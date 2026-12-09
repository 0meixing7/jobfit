# JobFit 后端（W2 → W4）— FastAPI + SQLAlchemy，13 端点

> 契约源：`jobfit/docs/contracts.md`（contract-v1.0.0）+ `jobfit/docs/rubric.md`（rubric-v1.0.0）。
> 本目录**没有**改契约；所有偏差都写在 §9，需要 architect 裁定。

---

## 0. 状态与执行环境（先读这一节）

| 项 | 状态 |
|---|---|
| 代码 / 测试 / 脚本 | 已写完（本目录） |
| **pytest 执行** | **已验证（captain 实测 2026-12-08）：`python -m pytest` → 170 passed，0 失败** |
| **`scripts/smoke.py` 执行** | **已验证：9/9 通过** |
| **uvicorn 启动验证** | **已验证：`/api/v1/openapi.json` 200、`/api/v1/docs` 可访问，各端点真实返回 201/200** |
| **真实 LLM 抽取（DeepSeek）** | **已验证：真 key 下 `POST /jds` → 201（`seniority=mid` / `years_min=3.0` / `education_min=unknown`）** |
| **Postgres 部署验证** | **[未执行]** — 只验证 DDL 编译（5/5 表、列数 21/16/20/16/12 与 `db/schema.sql` 一致），**未连真库跑过**；`requirements.txt` 仍无 `psycopg` |
| 本机已装依赖 | fastapi 0.162 / pydantic 2.13 / SQLAlchemy 2.0.50 / httpx 0.28 / uvicorn 0.48 |
| 本机**未装**依赖 | `pytest`（见 §2，先 `pip install pytest`；不装也能跑 smoke 自检） |
| SQLModel | **未使用**（本机没装；改用 SQLAlchemy 2.0 声明式，行为等价且少一个依赖） |

> 附注（t16 收口）：后半部分的逐任务附录（t7/t8/t9/…）保留了当时的「预期 N passed / smoke 9/9」，属**历史快照**；
> **最终口径以本节与 §8 的 captain 实测为准：`170 passed`（0 失败）、`smoke 9/9`**。

> 一句话：W2 交付时「本文所有通过都不是我跑出来的」；**W4 收口（t16）已由 captain 代跑并回填真实数字**（170 passed / 9/9 / 真 key 201）。仍标 [未执行] 的只剩 Postgres 实跑与并发压测。

---

## 1. 交付物

```
jobfit/backend/
├── requirements.txt            # 运行 + 测试依赖（pytest 单列）
├── pytest.ini                  # testpaths=tests, pythonpath=.（在 backend/ 下直接 pytest）
├── README.md                   # 本文件
├── jobfit_api/
│   ├── asgi.py                 # uvicorn 入口（刻意与 main 分离，import 不建库）
│   ├── main.py                 # create_app：中间件(X-Request-Id/X-Contract-Version)、统一错误信封、挂路由
│   ├── config.py               # env 驱动配置 + 版本常量（rubric/prompt/contract）
│   ├── errors.py               # 11 个错误码 → HTTP 状态 + ApiError 信封（contract §2）
│   ├── normalize.py            # NFC/换行/行尾空白 + sha256 + 「引文必是原文子串」的唯一实现
│   ├── models.py               # 5 张表（jds/resumes/runs/matches/applications），对齐 db/schema.sql
│   ├── db.py                   # 引擎/会话/建表；SQLite 内存库用 StaticPool
│   ├── repo.py                 # scoped()：owner_id 过滤的唯一入口（替代 RLS）
│   ├── auth.py                 # AUTH_MODE=dev + X-Dev-User
│   ├── deps.py                 # FastAPI 依赖（session / owner / request_id）
│   ├── extract_schemas.py      # contract §4.2 / §4.4 的严格 Pydantic 模型（extra=forbid, strict）
│   ├── schemas.py              # HTTP 请求/响应模型（响应字段与契约逐字一致）
│   ├── presenters.py           # 行 → 契约响应体（时间统一 Z，秒级）
│   ├── llm/{base,deepseek}.py  # LLM 协议 + DeepSeek 客户端 + 无 key 降级（NullLLMClient）
│   ├── services/
│   │   ├── extraction.py       # 严格校验 + 语义校验 + 失败回灌重试 1 次；简历年限重算
│   │   ├── jd_import.py        # POST /jds 编排（去重/落原文/抽取/回填列）
│   │   ├── scoring.py          # 确定性评分引擎（rubric R-SKILL/EXP/KW/HARD/BONUS + 证据 + 封顶）
│   │   ├── matching.py         # POST /matches 编排（评分→证据校验→落库→runs）
│   │   └── transitions.py      # applications 状态机（contract §1.7）
│   └── routers/{jds,matches,applications,resumes}.py
├── tests/                      # pytest 用例（fixture 造数据，不依赖真实 key）
│   ├── conftest.py  fakes.py  data.py  contract_spec.py
│   ├── test_jds.py  test_matches.py  test_applications.py  test_resumes.py
│   ├── test_extraction_validation.py  test_scoring.py  test_config.py
│   └── (fixtures: conftest.py / fakes.py / data.py / contract_spec.py)
├── .env.example                # 环境变量模板（t10 起用这个名字；旧的 env.example 只剩一行指针）
└── scripts/
    ├── smoke.py                # 不装 pytest 也能跑的端到端自检（8 项）
    └── seed_demo.py            # 造 1 JD + 2 简历 + 1 匹配 + 3 条投递，给前端联调
```

---

## 2. 命令（可复制）

```bash
# 0) 依赖（已经装过 fastapi/pydantic/SQLAlchemy/httpx/uvicorn 的可跳过第一行）
cd jobfit/backend
pip install -r requirements.txt

# 1) 启动后端（默认 sqlite:///./jobfit.db，端口 8000）
uvicorn jobfit_api.asgi:app --reload --port 8000
#   OpenAPI: http://127.0.0.1:8000/api/v1/docs
#   鉴权：AUTH_MODE=dev，请求头 X-Dev-User: <uuid>；不带则用默认开发用户

# 2) pytest（本机缺 pytest → 先 pip install pytest）
cd jobfit/backend && python -m pytest -q

# 3) 没有 pytest 时的等价自检（9 项，退出码 0 即通过）
cd jobfit/backend && python scripts/smoke.py

# 4) 造演示数据，然后看板就有东西了
cd jobfit/backend && python scripts/seed_demo.py
curl -s http://127.0.0.1:8000/api/v1/applications | python -m json.tool
```

