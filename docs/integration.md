# 端到端联调记录（W4 / t5 → t16 收口）

> 版本 `integration-v2.0.0` ｜ 收口时点 2026-12-08 ｜ 结论：**13/13 端点已补齐并对齐，三条主流程在真实 DeepSeek key 下跑通**（`POST /jds` 201 → `POST /matches` 201 → `GET /matches/{id}` 200 → `GET /applications` 200）。
> 全部数字来自 captain 执行的真实输出；**仍未部署**（无线上链接），鉴权仍是 `dev` 模式。逐条证据见 §3。

---

## 1. 一句话结论

| 问题 | 结论 |
|---|---|
| 前端能切到真后端吗？ | 能，改 `NEXT_PUBLIC_API_MODE=real` + 两个 URL/用户变量即可，不改代码（`lib/api.js` 单点分流） |
| 切过去能用吗？ | **能**：后端 13 个端点与前端 13 个操作一一对应（§4），真 key 下导入/匹配/详情/看板均返回 2xx |
| CORS 通吗？ | 通：预检 → **200**，`access-control-allow-origin: http://localhost:3000` |
| 模型抽取真的能用吗？ | 能：真实 DeepSeek key 下 `POST /jds` → **201**（`seniority=mid`、`years_min=3.0`、`education_min=unknown`） |
| 部署做了吗？ | **没有**。配置就位（Dockerfile / railway.json / fly.toml / vercel.json / env.example），但未登录平台、未部署、**没有任何线上 URL** |

---

## 2. 环境与端口

| 组件 | 端口 | 起法 | 依赖 |
|---|---|---|---|
| 后端 FastAPI | 8000 | `cd jobfit/backend && python -m uvicorn jobfit_api.asgi:app --reload --port 8000` | `pip install -r requirements.txt` |
| 前端 Next.js | 3000 | `cd jobfit/web && npm install && cp env.example .env.local && npm run dev` | Node ≥ 22（实测 24.16.0） |
| 数据库 | — | 默认 `sqlite+pysqlite:///./jobfit.db`（首次启动自动建表） | 无需外部服务 |

完整步骤见 [`local-run.md`](./local-run.md)（含种子数据、三条流程点击路径、常见问题）。

> ⚠️ **改完后端代码但不重启进程 → 新端点不会出现**，前端会拿到 404。`--reload` 启动的会自动重载；生产/无 reload 的环境必须**手动重启 uvicorn**。

### 2.1 环境变量（只进环境变量，不进仓库）

后端（`jobfit/backend/env.example` → 复制为 `.env`，**不提交**）：

| 变量 | 默认 | 联调时必须 |
|---|---|---|
| `JOBFIT_DATABASE_URL` | `sqlite+pysqlite:///./jobfit.db` | 不用改 |
| `AUTH_MODE` | `dev` | `dev`（前端走 `X-Dev-User`） |
| `DEV_USER_ID` | `11111111-1111-4111-8111-111111111111` | 与前端 `NEXT_PUBLIC_DEV_USER` 一致 |
| `JOBFIT_CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | 部署时加 Vercel 域名 |
| `JOBFIT_LLM_API_KEY` | 空 | 空也能起，但导入返回 502 `EXTRACTION_FAILED`；评分不受影响 |

前端（`jobfit/web/env.example` → 复制为 `.env.local`，**不提交**）：

| 变量 | mock 演示 | real 联调 |
|---|---|---|
| `NEXT_PUBLIC_API_MODE` | `mock` | `real` |
| `NEXT_PUBLIC_API_BASE` | 忽略 | `http://127.0.0.1:8000/api/v1` |
| `NEXT_PUBLIC_DEV_USER` | 忽略 | 同后端 `DEV_USER_ID` |

> ⚠️ 两点坑：
> ① 模板文件名是 `env.example`（不是 `.env.example`）——文件工具对 `.env*` 路径有凭据围栏，创建不了；复制命令照文档写即可。
> ② `NEXT_PUBLIC_*` 是**构建期内联**：本地改完要重启 `npm run dev`；Vercel 上改完要 **Redeploy**。

---

## 3. 状态总览（captain 实测，非推断）

