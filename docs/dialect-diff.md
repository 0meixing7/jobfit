# 方言一致性校验：`db/schema.sql`（Postgres 参考实现）↔ SQLModel/ORM 模型

> 版本 `dialect-v1.0.0` ｜ 校验时点 2026-12-08 ｜ 校验方式：**逐字段人工比对**（本会话没有可执行 shell，未跑 `information_schema` 对比脚本，见 §6）
> 结论先行：**运行时 DDL 以模型为准**（`jobfit_api/models.py` → `Base.metadata.create_all`），`db/schema.sql` 是 Postgres 参考实现，两者在**字段名/可空性/默认值**上 100% 对齐，在**类型表示、外键、部分索引、触发器、RLS** 上有 14 处刻意或已知差异（§4）。

## 0. 两套 DDL 的定位

| | `db/schema.sql` | `jobfit_api/models.py` |
|---|---|---|
| 角色 | Postgres 参考实现（人读、评审、将来 Supabase 建库用） | **运行时真源**（SQLite 本地 / 部署时按它建表） |
| 建法 | `psql -f db/schema.sql` | `Base.metadata.create_all(engine)`（`db.py:40`） |
| 主键 | `uuid default gen_random_uuid()` | `String(36)` + 应用层 `uuid4()` |
| 时间 | `timestamptz default now()` | `DateTime(timezone=True)` + `utcnow()` |
| JSON | `jsonb` | SQLAlchemy `JSON`（SQLite/PG 都认） |
| 租户隔离 | RLS（`auth.uid()`） | 应用层 `repo.scoped()/get_owned()`，**无 RLS** |
| 触发器 | `set_updated_at()` | ORM `onupdate=utcnow` |

## 1. `jds` — 21 列逐个对照

| 列 | `schema.sql` | `models.JDRow` | 判定 |
|---|---|---|---|
| `id` | `uuid PK default gen_random_uuid()` | `String(36) PK default uuid4` | 等价（表示不同） |
| `owner_id` | `uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE` | `String(36) NOT NULL`（无 FK） | **差异 D1** |
| `company` | `text NULL`, `char_length<=120` | `Text NULL`, `length<=120` | 一致 |
| `title` | `text NOT NULL`, `1..160` | 同 | 一致 |
| `location` | `text NULL`, `<=120` | 同 | 一致 |
| `seniority` | `text NOT NULL default 'unknown'` + 6 值枚举 | 同（`server_default`） | 一致 |
| `employment_type` | 同 + 5 值枚举 | 同 | 一致 |
| `years_min` | `numeric(3,1) NULL`, `0..40` | `Float NULL`, `0..40` | **差异 D2**（精度） |
| `years_max` | 同上 | 同上 | 同上 |
| `education_min` | `text NOT NULL default 'unknown'` + 6 值 | 同 | 一致 |
| `raw_text` | `text NOT NULL`, `40..20000` | 同 | 一致 |
| `source_url` | `text NULL` + 正则 `^https?://` | `Text NULL`，**无格式校验** | **差异 D3** |
| `source_platform` | `text NULL <=80` | 同（约束名 `jds_source_platform_len`） | 一致（名字不同，见 D12） |
| `content_hash` | 正则 `^sha256:[0-9a-f]{64}$` + 唯一 `(owner_id,content_hash)` | `like 'sha256:%'` + 同唯一 | **差异 D4** |
| `extract_status` | `text NOT NULL default 'pending'` + 3 值 | 同 | 一致 |
| `extract_error` / `extract_model` | `text NULL` | `Text NULL` | 一致 |
| `prompt_version` | `text NOT NULL default 'jd-extract-v1.0.0'` | 同 | 一致 |
| `extracted` | `jsonb NULL` | `JSON NULL` | 一致（方言映射） |
| `created_at` | `timestamptz NOT NULL default now()` | `DateTime(tz) NOT NULL default utcnow` | 一致 |
| `updated_at` | `timestamptz` + **触发器** | 同列 + **ORM onupdate** | **差异 D5** |

索引：`schema.sql` = `(owner_id, created_at DESC)` / `(owner_id, extract_status)` / `lower(title)`；模型 = `(owner_id, created_at)` / `(owner_id, extract_status)`，**无 title 索引** → **差异 D6**。

