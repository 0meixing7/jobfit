# JobFit 契约文档（数据模型 / API / 抽取 Prompt / 评分输出）

| 项 | 值 |
|---|---|
| 文档版本 | `contract-v1.0.0` |
| 状态 | 冻结（backend / frontend / eval 按此实现；改动走变更流程） |
| 适用阶段 | W1–W4 |
| 对齐文档 | [`docs/rubric.md`](./rubric.md)（评分口径）、[`db/schema.sql`](../db/schema.sql)（DDL）、`eval/README.md`（评测口径） |
| 拥有者 | architect |

> 本文件是**唯一契约源**。backend 不得擅自增删字段；需要改契约时先提给 architect，改完同步升级 `contract-vX.Y.Z` 与 `rubric_version / prompt_version`。

---

## 0. 全局约定

| 约定 | 规则 |
|---|---|
| Base URL | 本地 `http://127.0.0.1:8000/api/v1`，部署 `https://<host>/api/v1` |
| 传输 | 仅 HTTPS（本地 HTTP），`Content-Type: application/json; charset=utf-8`，请求/响应均 UTF-8 |
| ID | 全部 UUIDv4 字符串（小写带连字符），由数据库 `gen_random_uuid()` 生成，客户端不得自造 |
| 时间 | ISO 8601 UTC，秒级，形如 `2026-12-08T01:20:11Z`（DB 列 `timestamptz`） |
| 分数 | 0–100 的 `numeric(5,2)`，JSON 中最多 1 位小数（`80.5`）；**不得**出现 `NaN / null / 字符串数字` |
| 枚举 | 全小写 snake_case，闭集；DB 用 `CHECK` 约束，Python 用 `Literal` / `Enum`，TS 用 union |
| 鉴权 | `Authorization: Bearer <supabase_access_token>`；资源按 token 的 `sub` 隔离（`owner_id`）。本地开发 `AUTH_MODE=dev` 时可用 `X-Dev-User: <uuid>` 顶替 |
| 租户隔离 | 所有查询必须带 `owner_id = 当前用户`；跨用户访问一律 `404 NOT_FOUND`（不泄漏存在性） |
| 分页 | `?limit=1..100`（默认 20）+ `?offset=0`（默认 0），响应含 `total` |
| 幂等 | `POST` 可带 `Idempotency-Key`（客户端生成 UUID）；同 key 24h 内返回首次结果并附 `deduped: true`。无 key 时按 `content_hash` 去重（同用户同内容返回既有行） |
| 错误结构 | 统一 `{"error": {"code", "message", "details", "request_id"}}`，见 §3.2 |
| 版本头 | 响应带 `X-Contract-Version: 1.0.0`；不兼容变更升主版本 |
| 请求追踪 | 响应带 `X-Request-Id`；日志与 `runs` 表用同一 id 关联 |

**文本规范化（quote / span 的唯一口径）**：`raw_text` 存库前做 `NFC` 归一 + `\r\n → \n` + 去掉行尾空白；此后所有 `quote` 必须是该缓冲区**逐字子串**，`span = [start, end)` 是同一缓冲区上的 0 基字符偏移。服务端负责校验，不允许“改写后引用”。

---

## 1. 数据模型

### 1.1 关系总览

```
users(auth.users)
   │ 1
   ├──< jds            (owner_id)
   ├──< resumes        (owner_id)
   ├──< runs           (owner_id)
   └──< applications   (owner_id)

runs 1 ──< matches            (match.run_id，一次评分 = 一条 run)
jds  1 ──< matches            (match.jd_id)
resumes 1 ──< matches         (match.resume_id)
matches 1 ──< applications    (application.match_id，一条匹配最多一个投递记录)
jds  1 ──< applications       (application.jd_id)
resumes 1 ──< applications    (application.resume_id)
```

约束要点：

- `matches (jd_id, resume_id, input_hash)` **不唯一**——同一对输入会被重跑（稳定性评测需要多条）。最新一条用 `created_at DESC` 取。
- `applications (owner_id, jd_id, resume_id)` **唯一**——同一 JD + 同一简历只允许一条投递记录，避免看板重复。
- `jds` / `resumes` 的 `content_hash` 在 `(owner_id, content_hash)` 上唯一（去重）。
- 删除 `jds` / `resumes` 级联删除其 `matches`；`applications` 用 `ON DELETE RESTRICT`（有投递记录时不允许删 JD，先归档）。

### 1.2 `jds`（岗位）

| 字段 | 类型 | 可空 | 默认 / 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK, `gen_random_uuid()` | |
| `owner_id` | uuid | 否 | FK `auth.users(id)` ON DELETE CASCADE | 数据归属 |
| `company` | text | 是 | `length <= 120` | 公司名，抽取失败时允许人工填 |
| `title` | text | 否 | `length 1..160` | 岗位名 |
| `location` | text | 是 | `length <= 120` | 城市/远程 |
| `seniority` | text | 否 | CHECK ∈ `intern/junior/mid/senior/staff/unknown`，默认 `unknown` | 职级 |
| `employment_type` | text | 否 | CHECK ∈ `full_time/part_time/intern/contract/unknown`，默认 `unknown` | 用工形式 |
| `years_min` | numeric(3,1) | 是 | `>= 0` | 要求最低年限 |
| `years_max` | numeric(3,1) | 是 | `>= years_min` | 要求最高年限 |
| `education_min` | text | 否 | CHECK ∈ `none/associate/bachelor/master/phd/unknown`，默认 `unknown` | 学历门槛 |
| `raw_text` | text | 否 | `length >= 40` | JD 原文（规范化后），**证据引用的唯一来源** |
| `source_url` | text | 是 | `^https?://` | 原始链接 |
| `source_platform` | text | 是 | `length <= 80` | 渠道（meituan/liepin/…） |
| `content_hash` | text | 否 | `sha256:<64 hex>`，唯一 `(owner_id, content_hash)` | 去重 |
| `extract_status` | text | 否 | CHECK ∈ `pending/succeeded/failed`，默认 `pending` | 抽取状态 |
| `extract_error` | text | 是 | | 失败原因（给人看的一句话） |
| `extract_model` | text | 是 | | 抽取用模型名 |
| `prompt_version` | text | 否 | 默认 `jd-extract-v1.0.0` | 可追溯 |
| `extracted` | jsonb | 是 | | 结构化抽取结果（§4.3 输出原样存储） |
| `created_at` | timestamptz | 否 | `now()` | |
| `updated_at` | timestamptz | 否 | `now()` + 触发器 | |

### 1.3 `resumes`（简历）