| # | 项 | 状态 | 证据（真实输出） |
|---|---|---|---|
| 1 | 前端切真后端通道 | **已验证** | `lib/api.js` 单点分流；`npm run typecheck` exit 0 |
| 1a | 前端构建 | **已验证** | `npm run build` exit 0，生成 7 条路由（`/`、`/import`、`/matches`、`/matches/[id]`、`/board`、`/_not-found` + 1 动态） |
| 1b | 后端端点补齐 | **已验证** | 13 个端点，与 `lib/api.js` 的 13 个操作一一对应（§4） |
| 1c | 后端测试 | **已验证** | `python -m pytest` → **170 passed**（0 失败）；`python scripts/smoke.py` → **9/9** |
| 1d | 真实模型抽取 | **已验证** | 真 key 下 `POST /jds` → **201**（`seniority=mid`、`years_min=3.0`、`education_min=unknown`） |
| 1e | 真实匹配 | **已验证** | `POST /matches` → **201**：96.5（match）与 51.6（mismatch）两例；11 条证据全部 `verified`，**0 虚引** |
| 1f | 详情 / 看板 | **已验证** | `GET /matches/{id}` → 200；`GET /applications` → 200 |
| 1g | CORS 预检 | **已验证** | `OPTIONS /jds` → **200**，`allow-origin: http://localhost:3000` |
| 1h | 抽取幂等 | **已验证** | `POST /jds/{id}/extract` 不带 body → **200**（已成功过则直接返回，不重复烧额度） |
| 1i | 无模型也能演示 | **已验证** | `seed_demo.py` 后无需模型调用即可 `POST /matches` → **201**（种了一份 `succeeded` 的 fixture JD） |
| 3 | 方言一致性 | **已验证** | 模型 → PG DDL：5/5 表编译通过，列数 **21/16/20/16/12** 与 `db/schema.sql` 完全一致；静态差异清单见 [`dialect-diff.md`](./dialect-diff.md) |
| 4 | README | **已验证** | 数字与 `eval/report.md` 逐字一致（19/20=95.0%，CI[76.4,99.1]，波动 0.00%，虚引 0） |
| 5 | 60 秒录屏脚本 | **已就绪** | [`demo.md`](./demo.md)（录制本身未执行） |
| 2a | **实际部署 / 线上链接** | **[未做]** | 未登录 Vercel/Railway/Fly，**没有线上 URL**；步骤见 [`deploy.md`](./deploy.md) |
| 2b | **Supabase 登录 / 正式鉴权** | **[未做]** | 仍是 `AUTH_MODE=dev` + `X-Dev-User`，任何人带该头即可读写该用户数据 |

---

## 4. 端点覆盖：13/13（已补齐）

后端 13 个端点 ↔ 前端 `lib/api.js` 13 个操作，一一对应：

| # | 前端调用 | 端点 | 契约 | 备注 |
|---|---|---|---|---|
| 1 | `createJd` | `POST /jds` | §3.3 | 去重 + 落原文 + 同步抽取 |
| 2 | `listJds` | `GET /jds` | §3.4 | 分页 + `company`/`q` 过滤，列表项 12 字段 |
| 3 | `getJd` | `GET /jds/{id}` | §3.5 | §3.3 响应去掉 `deduped` |
| 4 | `reExtractJd` | `POST /jds/{id}/extract` | §3.6 | body 可省；`force=false` 且已成功 → 幂等 200 |
| 5 | `listResumes` | `GET /resumes` | §3.9 | 分页 + `is_default` 过滤 |
| 6 | `getResume` | `GET /resumes/{id}` | §3.9 | 含 `skills`/`experiences` |
| 7 | `createMatch` | `POST /matches` | §3.10 | 5 分项 + 证据 + `verification` |
| 8 | `listMatches` | `GET /matches` | §3.11 | 摘要 10 字段（不含 evidence/gaps/verification） |
| 9 | `getMatch` | `GET /matches/{id}` | §3.12 | 完整对象 + `rerun_of` + `latency_ms` |
| 10 | `rerunMatch` | `POST /matches/{id}/rerun` | §3.13 | 同输入再跑，`rerun_of` 指向原 match |
| 11 | `createApplication` | `POST /applications` | §3.14 | 重复建卡 409 + `application_id` |
| 12 | `listApplications` | `GET /applications` | §3.15 | `counts_by_status` |
| 13 | `patchApplication` | `PATCH /applications/{id}` | §3.16 | 状态机 + `applied_at` + `expected_updated_at` 409 |

**契约里仍未实现 4 个**（前端不用、不堵主流程）：`GET /health`（健康检查用 `/api/v1/openapi.json`）、`DELETE /jds/{id}`、`POST /resumes`（简历由 `seed_demo.py` 写入）、`GET /runs/{id}`。

---

## 5. 三条主流程验收（captain 实测）