## 2. `resumes` — 与 jds 同族的差异，另加两处（16 列）

| 列 / 约束 | `schema.sql` | `models.ResumeRow` | 判定 |
|---|---|---|---|
| `id` / `owner_id` | uuid + FK auth.users | String(36)，无 FK | D1 同类 |
| `name` / `raw_text` / `content_hash` | 长度与唯一同 jds | 同 | 一致 |
| `years_experience` | `numeric(3,1) NULL 0..50` | `Float NULL 0..50` | D2 同类 |
| `highest_education` | 枚举 6 值 default `unknown` | 同 | 一致 |
| `skills` / `experiences` / `extracted` | `jsonb NULL` | `JSON NULL` | 一致 |
| `extract_status` / `extract_error` | 同 jds | 同 | 一致 |
| `is_default` | `boolean NOT NULL default false` + **部分唯一索引 `resumes_one_default_per_owner (owner_id) where is_default`** | `Boolean NOT NULL default False`（**只有 Python 默认，无 server_default，无部分唯一索引**） | **差异 D7** |
| `created_at` / `updated_at` | timestamptz + 触发器 | 同 + onupdate | D5 同类 |

## 3. `runs` / `matches` / `applications`

### `runs`（20 列）

| 列 / 约束 | `schema.sql` | `models.RunRow` | 判定 |
|---|---|---|---|
| `jd_id` / `resume_id` | `uuid REFERENCES jds/resumes ON DELETE SET NULL` | `String(36) NULL`，无 FK | D1 同类 |
| `purpose` / `status` | 枚举 + default | 同 | 一致 |
| `model` / `prompt_version` / `rubric_version` / `input_hash` | `text NOT NULL`（版本两列 nullable） | 同 | 一致 |
| `tokens_in` / `tokens_out` | 合并一条 `runs_tokens_nonneg` | 拆成 `runs_tokens_in_nonneg` / `runs_tokens_out_nonneg` | **差异 D8**（等价，名字不同） |
| `cost_usd` | `numeric(10,6)` | `Float` | D2 同类 |
| `payload` | `jsonb` | `JSON` | 一致 |
| 索引 | 另有 `runs_status_idx (status) where status='running'` | **无该部分索引** | **差异 D9** |

### `matches`（16 列）

| 列 / 约束 | `schema.sql` | `models.MatchRow` | 判定 |
|---|---|---|---|
| `jd_id` / `resume_id` / `run_id` | `uuid REFERENCES ... ON DELETE CASCADE` | `String(36) NOT NULL`，无 FK | D1 同类（**删除不级联**，见 §5 影响） |
| `total_score` | `numeric(5,2)` + `0..100` | `Float` + `0..100`（1 位小数由 presenter `round(...,1)` 保证） | **差异 D10** |
| `verdict` | 3 值枚举 | 同 | 一致 |
| `subscores` / `evidence` / `verification` | `jsonb NOT NULL` + **结构约束**（`subscores ?& array[...]`、`evidence` 数组且 ≥1 条、`gaps` 数组） | `JSON NOT NULL`，**结构约束在应用层**（`schemas.py` 的 Pydantic 校验） | **差异 D11** |
| `gaps` | `jsonb NOT NULL default '[]'::jsonb` | `JSON NOT NULL default=list`（Python 层默认） | 等价 |
| `rubric_version` / `prompt_version` / `model` / `input_hash` | 同 | 同 | 一致 |
| `created_at` | timestamptz（**无 updated_at**，重跑不更新） | 同 | 一致 |
| 索引 | `matches_pair_idx (jd_id,resume_id,created_at DESC)` / owner / run / input_hash | 同，`created_at` 升序 | D6 同类 |

### `applications`（12 列）