| 字段 | 类型 | 可空 | 默认 / 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK | |
| `owner_id` | uuid | 否 | FK `auth.users(id)` CASCADE | |
| `name` | text | 否 | `length 1..120` | 简历名称（如“梅兴-AI Agent-实习”） |
| `file_path` | text | 是 | | Supabase Storage 路径；纯文本导入时为 null |
| `raw_text` | text | 否 | `length >= 40` | 简历正文（规范化后），证据来源 |
| `content_hash` | text | 否 | 唯一 `(owner_id, content_hash)` | 去重 |
| `years_experience` | numeric(3,1) | 是 | `>= 0` | 总工作年限（实习按月折算见 rubric §2.2） |
| `highest_education` | text | 否 | 同 `education_min` 枚举，默认 `unknown` | |
| `skills` | jsonb | 是 | | `[{"name","years","evidence_quote"}]` |
| `experiences` | jsonb | 是 | | `[{"company","title","start","end","highlights":[{"text","quote"}]}]` |
| `extracted` | jsonb | 是 | | 完整抽取结果（§4.6） |
| `extract_status` | text | 否 | 同 jds | |
| `extract_error` | text | 是 | | |
| `is_default` | boolean | 否 | 默认 `false`；`(owner_id) where is_default` 唯一 | 默认简历 |
| `created_at` / `updated_at` | timestamptz | 否 | `now()` | |

### 1.4 `matches`（匹配结果）

| 字段 | 类型 | 可空 | 默认 / 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK | |
| `owner_id` | uuid | 否 | FK `auth.users(id)` CASCADE | |
| `jd_id` | uuid | 否 | FK `jds(id)` ON DELETE CASCADE | |
| `resume_id` | uuid | 否 | FK `resumes(id)` ON DELETE CASCADE | |
| `run_id` | uuid | 否 | FK `runs(id)` ON DELETE CASCADE | 本次评分对应 run |
| `total_score` | numeric(5,2) | 否 | `0 <= x <= 100` | 加权总分（rubric §1） |
| `verdict` | text | 否 | CHECK ∈ `match/partial/mismatch` | 判定（阈值 rubric §3） |
| `subscores` | jsonb | 否 | 5 个分项，键固定 | §5.2 |
| `evidence` | jsonb | 否 | 数组，≥1 条 | §5.3，**每条分项都必须有证据** |
| `gaps` | jsonb | 否 | 数组，可为 `[]` | 缺失项 / 未满足的硬性要求 |
| `verification` | jsonb | 否 | | 证据校验统计 §5.4 |
| `rubric_version` | text | 否 | 默认 `rubric-v1.1.0` | |
| `prompt_version` | text | 否 | 默认 `match-v1.0.0` | |
| `model` | text | 否 | | 评分模型 |
| `input_hash` | text | 否 | `sha256(owner+jd.content_hash+resume.content_hash+rubric_version+prompt_version)` | 可复跑比对 |
| `created_at` | timestamptz | 否 | `now()` | 重跑按此排序 |

### 1.5 `applications`（投递看板）

| 字段 | 类型 | 可空 | 默认 / 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK | |
| `owner_id` | uuid | 否 | FK CASCADE | |
| `match_id` | uuid | 是 | FK `matches(id)` ON DELETE SET NULL | 可先建卡后补匹配 |
| `jd_id` | uuid | 否 | FK `jds(id)` ON DELETE RESTRICT | |
| `resume_id` | uuid | 否 | FK `resumes(id)` ON DELETE RESTRICT | |
| `status` | text | 否 | CHECK ∈ `todo/applied/interview/offer/rejected/ghosted`，默认 `todo` | 状态机 §2.3 |
| `channel` | text | 是 | `length <= 80` | 官网/BOSS/内推 |
| `applied_at` | timestamptz | 是 | | 首次转为 `applied` 时自动写 |
| `next_action_at` | timestamptz | 是 | | 下次跟进提醒 |
| `notes` | text | 是 | `length <= 4000` | 备注 |
| `created_at` / `updated_at` | timestamptz | 否 | `now()` | |

### 1.6 `runs`（执行记录 / 可观测）

| 字段 | 类型 | 可空 | 默认 / 约束 | 说明 |
|---|---|---|---|---|
| `id` | uuid | 否 | PK | 同时也是 `X-Request-Id` |
| `owner_id` | uuid | 否 | FK CASCADE | |
| `purpose` | text | 否 | CHECK ∈ `extract_jd/extract_resume/match` | |
| `status` | text | 否 | CHECK ∈ `running/succeeded/failed` | |
| `jd_id` / `resume_id` | uuid | 是 | FK SET NULL | 关联对象（评测样本可能不入库） |
| `model` | text | 否 | | |
| `prompt_version` / `rubric_version` | text | 是 | | |
| `input_hash` | text | 否 | | 重跑对比键 |
| `attempt` | int | 否 | `>= 1`，默认 1 | 内部重试序号 |
| `latency_ms` | int | 是 | `>= 0` | |
| `tokens_in` / `tokens_out` | int | 是 | `>= 0` | |
| `cost_usd` | numeric(10,6) | 是 | `>= 0` | |
| `error_code` | text | 是 | | §3.2 码 |
| `error_message` | text | 是 | | |
| `payload` | jsonb | 是 | | 请求快照（脱敏，不含 key） |
| `created_at` | timestamptz | 否 | `now()` | |
| `finished_at` | timestamptz | 是 | | |

### 1.7 状态机：`applications.status`

| 当前 | 允许流转到 |
|---|---|
| `todo` | `applied`, `ghosted`, `rejected` |
| `applied` | `interview`, `rejected`, `ghosted`, `todo`（撤回） |
| `interview` | `offer`, `rejected`, `ghosted` |
| `offer` | （终态，仅允许改 `notes` / `next_action_at`） |
| `rejected` | `todo`（重新激活） |
| `ghosted` | `applied`, `rejected` |

非法流转 → `422 INVALID_TRANSITION`，`details.allowed` 给出允许值。

---

## 2. 错误码

| `code` | HTTP | 触发场景 | 客户端处理 |
|---|---|---|---|
| `VALIDATION_ERROR` | 422 | 请求体/查询参数不合法（Pydantic 失败） | 高亮 `details[].field` |
| `UNAUTHORIZED` | 401 | 缺 token / token 过期 | 跳登录 |
| `FORBIDDEN` | 403 | token 有效但角色不允许（如调评测接口） | 提示无权限 |
| `NOT_FOUND` | 404 | 资源不存在或不属于当前用户 | 回列表 |
| `CONFLICT` | 409 | 唯一约束冲突；或 `expected_updated_at` 过期 | 提示“已被修改，刷新” |
| `INVALID_TRANSITION` | 422 | 投递状态非法流转 | 按 `details.allowed` 重填 |
| `EXTRACTION_INVALID_JSON` | 422 | 抽取结果不满足 schema（重试 1 次后仍失败） | 显示原文 + “重新抽取” |
| `EXTRACTION_FAILED` | 502 | 模型/网络/额度失败 | 允许稍后重试 |
| `EVIDENCE_UNVERIFIED` | 422 | 某分项没有任何可通过逐字校验的证据 | 不允许入库，提示重跑 |
| `PAYLOAD_TOO_LARGE` | 413 | `raw_text` > 20000 字符 | 截断后再提 |
| `RATE_LIMITED` | 429 | 单用户 10 次评分/分钟 | 退避重试 |
| `INTERNAL_ERROR` | 500 | 未预期异常（兜底，不得用于可读错误） | 提示 + 报 `request_id` |

