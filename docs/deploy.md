# 部署手册：Vercel（前端）+ Railway / Fly（后端）

> 版本 `deploy-v1.0.0` ｜ 核对时点 2026-12-08
> **状态：配置文件已就位，实际部署 [未执行]。** 本会话没有可执行 shell，也没有 Vercel/Railway/Fly 账号凭据，
> 因此仓库里**没有任何线上 URL**，也**没有任何"已验证可访问"的声明**。下给的是可照抄的执行步骤。

---

## 1. 目标拓扑

```
                    ┌──────────────────────────────┐
   浏览器  ───────▶ │ Vercel · Next.js（jobfit/web）│
                    │  页面：/ /import /matches /board │
                    └───────────────┬──────────────┘
                                    │ fetch（浏览器直连，无 BFF）
                                    │ NEXT_PUBLIC_API_BASE
                                    ▼
                    ┌──────────────────────────────┐
                    │ Railway / Fly · FastAPI      │
                    │ jobfit_api.asgi:app  :$PORT  │
                    │ CORS: JOBFIT_CORS_ORIGINS    │
                    └───────────────┬──────────────┘
                                    │
                        ┌───────────▼───────────┐
                        │ SQLite 文件（演示）    │
                        │ 或 Postgres（持久化）  │
                        └───────────────────────┘
```

要点：**前端不代理后端**（`lib/api.js` 直接拼 `NEXT_PUBLIC_API_BASE`），所以后端必须开 CORS；`NEXT_PUBLIC_*` 在构建期内联，改完要重新部署。

---

## 2. 后端 → Railway（首选）

1. 推送仓库到 GitHub（或 `railway up` 用本地目录）。
2. Railway → **New Project → Deploy from GitHub repo**，**Root Directory 设为 `jobfit/backend`**（`railway.json`、`Dockerfile`、`requirements.txt` 都在这一层）。
3. Railway 会按 `railway.json` 用 Dockerfile 构建；启动命令来自 Dockerfile 的
   `uvicorn jobfit_api.asgi:app --host 0.0.0.0 --port ${PORT:-8000}`。
4. **Variables** 里逐条加（对应 `backend/env.example`）：

   | 变量 | 值 | 备注 |
   |---|---|---|
   | `AUTH_MODE` | `dev` | 演示期；正式版需接 Supabase JWT |
   | `DEV_USER_ID` | 任意 uuid（与前端一致） | `11111111-1111-4111-8111-111111111111` |
   | `JOBFIT_CORS_ORIGINS` | `https://<你的-vercel-域名>` | 必须精确匹配前端 origin，不带尾斜杠 |
   | `JOBFIT_LLM_API_KEY` | 真实 key（可选） | 不填也能算分，抽取会退化 |
   | `JOBFIT_DATABASE_URL` | 见 §5 | 不设则用容器内 sqlite（重建即丢） |

5. 健康检查：`railway.json` 已指向 **`/api/v1/openapi.json`**（**不要**用 `/health`——后端没实现该端点，见 `docs/integration.md` §4）。
6. 验证（本机执行，非"已执行"）：

   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' https://<railway-域名>/api/v1/openapi.json   # 期望 200
   curl -s -X OPTIONS https://<railway-域名>/api/v1/jds \
     -H 'Origin: https://<vercel-域名>' -H 'Access-Control-Request-Method: POST' -i | head -20  # 期望 200 + access-control-allow-origin
   ```

## 3. 后端 → Fly.io（备用）

```bash
cd jobfit/backend
fly launch --no-deploy            # 确认 app 名，别覆盖别人的
fly volumes create jobfit_data --size 1
fly secrets set JOBFIT_LLM_API_KEY=... JOBFIT_CORS_ORIGINS=https://<vercel-域名>
fly deploy
```
`fly.toml` 已把 `PORT=8000`、`internal_port=8000`、volume 挂到 `/data`、`JOBFIT_DATABASE_URL=sqlite+pysqlite:////data/jobfit.db` 配好；`min_machines_running=0` 表示无流量自动休眠（演示够用，冷启动约 3–5s）。

---

## 4. 前端 → Vercel

1. Vercel → **Add New → Project → Import** 同一个仓库。
2. **Root Directory 必须设为 `jobfit/web`**（否则 Vercel 找不到 `package.json`）。
3. Framework Preset 自动识别 Next.js；`vercel.json` 已显式声明 `installCommand`/`buildCommand`。
4. **Environment Variables**（Production + Preview 都加）：

   | 变量 | 值 |
   |---|---|
   | `NEXT_PUBLIC_API_MODE` | `real` |
   | `NEXT_PUBLIC_API_BASE` | `https://<railway-域名>/api/v1` |
   | `NEXT_PUBLIC_DEV_USER` | 与后端 `DEV_USER_ID` 一致 |