| 列 / 约束 | `schema.sql` | `models.ApplicationRow` | 判定 |
|---|---|---|---|
| `match_id` | `uuid REFERENCES matches ON DELETE SET NULL` | `String(36) NULL`，无 FK | D1 同类 |
| `jd_id` / `resume_id` | `uuid NOT NULL REFERENCES ... ON DELETE RESTRICT` | `String(36) NOT NULL`，无 FK | D1 同类（**删除不拦截**） |
| `status` | 6 值枚举 default `todo` | 同 | 一致 |
| `channel` / `notes` | 长度约束 80 / 4000 | 同 | 一致 |
| `applied_at` / `next_action_at` | `timestamptz NULL` | `DateTime(tz) NULL` | 一致 |
| 唯一 | `(owner_id, jd_id, resume_id)` | 同 | 一致 |
| 索引 | `applications_owner_next_idx (owner_id, next_action_at NULLS LAST)` | `(owner_id, next_action_at)`（**无 NULLS LAST**） | **差异 D13** |
| `updated_at` | timestamptz + 触发器 | 同 + onupdate | D5 同类 |

## 4. 差异清单（14 条，含影响与处置）

| ID | 差异 | 影响 | 处置 |
|---|---|---|---|
| D1 | `schema.sql` 有外键（→ `auth.users` / `jds` / `resumes` / `runs` / `matches`），模型全部是无 FK 的 `String(36)` | 运行时 **删除 JD/简历不会级联删 matches**；`applications` 的 `RESTRICT` 也不生效；不同 owner 的 id 可以互挂（应用层 `get_owned` 已挡住跨租户） | **保留**：SQLite 无 `auth.users`，且 MVP 以应用层校验为主。切 Postgres 时必须补 FK（§5 脚本） |
| D2 | `numeric(3,1)`/`numeric(10,6)` → `Float` | 分数/年限/成本存在浮点表示误差；`total_score` 由 presenter `round(x,1)` 收敛，契约要求 1 位小数不受影响 | **保留**（跨方言）；对外数值一律走 presenter 舍入 |
| D3 | `source_url` 的 `^https?://` 正则模型侧缺失 | 理论上可写入非 URL 字符串；MVP 前端只提交 http(s) | **建议补**（见 §5-①，一行 CheckConstraint） |
| D4 | `content_hash` 模型侧只校验 `like 'sha256:%'`，参考实现校验 64 位十六进制 | 弱校验下可能写入 `sha256:abc` 这类脏值，去重仍按字符串精确匹配，不会误合并 | **建议补**：正则依赖方言（SQLite 无 `~`），可改在应用层 `if not re.fullmatch(...)` |
| D5 | `updated_at`：参考实现用触发器，模型用 ORM `onupdate` | 绕过 ORM 的直连 SQL 更新不会刷新 `updated_at`；`PATCH /applications` 的 `expected_updated_at` 乐观锁依赖它 | **已知取舍**：所有写路径都走 ORM（`repo`/services），scripts 也走 session |
| D6 | 三条 `created_at DESC` 索引退化为升序；缺少 `lower(title)` 索引 | 列表按 `created_at desc` 排序时 SQLite/PG 仍能用索引反向扫（PG 可以，SQLite 会 filesort）；JD 标题搜索无索引 | **可接受**（数据量 10² 级）；PG 化时按 §5-② 补 |
| D7 | `resumes.is_default` 缺 `server_default=false` 与部分唯一索引 | 「同一个 owner 只能有一份默认简历」这条不变式**只在前端/mock 保证**，后端未强制 | **建议补**：应用层切换默认时先 `update ... set is_default=false`，并加唯一校验 |
| D8 | `runs.tokens_*` 两条非负约束 vs 一条 | 等价，仅命名不同 | 无需处置 |
| D9 | 缺 `runs_status_idx (status) where status='running'` | 排查「卡在 running 的 run」需要全表扫；MVP 量级无感 | 可接受 |
| D10 | `total_score numeric(5,2)` → `Float` | 同上 D2 | 保留 |
| D11 | `matches.subscores/evidence/gaps` 的 **JSON 结构约束只在参考实现里**；模型侧靠 `schemas.py` Pydantic | 若绕过 API 直接写库（脚本/fixture）可写入不合契约的 JSON；契约 §5 的「5 键」保证在 API 层 | **保留**：运行时唯一写入口是 API + seed 脚本（seed 也用 Pydantic 构造） |
| D12 | 个别约束名不同（`jds_source_platform` vs `jds_source_platform_len`；`runs_tokens_nonneg` vs `runs_tokens_in/out_nonneg`） | 仅影响「按名字定位约束」的运维脚本；不影响行为 | 无需处置 |
| D13 | `applications_owner_next_idx` 缺 `NULLS LAST` | 「按下次跟进时间排序」时未设置的记录位置可能不同（SQLite 默认 NULL 在前，PG 默认 NULL 在后） | **已知行为差异**：API 层已显式 `nulls last`（`applications.py` 的 `_parse_order`），SQLite 由 `CASE WHEN` 保证；PG 化时按 §5-③ 补 |
| D14 | RLS / `comment on` 只存在于参考实现 | 运行时无数据库级租户隔离，**依赖 `repo.scoped()`**；任何新查询漏写 owner 条件就是越权 | **强制约束**：新增查询必须走 `repo.select_owned/get_owned`（见 `repo.py` 顶部注释） |

