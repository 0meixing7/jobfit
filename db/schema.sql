-- =============================================================================
-- JobFit 数据库 Schema — Postgres 15+（Supabase 兼容）
-- 契约版本: contract-v1.0.0   |   对齐文档: docs/contracts.md §1
-- 说明:
--   1) 方言为 Postgres；枚举统一用 text + CHECK（不用 CREATE TYPE），
--      目的是让 backend t2 的 SQLite 本地开发也能用同一份 DDL 语义（SQLite 侧由迁移脚本降级处理，
--      只需把 jsonb→text、timestamptz→text、uuid 默认值改成应用层生成即可）。
--   2) 所有时间列用 timestamptz，写入 UTC；JSON 传输格式见契约 §0。
--   3) RLS 段仅在 Supabase 环境执行；本地直连 Postgres 时整段无效（auth.uid() 不存在），
--      用 `psql -v skip_rls=1` 之外的简单做法：把第 9 节注释掉即可。
--   4) 本文件是唯一 DDL 源；改它必须同步改 docs/contracts.md 并升版本。
-- =============================================================================

create extension if not exists pgcrypto;   -- gen_random_uuid()

-- -----------------------------------------------------------------------------
-- 0. 通用触发器：updated_at 自动维护
-- -----------------------------------------------------------------------------
create or replace function set_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

-- =============================================================================
-- 1. jds — 岗位（JD）
-- =============================================================================
create table if not exists jds (
  id               uuid primary key default gen_random_uuid(),
  owner_id         uuid not null references auth.users (id) on delete cascade,

  company          text,
  title            text not null,
  location         text,
  seniority        text not null default 'unknown',
  employment_type  text not null default 'unknown',
  years_min        numeric(3,1),
  years_max        numeric(3,1),
  education_min    text not null default 'unknown',

  raw_text         text not null,
  source_url       text,
  source_platform  text,
  content_hash     text not null,

  extract_status   text not null default 'pending',
  extract_error    text,
  extract_model    text,
  prompt_version   text not null default 'jd-extract-v1.0.0',
  extracted        jsonb,

  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),

  constraint jds_title_len        check (char_length(title) between 1 and 160),
  constraint jds_company_len      check (company is null or char_length(company) <= 120),
  constraint jds_location_len     check (location is null or char_length(location) <= 120),
  constraint jds_source_url_fmt   check (source_url is null or source_url ~ '^https?://'),
  constraint jds_source_platform  check (source_platform is null or char_length(source_platform) <= 80),
  constraint jds_raw_text_len     check (char_length(raw_text) between 40 and 20000),
  constraint jds_content_hash_fmt check (content_hash ~ '^sha256:[0-9a-f]{64}$'),

  constraint jds_seniority_enum check (seniority in ('intern','junior','mid','senior','staff','unknown')),
  constraint jds_employment_enum check (employment_type in ('full_time','part_time','intern','contract','unknown')),
  constraint jds_education_enum check (education_min in ('none','associate','bachelor','master','phd','unknown')),
  constraint jds_extract_status_enum check (extract_status in ('pending','succeeded','failed')),

  constraint jds_years_min_range check (years_min is null or (years_min >= 0 and years_min <= 40)),
  constraint jds_years_max_range check (years_max is null or (years_max >= 0 and years_max <= 40)),
  constraint jds_years_order     check (years_min is null or years_max is null or years_max >= years_min),

  constraint jds_owner_content_hash_uniq unique (owner_id, content_hash)
);

comment on table  jds is '岗位 JD：原文 + 结构化抽取结果；raw_text 是证据引用唯一来源';
comment on column jds.content_hash is 'sha256:<64 hex>，规范化 raw_text 的摘要，用于同用户去重';
comment on column jds.extract_status is 'pending/succeeded/failed，失败时原文仍保留，可重试抽取';

create index if not exists jds_owner_created_idx on jds (owner_id, created_at desc);
create index if not exists jds_owner_status_idx  on jds (owner_id, extract_status);
create index if not exists jds_title_trgm_idx    on jds (lower(title));

create trigger jds_set_updated_at
  before update on jds
  for each row execute function set_updated_at();

