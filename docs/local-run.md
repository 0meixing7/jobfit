# 本地运行指南（JobFit）

> 实测环境：Windows 11 · Python 3.13.9 · Node 24.16.0。
> 全部命令在仓库根目录 `jobfit/` 下执行。Windows 用 PowerShell 或 Git Bash 均可。

---

## 0. 前置条件

| 依赖 | 版本 | 检查命令 |
|---|---|---|
| Python | 3.11+ | `python --version` |
| Node.js | 18+（实测 24） | `node -v` |
| 大模型 Key | DeepSeek / 兼容 OpenAI 的端点 | — |

> 没有 Key 也能启动，但「导入 JD」会返回 502 `EXTRACTION_FAILED`（契约要求不返回假数据）。
> 打分是确定性规则引擎，不调模型。

---

## 1. 启动后端（端口 8000）

```powershell
cd jobfit\backend
pip install -r requirements.txt
copy env.example .env            # Git Bash: cp env.example .env
```

编辑 `jobfit\backend\.env`，至少填一行：

```ini
JOBFIT_LLM_API_KEY=sk-你的key
```

（可选：`JOBFIT_LLM_BASE_URL`、`JOBFIT_LLM_MODEL`，默认 DeepSeek `deepseek-chat`。）

造演示数据（1 个 JD + 3 份简历，其中 1 份故意保持 pending 态用于演示）：

```powershell
python scripts\seed_demo.py
```

启动：

```powershell
python -m uvicorn jobfit_api.asgi:app --reload --port 8000
```

**验证后端就绪**：

```powershell
curl http://127.0.0.1:8000/api/v1/openapi.json
```

返回 200 即成功。接口文档在 <http://127.0.0.1:8000/api/v1/docs>。

---

## 2. 启动前端（端口 3000）

```powershell
cd jobfit\web
npm install
copy env.example .env.local      # Git Bash: cp env.example .env.local
```

编辑 `jobfit\web\.env.local`：

```ini
NEXT_PUBLIC_API_MODE=real
NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000/api/v1
NEXT_PUBLIC_DEV_USER=11111111-1111-4111-8111-111111111111
```

> ⚠️ `NEXT_PUBLIC_DEV_USER` **必须等于**后端的 `DEV_USER_ID`（默认即上面这串）。
> 不一致的表现是：页面能开，但看板/简历列表全是空的。

启动：

```powershell
npm run dev
```

打开 <http://127.0.0.1:3000>。

---

## 3. 走一遍三条主流程

| 步骤 | 页面 | 做什么 | 预期 |
|---|---|---|---|
| 1 | `/import` | 粘贴一段真实 JD，点导入 | 显示公司、岗位、硬性要求、加分项、关键词 |
| 2 | `/matches/{id}` | 从导入结果点进去 | 总分 + 5 个分项分；每条可展开看 JD 与简历原文证据 |
| 3 | `/board` | 进入看板 | 6 列（待投/已投/面试/Offer/挂/失联），可拖状态 |

命令行验证（可选，不依赖前端）：

```powershell
$H = @{ "X-Dev-User" = "11111111-1111-4111-8111-111111111111"; "Content-Type" = "application/json" }
$jd = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/jds -Headers $H -Body (@{
  raw_text = "招聘 AI Agent 开发工程师。熟练掌握 Python，熟悉 LangGraph，有 RAG 与向量数据库经验，3 年以上经验。"
  company  = "测试公司"; title = "AI Agent 开发工程师"
} | ConvertTo-Json -Compress)
$jd.id
$resume = (Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/resumes -Headers $H).items[0].id
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/matches -Headers $H -Body (@{ jd_id = $jd.id; resume_id = $resume } | ConvertTo-Json -Compress) |
  Select-Object total_score, verdict
```

---

## 4. 只用前端（不启后端）

把 `jobfit\web\.env.local` 改成：

```ini
NEXT_PUBLIC_API_MODE=mock
```

前端会用 `lib/mock/` 里与契约逐字一致的 fixtures，三条流程可完整点通，适合只看界面。

---

## 5. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 导入 JD 返回 502 `EXTRACTION_FAILED`（no_api_key_configured） | `.env` 没生效 | 确认 `backend\.env` 存在且写了 `JOBFIT_LLM_API_KEY`，重启 uvicorn |
| 页面能开但列表/看板为空 | 前端 `NEXT_PUBLIC_DEV_USER` ≠ 后端 `DEV_USER_ID` | 两边改成同一个 UUID |
| 浏览器报 CORS 错误 | 前端端口不是 3000 | 后端设 `JOBFIT_CORS_ORIGINS=http://localhost:你的端口` |
| `Address already in use` | 8000/3000 被占 | 换 `--port 8001`，同时改前端的 `NEXT_PUBLIC_API_BASE` |
| 新端点仍返回 `404`，但代码里明明有 | 后端进程是否重启过 | 改了后端代码**必须重启** uvicorn（`--reload` 启动的会自动重载） |
| 导入成功但打分为空 | 该简历 `extract_status=pending`（种子数据里故意留的一份） | 换一份 `succeeded` 的简历 |

---

## 6. 停止服务

两个终端各按 `Ctrl+C`。