5. Deploy。**之后任何 env 改动都要 Redeploy**（`NEXT_PUBLIC_*` 是构建期内联，不是运行时读取）。
6. 部署完把 Vercel 域名回填到后端 `JOBFIT_CORS_ORIGINS`，并重启/重部署后端——**顺序不能反**，否则页面首次请求就会 CORS 失败。

---

## 5. 数据库与持久化（演示期最容易踩的坑）

| 方案 | 配置 | 代价 |
|---|---|---|
| 容器内 SQLite（默认） | 不设 `JOBFIT_DATABASE_URL` | 每次重新部署/重启**数据清空**；只能用于"演示前灌种子数据" |
| Fly volume + SQLite | `fly.toml` 已配 `/data` | 单机可用；多实例会互相锁库 |
| **Postgres（推荐）** | `JOBFIT_DATABASE_URL=postgresql+psycopg://user:pass@host:5432/jobfit` | 需先 `pip install "psycopg[binary]"` 并写进 `requirements.txt`（**当前未加**）；建表用 `Base.metadata.create_all`（启动时自动），或改用 `db/schema.sql` + `docs/dialect-diff.md` §5 的补丁 SQL |
| Supabase（团队原计划） | 同上，连 Supabase 的 Postgres | 需把 `owner_id` 指到真实 `auth.users` 并开 RLS（`schema.sql` 已写策略） |

> 现状：`requirements.txt` 只有 `fastapi/pydantic/SQLAlchemy/uvicorn/httpx/pytest`，**没有 psycopg**；所以在 Postgres 上跑之前必须补这一行，否则启动即 `ModuleNotFoundError`。

---

## 6. 密钥纪律（硬要求）

1. **只进平台环境变量**：Railway Variables / Fly secrets / Vercel Env，逐条手工加，不进仓库、不进 Dockerfile、不进 `NEXT_PUBLIC_*`。
2. 仓库里只有 `backend/env.example`、`web/env.example` 两个**占位模板**（值全是默认/空），`jobfit/.gitignore` 已忽略 `.env`、`.env.*`、`*.db`。
3. `NEXT_PUBLIC_*` 会被打进浏览器包，**绝不能**放 key；模型 key 只在后端。
4. 一旦怀疑泄漏：立即在 DeepSeek 控制台轮换 key → 改 Railway/Fly 变量 → 重部署后端（前端无需动）。
5. 本地演示用 `AUTH_MODE=dev`；对外演示前如果换回 `bearer`，前端必须能带 `Authorization`（当前未实现，见 `docs/integration.md` §7-1）。

---

## 7. 上线验收清单（逐条勾，未勾的不许写"已通过"）

> 说明：下表的**本地等价项**已由 captain 验证——`/api/v1/openapi.json` 200、`OPTIONS /jds` 预检 200、`POST /jds` 201、`POST /matches` 201、`GET /matches/{id}` 200、`GET /applications` 200。
> 本表专指**部署到 Vercel + Railway/Fly 之后**再逐条验收；目前全部 **[未执行]**。

| # | 检查 | 期望 | 本次状态 |
|---|---|---|---|
| 1 | `GET /api/v1/openapi.json` | 200 | **[未执行]** |
| 2 | 预检 `OPTIONS /api/v1/jds` + Vercel Origin | 200 且 `access-control-allow-origin` 命中 | **[未执行]** |
| 3 | `POST /api/v1/jds` 导入一条真 JD | 201，`extract_status` ∈ {succeeded,failed}，原文落库 | **[未执行]** |
| 4 | `POST /api/v1/matches` 完成一次完整匹配 | 201，`total_score` + 5 分项 + `evidence[]` + `verification.evidence_complete=true` | **[未执行]** |
| 5 | 页面 `/import` 提交后不再显示 mock 横幅 | 真实数据 | **[未执行]** |
| 6 | 页面 `/matches/{id}` 展开证据能看到 JD/简历原文 | 两栏引文非空 | **[未执行]** |
| 7 | `/board` 加卡 + 状态流转 | 列头计数变化、`applied_at` 自动写入 | **[未执行]** |
| 8 | 重复加卡 | 409 CONFLICT + `application_id` | **[未执行]** |
| 9 | 部署后重启一次，数据仍在 | （仅当已切 Postgres/挂 volume） | **[未执行]** |

---

## 8. 回滚与成本

- **回滚**：Vercel → Deployments → 选上一个 → Promote；Railway → Deployments → 选上一个 → Redeploy。数据库若已迁移，回滚代码不回滚 schema（本合同期无迁移，无此风险）。
- **成本**：Vercel Hobby + Railway 免费额度/Fly 按秒计费，演示量级（<100 次匹配/天、无并发）基本 0 元；注意 Railway 试用额度用完后服务会停，Fly 的 `min_machines_running=0` 有冷启动。
- **冷启动体验**：录屏前先 `curl` 打一次 `openapi.json` 预热，避免第一屏白等 3–5s。