关键环境变量（都可不设）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `JOBFIT_DATABASE_URL` / `DATABASE_URL` | `sqlite+pysqlite:///./jobfit.db` | 部署切 Postgres：`postgresql+psycopg://user:pass@host/db` |
| `AUTH_MODE` | `dev` | 非 dev 时**直接 401**（Bearer 校验是 post-MVP，不做假校验） |
| `DEV_USER_ID` | `11111111-1111-4111-8111-111111111111` | dev 模式默认用户 |
| `JOBFIT_LLM_API_KEY` / `DEEPSEEK_API_KEY` | 空 | 空 → `POST /jds` 抽取返回 502 `EXTRACTION_FAILED`（不返回假数据）；`/matches` 仍可算分 |
| `JOBFIT_LLM_BASE_URL` / `JOBFIT_LLM_MODEL` | `https://api.deepseek.com` / `deepseek-chat` | OpenAI 兼容根地址，客户端自己拼 `/chat/completions`；带不带 `/v1` 都行（deepseek-chat 已实测可用） |
| `JOBFIT_CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | 前端 origin，逗号分隔 |
| `JOBFIT_ENV_FILE` | 空 | 显式指定 .env 路径（默认读 `backend/.env`） |

### 2.1 环境变量怎么给（两条路径，别混）

**路径 A：本地开发 —— 用 `.env` 文件**

```bash
cd jobfit/backend
cp .env.example .env      # 然后编辑 .env，至少填 JOBFIT_LLM_API_KEY=sk-...
python -m uvicorn jobfit_api.asgi:app --reload --port 8000
```

- `.env` 由 `jobfit_api/config.py::load_env_file()` 用 **python-dotenv** 加载（`requirements.txt` 里有）；
- `override=False` → **优先级：真实环境变量 > .env > 代码默认值**（平台注入的变量永远赢）；
- 默认读 `backend/.env`（不依赖当前工作目录）；也可以用 `JOBFIT_ENV_FILE=/path/to/.env` 指定；
- 没装 python-dotenv 也没关系：`load_env_file()` 是软依赖，会安静跳过、只读真实环境变量（服务照常启动）；
- `.env` 已被 `.gitignore` 忽略，**不要提交**；仓库里只有 `.env.example`。

**路径 B：部署（Railway / Fly / Vercel）—— 用平台环境变量**

- 不要在镜像/仓库里塞 `.env`，直接在平台面板逐条设置同名变量（上表那些名字）；
- 本地 `.env` 与平台变量**同名同义**，所以切换环境只需要换注入方式，不改代码；
- 校验是否生效：`curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/v1/openapi.json`（期望 200），
  再 `POST /api/v1/jds` 看是否返回 201（配了 key）或 502 `EXTRACTION_FAILED`（没配 key）。

---

## 3. 已实现端点（8 个 = t2 的 4 个 + t8 补齐的 4 个 P0）

t2 交付的 4 个（不动）：

| # | 方法 | 路径 | 成功码 | 契约 | 失败路径（都有测试） |
|---|---|---|---|---|---|
| 1 | POST | `/api/v1/jds` | 201 | §3.3 | 422 抽取不合法（重试 1 次后）/ 502 模型失败 / 413 原文超长 / 422 原文过短 / 422 字段非法 |
| 2 | POST | `/api/v1/matches` | 201 | §3.10 | 404 JD 或简历不存在（含越权）/ 502 未抽取 / 422 证据未通过校验 / 422 非法 rubric 版本 |
| 3 | GET | `/api/v1/applications` | 200 | §3.15 | 422 status/order 取值非法 |
| 4 | PATCH | `/api/v1/applications/{id}` | 200 | §3.16 | 404 / 422 非法流转 `INVALID_TRANSITION` / 409 并发冲突 / 422 空 body |

t8 补齐的 4 个 P0（前端 real 模式三条主流程必需，见 `docs/integration.md` §4）：

| # | 方法 | 路径 | 成功码 | 契约 | 失败路径（都有测试） |
|---|---|---|---|---|---|
| 5 | GET | `/api/v1/resumes` | 200 | §3.9 | 422 limit/offset 非法（越界走统一校验信封） |
| 6 | GET | `/api/v1/resumes/{id}` | 200 | §3.9 | 404 不存在 / 404 跨用户（不泄漏存在性） |
| 7 | GET | `/api/v1/matches/{id}` | 200 | §3.12 | 404 不存在 / 404 跨用户 |
| 8 | POST | `/api/v1/applications` | 201 | §3.14 | 404 JD/简历/匹配不存在或越权 / **409 重复建卡**（`details[0].application_id`） |

`GET /matches/{id}` 的 `rerun_of` 不落库（`matches` 表没有该列），按 `POST /matches` 的同一口径重算：
同 jd + 同 resume 里 `created_at` 更早的最新一条；`latency_ms` 从 `runs` 表按 `run_id` 取回（契约 §3.17）。

响应字段与契约逐字一致由测试断言守着：`tests/contract_spec.py` 里是字段集合常量，用例用 `set(body) == JD_KEYS` 之类的等式断言（多一个字段、少一个字段都会红）。

响应头：所有响应带 `X-Request-Id`、`X-Contract-Version: 1.0.0`；`POST /matches` 的 `run_id` 就等于该请求的 `X-Request-Id`（契约 §1.6）。

---

## 4. post-MVP 端点（**未实现**）

契约里还有 9 个端点未实现，其中 5 个前端仍会用（P1/P2），本次不承诺：

| 前端调用 | 缺的端点 | 契约 | 影响 |
|---|---|---|---|
| `listJds` | `GET /jds` | §3.4 | 导入页/JD 列表空态（当前需种子数据） |
| `getJd` | `GET /jds/{id}` | §3.5 | 刷新 JD 详情页 404 |
| `listMatches` | `GET /matches` | §3.11 | 匹配历史列表缺失（可直链详情） |
| `rerunMatch` | `POST /matches/{id}/rerun` | §3.13 | 稳定性对比按钮（评测走脚本，不需要） |
| `reExtractJd` | `POST /jds/{id}/extract` | §3.6 | 抽取失败后的"重新抽取"按钮 |

另有 4 个前端不用的：`GET /health`、`DELETE /jds/{id}`、`POST /resumes`、`GET /runs/{run_id}`
（部署健康检查已改用 `/api/v1/openapi.json`，见 `railway.json` / `fly.toml`）。

访问这些路径会得到统一错误信封（`404 NOT_FOUND`），不是 Starlette 默认的 `{"detail": ...}`。

**连带影响**：没有 `POST /resumes`，所以简历仍只能由数据层写入——测试用 `tests/data.py` 的种子函数，
演示用 `scripts/seed_demo.py`。但读简历有了 `GET /resumes` / `GET /resumes/{id}`，前端选简历这一步已经通了。

---

## 5. captain 五条硬性要求的落点

| 要求 | 落点 |
|---|---|
| JSON 字段用 `JSON`，不用 JSONB | `models.py` 全部 `mapped_column(JSON)`（SQLite/PG 都兼容） |
| UUID 用 `String(36)` + `uuid4()` | `models.py::new_uuid`，无 `gen_random_uuid()` 依赖 |
| 不用数据库触发器，`updated_at` 应用层维护 | `updated_at` 用 `default=utcnow, onupdate=utcnow`；PATCH 里再显式赋值 |
| 不用 RLS，`owner_id` 每个查询显式过滤 + 集中封装 | `repo.py::scoped()` / `select_owned()` / `get_owned()` / `count_owned()`，路由层不裸写 `select(Model)` |
| 硬性 fail → 封顶 55 且 verdict 不得 match（写在代码里） | `services/scoring.py::_apply_caps` + `_verdict`（`HARD_FAIL_CAP = 55.0`），**不在 prompt 里** |

检查「有没有人绕过 scoped」：`grep -n "select(" jobfit_api/routers/*.py` 里每一处都经过 `scoped(...)`。

---

## 6. 评分链路：确定性规则引擎（不是 LLM 打分）

`POST /matches` 的分项分与证据由 `services/scoring.py` 用规则算出，理由有三条（rubric §0）：

1. **重跑稳定性**：规则引擎同输入 0 波动，天然满足 `eval/README.md` 的「3 次重跑 range/mean <5%」；
2. **证据可校验**：`jd_quote` / `resume_quote` 是从 `raw_text` 切出来的窗口，子串性由构造保证；
3. **无 key 可评测**：t4 的评测不需要模型 key 也能跑分。

规则映射（代码里也是这个顺序）：

| rubric | 实现 |
|---|---|
| R-SKILL-1..5 | `_score_skills`：行为证据 1.0 / 仅在技能清单 0.5；`must/nice` 0.7/0.3 加权；都没抽到 → 中性 60 + gap |
| R-EXP-1..3 | `_score_experience` + `extraction.recompute_years_experience`（实习 ×0.5）；年限不足时 `years_factor` 梯度，硬门槛不双罚 |
| R-EXP 领域 | `detect_domain` 按附录 A 关键词计票 + 附录 B 矩阵取格；`cannot_judge` 记 0.5 并写 gap |
| R-KW-1..6 | `_score_keywords`：二值命中、`weighted_hit/weighted_total`、缺口按权重分级 |
| R-HARD-1..5 | `_score_hard_requirements`：pass 1 / unknown 0.5 / fail 0（`unknown` 不当 fail）；token = ASCII 词 + 中文 bigram（见 §13） |
| R-BONUS-1..4 | `_score_bonus`：无加分项 → 100（不惩罚）；同样用 ASCII 词 + 中文 bigram 命中 |
| §3.1 阈值 / §3.2 封顶 | `_verdict` / `_apply_caps` |
| §4.3 校验顺序 | `verify_evidence`（子串 + span + claim 长度）→ `enforce_evidence`（严格模式 422） |

「未使用/不满足」的处理：带否定标记（`未使用/未涉及/不熟悉/…`）的整行从命中判定里剔除，所以简历写「未使用 Java / Spring」不会被判成命中 Java，反而在硬性要求里判 `fail`（rubric §6）。

`matches.model` 写的是 `jobfit-rule-engine-v1`（不是模型名），`prompt_version` 固定 `match-v1.0.0`，两者都入库，便于评测区分口径。

---

## 7. 失败路径的行为（契约要求的三条命门）

1. **抽取失败不丢原文**：`POST /jds` 抽取失败时仍 commit 该 JD（`extract_status=failed` + 可读 `extract_error`），错误响应 `details[0].jd_id` 指回它；测试 `test_post_jds_invalid_extraction_returns_422_and_keeps_raw_text` 断言了这条。
2. **失败码不是 500**：结构/语义校验两次不过 → `422 EXTRACTION_INVALID_JSON`；模型/网络失败 → `502 EXTRACTION_FAILED`。500 只留给未预期异常（并带 `request_id`）。
3. **不返回假分数**：JD/简历没抽取成功、或没配 key，`POST /matches` 一律 502，不返回编造的分项分。
4. **引文不接受"声明"**：`verified` 只在落库边界由 `verify_evidence` 算一次（`reverify_result`），
   任何伪造/改写的引文都会被作废；核心分项被清空 → 422，不落库（详见 §11 P0）。

---

## 8. 已知未验证项（诚实清单）

- **`pytest -q`：已验证（captain 实测）`170 passed`（0 失败）**，含 t7/t8/t9 新增回归用例。
- **`python scripts/smoke.py`：已验证（captain 实测）`9/9`**。
- 已验证：`uvicorn jobfit_api.asgi:app` 实际监听，`/api/v1/docs` 可访问。
- 已验证：真实 DeepSeek 调用 —— `POST /jds` → 201；`POST /matches` → 201（96.5 / 51.6 两例，11 条证据全 `verified`、0 虚引）。
- 已验证：`scripts/seed_demo.py` 跑通；种完数据后**无需模型调用**即可 `POST /matches` → 201。
- [未执行] Postgres 真库运行（仅验证 DDL 编译：5/5 表、列数 21/16/20/16/12 与 `db/schema.sql` 一致）。
- [未执行] 并发/性能：并发冲突只测了 `expected_updated_at` 的逻辑分支，没做真实并发压测。
- 静态审读已做（逐文件回读 + 关键路径手工推演），但**不等于执行验证**。

---

## 9. 契约偏差与需要 architect 裁定的点

1. ~~**领域因子与 rubric §5 算例不一致（需要裁定）**~~ → **已裁定（captain 2026-12-08）：以附录 B 矩阵为准**
   rubric §5 的算例把「AI/Agent 岗 × AI/Agent 简历」判成 `adjacent`（84.0），但附录 B 矩阵对
   `(ai_agent, ai_agent)` 写的是 `same`（1.0）。裁定结论：**矩阵是判定规则，§5 只是演示 adjacent 的算例**，
   本实现按矩阵取格是正确实现，不改；矩阵算例的注由 architect 补文档。

2. **`Idempotency-Key` 只做了内容去重**
   契约 §0 说「同 key 24h 内返回首次结果」，但 key→结果 的缓存需要第 6 张表，`db/schema.sql` 里没有。
   现状：`POST /jds` 走 `(owner_id, content_hash)` 去重（`deduped: true`），`POST /matches` 走重跑语义 + `rerun_of`。
   按 key 的缓存标 post-MVP，需不需要 W3 补，请 captain/architect 定。

3. **`resume_span` 允许为 null**
   rubric R-HARD-3 允许 `result=unknown` 的硬性要求不引用简历原文（`resume_quote` 为空），
   此时 `resume_span` 也为 null。契约 §5.3 只写了「引文 ≥6 字符」，没写空值形态，这里按 rubric 处理。

4. **读取已落库的 JD 抽取结果时放宽 `keywords` 下限**
   服务端会丢弃「term 不在 JD 原文」的关键词（§4.2-2），丢弃后合法结果可能不足 3 条。
   若读取仍用输入 schema（`minItems: 3`），已通过校验的数据会被判成不可用。
   因此 `extract_schemas.JDExtractionStored` 只把 `keywords` 的下限放开，其余约束完全一致。

5. **`bonus` 维度：只有「有得分」时才要求证据** → **已裁定（captain 2026-12-08，实现已按此）**
   规则：`required_dimensions()` 选出「必须有证据」的分项 = 4 个核心分项 + 得分 > 0 的 `bonus`。
   即 bonus 命中 0 条、得分 0.0 → 等于「没有声称」，**不**计入 `dimensions_without_evidence`、不影响
   `evidence_complete`；一旦 bonus 有得分（>0）却拿不出可校验证据 → `evidence_complete=false` → 严格模式 422。
   （此前实现是「永远不要求 bonus 证据」，两处都按新裁定改过：`scoring.required_dimensions` + 测试断言。）

6. **严格模式下也只落库通过校验的证据**
   契约 §3.10 说 `strict_evidence=false` 时「允许落库」并记录 `dropped_unverified`。
   本实现两种模式下都只存通过校验的证据，`dropped_unverified` 如实计数（不落坏证据，避免前端展示不可校验的引用）。
   如果评测需要看到坏证据，请说一声，我改成 `strict=false` 时保留 `verified: false` 的条目。

7. **`resumes.is_default` 的「每用户唯一默认」约束只在 Postgres 侧生效**
   `db/schema.sql` 有部分唯一索引，SQLite 的 ORM 模型没建（避免种子数据互相打架）。MVP 没有简历导入端点，暂无影响。

8. **未实现 `RATE_LIMITED`（10 次评分/分钟）**
   错误码已定义，限流未实现（post-MVP）。

9. **未实现 Bearer/Supabase 鉴权**
   `AUTH_MODE != dev` 时直接 401，不做假校验。真鉴权（JWT 验签 + `sub` → `owner_id`）是 post-MVP。

---

## 10. 契约对照速查（响应字段）

- `POST /jds` 201：`id, owner_id, company, title, location, seniority, employment_type, years_min, years_max, education_min, source_url, source_platform, content_hash, raw_text, extract_status, extract_error, extract_model, prompt_version, extracted, created_at, updated_at, deduped`（22 个，顺序同契约）
- `POST /matches` 201：`id, jd_id, resume_id, run_id, rerun_of, total_score, verdict, subscores{5 键}, gaps, evidence, verification, rubric_version, prompt_version, model, input_hash, latency_ms, created_at`
- `GET /applications` 200：`items[], total, limit, offset, counts_by_status{6 键全给}`
- `PATCH /applications/{id}` 200：item 结构（同列表项，含新 `updated_at`）
- 错误体：`{"error": {"code", "message", "details", "request_id"}}`

---

## 11. 修复记录（t7，2026-12-08）

### P0（命门）：引擎伪造的 JD 引文被标成 `verified: true` 并落库

**根因（两个位置叠加）**

1. `services/scoring.py::score_match` 在函数内部调 `verify_evidence()` 算出 `verified` 与 `verification`，
   **之后**这个结果就被当成事实；
2. `services/matching.py::create_match` 落库前只调 `enforce_evidence()`，而它只读
   `result.verification["evidence_complete"]`，**从不重新比对引文**。

于是「`score_match` 之后再被改动/替换的 evidence」完全绕过闸门：只要 `verification` 里写着
`evidence_complete=true`，任何伪造引文都会带着 `verified=true` 入库。
（captain 复现的用例正是这一路：测试 monkeypatch 了 `matching.score_match`，把 keywords 证据的
`jd_quote` 改成原文里不存在的句子、`jd_span` 置 null，`verification` 仍是旧的 `complete=True`。）

**修复：在落库边界加第二道闸（不信任上游）**

`matching.create_match` 现在是：`score_match` → **`reverify_result`** → `enforce_evidence` → 落库。
`reverify_result()` 把「本轮保留的 + 上一轮被作废的」全部候选重新丢给 `verify_evidence()`，
并用这一次的结果**覆盖** `evidence` / `rejected_evidence` / `verification`。

**校验链路（`verify_evidence` 逐条做，顺序固定）**

1. `claim` 去空白后必须 ≥10 字符（R-EV-4）；
2. `jd_quote` / `resume_quote` 先做 **NFC 归一**，归一后必须仍是 `raw_text` 的**逐字子串**，
   否则整条作废（`_canonical_quote`：只归一、不拼接，绝不"修好"引文）；
3. 引文各 ≥6 字符（R-EV-2）；
4. `span` 必须满足 `raw_text[start:end] == quote`；未给 span 时用 `find_span` 按引文位置补齐
   （R-EV-3：span 与引文不一致即作废，绝不出现「span 为 null 但 verified=true」）；
5. 简历侧为空只允许一个豁免：`dimension=hard_requirements` 且 `claim` 含 `unknown`（R-HARD-3）；
6. 通过 → `verified=true` 且引文写回归一后的原文切片；不通过 → `verified=false` 且 `dropped_unverified++`
   （被作废条目只用于错误 details，**不落库**）；
7. 收尾：`dimensions_without_evidence` = 「必须证据」的分项里没有一条通过的分项；
   非空 → `evidence_complete=false` → 严格模式 422 `EVIDENCE_UNVERIFIED`，不产生 match。

**为什么这条路现在堵死了**：`verified` 不再由上游"声明"，只由 `verify_evidence` 在落库前算一次；
哪怕有人替换 `score_match`、或未来接入 LLM 打分、或把 `verified` 直接写成 `true`，
引文仍必须逐字出现在 `raw_text` 里、span 仍必须切片一致，否则一律作废；
核心分项被清空就整单 422。回归用例：`tests/test_scoring.py::test_reverify_result_drops_forged_quote_marked_verified`
（伪造引文 + 谎报 verified → 被剔除、dropped_unverified≥1）、
`tests/test_matches.py::test_post_match_evidence_unverified_returns_422_and_does_not_persist`（端到端 422 且不落库）。

### P1：bonus 是否计入「缺证据分项」

按 captain 裁定实现（见 §9-5）：`required_dimensions()` = 4 个核心分项 + **得分 > 0** 的 bonus。
测试断言同步改为「仅对得分 > 0 的维度要求证据」，并新增
`test_bonus_with_score_still_requires_verified_evidence` 守住反向：bonus 有得分却无证据时必须拦。

### P2：insufficient_data 的 gap 文案

以 rubric 原文为准（§3.2「写 gaps(severity=high)『输入信息不足，结论仅供参考』」），
改的是**代码**不是测试：`_apply_caps` 的 gap note 现在以「输入信息不足，结论仅供参考：…」开头。

### t7 之后的自检口径

- `python -m pytest -q` → 预期 **34 passed**（原 31 + 3 个新增回归用例；P0/P1/P2 三条用例应全绿）
- `python scripts/smoke.py` → 预期 **8/8**（smoke 校验的 `evidence_complete`、逐字子串断言与新闸门一致）

---

## 12. t8 新增记录（2026-12-08）：补齐 4 个 P0 端点

**为什么补**：`docs/integration.md` §4 指出前端 real 模式需要 13 个操作，后端只有 4 个，
三条主流程（导入 → 匹配 → 看板）在"选简历 / 展开证据 / 加入看板"三处断掉。

**补了哪 4 个**：`GET /resumes`、`GET /resumes/{id}`、`GET /matches/{id}`、`POST /applications`（见 §3 表格 5–8 行）。
未动 t2 已交付的 4 个端点，未动 `docs/`。

**实现约束的落点**：

| 要求 | 落点 |
|---|---|
| 路由里不允许裸 `select` | 新增 `repo.first_scoped()` / `repo.count_scoped()`；`routers/resumes.py` 只用 `select_owned()` + `count_scoped()`，`routers/matches.py` / `applications.py` 用 `select_owned()` + `first_scoped()` + `get_owned()` |
| 跨用户一律 404 | 三个读端点都走 `get_owned(...)`（内部 `select_owned` + `not_found`） |
| 重复建卡 409 而不是 500 | 先按 `(owner_id, jd_id, resume_id)` 预查 → `409 CONFLICT` + `details[0].application_id`；`IntegrityError` 兜底同样转 409（并发） |
| 字段逐字一致 | `tests/contract_spec.py` 新增 `RESUME_LIST_ITEM_KEYS` / `RESUME_LIST_KEYS` / `RESUME_DETAIL_KEYS` / `APPLICATION_CREATED_KEYS`，用例用 `set(body) == KEYS` 断言；响应模型全部 `extra="forbid"` |

**新增测试（13 个）**：`tests/test_resumes.py` 5 个（列表形状 / is_default 过滤 + owner 隔离 / 详情形状 / 404 未知 / 404 跨用户），
`tests/test_matches.py` 3 个（详情与创建响应逐字段一致 + `latency_ms` 取回 / `rerun_of` 重算 / 404），
`tests/test_applications.py` 5 个（创建形状 + 立刻出现在看板 / 409 重复 / 404 未知 JD / 404 跨用户简历 / applied 自动写 `applied_at`）。
smoke 增加 1 项端到端检查（`smoke_p0_endpoints`），总数 9 项。

**复跑口径**：`python -m pytest -q` → 已验证 **170 passed**（captain 实测，含 t7/t8/t9 后续新增用例）；
`python scripts/smoke.py` → 已验证 **9/9**。

---

## 13. t9 修复记录（2026-12-08）：中文分词缺陷

### 问题（t7 报告、captain 确认要修）

`scoring.py::_tokens` 旧实现用 `[\u4e00-\u9fff]{2,12}` 匹配**整段中文**，于是 `_matched_tokens`
只能做"整句子串"匹配：

- 纯中文加分项「有论文或开源项目」→ 须原文整句出现才命中，强简历的 `bonus` **恒为 0.0**；
- 纯中文 `hard_requirements(kind=other)`（如「有团队协作与沟通能力」）→ 全部判 `unknown`，门槛形同虚设。

### 改法（`jobfit_api/services/scoring.py`）

1. token 切分改为两段：**ASCII 词**（原规则）+ **中文 bigram**；
2. 中文先按**连接词/标点**切短语（`以及|或者|或|与|和|及|等|者|，。、；：…`），
   再切 2 字窗口，并丢掉两类碎片：含虚词的（"有论"/"文或"：`有得了与和及或等之是在…`）与泛词（沿用 `TOKEN_STOPWORDS`：经验/能力/项目/工作…）；
3. 判定规则不动：仍是 `ratio = 命中 token 数 / token 总数 >= 0.5` 才 `pass`（hard）或命中（bonus），
   `any_hits`（含否定行）非空且 ratio 不够 → `fail`，都没有 → `unknown`（不双罚）；
4. **证据层完全没动**：`verify_evidence` / `reverify_result` 一行未改，命中仍必须落到
   简历原文逐字引文 + span 切片一致，否则照样作废/422。

例：`有论文或开源项目` → 段 `有论文`/`开源项目` → bigram `论文`、`开源`、`源项`
（`有论` 含虚词丢弃、`项目` 是泛词丢弃）→ 简历写「发表论文 1 篇，维护开源项目 2 个」命中 3/3 → bonus 命中。

### 顺带修掉的真实崩溃（不在原范围，但不修就没法测）

`_score_skills` 在 `must_total > 0 且 nice_total == 0` 时会 `ZeroDivisionError`
（R-SKILL-2 的分母含 `nice_total`，R-SKILL-3 只覆盖了 `must_total == 0` 的镜像）。
**任何没有"加分项"的 JD（很常见）都会在打分时 500。** 现按 R-SKILL-3 的镜像处理：
没有 `nice_skills` 时权重整体给 must → `S_skill = 100 × must_hit/must_total`，`raw.redistributed = true`。

### 新增用例（3 个，`tests/test_scoring.py`）

| 用例 | 断言 |
|---|---|
| `test_cjk_bonus_hits_when_resume_says_paper_or_open_source` | 中文 bonus `hits == 1`、`score == 100.0`、bonus 证据逐字可校验；`reverify_result` 后 `dropped_unverified == 0`（闸门没放宽） |
| `test_cjk_other_hard_requirement_is_judged_pass_not_unknown` | 中文 other 门槛 `pass`（`hard raw` 里 `pass == 2, unknown == 0`），不判 unknown |
| `test_cjk_other_hard_requirement_fails_when_only_negated` | 只在「未参与…」否定行出现 → 判 `fail`（不是 unknown），引文仍是原文切片 |

配套数据：`tests/data.py` 新增 `CJK_JD_TEXT` / `CJK_JD_EXTRACTION` / `CJK_RESUME_TEXT` / `CJK_RESUME_EXTRACTION`。

### 影响与复跑

- **会改变打分结果**（强简历的 bonus 从 0 → 100，纯中文 other 门槛从 unknown → pass/fail），
  因此 `eval --live` 的数字会变；**`eval --offline` 基线是独立实现，不受影响，也没有为了对齐它去调基线**。
- `python -m pytest -q` → 预期 **50 passed**（t8 的 47 + 新增 3）；`python scripts/smoke.py` → 预期 **9/9**。
  **[未执行]**，由 captain 代跑后回填。

---

## 14. t10 修复记录（2026-12-08）：真实模型打穿枚举 + 后端不加载 .env

### P0：JD 抽取被真实 deepseek-chat 输出打穿（502）

**现象**：配真实 key 时 `POST /jds` 返回 502 `EXTRACTION_INVALID_JSON`：
`education_min Input should be 'none', 'associate', 'bachelor', 'master', 'phd' or 'unknown'`。

**根因**：契约 §4.2/§4.4 的枚举只有英文值，而真实模型会输出
`education_min="本科"`、`seniority="不限"`、`employment_type="全职"`、`language="中文"`、
`hard_requirements[].kind="年限"`；`extraction.py` 直接把它们塞进严格 Pydantic → 必失败；
重试时只回灌了 pydantic 报错文本、**没给合法枚举清单**，于是两次都失败 → 502。

**修法（枚举本身不扩，仍然只有契约那 6/7 个值）**

1. **服务端归一化** `normalize_jd_enums()` / `normalize_resume_enums()`：在 Pydantic 校验**之前**把中文/同义写法
   映射回契约枚举——本科/学士→`bachelor`、硕士/研究生→`master`、博士→`phd`、大专/专科→`associate`、
   不限/无要求→`none`、未提及/认不出→`unknown`；`kind` 同理（年限→`years`…其他/认不出→`other`）。
   认不出的值**不 500/502、也不静默丢字段**，改写记录进 `warnings` 并写进 `runs.payload` 可审计。
   简历的 `highest_education` 用同一张表（同一个坑）。
2. **清单进 prompt**：`build_jd_payload` / `build_resume_payload` 从一开始就带
   `enum_values`（每字段合法值）和 `schema_hints`（数量/长度/引文规则，如 keywords 3..20、quote 6..120 逐字复制）；
   重试时再附 `validation_errors` + 在 instructions 里点名"只能取英文枚举值"。
3. **真实 payload 回归**：用 captain 实测的原始 payload + 按报错复现的录制响应（`tests/data.py`
   的 `REAL_JD_PAYLOAD_TEXT` / `REAL_MODEL_JD_EXTRACTION`），不联网。

| 用例 | 断言 |
|---|---|
| `test_post_jds_with_real_model_chinese_enums_returns_201` | 模型给 本科/全职/不限/年限/中文 → **201**；`education_min=bachelor`、`employment_type=full_time`、`seniority=unknown`、`language=zh`、`kind=years` |
| `test_post_jds_unrecognized_enum_falls_back_to_unknown` | 认不出的值 → `unknown`/`other`，仍 201 |
| 5 组参数化（42 例）：`test_education_enum_is_normalized` 等 | education/seniority/employment/language/kind 的同义写法逐个映射 |
| `test_resume_education_normalized_end_to_end` | 简历 `highest_education="本科"` → `bachelor` + warning |
| `test_retry_payload_carries_enum_values_and_validation_errors` | 重试 payload 同时带 `enum_values`、`validation_errors` 与更强的 instructions |

> **顺带排查**：captain 提到「李工-Java 后端（4.5 年）」仍是 pending / skills=[] —— 那**不是枚举问题**，
> 是 `scripts/seed_demo.py` 里 `seed_other_resume(extract_status="pending")` **故意留的未抽取样本**
> （演示 pending 态用）。已在种子脚本输出里加注，避免再被当成 bug。

### P1：后端不加载 .env

- `requirements.txt` 加 `python-dotenv>=1.0,<2.0`；
- `jobfit_api/config.py` 新增 `load_env_file()`：`load_dotenv(override=False)`，
  默认读 `backend/.env`（不依赖 cwd），支持 `JOBFIT_ENV_FILE` 指定路径；
  **软依赖**——没装 python-dotenv 也能启动，只是不读 .env；
- 模板改名：`env.example` → **`.env.example`**（与前端 `jobfit/web` 一致）。旧 `env.example` 已改成一行指针
  （本会话文件工具没有删除能力，需要 `git rm jobfit/backend/env.example`）；
- README §2.1 写清两条路径：**本地 `.env`** 与 **部署平台环境变量**；
- `JOBFIT_LLM_BASE_URL=https://api.deepseek.com` 与 `deepseek-chat` 兼容：captain 已实测可用；
  客户端请求的是 OpenAI 兼容的 `/chat/completions`，base 带不带 `/v1` 都行。

### 复跑口径

- `python -m pytest -q` → 预期 **101 passed**（t9 的 50 + t10 新增 51：
  2 个端点回归 + 42 个参数化枚举用例 + 2 个抽取单测 + 5 个配置/`.env` 单测）；
- `python scripts/smoke.py` → 预期 **9/9**；
- 真实 key 复跑：`cp .env.example .env` 填 `JOBFIT_LLM_API_KEY` 后，用 §14 那条 payload
  `POST /api/v1/jds` 应返回 **201**（若仍 502，把响应体贴回来，我按新报错再修）。

> 已知仍会 502 的相邻情形（不属于枚举问题）：模型把 `quote` 里的空格/标点改写时，
> 引文不再是原文逐字子串 → 按契约必须 `422 EXTRACTION_INVALID_JSON`（不允许"改写后引用"）。
> 这次没有放宽这一条；如果真实模型频繁改写引文，下一步是在重试提示里明确"逐字复制、不要补空格"。

---

## 15. t11 修复记录（2026-12-08）：抽取层 `extra="forbid"` 过严

### 现象

真实 deepseek-chat 复跑 `POST /jds` → `422 EXTRACTION_INVALID_JSON`：
`missing Extra inputs are not permitted`。模型在契约字段之外还返回了 `missing`（有的还会给
`reasoning`、嵌套层的 `confidence`），而抽取模型用的是 `extra="forbid"` → 两次重试都失败。

### 设计取舍（这次定下来的规矩）

| 输入类型 | 策略 |
|---|---|
| **模型输出**（外部不可控） | `extra="ignore"` + 服务端主动剔除并记录；**不允许**因为多一个键就整单失败 |
| **对外 API 响应**（契约约束） | 继续 `extra="forbid"`（`schemas.py` 里那些 `*Response` 模型，一个字段都不许偏） |

### 改动

1. `extract_schemas.py`：新增 `MODEL_OUTPUT = ConfigDict(extra="ignore", strict=True)`，
   11 个抽取模型（含 JD/简历的嵌套 item 模型）全部改用；`strict=True` 保留（类型仍严格）。
2. `extraction.py` 新增 `strip_unknown_fields(raw, model)`：按模型字段表**递归**剔除契约外的键
   （含 `list[X]` / `X | None` 里的嵌套模型），返回被剔除的路径（如 `missing`、`must_skills[0].confidence`）；
   在校验前执行，所以：模型多给键 → 忽略；归一化/未来代码若注入内部标记 → 也在这一步被挡在 Pydantic 之外。
3. 被剔除的路径写进 `warnings`（`"模型返回了契约之外的字段，已忽略：…"`）并随
   `runs.payload.dropped_fields` 落库——**是记录，不是静默丢弃**。
4. payload 增加 `allowed_fields`（顶层字段白名单）+ 保留 `enum_values` / `schema_hints`；
   instructions 里明确"只允许 allowed_fields 里的字段，不要输出 missing/reasoning/confidence"。

### 回归用例（这次漏掉的就是它）

| 用例 | 断言 |
|---|---|
| `test_post_jds_ignores_extra_model_fields` | 模型给 `missing` + `reasoning` + `must_skills[0].confidence` → **201**，三个键都不进 `extracted`，且 `run.payload.warnings` 记录"契约之外的字段"、`dropped_fields` 非空 |
| `test_post_jds_extra_field_with_chinese_enums_still_returns_201` | 多余字段 + 中文枚举同时出现 → 仍 **201**，`education_min=bachelor`、`employment_type=full_time` |
| `test_extra_fields_are_ignored_and_recorded` / `test_resume_extra_fields_are_ignored_and_recorded` | 单测：JD/简历两侧都忽略并记录（`dropped_fields` 精确到嵌套路径） |
| `test_payload_lists_allowed_fields_and_hints` | payload 带 `allowed_fields`（含 `education_min`、不含 `missing`）与 `schema_hints` |

> 注意：`test_extra_field_is_rejected` 这条旧用例**按新规矩改写成了"忽略并记录"**——
> 它固化的正是这次要推翻的策略，属于有意变更。

### 复跑口径

- `python -m pytest` → 基线 136 passed + 本次新增 4 个（2 个端点回归 + 2 个单测）、
  改写 1 个（extra 策略）→ 预期 **140 passed**；
- `python scripts/smoke.py` → 预期 **9/9**；
- 真实 key 复跑 `POST /jds`（同一条 payload）→ 应 201。若模型又返回别的意外结构，
  按同一原则处理：**忽略 + 记录**，不放宽证据校验（quote 仍必须逐字子串 + span 一致）。

---

## 16. t12 修复记录（2026-12-08）：逐条容错（别名归一 + 单条失败只丢该条）

### 现象

真实 deepseek-chat 的 `must_skills` 条目用了 `skill` 当键名（而不是 `name`），t11 的
`strip_unknown_fields` 把 `skill` 当未知键剔掉之后，`name` 变成必填缺失 → 整单
`422 EXTRACTION_INVALID_JSON`。t11 只解决了"多字段"，没解决"字段异名/缺失"。

### 三层规矩（通例，不再逐个打补丁）

1. **别名归一**（`services/extraction_salvage.py`）：
   `must_skills[].skill|text|keyword|key|title → name`、`evidence|source_text → quote`；
   `hard_requirements[].item|requirement|description → text`、`type|category → kind`、
   `requirement_id → id`；`keywords[].keyword|word → term`、`score|importance → weight`（high/medium/low → 3/2/1）；
   顶层 `education|degree → education_min`、`job_title|position → title`、`city → location` …
   简历侧同理（`skill → name`、`quote → evidence_quote`、`position → title`、`achievements → highlights` …
   ）。**映射前后都记录**（`runs.payload.aliased_items` + warnings）。
2. **逐条宽松**：列表里的 item 单独校验，失败只丢该条并记录 `runs.payload.dropped_items`
   （`{field, reason}`，嵌套项如 `experiences[0].highlights[1]` 也精确到条）；
   缺失的"位置信息"由服务端补：`hard_requirements[].id` → `hr_{n}`、`kind` 缺失 → `other`、`weight` 缺失 → 1。
3. **整单失败收窄**：只有两种情况还失败——`title` 抽不出/是占位值，或
   `must_skills`/`nice_skills`/`hard_requirements` **三类全空**（结果拿去评分没有意义）。
   其他一切"能修就修、修不了丢该条"。

### 重试 prompt 强化

payload 新增 `item_fields`（每类条目的合法键名）与 `examples`（正确示例对象，例如
`{"name":"Python","quote":"熟练掌握 Python"}`）；instructions 明确"技能条目必须是 {name, quote}"。

### 回归用例

| 用例 | 断言 |
|---|---|
| `test_post_jds_aliases_skill_key_to_name` | `must_skills:[{skill:"Python",quote:"…"}]` → **201**，`name` 归一为 Python；`aliased_items` 有 `must_skills[0].skill → must_skills[0].name`，`dropped_fields` 记录被剔除的 `skill` 键 |
| `test_post_jds_drops_only_the_invalid_item` | 一条既没 name 也没 quote → 只丢该条，其余保留，**201**；`dropped_items[0].field == "must_skills[1]"` |
| `test_post_jds_all_items_invalid_returns_422` | 三类要求全部无效 → **422 EXTRACTION_INVALID_JSON**（契约 §2：schema/结果不可用是 422，502 留给模型/网络故障） |
| 单测 `test_skill_item_alias_is_normalized` / `test_invalid_item_is_dropped_not_fatal` / `test_all_items_invalid_is_fatal` / `test_hard_requirement_missing_id_and_kind_gets_defaults` / `test_keyword_weight_words_are_coerced` / `test_resume_item_alias_and_bad_highlight_dropped` | 逐条规则的单元级覆盖（含简历侧嵌套 highlights 只丢坏的那条） |

> 记录口径：别名改写在 `runs.payload.aliased_items`，未知键在 `dropped_fields`，
> 丢条在 `dropped_items`，三者同时进 `warnings`。证据校验（quote 逐字子串 + span 一致）**一行未改**。

### 复跑口径

- `python -m pytest` → 基线 140 + 新增 9（3 个端点回归 + 6 个单测）→ 预期 **149 passed**；
- `python scripts/smoke.py` → 预期 **9/9**；
- 真实 key 复跑 `POST /jds` → 应 201；若模型再漂移，按同一原则：能修就修 → 修不了丢该条 → 只有整单不可用才失败。

---

## 17. t13 修复记录（2026-12-08）：bonus「有分却无证据」把整单拖进 422

### 现象（真实 key 复跑 `POST /matches`）

```
422 EVIDENCE_UNVERIFIED
message: 分项 bonus 在严格模式下没有任何可通过逐字校验的证据，拒绝入库
details: [{"dimension": "bonus", "quotes": [""]}]
```

### 根因（两条叠加）

1. **R-BONUS-3 的中性 100 分**：JD 没写加分项时 `S_bonus = 100`（"不惩罚"）。这条分数**没有任何条目可声称**，
   但 `required_dimensions()` 只按"得分 > 0"就要求 bonus 证据 → 必然零证据 → 422。
2. **空引文占位**：`_score_bonus` 在"命中 token 但定位不到原文窗口"时会写下 `resume_quote=""` 的证据条目，
   这种占位证据必然通不过逐字校验，只会把整单拖进 422。`enforce_evidence` 的 `or [""]` 兜底又把
   `quotes` 渲染成 `[""]`，看起来像"空引文"（实际是"一条都没有"）。

### 修法（t13 的 5 条要求逐条落点）

| 要求 | 落点 |
|---|---|
| 1. 不生成空引文 | `_score_bonus` 在**生成前**就校验：`resume_quote` 与 `jd_quote` 都必须 ≥6 字符且是各自原文的逐字子串，否则不生成 |
| 2. 取不到证据的命中 → 丢弃并重算 | 该条命中不计入 `hits`，记进 `dropped_items`（`reason: no_verbatim_quote`）+ `warnings`，分数按 `hits/total` 重算 |
| 3. 重算后 bonus=0 → 零分豁免 | `required_dimensions()` 只在 `bonus_claimable and score > 0` 时要求证据；JD 没写 bonus_items 时**不要求**证据（中性分本来没有"声称"） |
| 4. 有引文则正常通过 | 保留原路径：命中 + 逐字引文 → 正常生成证据、`verified=true` |
| 5. 不放宽校验 | `verify_evidence` / `reverify_result` / `_canonical_quote` **一行未改** |

补充：`required_dimensions()` 的判定口径由 `score_match` 算一次并存进 `ScoreResult.required_dimensions`，
`reverify_result` 直接沿用（避免两处口径漂移）；`enforce_evidence` 的 `details[].quotes` 不再用 `or [""]`，
一条都没有就是 `[]`。`runs.payload.dropped_items` 记录被丢弃的命中（落库前写入，失败路径也会记录）。

### 回归用例

| 用例 | 断言 |
|---|---|
| `test_post_match_without_bonus_items_returns_201` | JD 无加分项 → **201**；`bonus.score == 100.0`、`total_bonus_items == 0`、无 bonus 证据、`bonus` 不在 `dimensions_without_evidence`、`evidence_complete=True` |
| `test_bonus_hit_without_verifiable_quote_is_dropped`（单测，monkeypatch 让定位永远失败） | `evidence == []`（无空引文）、`hits == 0`、`score == 0.0`、`dropped_items[0].reason == "no_verbatim_quote"` |
| `test_required_dimensions_skips_bonus_when_jd_has_no_bonus_items` | 有 bonus_items 时 bonus 必须在 required 里；无 bonus_items 时不在 |
| `test_post_match_core_dimension_without_evidence_still_returns_422`（反向守住） | 把 skills 证据全删 → 仍 **422** `EVIDENCE_UNVERIFIED`，`details[0].dimension == "skills"`、`quotes == []` |

### 复跑口径

- `python -m pytest` → 基线 149 + 新增 4（2 个端点/回归 + 2 个单测）→ 预期 **153 passed**；
- `python scripts/smoke.py` → 预期 **9/9**；
- 真实 key 复跑 `POST /matches` → 应 201（bonus 为中性 100 但不再要求证据；有命中且有引文时照常给证据）。

---

## 18. t14 补齐记录（2026-12-08）：前端还在调用的 5 个端点

### 补的是哪 5 个（对应 `docs/integration.md` §4）

| 方法 | 路径 | 契约 | 说明 |
|---|---|---|---|
| GET | `/api/v1/jds` | §3.4 | 列表，`limit/offset` + `company` / `q`（关键词搜 title+raw_text）；`{items,total,limit,offset}` |
| GET | `/api/v1/jds/{id}` | §3.5 | 完整 JD（**不含 `deduped`**，§3.5 明确"去掉 deduped"）；不存在/跨用户 404 |
| POST | `/api/v1/jds/{id}/extract` | §3.6 | 重新抽取；`force=false` 且已成功 → **幂等返回既有结果**（不重复烧模型额度）；失败仍是 422 `EXTRACTION_INVALID_JSON` / 502 `EXTRACTION_FAILED`，原文照样保留 |
| GET | `/api/v1/matches` | §3.11 | 列表，`jd_id`/`resume_id`/`limit`/`offset`；按 `created_at DESC`；**摘要不带 evidence/gaps/verification** |
| POST | `/api/v1/matches/{id}/rerun` | §3.13 | 同 jd+resume 重新打分，新写一条 match，`rerun_of` 固定指向**被重跑的那条**；请求体的 `rubric_version`/`prompt_version` 接受并回显 |

实现细节：

- 抽取链路复用 `jd_import.extract_into_row()`（导入与重新抽取同一个函数，失败语义完全一致）；
- `create_match()` 新增 `rerun_of=` 参数：显式给定时不再按"同 pair 最新一条"推断，避免二次重跑时 `rerun_of` 漂移；
- `GET /matches` 的 `rerun_of` 用「一次查询 + 内存分组」批量算（不做 N+1）；
- 新代码零裸 `select`：`repo.select_owned / count_scoped / get_owned / first_scoped`；
- 响应模型全部 `extra="forbid"`。

### 字段口径说明（两处与契约示例不同，需要 architect 同步文档）

1. **`GET /jds` 列表项 = 契约 §3.4 ∪ captain t14 要求**：§3.4 只列了
   `id/company/title/location/seniority/years_min/extract_status/source_platform/created_at`，
   captain 要求再加 `employment_type/years_max/education_min`（前端导入页要渲染这些）。
   本实现取**并集**（12 个字段），既满足契约字段也满足前端；建议 architect 把 §3.4 补成这 12 个。
2. **`GET /matches` 摘要 = §3.11 的 8 字段 + `subscores` + `rerun_of`**：§3.11 示例没有后两个，
   captain 明确要求它们（前端"稳定性对比"列表直接用 `rerun_of` 串版本、用 `subscores` 画分项）。
   本实现按 captain 要求返回 10 个字段，仍**不含** `evidence/gaps/verification`（摘要语义不变）。

### 新增用例（13 个）

- `test_jds.py` 8 个：列表形状 / company+关键词过滤（含 `limit=0` 422）/ 详情形状（`JD_DETAIL_KEYS`）/
  未知+跨用户 404 / 重新抽取从 failed 恢复 200 / `force=false` 幂等且不再调模型 / 模型失败 502 且行仍 failed /
  跨用户 404 + 非法 `prompt_version` 422。
- `test_matches.py` 5 个：列表形状（无 evidence、`rerun_of` 串联、`created_at DESC`）/ `jd_id` 过滤 + 非 UUID 422 /
  重跑 201（`rerun_of` 指向原 match、`input_hash` 与总分一致、版本回显）/ 未知+跨用户 404 / 非法 `rubric_version` 422。

### 复跑口径

- `python -m pytest` → 基线 153 + 新增 13 → 预期 **166 passed**；
- `python scripts/smoke.py` → 预期 **9/9**（smoke 未新增检查项，避免动到已稳定的断言）；
- 前端 real 模式点通：匹配列表（`GET /matches`）、重跑（`POST /matches/{id}/rerun`）、导入页列表（`GET /jds`）三条都应有响应。

---

## 19. t15 修复记录（2026-12-08）：extract 无 body / seed 不可打分 / 404 文案

### P0 `POST /jds/{id}/extract` 强制要请求体（前端不发 body）

- 原因：handler 把 `JDExtractRequest` 当**必填** body，前端 `reExtractJd` 是
  `request(`/jds/${id}/extract`, { method: 'POST' })` —— 没有 body → `422 {"field":"body","issue":"Field required"}`。
- 改法：`payload: JDExtractRequest | None = Body(default=None)`，`payload or JDExtractRequest()`；
  并把模型默认值改成 `force: bool = False`，于是「不带 body」≡「`{}`」≡「`{"force": false}`」，
  语义一致：已抽成功的 JD 幂等返回、失败/未抽取的照常重抽；显式 `{"force": true}` 仍强制重跑。
- 回归：`test_reextract_jd_without_body_returns_200`（不带 body → 200 且从 failed 恢复；再点一次仍 200 且不再调模型）。

### P1 seed 出来的 JD 是 pending → `POST /matches` 打不了分

- 原因：`seed_demo.py` 的跳过条件写的是「jds 表非空就跳过」。老库/演示库里已经有一条 **pending** 的 JD
  （状态示例那条）时，脚本直接跳过 → 库里没有可打分的 JD → 前端点匹配报
  `EXTRACTION_FAILED "JD 尚未成功抽取"`。另一个隐性原因是列表按 `created_at DESC`，
  pending 那条如果后插入就会排在第一位，前端默认选它。
- 改法：
  1. 跳过条件从「表非空」改成「**存在 extract_status=succeeded 且有 extracted 的 JD**」；
     不满足就补种（保留已有数据，不清库）；
  2. 先种 pending 的状态示例、**后种**已抽取完成的 JD（固定 fixture 直接写 `extracted`，
     `extract_status=succeeded`，**不调模型、不烧额度**），于是 DESC 列表里可打分的那条排第一；
  3. 输出里给两条 JD 标注用途（`← 用它打分` / `← 状态示例，不可打分`），并直接打印一条
     **可复制的 `POST /matches` curl**（离线也能演示）。
- 说明：pending 的 JD 仍然保留（演示"未抽取状态"用），只是不再挡住主流程。

### P2 未匹配路由的 404 文案误导

- 原因：404 文案写着「接口或资源不存在（post-MVP 端点未实现，见 README 的端点清单）」，
  但 13 个端点现在都实现了；`/matches//rerun` 这类是**路径拼错**，不是"未实现"。
- 改法：`main._HTTP_MESSAGE_MAP[404]` 改成中性文案「请求的路径或资源不存在（请检查 URL 与方法；契约清单见 README 的端点表）」。

### 新增用例（4 个）

- `test_jds.py`：`test_reextract_jd_without_body_returns_200`；
- `tests/test_meta.py`（新文件）：`test_openapi_lists_every_frontend_endpoint`（前端 13 个操作落在 10 条路径上，缺一条就红）、
  `test_unknown_route_returns_neutral_not_found`（文案不含 "post-MVP"）、
  `test_method_not_allowed_uses_error_envelope`（405 也走统一错误信封）。

### 关于 t14 的三个口径（captain 已答复）

a) `GET /jds` 12 字段（并集）→ **保持**，architect 会同步 §3.4；
b) `GET /matches` 摘要 10 字段（含 subscores/rerun_of）→ **保持**，architect 会同步 §3.11；
c) `GET /jds/{id}` 按契约 §3.5 去掉 `deduped`（21 字段）→ **保持现状**，不用改。

### 复跑口径

- `python -m pytest` → 基线 166 + 新增 4 → 预期 **170 passed**；
- `python scripts/smoke.py` → 预期 **9/9**；
- 实测两件事：`curl -X POST .../jds/{id}/extract`（**不带 body**）应 200；
  `python scripts/seed_demo.py` 后直接 `POST /matches`（用输出的 jd_id/resume_id）应 201。