| 流程 | 操作 | 结果 |
|---|---|---|
| ① 导入 | `/import` 粘贴 JD → 提交 | `POST /jds` **201**，抽取出 `seniority=mid` / `years_min=3.0` / `education_min=unknown`；失败态显示 `extract_error` + 重新抽取（`POST /jds/{id}/extract` 幂等 200） |
| ② 匹配 | 选简历 → 触发匹配 → `/matches/{id}` | `POST /matches` **201**：96.5(match) / 51.6(mismatch)；`GET /matches/{id}` **200**；11 条证据全部 `verified`、0 虚引 |
| ③ 看板 | 「加入看板」→ `/board` | `GET /applications` **200**（含 `counts_by_status`）；`PATCH` 状态流转与 `applied_at` 自动写入由 170 个后端用例覆盖 |

> 注：上表是「接口级」实测；浏览器逐屏点击（窄屏 420px、证据两栏折叠）本轮未逐项回归 —— 见 README「未做」栏。

---

## 6. 常见故障排查（照这个顺序，别乱猜）

| 症状 | 先查 | 典型原因 |
|---|---|---|
| 页面一直显示 mock 数据 | 浏览器 Network 有没有 `/api/v1/*` | `NEXT_PUBLIC_API_MODE` 没生效：改完没重启 dev / Vercel 没 Redeploy |
| `NETWORK_ERROR 连不上后端` | 后端 8000 是否在跑 | 后端没起，或 `NEXT_PUBLIC_API_BASE` 写错（少了 `/api/v1`） |
| 控制台 `blocked by CORS policy` | 后端启动日志 + `JOBFIT_CORS_ORIGINS` | 前端 origin 不在放行列表（例如用 `http://192.168.x.x:3000` 打开） |
| 新端点仍返回 `404 NOT_FOUND` | 进程是否重启过 | **改了后端代码没重启**（`--reload` 除外） |
| `401 UNAUTHORIZED` | 后端 `AUTH_MODE` | 设成了 `bearer` 但前端只发 `X-Dev-User` |
| 导入返回 `502 EXTRACTION_FAILED` | `.env` 的 `JOBFIT_LLM_API_KEY` | 没配 key 或 key 额度用尽；评分不依赖模型，仍可手工种数据 |
| `sqlite3.OperationalError: database is locked` | 是否同时跑了 seed/评测/服务 | 多进程写同一 sqlite 文件；演示期只留一个写入者 |
| 看板空但匹配有数据 | 是否点过「加入看板」 | 未创建 application；重复建卡会 409 |

---

## 7. 已知风险

1. **dev 鉴权无隔离**：`AUTH_MODE=dev` 时任何人带 `X-Dev-User` 即可读写该用户数据，**只能用于本地/演示**；Supabase JWT 分支未实现。
2. **sqlite 无持久化保障**：容器重建即丢库；Fly 需挂 volume（`fly.toml` 已配 `/data`）；真持久必须换 Postgres（`dialect-diff.md` §5 补丁 SQL + `pip install "psycopg[binary]"`，当前 `requirements.txt` **未含** psycopg）。
3. **CORS 已实测 200**，但只验证了 `http://localhost:3000` 一个 origin；用局域网 IP 打开页面时要补进 `JOBFIT_CORS_ORIGINS`。
4. **前端 mock 残留**：mock 模式把数据写进 `localStorage['jobfit.mock.v1']`；切 real 前清一次，避免拿 mock 的 id 调真接口。
5. **未提交任何 `.env`**：模板是 `env.example`；`jobfit/.gitignore` 已忽略 `.env*`、`*.db`、`node_modules`、`.next`。
6. **rubric 版本双轨**：文档 `rubric-v1.1.0`，运行时仍是 `rubric-v1.0.0`（`backend/config.py`）——传 `v1.1.0` 会被 422 拒；传播清单见 `rubric.md` §7.1。

---

## 8. 复跑与部署

```bash
# 1) 后端自检（已验证：170 passed / smoke 9/9）
cd jobfit/backend && pip install -r requirements.txt pytest
python -m pytest -q && python scripts/smoke.py && python scripts/seed_demo.py

# 2) 本地联调（两个终端）
python -m uvicorn jobfit_api.asgi:app --reload --port 8000                 # 终端 A
cd jobfit/web && npm install && cp env.example .env.local && npm run dev   # 终端 B（NEXT_PUBLIC_API_MODE=real）

# 3) 部署（[未做]，步骤见 docs/deploy.md）
cd jobfit/backend && railway up            # 或 fly deploy
cd jobfit/web && vercel --prod             # 之后把 Vercel 域名加进 JOBFIT_CORS_ORIGINS 并重启后端
```
