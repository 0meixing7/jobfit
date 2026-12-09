# JobFit — AI 岗位匹配与投递工作台

> 一条 JD + 一份简历 → **带原文证据的匹配分**（5 分项）→ 投递看板。
> Next.js 15（App Router）· FastAPI · SQLAlchemy 2.0（运行 SQLite / 目标 Postgres+Supabase）· 确定性评分引擎 + 可选 DeepSeek 抽取。
>
> **仓库**：<https://github.com/0meixing7/jobfit>　｜　**在线 Demo**：<https://jobfit-web-azure.vercel.app>（Vercel，国内直连可能超时）

## 0. 项目状态

### 已完成

| 项 | 结果 |
|---|---|
| 后端测试 | `python -m pytest` → **170 passed**（0 失败） |
| 后端冒烟 | `python scripts/smoke.py` → **9/9** |
| 前端类型检查 / 构建 | `npm run typecheck` exit 0；`npm run build` exit 0，产出 7 条路由（`/`、`/import`、`/matches`、`/matches/[id]`、`/board`、`/_not-found` + 1 动态） |
| 模型 → PG DDL | 5/5 表编译通过，列数 **21 / 16 / 20 / 16 / 12** 与 `db/schema.sql` **完全一致** |
| 真实 DeepSeek 抽取 | `POST /jds` → **201**（`seniority=mid`、`years_min=3.0`、`education_min=unknown`） |
| 真实匹配 | `POST /matches` → **201**：96.5（match）与 51.6（mismatch）两例；**11 条证据全部 `verified`，0 虚引** |
| 详情 / 看板 | `GET /matches/{id}` → **200**；`GET /applications` → **200** |
| 端点覆盖 | 后端 **13** 个端点 ↔ 前端 `lib/api.js` **13** 个操作，一一对应（§5） |
| 抽取幂等 | `POST /jds/{id}/extract` 不带 body → **200**（已成功过则直接返回，不重复烧模型额度） |
| 无模型演示 | `seed_demo.py` 后**不需要模型调用**即可 `POST /matches` → **201**（种了一份 `succeeded` 的 fixture JD） |
| CORS | 预检 → **200**，`access-control-allow-origin: http://localhost:3000` |
| 线上部署 | Vercel 已部署：<https://jobfit-web-azure.vercel.app>（mock 数据源，不连后端） |
| GitHub 仓库 | 已公开：<https://github.com/0meixing7/jobfit>（`main` 分支） |
| 内部评测（offline） | 20 条标注 **19/20 = 95.0%**，Wilson CI [76.4%, 99.1%]，重跑波动 **0.00%**，虚引 **0**（口径见 §6.1） |
| 真实模型评测（`--live`） | 20 对 × 3 轮 → **15/20 = 75.0%**，precision 100% / recall 50%，虚引 **0/516**（见 §6.2） |

### 尚未完成

| 项 | 现状 |
|---|---|
| Supabase 登录 / 正式鉴权 | 仍是 `AUTH_MODE=dev` + `X-Dev-User`；JWT 分支未实现 |
| 浏览器逐屏回归 | 窄屏 ≤420px、证据两栏折叠、拖拽换列未逐项回归（接口级已验证，页面级未逐屏点） |
| 分项证据覆盖率 | `--live` 有 **12/100** 个「本可引证」的分项没给出证据（虚引已为 0），evidence 门禁因此未过 |
| Postgres 实跑 | 只验证了 DDL 编译一致，未连真库跑过；`requirements.txt` 仍无 `psycopg` |

## 1. 架构

```
┌─────────────────────────────────────────────────────────────────┐
│ 浏览器（Next.js 15 App Router，零 UI 库，仅 :root token）        │
│  /            首页/导航                                          │
│  /import      粘贴 JD → POST /jds → 抽取卡（公司/岗位/硬性/加分/词）│
│  /matches/[id] 总分 + 5 分项 + 证据两栏对照 + gaps + 证据审计       │
│  /board       6 列看板（待投/已投/面试/offer/挂/失联）+ 状态流转    │
│  lib/api.js   ★唯一数据入口：NEXT_PUBLIC_API_MODE=mock|real 分流    │
└───────────────┬─────────────────────────────────────────────────┘
                │ fetch（浏览器直连，无 BFF；CORS 放行 3000）
                ▼
┌─────────────────────────────────────────────────────────────────┐
│ FastAPI（uvicorn jobfit_api.asgi:app）                           │
│  routers/  jds(4) · matches(4) · resumes(2) · applications(3)     │
│  services/ jd_import · extraction(重试1次) · matching · scoring   │
│            · transitions(状态机)                                  │
│  repo.py   ★唯一租户隔离点：scoped()/get_owned()（无 RLS）        │
│  llm/      DeepSeek（可选；无 key 时导入 502，评分不受影响）        │
└───────────────┬─────────────────────────────────────────────────┘
                │ SQLAlchemy 2.0（运行时 DDL 以 models.py 为准）
                ▼
┌─────────────────────────────────────────────────────────────────┐
│ SQLite ./jobfit.db（本地，已验证）→ Postgres/Supabase（未实跑）    │
│  5 表：jds / resumes / runs / matches / applications             │
└─────────────────────────────────────────────────────────────────┘

评测旁路（不经过 UI）：eval/run_eval.py --offline|--replay-fixtures|--live
  → 20 条标注 × 3 次重跑 → eval/report.md + eval/metrics.json
```