-- =============================================================================
-- 2. resumes — 简历
-- =============================================================================
create table if not exists resumes (
  id                 uuid primary key default gen_random_uuid(),
  owner_id           uuid not null references auth.users (id) on delete cascade,

  name               text not null,
  file_path          text,
  raw_text           text not null,
  content_hash       text not null,

  years_experience   numeric(3,1),
  highest_education  text not null default 'unknown',
  skills             jsonb,
  experiences        jsonb,
  extracted          jsonb,

  extract_status     text not null default 'pending',
  extract_error      text,
  is_default         boolean not null default false,

  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),

  constraint resumes_name_len        check (char_length(name) between 1 and 120),
  constraint resumes_raw_text_len    check (char_length(raw_text) between 40 and 20000),
  constraint resumes_content_hash_fmt check (content_hash ~ '^sha256:[0-9a-f]{64}$'),
  constraint resumes_years_range     check (years_experience is null or (years_experience >= 0 and years_experience <= 50)),
  constraint resumes_education_enum  check (highest_education in ('none','associate','bachelor','master','phd','unknown')),
  constraint resumes_extract_status_enum check (extract_status in ('pending','succeeded','failed')),

  constraint resumes_owner_content_hash_uniq unique (owner_id, content_hash)
);

comment on table  resumes is '简历：原文 + 结构化抽取（技能/经历/项目），raw_text 是证据引用唯一来源';
comment on column resumes.years_experience is '服务端按 experiences 重算（实习按 50% 折算），见 docs/rubric.md §2.2';

create unique index if not exists resumes_one_default_per_owner
  on resumes (owner_id) where (is_default);

create index if not exists resumes_owner_created_idx on resumes (owner_id, created_at desc);

create trigger resumes_set_updated_at
  before update on resumes
  for each row execute function set_updated_at();

-- =============================================================================
-- 3. runs — 每次模型调用的执行记录（可观测 / 可复跑比对 / 评测）
-- =============================================================================
create table if not exists runs (
  id              uuid primary key default gen_random_uuid(),
  owner_id        uuid not null references auth.users (id) on delete cascade,

  purpose         text not null,
  status          text not null default 'running',
  jd_id           uuid references jds (id) on delete set null,
  resume_id       uuid references resumes (id) on delete set null,

  model           text not null,
  prompt_version  text,
  rubric_version  text,
  input_hash      text not null,

  attempt         integer not null default 1,
  latency_ms      integer,
  tokens_in       integer,
  tokens_out      integer,
  cost_usd        numeric(10,6),

  error_code      text,
  error_message   text,
  payload         jsonb,

  created_at      timestamptz not null default now(),
  finished_at     timestamptz,

  constraint runs_purpose_enum check (purpose in ('extract_jd','extract_resume','match')),
  constraint runs_status_enum  check (status in ('running','succeeded','failed')),
  constraint runs_attempt_pos  check (attempt >= 1),
  constraint runs_latency_nonneg check (latency_ms is null or latency_ms >= 0),
  constraint runs_tokens_nonneg  check ((tokens_in is null or tokens_in >= 0) and (tokens_out is null or tokens_out >= 0)),
  constraint runs_cost_nonneg    check (cost_usd is null or cost_usd >= 0),
  constraint runs_input_hash_fmt check (input_hash ~ '^sha256:[0-9a-f]{64}$')
);

comment on table runs is '一次模型调用 = 一条 run；id 同时作为响应头 X-Request-Id';
comment on column runs.input_hash is 'sha256(owner+jd_hash+resume_hash+rubric_version+prompt_version)，重跑对比键';

create index if not exists runs_owner_created_idx on runs (owner_id, created_at desc);
create index if not exists runs_input_hash_idx    on runs (input_hash);
create index if not exists runs_status_idx        on runs (status) where status = 'running';

-- =============================================================================
-- 4. matches — 匹配结果（5 分项 + 证据）
-- =============================================================================
create table if not exists matches (
  id              uuid primary key default gen_random_uuid(),
  owner_id        uuid not null references auth.users (id) on delete cascade,
  jd_id           uuid not null references jds (id) on delete cascade,
  resume_id       uuid not null references resumes (id) on delete cascade,
  run_id          uuid not null references runs (id) on delete cascade,

  total_score     numeric(5,2) not null,
  verdict         text not null,

  subscores       jsonb not null,
  evidence        jsonb not null,
  gaps            jsonb not null default '[]'::jsonb,
  verification    jsonb not null,

  rubric_version  text not null default 'rubric-v1.1.0',
  prompt_version  text not null default 'match-v1.0.0',
  model           text not null,
  input_hash      text not null,

  created_at      timestamptz not null default now(),

  constraint matches_total_range   check (total_score >= 0 and total_score <= 100),
  constraint matches_verdict_enum  check (verdict in ('match','partial','mismatch')),
  constraint matches_input_hash_fmt check (input_hash ~ '^sha256:[0-9a-f]{64}$'),

  -- 结构强约束：subscores 必须恰好有 5 个固定键；evidence 至少 1 条
  constraint matches_subscores_keys check (
    subscores ?& array['skills','experience','keywords','hard_requirements','bonus']
  ),
  constraint matches_evidence_shape check (
    jsonb_typeof(evidence) = 'array' and jsonb_array_length(evidence) >= 1
  ),
  constraint matches_gaps_shape check (jsonb_typeof(gaps) = 'array')
);