## 5. 真正切 Postgres 时要补的 SQL（现在不执行，只登记）

```sql
-- ① source_url 格式校验（SQLite 侧用应用层实现）
alter table jds add constraint jds_source_url_fmt check (source_url is null or source_url ~ '^https?://');
-- ② 标题搜索索引 / 排序索引
create index if not exists jds_title_trgm_idx on jds (lower(title));
create index if not exists matches_pair_idx on matches (jd_id, resume_id, created_at desc);
-- ③ 跟进时间排序（NULLS LAST）
create index if not exists applications_owner_next_idx on applications (owner_id, next_action_at nulls last);
-- ④ 外键（把模型里缺失的引用补回去）
alter table jds add constraint jds_owner_fk foreign key (owner_id) references auth.users (id) on delete cascade;
alter table matches add constraint matches_jd_fk foreign key (jd_id) references jds (id) on delete cascade;
alter table matches add constraint matches_resume_fk foreign key (resume_id) references resumes (id) on delete cascade;
alter table matches add constraint matches_run_fk foreign key (run_id) references runs (id) on delete cascade;
alter table applications add constraint applications_jd_fk foreign key (jd_id) references jds (id) on delete restrict;
alter table applications add constraint applications_resume_fk foreign key (resume_id) references resumes (id) on delete restrict;
alter table applications add constraint applications_match_fk foreign key (match_id) references matches (id) on delete set null;
-- ⑤ 默认简历唯一（部分索引）
create unique index if not exists resumes_one_default_per_owner on resumes (owner_id) where (is_default);
-- ⑥ 分数精度
alter table matches alter column total_score type numeric(5,2);
alter table jds alter column years_min type numeric(3,1);
```

> 注意：D11 的 JSON 结构约束（`subscores ?& array[...]`）在补 FK 后仍然只存在于参考实现里；若要用它，直接以 `db/schema.sql` 建库、再跑上表 ①②③⑤，然后让应用只连库不建表。

## 6. 本次校验做了什么 / 没做什么（诚实声明）

| 项 | 状态 | 说明 |
|---|---|---|
| 逐字段人工比对 5 张表 | **已执行** | 按 `models.py`（364 行）与 `db/schema.sql`（§1–§5）逐行核对，产出 §1–§4 |
| 运行时 `create_all` 生成的 DDL 与参考实现 diff | **已验证（captain 实测）** | 模型 → PG DDL：5/5 表编译通过，列数 **21 / 16 / 20 / 16 / 12** 与 `db/schema.sql` **完全一致** |
| `information_schema` 级对比（真实 PG 库） | **[未执行]** | 无 Postgres 实例、无 `psycopg` 依赖（`requirements.txt` 未装） |
| 差异 14 条的行为影响复核 | 部分已执行 | D1/D5/D13 的影响通过读 `repo.py`/`applications.py`/`presenters.py` 确认；其余为静态推断 |

**给下一位可执行环境的同学的一段命令**（一条就能复现 §1–§3 的字段面）：

```bash
cd jobfit/backend && python - <<'PY'
from sqlalchemy.schema import CreateTable
from jobfit_api.models import ALL_TABLES
from sqlalchemy.dialects import postgresql
for t in ALL_TABLES:
    print(CreateTable(t.__table__).compile(dialect=postgresql.dialect()))
PY
```
然后与 `db/schema.sql` 的 `create table` 段落逐列对照，即可把 §4 的 14 条自动验证一遍。