设计取舍：**评分是确定性规则引擎，不调模型**——因此重跑波动天然为 0、证据由 `raw_text` 切片构造、没有 key 也能跑评测与演示；只有 JD 抽取用模型。

## 2. 快速开始

### 2.1 后端（8000）

```bash
cd jobfit/backend
pip install -r requirements.txt          # 跑测试再 pip install pytest
cp env.example .env                      # 模板名是 env.example（仓库不接受 .env* 文件名）
python -m uvicorn jobfit_api.asgi:app --reload --port 8000
# OpenAPI: http://127.0.0.1:8000/api/v1/docs
python scripts/seed_demo.py              # 演示数据：1 JD + 3 简历 + 1 匹配 + 3 投递
python scripts/smoke.py                  # 9 项端到端自检（无需 pytest）
python -m pytest -q                      # 170 passed
```

鉴权：`AUTH_MODE=dev` 时带请求头 `X-Dev-User: <uuid>`（默认 `11111111-1111-4111-8111-111111111111`）。

### 2.2 前端（3000）

```bash
cd jobfit/web
npm install
cp env.example .env.local                # 默认 NEXT_PUBLIC_API_MODE=mock，先看页面
npm run dev                              # http://127.0.0.1:3000
npm run typecheck && npm run build       # 均已 exit 0
```

切真后端：`.env.local` 改 `NEXT_PUBLIC_API_MODE=real` + `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000/api/v1` + `NEXT_PUBLIC_DEV_USER=<同上>`，然后**重启 dev**（`NEXT_PUBLIC_*` 构建期内联）。

### 2.3 评测（无需网络 / 无需 key）

```bash
cd jobfit
python eval/run_eval.py --offline --runs 3      # 产出 eval/report.md + eval/metrics.json
python eval/run_eval.py --offline --replay-fixtures
python eval/run_eval.py --live --base-url http://127.0.0.1:8000/api/v1 --runs 3   # [未执行]
```

## 3. 本地运行（已验证）→ 详细步骤见 [`docs/local-run.md`](./docs/local-run.md)

[`docs/local-run.md`](./docs/local-run.md) 是本轮实测过的完整本地手册：环境前置、启动、种子数据、三条主流程点击路径、命令行等价验证、常见问题、停止服务。

三条硬事实（踩过才知道）：

1. **后端改了代码需要重启进程**，新端点/新字段才会生效——前端会先拿到 **404**，看着像"没接上"，其实是旧进程。用 `--reload` 启动的会自动重载。
2. `NEXT_PUBLIC_*` 是**构建期内联**：本地改完重启 `npm run dev`；Vercel 改完需要 **Redeploy**。
3. `NEXT_PUBLIC_DEV_USER` 与后端 `DEV_USER_ID` **需一致**，否则页面能开但列表/看板全空。

已验证的本地闭环（接口级，本地实测）：`POST /jds` 201（真 key）→ `POST /matches` 201（96.5 / 51.6，11 条证据全 verified）→ `GET /matches/{id}` 200 → `GET /applications` 200；无 key 时用 `seed_demo.py` 的 fixture JD 也能 201。

## 3.5 在线 Demo（mock 模式部署，零配置）

> 线上演示**刻意使用 mock 数据源**：页面可完整点通，但不接后端、不消耗模型额度、不需要数据库。

Vercel 零配置即可部署（`NEXT_PUBLIC_API_MODE` 缺省即 `mock`）：

1. 仓库已公开在 GitHub：<https://github.com/0meixing7/jobfit>（仓库根 = `jobfit/`）
2. Vercel → Import Project → 选该仓库 → **Root Directory 设为 `web`** → Framework 自动识别 Next.js
3. 环境变量：**一个都不用填**（如需显式声明，填 `NEXT_PUBLIC_API_MODE=mock`）
4. Deploy → 得到 `https://<project>.vercel.app`

页面顶部会显示 mock 横幅：「数据来自 `lib/mock/` 的契约 fixtures，不是真实模型输出」——这是有意为之，避免把示例当真实抽取结果。