comment on table  matches is '一次评分结果；同 jd+resume 可有多条（重跑），最新用 created_at desc 取';
comment on column matches.subscores is '固定 5 键：skills/experience/keywords/hard_requirements/bonus，见 docs/rubric.md';
comment on column matches.evidence is '证据数组，每条含 jd_quote/resume_quote 与 span，必须逐字可校验';

-- 不唯一：稳定性评测需要对同一输入重跑多次
create index if not exists matches_pair_idx      on matches (jd_id, resume_id, created_at desc);
create index if not exists matches_owner_idx     on matches (owner_id, created_at desc);
create index if not exists matches_run_idx       on matches (run_id);
create index if not exists matches_input_hash_idx on matches (input_hash);

-- =============================================================================
-- 5. applications — 投递看板
-- =============================================================================
create table if not exists applications (
  id              uuid primary key default gen_random_uuid(),
  owner_id        uuid not null references auth.users (id) on delete cascade,

  match_id        uuid references matches (id) on delete set null,
  jd_id           uuid not null references jds (id) on delete restrict,
  resume_id       uuid not null references resumes (id) on delete restrict,

  status          text not null default 'todo',
  channel         text,
  applied_at      timestamptz,
  next_action_at  timestamptz,
  notes           text,

  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),

  constraint applications_status_enum check (status in ('todo','applied','interview','offer','rejected','ghosted')),
  constraint applications_channel_len check (channel is null or char_length(channel) <= 80),
  constraint applications_notes_len   check (notes is null or char_length(notes) <= 4000),
  -- 同一 JD + 同一简历只允许一条投递记录（看板去重）
  constraint applications_owner_pair_uniq unique (owner_id, jd_id, resume_id)
);

comment on table  applications is '投递看板：状态机见 docs/contracts.md §1.7；不合法流转由应用层返回 INVALID_TRANSITION';
comment on column applications.applied_at is '首次转为 applied 时由服务端写入（若为空）';

create index if not exists applications_owner_status_idx on applications (owner_id, status);
create index if not exists applications_owner_next_idx   on applications (owner_id, next_action_at nulls last);
create index if not exists applications_match_idx        on applications (match_id);

create trigger applications_set_updated_at
  before update on applications
  for each row execute function set_updated_at();

-- =============================================================================
-- 6. 行级安全（Supabase）：每张表按 owner_id = auth.uid() 隔离
--    本地直连 Postgres 时 auth.uid() 不存在 → 整段不要执行
-- =============================================================================
alter table jds          enable row level security;
alter table resumes      enable row level security;
alter table runs         enable row level security;
alter table matches      enable row level security;
alter table applications enable row level security;

drop policy if exists jds_owner_all on jds;
create policy jds_owner_all on jds
  for all to authenticated
  using (owner_id = auth.uid())
  with check (owner_id = auth.uid());

drop policy if exists resumes_owner_all on resumes;
create policy resumes_owner_all on resumes
  for all to authenticated
  using (owner_id = auth.uid())
  with check (owner_id = auth.uid());

drop policy if exists runs_owner_all on runs;
create policy runs_owner_all on runs
  for all to authenticated
  using (owner_id = auth.uid())
  with check (owner_id = auth.uid());

drop policy if exists matches_owner_all on matches;
create policy matches_owner_all on matches
  for all to authenticated
  using (owner_id = auth.uid())
  with check (owner_id = auth.uid());

drop policy if exists applications_owner_all on applications;
create policy applications_owner_all on applications
  for all to authenticated
  using (owner_id = auth.uid())
  with check (owner_id = auth.uid());

-- =============================================================================
-- 7. 一致性自检（部署后手动跑一遍，期望全部返回 0 行）
-- =============================================================================
-- 7.1 总分与加权分项不一致的行（容差 0.05）
-- select id, total_score, subscores from matches
--  where abs(total_score - (
--          (subscores->'skills'->>'score')::numeric            * 0.35
--        + (subscores->'experience'->>'score')::numeric        * 0.25
--        + (subscores->'keywords'->>'score')::numeric          * 0.15
--        + (subscores->'hard_requirements'->>'score')::numeric * 0.20
--        + (subscores->'bonus'->>'score')::numeric             * 0.05
--      )) > 0.05;
--
-- 7.2 状态为 applied/interview/offer 但 applied_at 为空
-- select id from applications where status in ('applied','interview','offer') and applied_at is null;
--
-- 7.3 证据数组为空的匹配
-- select id from matches where jsonb_array_length(evidence) = 0;