错误响应示例（`VALIDATION_ERROR`）：

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "请求体校验失败：raw_text 不能为空",
    "details": [{ "field": "raw_text", "issue": "must be at least 40 characters" }],
    "request_id": "6f0a9d3f-2c1e-4f7a-9b55-1e2a3c4d5e6f"
  }
}
```

---

## 3. API 契约

### 3.1 端点总览

| # | 方法 | 路径 | 用途 | 成功码 |
|---|---|---|---|---|
| 1 | GET | `/health` | 存活 + 依赖探活 | 200 |
| 2 | POST | `/jds` | 导入 JD（存原文 + 同步抽取） | 201 |
| 3 | GET | `/jds` | JD 列表（分页；`company` / `q` 过滤） | 200 |
| 4 | GET | `/jds/{jd_id}` | JD 详情 | 200 |
| 5 | POST | `/jds/{jd_id}/extract` | 重新抽取（失败重试入口） | 200 |
| 6 | DELETE | `/jds/{jd_id}` | 删除 JD（有投递记录时 409） | 204 |
| 7 | POST | `/resumes` | 导入简历 | 201 |
| 8 | GET | `/resumes` | 简历列表 | 200 |
| 9 | GET | `/resumes/{resume_id}` | 简历详情 | 200 |
| 10 | POST | `/matches` | 对某 JD + 简历打分（返回 5 分项 + 证据） | 201 |
| 11 | GET | `/matches` | 匹配历史（按 `jd_id`/`resume_id` 过滤） | 200 |
| 12 | GET | `/matches/{match_id}` | 单次匹配详情 | 200 |
| 13 | POST | `/matches/{match_id}/rerun` | 同输入再跑一次（稳定性） | 201 |
| 14 | POST | `/applications` | 建投递卡（从匹配或直接建） | 201 |
| 15 | GET | `/applications` | 看板列表（按状态分组可用） | 200 |
| 16 | PATCH | `/applications/{id}` | 状态流转 / 备注 | 200 |
| 17 | GET | `/runs/{run_id}` | 单次执行记录（排查/评测） | 200 |

> **实现状态（2026-12-08，captain 实测）**：后端已实现 **13/17**，与前端 `lib/api.js` 的 13 个操作一一对应 —— #2–#5、#8–#16。
> **未实现 4 个**（访问返回统一 404 信封）：#1 `GET /health`（健康检查改用 `/api/v1/openapi.json`）、#6 `DELETE /jds/{id}`、#7 `POST /resumes`（简历由 `scripts/seed_demo.py` 写入）、#17 `GET /runs/{run_id}`。

### 3.2 `GET /health`

请求：

```http
GET /api/v1/health
```

响应 `200`：

```json
{
  "status": "ok",
  "version": "0.1.0",
  "contract_version": "1.0.0",
  "deps": { "db": "ok", "llm": "degraded", "llm_detail": "no_api_key_configured" },
  "time": "2026-12-08T01:18:02Z"
}
```

`llm=degraded` 时 `POST /matches` 返回 `502 EXTRACTION_FAILED`（不返回假分数）。`db=down` 返回 `503`。

### 3.3 `POST /jds` — 导入 JD

请求：

```http
POST /api/v1/jds
Content-Type: application/json
Authorization: Bearer eyJhbGciOi...
Idempotency-Key: 3f6f1b0e-6c2a-4a54-9a6a-1b2c3d4e5f60
```

```json
{
  "raw_text": "AI Agent 研发工程师\n美团 · 北京\n岗位职责\n1. 负责 AI Agent 应用的创新架构设计与核心模块研发，构建和优化 Agentic 交互逻辑与智能决策引擎。\n2. 推动 AI Agent 的工程化落地，设计和实现高效的 Agentic 工作流。\n3. 构建和探索面向 Agent 的评估体系与方法。\n岗位基本要求\n1. 3 年以上后端或算法工程经验。\n2. 熟练掌握 Python，熟悉 LangChain / LangGraph 等 Agent 框架。\n3. 有 RAG 检索增强与向量数据库实战经验。\n加分项\n1. 有 LLM 应用线上稳定性治理经验。\n2. 有论文或开源项目。",
  "source_url": "https://zhaopin.meituan.com/web/position/detail?jobUnionId=3424160265",
  "source_platform": "meituan",
  "company": null,
  "title": null,
  "extract": true
}
```

字段说明：`raw_text` 必填 40–20000 字符；`extract=false` 时只存原文（`extract_status=pending`），供“先囤 JD 后批量抽取”。

响应 `201`：

```json
{
  "id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c",
  "owner_id": "1b7d2c3e-4f50-4a61-8b72-9c8d0e1f2a3b",
  "company": "美团",
  "title": "AI Agent 研发工程师",
  "location": "北京",
  "seniority": "senior",
  "employment_type": "full_time",
  "years_min": 3.0,
  "years_max": null,
  "education_min": "bachelor",
  "source_url": "https://zhaopin.meituan.com/web/position/detail?jobUnionId=3424160265",
  "source_platform": "meituan",
  "content_hash": "sha256:3b1f9c0d2e7a45f6b8c9d0e1f2a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5",
  "raw_text": "AI Agent 研发工程师\n美团 · 北京\n岗位职责\n…",
  "extract_status": "succeeded",
  "extract_error": null,
  "extract_model": "deepseek-chat",
  "prompt_version": "jd-extract-v1.0.0",
  "extracted": {
    "company": "美团",
    "title": "AI Agent 研发工程师",
    "location": "北京",
    "seniority": "senior",
    "employment_type": "full_time",
    "years_min": 3,
    "years_max": null,
    "education_min": "bachelor",
    "must_skills": [
      { "name": "Python", "quote": "熟练掌握 Python" },
      { "name": "LangChain/LangGraph", "quote": "熟悉 LangChain / LangGraph 等 Agent 框架" },
      { "name": "RAG", "quote": "有 RAG 检索增强与向量数据库实战经验" }
    ],
    "nice_skills": [
      { "name": "LLM 稳定性治理", "quote": "有 LLM 应用线上稳定性治理经验" }
    ],
    "hard_requirements": [
      { "id": "hr_1", "text": "3 年以上后端或算法工程经验", "kind": "years", "quote": "3 年以上后端或算法工程经验" },
      { "id": "hr_2", "text": "熟悉 Agent 框架", "kind": "other", "quote": "熟悉 LangChain / LangGraph 等 Agent 框架" }
    ],
    "bonus_items": [
      { "text": "有论文或开源项目", "quote": "有论文或开源项目" }
    ],
    "keywords": [
      { "term": "Agent", "weight": 3 },
      { "term": "RAG", "weight": 2 },
      { "term": "LangGraph", "weight": 2 },
      { "term": "评估体系", "weight": 1 },
      { "term": "向量数据库", "weight": 1 }
    ],
    "responsibilities": [
      { "text": "Agentic 交互逻辑与智能决策引擎", "quote": "构建和优化 Agentic 交互逻辑与智能决策引擎" }
    ],
    "language": "zh"
  },
  "created_at": "2026-12-08T01:20:11Z",
  "updated_at": "2026-12-08T01:20:14Z",
  "deduped": false
}
```

失败示例（抽取结果不合 schema，已重试 1 次）：

```json
{
  "error": {
    "code": "EXTRACTION_INVALID_JSON",
    "message": "JD 结构化抽取结果不满足 schema（已重试 1 次）：must_skills[0].quote 不是原文子串",
    "details": [
      { "field": "extracted.must_skills[0].quote", "issue": "quote_not_substring", "jd_id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c" }
    ],
    "request_id": "0c2e9a11-7d33-4f10-9a2e-5b6c7d8e9f01"
  }
}
```

> 注：即使抽取失败，**原文已落库**（`extract_status=failed`，`extract_error` 有值），前端可展示原文并给出“重新抽取”；客户端用 `details[].jd_id` 拿到该 JD。`extract=false` 时 `extracted=null`、`extract_status=pending`。

### 3.4 `GET /jds`

请求：

```http
GET /api/v1/jds?limit=20&offset=0&company=美团&q=Agent
```

查询参数（与实现一致）：`limit`（1–100，默认 20）、`offset`（≥0）、`company`（公司名模糊，≤120）、`q`（在 `title` 与 `raw_text` 里模糊，≤200）。排序 `created_at desc, id`。
**没有** `extract_status` 与 `order` 参数——需要按抽取状态筛选时，前端对 `items[].extract_status` 自行过滤。

响应 `200`（列表项 **12 个字段**，与 `presenters.jd_summary` 逐字段对齐；t14 追加 `employment_type` / `years_max` / `education_min`）：

```json
{
  "items": [
    {
      "id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c",
      "company": "美团",
      "title": "AI Agent 研发工程师",
      "location": "北京",
      "seniority": "mid",
      "employment_type": "full_time",
      "years_min": 3.0,
      "years_max": null,
      "education_min": "unknown",
      "extract_status": "succeeded",
      "source_platform": "meituan",
      "created_at": "2026-12-08T01:20:11Z"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

> 字段口径：12 = 契约原 9 个 + `employment_type` / `years_max` / `education_min`（前端列表与筛选需要）。列表项**不含** `raw_text` / `extracted` / `source_url` 等大字段，要看原文请走 §3.5 详情。

### 3.5 `GET /jds/{jd_id}`

```http
GET /api/v1/jds/9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c
```

响应 `200`：单个 JD 完整对象（同 §3.3 的 201 响应体，去掉 `deduped`）。`404`：

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "JD 不存在或无权访问",
    "details": [],
    "request_id": "4a1b2c3d-5e6f-4071-8293-a4b5c6d7e8f9"
  }
}
```

### 3.6 `POST /jds/{jd_id}/extract` — 重新抽取

```json
{ "force": true, "prompt_version": "jd-extract-v1.0.0" }
```

响应 `200`：返回更新后的 JD 完整对象。失败：

```json
{
  "error": {
    "code": "EXTRACTION_FAILED",
    "message": "模型调用失败：upstream timeout (12s)",
    "details": [{ "attempts": 2, "model": "deepseek-chat" }],
    "request_id": "7c8d9e0f-1a2b-4c3d-8e9f-0a1b2c3d4e5f"
  }
}
```

### 3.7 `DELETE /jds/{jd_id}`

响应 `204`（无 body）。有投递记录时：

```json
{
  "error": {
    "code": "CONFLICT",
    "message": "该 JD 已有投递记录，请先删除投递记录",
    "details": [{ "applications": 1 }],
    "request_id": "2b3c4d5e-6f70-4182-93a4-b5c6d7e8f901"
  }
}
```

### 3.8 `POST /resumes` — 导入简历

```json
{
  "name": "梅兴-AI Agent 实习",
  "raw_text": "梅兴 · 求职意向：AI Agent 开发工程师（实习）\n…（简历正文，≥40 字符）",
  "file_path": "resumes/1b7d2c3e/meixing.pdf",
  "extract": true
}
```

响应 `201`：

```json
{
  "id": "5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f",
  "owner_id": "1b7d2c3e-4f50-4a61-8b72-9c8d0e1f2a3b",
  "name": "李工-AI Agent 工程师（3.5 年）",
  "years_experience": 3.5,
  "highest_education": "bachelor",
  "skills": [
    { "name": "Python", "years": 3.5, "evidence_quote": "Python 3.10+（类型注解、TypedDict 管状态）" },
    { "name": "LangGraph", "years": 1.5, "evidence_quote": "LangGraph 单链路（7 节点 + 1 个条件边回环）" }
  ],
  "experiences": [
    {
      "company": "某 SaaS 公司",
      "title": "AI 应用开发工程师",
      "start": "2022-06",
      "end": null,
      "highlights": [
        { "text": "LangGraph 分支图编排（路由 / ReAct 工具循环 / 人工审批）", "quote": "LangGraph 分支图（路由 / 闲聊 / ReAct 工具循环 / 人工审批）" }
      ]
    }
  ],
  "extract_status": "succeeded",
  "extract_error": null,
  "is_default": true,
  "created_at": "2026-12-08T01:31:40Z",
  "updated_at": "2026-12-08T01:31:44Z",
  "deduped": false
}
```

### 3.9 `GET /resumes`、`GET /resumes/{resume_id}`

请求：

```http
GET /api/v1/resumes?limit=20&offset=0&is_default=true
```

响应 `200`：

```json
{
  "items": [
    {
      "id": "5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f",
      "name": "李工-AI Agent 工程师（3.5 年）",
      "years_experience": 3.5,
      "highest_education": "bachelor",
      "extract_status": "succeeded",
      "is_default": true,
      "skill_count": 12,
      "created_at": "2026-12-08T01:31:40Z"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

`GET /resumes/{resume_id}` 返回单个简历完整对象（同 §3.8 的 201 响应体，去掉 `deduped`）；不存在或越权 → `404 NOT_FOUND`（同 §3.5 错误体）。

### 3.10 `POST /matches` — 打分（核心接口）

> 示例说明：本文所有 `raw_text` 为**压缩后的演示文本**（为可读性删掉部分段落），字段形状、类型、单位以本文为准；线上真实 JD 的原文以导入内容为准。因此示例里的 `jd_span`/`resume_span` 只示意位置，不复现线上偏移。

请求：

```http
POST /api/v1/matches
Idempotency-Key: 8b7a6c5d-4e3f-4021-9a8b-7c6d5e4f3a2b
```

```json
{
  "jd_id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c",
  "resume_id": "5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f",
  "strict_evidence": true,
  "rubric_version": "rubric-v1.1.0"
}
```

- `strict_evidence`（默认 `true`）：任一被引用的 `quote` 不是原文子串 → 该条证据作废；若某分项因此在作废后没有任何证据 → `422 EVIDENCE_UNVERIFIED`，**不落库**。`false` 时仅记录 `verification.dropped_unverified`，允许落库（评测对比用）。
- 同一 `jd_id + resume_id + 版本` 已存在时：默认仍**新建**一条 match（重跑语义），响应附 `rerun_of`；配合 `Idempotency-Key` 可避免重复提交。

响应 `201`：

```json
{
  "id": "c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f",
  "jd_id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c",
  "resume_id": "5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f",
  "run_id": "1f2e3d4c-5b6a-4978-8a9b-0c1d2e3f4a5b",
  "rerun_of": null,
  "total_score": 85.1,
  "verdict": "match",
  "subscores": {
    "skills": {
      "weight": 0.35,
      "score": 80.8,
      "raw": { "must_total": 6, "must_hit": 5, "nice_total": 4, "nice_hit": 3 }
    },
    "experience": {
      "weight": 0.25,
      "score": 84.0,
      "raw": { "years_required": 3.0, "years_actual": 3.5, "years_factor": 1.0, "domain_level": "adjacent", "domain_factor": 0.6 }
    },
    "keywords": {
      "weight": 0.15,
      "score": 88.9,
      "raw": { "weighted_hit": 8.0, "weighted_total": 9.0, "matched_terms": ["Agent", "RAG", "LangGraph", "向量数据库"], "missed_terms": ["评估体系"] }
    },
    "hard_requirements": {
      "weight": 0.20,
      "score": 100.0,
      "raw": { "pass": 2, "unknown": 0, "fail": 0 }
    },
    "bonus": {
      "weight": 0.05,
      "score": 50.0,
      "raw": { "hits": 1, "total_bonus_items": 2 }
    }
  },
  "gaps": [
    {
      "dimension": "keywords",
      "item": "评估体系",
      "severity": "low",
      "note": "JD 要求构建 Agent 评估体系，简历只有 SQL 执行准确率评测脚本"
    }
  ],
  "evidence": [
    {
      "id": "ev_01",
      "dimension": "skills",
      "claim": "JD 要求 LangChain/LangGraph，简历有 LangGraph 图编排实做",
      "jd_quote": "熟悉 LangChain / LangGraph 等 Agent 框架",
      "resume_quote": "LangGraph 单链路（7 节点 + 1 个条件边回环）",
      "jd_span": [141, 174],
      "resume_span": [88, 122],
      "verified": true
    },
    {
      "id": "ev_02",
      "dimension": "hard_requirements",
      "claim": "JD 要求 3 年后端/算法经验，简历全职 3.5 年，门槛达标",
      "jd_quote": "3 年以上后端或算法工程经验",
      "resume_quote": "2022-06 至今 某 SaaS 公司 · AI 应用开发工程师",
      "jd_span": [210, 226],
      "resume_span": [301, 348],
      "verified": true
    },
    {
      "id": "ev_03",
      "dimension": "experience",
      "claim": "JD 为 Agent 工程岗，简历项目为 Agent 编排，属相邻领域",
      "jd_quote": "推动 AI Agent 的工程化落地，设计和实现高效的 Agentic 工作流",
      "resume_quote": "LangGraph 分支图（路由 / 闲聊 / ReAct 工具循环 / 人工审批）",
      "jd_span": [60, 92],
      "resume_span": [140, 180],
      "verified": true
    }
  ],
  "verification": {
    "checked_quotes": 3,
    "verified_quotes": 3,
    "dropped_unverified": 0,
    "evidence_complete": true,
    "dimensions_without_evidence": []
  },
  "rubric_version": "rubric-v1.1.0",
  "prompt_version": "match-v1.0.0",
  "model": "deepseek-chat",
  "input_hash": "sha256:9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d6c5b4a",
  "latency_ms": 4120,
  "created_at": "2026-12-08T01:35:02Z"
}
```

失败示例（硬性要求不满足导致封顶后的**正常响应**不算错误；下面是证据缺失）：

```json
{
  "error": {
    "code": "EVIDENCE_UNVERIFIED",
    "message": "分项 hard_requirements 的 2 条证据均非原文子串，拒绝入库",
    "details": [
      { "dimension": "hard_requirements", "quotes": ["要求 3 年以上经验", "熟悉 LangGraph"] }
    ],
    "request_id": "9e8d7c6b-5a49-4382-9b1a-2c3d4e5f6a7b"
  }
}
```

### 3.11 `GET /matches`

```http
GET /api/v1/matches?jd_id=9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c&limit=10&offset=0
```

查询参数：`limit`（1–100，默认 20）、`offset`（≥0）、`jd_id`（可选，UUID）、`resume_id`（可选，UUID）。排序 `created_at desc, id`；**无** `order` 参数。

响应 `200`（摘要项 **10 个字段**，与 `presenters.match_summary` 逐字段对齐；t14 追加 `subscores` / `rerun_of`）：

```json
{
  "items": [
    {
      "id": "c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f",
      "jd_id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c",
      "resume_id": "5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f",
      "run_id": "1f2e3d4c-5b6a-4978-8a9b-0c1d2e3f4a5b",
      "total_score": 85.1,
      "verdict": "match",
      "subscores": {
        "skills": { "weight": 0.35, "score": 80.8, "raw": {} },
        "experience": { "weight": 0.25, "score": 84.0, "raw": {} },
        "keywords": { "weight": 0.15, "score": 88.9, "raw": {} },
        "hard_requirements": { "weight": 0.2, "score": 100.0, "raw": {} },
        "bonus": { "weight": 0.05, "score": 50.0, "raw": {} }
      },
      "rubric_version": "rubric-v1.1.0",
      "created_at": "2026-12-08T01:35:02Z",
      "rerun_of": null
    }
  ],
  "total": 1,
  "limit": 10,
  "offset": 0
}
```

> 摘要**明确不含** `evidence` / `gaps` / `verification`（可能几十 KB）——要证据请请求 §3.12 详情。
> `rerun_of` 不落库，由服务端按「同 `jd_id` + `resume_id` 中 `created_at` 更早的最新一条」实时算出；列表接口一次查询为本页全部行算好。
  "total": 1,
  "limit": 10,
  "offset": 0
}
```

摘要不带 `evidence`（证据字段可能几十 KB），前端需要时再请求详情。

### 3.12 `GET /matches/{match_id}`

请求：

```http
GET /api/v1/matches/c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f
```

响应 `200`：完整匹配对象（同 §3.10）。前端“展开看证据”直接用 `evidence[].jd_quote / resume_quote / dimension`。

### 3.13 `POST /matches/{match_id}/rerun`

请求：

```http
POST /api/v1/matches/c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f/rerun
```

```json
{ "rubric_version": "rubric-v1.1.0", "prompt_version": "match-v1.0.0" }
```

响应 `201`（只列关键字段，完整结构同 §3.10）：

```json
{
  "id": "d2e3f4a5-b6c7-4d8e-9f01-1b2c3d4e5f60",
  "jd_id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c",
  "resume_id": "5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f",
  "run_id": "2a3b4c5d-6e7f-4081-92a3-b4c5d6e7f809",
  "rerun_of": "c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f",
  "total_score": 84.8,
  "verdict": "match",
  "input_hash": "sha256:9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d6c5b4a",
  "created_at": "2026-12-08T02:02:31Z"
}
```

用途：稳定性评测（同输入 3 次，见 `eval/README.md` §3）。两次 `input_hash` 必须一致（否则说明输入或版本变了，不算同输入重跑），`total_score` 差异即波动样本。

### 3.14 `POST /applications`

```json
{
  "match_id": "c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f",
  "jd_id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c",
  "resume_id": "5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f",
  "status": "todo",
  "channel": "官网",
  "notes": "简历已按 JD 调整"
}
```

`match_id` 可省（手填投递），但 `jd_id`/`resume_id` 必填。响应 `201`：

```json
{
  "id": "e5f6a7b8-c9d0-4e1f-8a2b-3c4d5e6f7a8b",
  "match_id": "c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f",
  "jd_id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c",
  "resume_id": "5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f",
  "status": "todo",
  "channel": "官网",
  "applied_at": null,
  "next_action_at": null,
  "notes": "简历已按 JD 调整",
  "jd": { "company": "美团", "title": "AI Agent 研发工程师" },
  "total_score": 85.1,
  "created_at": "2026-12-08T01:36:10Z",
  "updated_at": "2026-12-08T01:36:10Z"
}
```

重复建卡 → `409 CONFLICT`：

```json
{
  "error": {
    "code": "CONFLICT",
    "message": "该 JD + 简历已存在投递记录",
    "details": [{ "application_id": "e5f6a7b8-c9d0-4e1f-8a2b-3c4d5e6f7a8b" }],
    "request_id": "0f1e2d3c-4b5a-4697-8879-1a2b3c4d5e6f"
  }
}
```

### 3.15 `GET /applications`

```http
GET /api/v1/applications?status=interview,todo&limit=20&offset=0&order=next_action_at.asc
```

响应 `200`：

```json
{
  "items": [
    {
      "id": "e5f6a7b8-c9d0-4e1f-8a2b-3c4d5e6f7a8b",
      "jd_id": "9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c",
      "resume_id": "5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f",
      "status": "applied",
      "channel": "官网",
      "applied_at": "2026-12-08T02:10:00Z",
      "next_action_at": "2026-12-15T02:00:00Z",
      "notes": "已投，等 HR",
      "jd": { "company": "美团", "title": "AI Agent 研发工程师" },
      "total_score": 85.1,
      "updated_at": "2026-12-08T02:10:03Z"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0,
  "counts_by_status": { "todo": 3, "applied": 1, "interview": 0, "offer": 0, "rejected": 0, "ghosted": 0 }
}
```

### 3.16 `PATCH /applications/{id}`

```json
{
  "status": "interview",
  "next_action_at": "2026-12-16T06:00:00Z",
  "notes": "一面 12/16 14:00，准备 Agent 评测体系回答",
  "expected_updated_at": "2026-12-08T02:10:03Z"
}
```

- 所有字段可选，至少给一个。
- `expected_updated_at` 可选；给定时若与服务端不一致 → `409 CONFLICT`（并发保护）。
- `status` 由 `todo → applied` 时服务端自动写 `applied_at`（若为空）。

响应 `200`：完整 application 对象（同 §3.15 item，含 `updated_at` 新值）。

非法流转：

```json
{
  "error": {
    "code": "INVALID_TRANSITION",
    "message": "不允许从 offer 流转到 interview",
    "details": [{ "from": "offer", "to": "interview", "allowed": [] }],
    "request_id": "a1b2c3d4-e5f6-4071-8293-849506172839"
  }
}
```

### 3.17 `GET /runs/{run_id}`

请求：

```http
GET /api/v1/runs/1f2e3d4c-5b6a-4978-8a9b-0c1d2e3f4a5b
```

响应 `200`：
```json
{
  "id": "1f2e3d4c-5b6a-4978-8a9b-0c1d2e3f4a5b",
  "purpose": "match",
  "status": "succeeded",
  "model": "deepseek-chat",
  "prompt_version": "match-v1.0.0",
  "rubric_version": "rubric-v1.1.0",
  "input_hash": "sha256:9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d6c5b4a",
  "attempt": 1,
  "latency_ms": 4120,
  "tokens_in": 3821,
  "tokens_out": 986,
  "cost_usd": 0.00412,
  "error_code": null,
  "error_message": null,
  "created_at": "2026-12-08T01:35:02Z",
  "finished_at": "2026-12-08T01:35:06Z"
}
```

---

## 4. 抽取 Prompt 契约

### 4.1 调用形态

| 项 | 值 |
|---|---|
| 任务名 | `extract_jd` / `extract_resume` |
| `prompt_version` | `jd-extract-v1.0.0`、`resume-extract-v1.0.0` |
| `schema_version` | `jd-extract-schema-v1`、`resume-extract-schema-v1` |
| 模型 | 文本抽取统一用便宜档（`deepseek-chat`），`temperature=0`，`max_tokens=2000`，`response_format={"type":"json_object"}` |
| 输入长度 | `raw_text` ≤ 20000 字符，超出截断并置 `truncated: true` |
| 重试 | 校验失败 → 把校验错误回灌，重试 1 次；仍失败 → `runs.status=failed` + `EXTRACTION_INVALID_JSON` |
| 禁止 | 不得改写原文；不得输出原文不存在的技能/要求；`quote` 必须逐字复制 ≥6 字符 |

模型输入（**API 与模型之间的内部契约**，不含用户数据以外的内容）：

```json
{
  "task": "extract_jd",
  "schema_version": "jd-extract-schema-v1",
  "locale": "zh-CN",
  "instructions": "只输出 JSON；所有 quote 从 raw_text 逐字复制；无法确定的字段填 null；不要编造公司名或技能。",
  "input": {
    "source_url": "https://zhaopin.meituan.com/web/position/detail?jobUnionId=3424160265",
    "raw_text": "AI Agent 研发工程师\n美团 · 北京\n…"
  }
}
```

### 4.2 输出 JSON Schema（JD，严格）

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "jd-extract-schema-v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "company", "title", "location", "seniority", "employment_type",
    "years_min", "years_max", "education_min",
    "must_skills", "nice_skills", "hard_requirements",
    "bonus_items", "keywords", "responsibilities", "language"
  ],
  "properties": {
    "company": { "type": ["string", "null"], "maxLength": 120 },
    "title": { "type": "string", "minLength": 1, "maxLength": 160 },
    "location": { "type": ["string", "null"], "maxLength": 120 },
    "seniority": { "enum": ["intern", "junior", "mid", "senior", "staff", "unknown"] },
    "employment_type": { "enum": ["full_time", "part_time", "intern", "contract", "unknown"] },
    "years_min": { "type": ["number", "null"], "minimum": 0, "maximum": 40 },
    "years_max": { "type": ["number", "null"], "minimum": 0, "maximum": 40 },
    "education_min": { "enum": ["none", "associate", "bachelor", "master", "phd", "unknown"] },
    "must_skills": {
      "type": "array", "minItems": 0, "maxItems": 20,
      "items": {
        "type": "object", "additionalProperties": false,
        "required": ["name", "quote"],
        "properties": {
          "name": { "type": "string", "minLength": 1, "maxLength": 60 },
          "quote": { "type": "string", "minLength": 6, "maxLength": 120 }
        }
      }
    },
    "nice_skills": { "type": "array", "maxItems": 20, "items": { "$ref": "#/$defs/skillQuote" } },
    "hard_requirements": {
      "type": "array", "minItems": 0, "maxItems": 12,
      "items": {
        "type": "object", "additionalProperties": false,
        "required": ["id", "text", "kind", "quote"],
        "properties": {
          "id": { "type": "string", "pattern": "^hr_[0-9]+$" },
          "text": { "type": "string", "minLength": 2, "maxLength": 120 },
          "kind": { "enum": ["years", "education", "certificate", "language", "location", "work_auth", "other"] },
          "quote": { "type": "string", "minLength": 6, "maxLength": 120 }
        }
      }
    },
    "bonus_items": {
      "type": "array", "maxItems": 10,
      "items": {
        "type": "object", "additionalProperties": false,
        "required": ["text", "quote"],
        "properties": {
          "text": { "type": "string", "minLength": 2, "maxLength": 120 },
          "quote": { "type": "string", "minLength": 6, "maxLength": 120 }
        }
      }
    },
    "keywords": {
      "type": "array", "minItems": 3, "maxItems": 20,
      "items": {
        "type": "object", "additionalProperties": false,
        "required": ["term", "weight"],
        "properties": {
          "term": { "type": "string", "minLength": 1, "maxLength": 40 },
          "weight": { "type": "integer", "minimum": 1, "maximum": 3 }
        }
      }
    },
    "responsibilities": {
      "type": "array", "maxItems": 15,
      "items": {
        "type": "object", "additionalProperties": false,
        "required": ["text", "quote"],
        "properties": {
          "text": { "type": "string", "minLength": 2, "maxLength": 200 },
          "quote": { "type": "string", "minLength": 6, "maxLength": 120 }
        }
      }
    },
    "language": { "enum": ["zh", "en"] }
  },
  "$defs": {
    "skillQuote": {
      "type": "object", "additionalProperties": false,
      "required": ["name", "quote"],
      "properties": {
        "name": { "type": "string", "minLength": 1, "maxLength": 60 },
        "quote": { "type": "string", "minLength": 6, "maxLength": 120 }
      }
    }
  }
}
```

**Schema 之外的强制校验（服务端做，模型不负责）**：

1. 每个 `quote` 必须是 `raw_text` 的逐字子串，否则 `EXTRACTION_INVALID_JSON`（回灌后重试 1 次）。
2. `keywords[].term` 必须（大小写不敏感）出现在 `raw_text` 中；否则丢弃该关键词并计入 `dropped_keywords`。
3. `years_max >= years_min`（否则置 null 并 warn）。
4. `must_skills` 去重（`name` 归一后完全重复只保留首个）。
5. 缺失字段一律用 `null` / `[]` / `unknown`，**不允许**输出 `"N/A"`、`"未提及"`、空字符串等占位值。

### 4.3 模型输出示例（JD 抽取，原始输出）

```json
{
  "company": "美团",
  "title": "AI Agent 研发工程师",
  "location": "北京",
  "seniority": "senior",
  "employment_type": "full_time",
  "years_min": 3,
  "years_max": null,
  "education_min": "bachelor",
  "must_skills": [
    { "name": "Python", "quote": "熟练掌握 Python" },
    { "name": "LangGraph", "quote": "熟悉 LangChain / LangGraph 等 Agent 框架" },
    { "name": "RAG", "quote": "有 RAG 检索增强与向量数据库实战经验" }
  ],
  "nice_skills": [{ "name": "LLM 稳定性治理", "quote": "有 LLM 应用线上稳定性治理经验" }],
  "hard_requirements": [
    { "id": "hr_1", "text": "3 年以上后端或算法工程经验", "kind": "years", "quote": "3 年以上后端或算法工程经验" }
  ],
  "bonus_items": [{ "text": "有论文或开源项目", "quote": "有论文或开源项目" }],
  "keywords": [
    { "term": "Agent", "weight": 3 },
    { "term": "RAG", "weight": 2 },
    { "term": "LangGraph", "weight": 2 },
    { "term": "评估体系", "weight": 1 }
  ],
  "responsibilities": [
    { "text": "Agentic 交互逻辑与智能决策引擎", "quote": "构建和优化 Agentic 交互逻辑与智能决策引擎" }
  ],
  "language": "zh"
}
```

### 4.4 简历抽取输出 Schema（`resume-extract-schema-v1`）

```json
{
  "$id": "resume-extract-schema-v1",
  "type": "object",
  "additionalProperties": false,
  "required": ["name", "years_experience", "highest_education", "skills", "experiences", "projects", "certificates", "languages"],
  "properties": {
    "name": { "type": ["string", "null"], "maxLength": 60 },
    "years_experience": { "type": ["number", "null"], "minimum": 0, "maximum": 50 },
    "highest_education": { "enum": ["none", "associate", "bachelor", "master", "phd", "unknown"] },
    "skills": {
      "type": "array", "maxItems": 60,
      "items": {
        "type": "object", "additionalProperties": false,
        "required": ["name", "years", "evidence_quote"],
        "properties": {
          "name": { "type": "string", "minLength": 1, "maxLength": 60 },
          "years": { "type": ["number", "null"], "minimum": 0, "maximum": 50 },
          "evidence_quote": { "type": "string", "minLength": 4, "maxLength": 120 }
        }
      }
    },
    "experiences": {
      "type": "array", "maxItems": 20,
      "items": {
        "type": "object", "additionalProperties": false,
        "required": ["company", "title", "start", "end", "highlights"],
        "properties": {
          "company": { "type": "string", "maxLength": 120 },
          "title": { "type": "string", "maxLength": 120 },
          "start": { "type": "string", "pattern": "^[0-9]{4}-[0-9]{2}$" },
          "end": { "type": ["string", "null"], "pattern": "^[0-9]{4}-[0-9]{2}$" },
          "highlights": {
            "type": "array", "maxItems": 20,
            "items": {
              "type": "object", "additionalProperties": false,
              "required": ["text", "quote"],
              "properties": {
                "text": { "type": "string", "minLength": 2, "maxLength": 300 },
                "quote": { "type": "string", "minLength": 4, "maxLength": 120 }
              }
            }
          }
        }
      }
    },
    "projects": {
      "type": "array", "maxItems": 20,
      "items": {
        "type": "object", "additionalProperties": false,
        "required": ["name", "summary", "quote"],
        "properties": {
          "name": { "type": "string", "maxLength": 120 },
          "summary": { "type": "string", "maxLength": 500 },
          "quote": { "type": "string", "minLength": 4, "maxLength": 200 }
        }
      }
    },
    "certificates": { "type": "array", "maxItems": 20, "items": { "type": "string", "maxLength": 120 } },
    "languages": { "type": "array", "maxItems": 10, "items": { "type": "string", "maxLength": 60 } }
  }
}
```

简历侧额外规则：`years_experience` 由服务端按 `experiences[].start/end` 重算（实习按 50% 折算），与模型值差异 >0.5 年时以服务端为准并写 `warnings[]`。

---

## 5. 评分输出契约（与 `docs/rubric.md` 严格对齐）

### 5.1 总分

`total_score = Σ(weight_i × score_i)`，保留 1 位小数（四舍五入）。权重与封顶规则见 `rubric.md` §1、§3；本文件不复述具体算分，**只固定结构**。

### 5.2 `subscores`（键固定，缺一不可）

```json
{
  "skills":            { "weight": 0.35, "score": 0.0, "raw": {} },
  "experience":        { "weight": 0.25, "score": 0.0, "raw": {} },
  "keywords":          { "weight": 0.15, "score": 0.0, "raw": {} },
  "hard_requirements": { "weight": 0.20, "score": 0.0, "raw": {} },
  "bonus":             { "weight": 0.05, "score": 0.0, "raw": {} }
}
```

- `score` ∈ [0,100]，1 位小数；`raw` 是该分项的可核对中间量（评测/前端展示用），键名各分项不同但必须能复原得分（见 rubric §2）。
- 权重和必须等于 1.00（±0.001）；不等则由服务端拒绝返回（`INTERNAL_ERROR`）。

### 5.3 `evidence`（强制）

每条：`{id, dimension, claim, jd_quote, resume_quote, jd_span, resume_span, verified}`。

- `dimension` ∈ `skills/experience/keywords/hard_requirements/bonus`。
- **每个分项至少 1 条证据**；`bonus` 无命中时允许空，但须在 `verification.dimensions_without_evidence` 中列出。
- `jd_quote` / `resume_quote` 各 ≥6 字符，且必须是各自 `raw_text` 的逐字子串（服务端校验）。
- `claim` 一句话说明“这条证据支撑了哪个分数判断”，不得空泛（如“表现不错”）。

### 5.4 `verification`

```json
{
  "checked_quotes": 3,
  "verified_quotes": 3,
  "dropped_unverified": 0,
  "evidence_complete": true,
  "dimensions_without_evidence": []
}
```

`evidence_complete=false` 时 `strict_evidence=true` 必须拒绝返回（`422 EVIDENCE_UNVERIFIED`）。

### 5.5 `gaps`

```json
{ "dimension": "hard_requirements", "item": "3 年以上后端经验", "severity": "blocker", "note": "实际 2.7 年" }
```

`severity` ∈ `blocker/high/medium/low`；`blocker` 对应硬性要求 fail（触发封顶，见 rubric §3）。

---

## 6. 前端消费要点

1. 导入 JD：`POST /jds` → 若 `extract_status=failed`，展示 `extract_error` + “重新抽取”按钮（`POST /jds/{id}/extract`）。
2. 匹配结果：`total_score` / `verdict` / 5 个 `subscores`；点击分项按 `evidence[].dimension` 过滤展开原文引用（`jd_quote` / `resume_quote`）。`verified=false` 的证据灰显并标注“未通过原文校验”（仅 `strict_evidence=false` 时可能出现）。
3. 缺项：`gaps` 按 `severity` 排序，`blocker` 置顶。
4. 看板：`GET /applications` 的 `counts_by_status` 直接做列头计数，避免前端二次聚合。
5. 窄屏：证据引用默认折叠，展开为两栏（JD / 简历）竖排。
6. 不依赖 `raw_text` 全量渲染大字段——详情页需要时才请求 `GET /jds/{id}`。

---

## 7. 变更记录

| 版本 | 日期 | 变更 | 影响 |
|---|---|---|---|
| `contract-v1.0.0` | 2026-12-08 | 首版：5 表、17 端点、抽取 schema、评分结构 | backend t2 / frontend t3 / eval t4 基线 |
| `contract-v1.0.0`（补充） | 2026-12-08 | 对齐 `rubric-v1.1.0` 的 captain 裁定：① 领域相关度以 rubric 附录 B 矩阵为准（本期示例中的 `adjacent` 仅为算法演示）；② 新增 R-EV-8：命中 0 条、得分 0 的分项不计入 `dimensions_without_evidence`。**本文 §1.4 默认值与 §3.10/§3.13 示例仍写 `rubric-v1.0.0`**（与运行时一致），待 `docs/rubric.md` §7.1 传播清单执行完再统一改为 `rubric-v1.1.0` | backend 需按 R-EV-8 调整 `verification.dimensions_without_evidence` 口径（得分 0 不列）；其余不变 |
| `contract-v1.1.0`（版本统一） | 2026-12-09 | rubric 版本传播执行完成：运行时 `RUBRIC_VERSION`、`matches.rubric_version` 默认值、前端请求体与 mock、`eval/run_eval.py` 与 20 条标注、`db/schema.sql`、本文 §1.4/§3.10/§3.13 示例统一为 `rubric-v1.1.0`；`eval/` 数字已按新版本重跑 | 跨版本数字不可比较 |
| `contract-v1.0.0`（字段同步 t16） | 2026-12-08 | 按实现收口：§3.1 补实现状态 13/17 与查询参数纠正；§3.4 列表项补到 **12 字段**（+`employment_type`/`years_max`/`education_min`）；§3.11 摘要补到 **10 字段**（+`subscores`/`rerun_of`，明确不含 `evidence`/`gaps`/`verification`） | 向后兼容的字段补充，契约主版本不变；frontend 列表/筛选与 mock fixtures 以此为准 |

变更流程：提议（issue/消息给 architect）→ 改本文档 + `db/schema.sql` → 升 `contract-vX.Y.Z` → 通知 backend/frontend/eval。**冻结期内不允许只改代码不改文档。**