要接真后端，见 [`docs/deploy.md`](./docs/deploy.md)（Vercel + Railway/Fly，含 CORS 顺序与 SQLite 持久化的坑）。

## 4. 目录

```
jobfit/
├─ docs/contracts.md     契约：5 表 + 17 端点（实现 13）+ 抽取 JSON Schema + 评分输出结构
├─ docs/rubric.md        评分规则：权重 .35/.25/.15/.20/.05、阈值 75/55、封顶、证据义务（v1.1.0）
├─ docs/dialect-diff.md  schema.sql ↔ ORM 模型逐字段差异（14 条）+ 切 PG 的补丁 SQL
├─ docs/integration.md   联调记录（13/13 已补齐）+ CORS/故障排查 + 验收结果
├─ docs/local-run.md     本地运行手册（已验证）
├─ docs/deploy.md        部署手册（Vercel + Railway/Fly，未执行）
├─ docs/demo.md          60 秒录屏脚本
├─ db/schema.sql         Postgres 参考 DDL（含触发器、RLS、自检 SQL）
├─ backend/              FastAPI（jobfit_api/）+ scripts/{seed_demo,smoke}.py + tests/（170 用例）+ Dockerfile/railway.json/fly.toml
├─ web/                  Next.js（app/、components/、lib/{api.js,mock/}）+ vercel.json
└─ eval/                 20 条标注 + 16 条真实 JD 节选 + 6 份简历画像 + run_eval.py + report.md/metrics.json
```

## 5. API 覆盖度：13/17（与前端 13 个操作一一对应）

| 已实现 | 契约 |
|---|---|
| `POST /jds`、`GET /jds`、`GET /jds/{id}`、`POST /jds/{id}/extract` | §3.3–§3.6 |
| `GET /resumes`、`GET /resumes/{id}` | §3.9 |
| `POST /matches`、`GET /matches`、`GET /matches/{id}`、`POST /matches/{id}/rerun` | §3.10–§3.13 |
| `POST /applications`、`GET /applications`、`PATCH /applications/{id}` | §3.14–§3.16 |

契约里**未实现 4 个**（前端不用、不堵主流程）：`GET /health`（健康检查用 `/api/v1/openapi.json`）、`DELETE /jds/{id}`、`POST /resumes`（简历由 seed 脚本写入）、`GET /runs/{id}`。
列表字段口径：`GET /jds` 列表项 **12 字段**、`GET /matches` 摘要 **10 字段**（含 `subscores`/`rerun_of`，不含 `evidence`/`gaps`/`verification`）——详见 [`docs/contracts.md`](./docs/contracts.md) §3.4/§3.11。

## 6. 评测数字（6.1 offline 基线 / 6.2 真实模型 `--live`）

### 6.1 offline 确定性基线（**不是模型准确率**）

来源：`python eval/run_eval.py --offline --runs 3`（baseline-v1，20 条人工标注：match 10 / mismatch 10）。

| 指标 | 值 |
|---|---|
| 准确率 | **19/20 = 95.0%**，Wilson 95% CI **[76.4%, 99.1%]**（全判 match 的 50% 基线之上 +45.0pt） |
| 混淆矩阵 | TP = 10 ｜ FP = 1 ｜ TN = 9 ｜ FN = 0 |
| precision / recall / F1 | 90.91% / 100.00% / 0.952 |
| 错判 | 仅 `a07`（标注 mismatch，基线判 match，total 80.0） |
| 稳定性（同输入重跑 3 次） | total 波动 P50 **0.00%** / P90 **0.00%** / max **0.00%**；verdict 一致率 20/20 |
| 证据审计 | 300 条引文逐字校验，虚引 **0** 条（0.00%），分项覆盖缺口 **0** |

**四条限定**（原文见 `eval/report.md` §1/§8）：

1. 这是 **offline 确定性基线**，不含 LLM 采样，波动恒为 0——只证明**评测管线可复跑**，不代表线上模型稳定性。
2. 基线词表与这 20 条样本**同源**，95% 应视为规则基线的**上限估计**，不能外推新岗位。
3. 标注为**单标注员、未经第二人复核**；对外发布前须完成 `eval/report.md` §9 的 6 条人工抽检。
4. `rubric-v1.1.0` 的两条裁定（矩阵为准、零分豁免）落地后需**全量重跑**；跨版本数字禁止比较。

### 6.2 真实模型（`--live`，2026-12-09）

`python eval/run_eval.py --live --base-url http://127.0.0.1:8000/api/v1 --runs 3`：真实 DeepSeek 抽取 + 规则引擎打分，20 对 × 3 轮。

| 指标 | 值 |
|---|---|
| 准确率 | **15/20 = 75.0%**，Wilson 95% CI [53.1%, 88.8%] |
| 混淆矩阵 | TP = 5 ｜ FP = 0 ｜ TN = 10 ｜ FN = 5 |
| precision / recall | **100.0% / 50.0%** |
| 稳定性 | total 波动 **0.00%**，verdict 一致率 20/20 |
| 证据审计 | 516 条引文，**虚引 0 条（0.00%）**，分项覆盖缺口 12 |
| 门禁 | accuracy 未过 ｜ stability 通过 ｜ evidence 未过（虚引项通过，覆盖率未过） |

**怎么读这组数字**（比数字本身重要）：

1. **precision 100% / recall 50%**：从不说「匹配」而实际不匹配，但漏掉一半真匹配——偏保守。根因是硬性要求拿不到证据时按不满足处理。
2. **虚引 0/516**：每条引文都通过了「NFC 归一后仍是原文切片 + span 一致 + ≥6 字符」三重校验。早先报告的 1.78% 是评测脚本漏实现 R-HARD-3（unknown 免证据）造成的**误报**，已修正。
3. **offline 95% → live 75%**：规则骨架与自编标注的「自洽性」不等于模型能力，对外只应引用 `--live` 数字。
4. **evidence 门禁未过**的原因不是虚引，而是**覆盖率**：12/100 个「本可引证」的分项没有给出证据（见 §7 第 4 条）。

## 7. 已知限制

1. **线上 Demo 国内直连超时**：已部署 Vercel（`https://jobfit-web-azure.vercel.app`），但 `*.vercel.app` 在国内多被 DNS 污染/阻断。
2. **`AUTH_MODE=dev` 无真实鉴权**：任何人带 `X-Dev-User` 即读写该用户数据；Supabase JWT 未实现。
3. **SQLite 非持久**：容器重启即丢；切 Postgres 前要 `pip install "psycopg[binary]"` 并补 `dialect-diff.md` §5 的 FK/索引 SQL。
4. **证据覆盖率不足**：`--live` 有 12/100 个可引证分项无证据（虚引为 0）；需让规则引擎在 `keywords`/`hard_requirements` 等分项上补充引文。
5. **抽取依赖模型质量**：无 key 时导入返回 502（不返回假数据）；评分不依赖模型，可先种数据演示。
6. **rubric 权重是先验拍定**（0.35/0.25/0.15/0.20/0.05），未用数据调过。
7. **页面级回归未做**：窄屏、证据折叠、拖拽换列等交互未逐屏验证。

## 8. 文档索引与责任

| 文档 | 内容 | 负责人 | 版本 |
|---|---|---|---|
| [`docs/contracts.md`](./docs/contracts.md) | 数据模型 / API / 抽取 Schema / 评分结构（含 13/17 实现状态） | architect | `contract-v1.0.0`（t16 字段同步） |
| [`docs/rubric.md`](./docs/rubric.md) | 5 分项权重与规则、阈值、证据义务、§7.1 版本传播清单 | architect | `rubric-v1.1.0`（运行时已统一） |
| [`docs/dialect-diff.md`](./docs/dialect-diff.md) | schema.sql ↔ 模型 14 条差异 + PG 补丁 SQL | architect | `dialect-v1.0.0` |
| [`docs/integration.md`](./docs/integration.md) | 联调记录 13/13、CORS、验收结果、排障 | architect | `integration-v2.0.0` |
| [`docs/local-run.md`](./docs/local-run.md) | 本地运行手册（已验证） | architect | — |
| [`docs/deploy.md`](./docs/deploy.md) | 部署手册与上线验收清单（全未执行） | architect | `deploy-v1.0.0` |
| [`docs/demo.md`](./docs/demo.md) | 60 秒录屏脚本 | architect | `demo-v1.0.0` |
| [`eval/README.md`](./eval/README.md) | 评测口径（准确率 / 稳定性 / 证据审计） | architect | `eval-v1.0.0`（+ `v1.0.1` 实现补充） |
| [`eval/report.md`](./eval/report.md) | 真实跑分报告 | eval | baseline-v1 |
| [`backend/README.md`](./backend/README.md) · [`web/README.md`](./web/README.md) | 两侧实现说明与各自清单 | backend / frontend | — |

## 9. 三条硬约束

1. 改契约 → 先改文档再改代码，升 `contract-vX.Y.Z`，通知另外两位；冻结期内不允许只改代码。
2. 改权重/阈值/规则 → 升 `rubric-vX.Y.Z`，按 `docs/rubric.md` §7.1 传播（后端常量、前端请求体、评测与标注、参考 DDL 一起改），旧报告保留旧版本号。
3. **分数没有原文证据 = 无效结果**（`422 EVIDENCE_UNVERIFIED`）；得分为 0 的分项不要求证据（R-EV-8）。
