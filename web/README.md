# JobFit Web（frontend · W2）

Next.js 15（App Router）+ React 19 + TypeScript，**零 UI 组件库**。三条主流程：导入 JD → 匹配结果（5 分项 + 原文证据）→ 投递看板。
契约来源：[`../docs/contracts.md`](../docs/contracts.md)（`contract-v1.0.0`）、[`../docs/rubric.md`](../docs/rubric.md)（`rubric-v1.1.0`；**运行时仍为 `v1.0.0`**，见其 §7.1）。

| 项 | 值 |
|---|---|
| 目标运行环境 | 本机 Node 24.16.0 / npm 10+（`package.json` 里 `engines.node >= 22`） |
| 依赖 | `next 15.1.6`、`react 19.0.0`、`react-dom 19.0.0`；devDeps 只有 typescript 与 @types |
| 数据源开关 | `NEXT_PUBLIC_API_MODE=mock`（默认）/ `real` |
| 主题改动 | 只改颜色与间距 token（`app/globals.css` 的 `:root`），不引入/覆写任何组件库主题 |

---

## 1. 启动命令

```bash
cd jobfit/web
npm install
cp env.example .env.local       # W4 集成：模板文件名为 env.example（文件工具凭据围栏不充许创建 .env* 文件）
                                # 默认 NEXT_PUBLIC_API_MODE=mock，无需后端
npm run dev                      # http://127.0.0.1:3000
```

其它脚本：`npm run build`、`npm start`、`npm run typecheck`（`tsc --noEmit`）。

依赖用 caret range（`^15.1.6` / `^19.0.0`），避免把一个本机 npm registry 里可能不存在的**精确**版本锁死；
首次安装后建议 `npm install --package-lock-only` 生成 `package-lock.json`。

> **W4 收口（t16）**：`npm run typecheck` 与 `npm run build` 已由 captain 实测 **exit 0**，构建产出 7 条路由（`/`、`/import`、`/matches`、`/matches/[id]`、`/board`、`/_not-found` + 1 动态）。
> **页面级逐屏回归仍未执行**（窄屏 420px、证据折叠、拖拽换列），见 §7。

## 2. 页面与契约的对应关系

| 路由 | 文件 | 用到的接口（契约章节） | 验收点 |
|---|---|---|---|
| `/` | `app/page.tsx` | — | 三条流程入口、数据源说明、重置 mock |
| `/import` | `app/import/page.tsx` | `POST /jds` §3.3 · `GET /resumes` §3.9 · `POST /matches` §3.10 · `POST /jds/{id}/extract` §3.6 | 粘贴文本 / 贴链接；抽取结果展示**公司、岗位、硬性要求、加分项、关键词**；失败态给「重新抽取」 |
| `/matches` | `app/matches/page.tsx` | `GET /matches` §3.11 | 匹配历史（摘要不带 evidence） |
| `/matches/[id]` | `app/matches/[id]/page.tsx` | `GET /matches/{id}` §3.12 · `POST /matches/{id}/rerun` §3.13 · `POST /applications` §3.14 | **5 个分项分 + 总分**；每个分项**展开看证据**（JD 原文 + 简历原文）；**缺失项单独列出**（blocker 置顶）；证据审计；重跑对比 |
| `/board` | `app/board/page.tsx` | `GET /applications` §3.15 · `PATCH /applications/{id}` §3.16 | 待投 / 已投 / 面试 / 挂（+ Offer / 失联）分列；状态流转、备注、`counts_by_status` 列头 |

组件：`components/SubscoreTable.tsx`（5 分项 + 逐项展开证据）、`components/EvidenceList.tsx`（两栏原文引用、未通过校验灰显）、
`components/KanbanBoard.tsx`（状态机下拉 + 备注）、`components/JdExtractionView.tsx`（抽取结果）、`components/ui.tsx`（Badge/ScoreBar/错误条）。

纯逻辑层：`lib/domain.js` —— 阈值与封顶、`recomputeTotal`、`sortGaps`、`evidenceAudit`、状态机 `TRANSITIONS`、
`boardColumns`、`validateJdInput`（40–20000 字符、`^https?://`）。写成无依赖纯 JS 是为了页面与验证脚本共用同一份实现。

## 3. mock 数据在哪

```
lib/mock/jd.js            # POST /jds 201 响应 + extracted（契约 §3.3 / §4.3）
lib/mock/resumes.js       # GET /resumes（§3.9）
lib/mock/match.js         # POST /matches 201（§3.10）、GET /matches 摘要（§3.11）、rerun（§3.13）
lib/mock/applications.js  # POST /applications 201（§3.14）、GET /applications（§3.15）
lib/mock/index.js         # mock「服务端」：校验 / content_hash 去重 / (jd,resume) 唯一 / 状态机 / localStorage 持久化
lib/api.js                # 唯一数据入口：mock ↔ real 在这里分流
```

- fixtures 字段与契约 §3 的响应示例**逐字一致**（含 `raw_text`、`extracted`、`evidence[].jd_span` 等）；
- 写入（导入 JD、打分、流转、备注）在 mock 下落到 `localStorage['jobfit.mock.v1']`，刷新不丢；
  首页「重置 mock 数据」回到 seed；
- 为了让 UI 分支可复现，补了两条非契约示例的样例（`MATCH_B` 硬性 fail 封顶 55.0、`MATCH_C` mismatch 42.5），
  分项分与 rubric §1 权重自洽（已核算：A 85.1、C 42.5 与总分一致，B 加权 60.0 被 §3 封顶到 55.0）。

## 4. 切到真后端要改哪几个文件

**一个文件都不用改**，只改环境变量：

```bash
# .env.local
NEXT_PUBLIC_API_MODE=real
NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000/api/v1
NEXT_PUBLIC_DEV_USER=<uuid>          # 后端 AUTH_MODE=dev 时替代 Bearer token（契约 §0）
```

分流只发生在 `lib/api.js`（`isMock` 判断）。`real` 分支已实现：`Content-Type`、`Idempotency-Key`（POST 三处）、
`X-Dev-User`、错误体解析成 `ApiError{code,message,details,request_id}`、204 空响应。
若后端字段/枚举有变动，只改 `lib/types.ts` 与对应组件。

## 5. 三条主流程点检（在能跑 Node 的机器上照做）

1. **导入**：`/import` → 点「填入契约示例 JD」→「提交并抽取」→ 应看到 美团 / AI Agent 研发工程师 / 3 条硬性要求 /
   1 条加分项 / 5 个关键词（含权重）× 渠道 `meituan`；选默认简历 →「开始匹配」→ 跳到 `/matches/{id}`。
2. **匹配**：详情页看总分 85.1 + 5 个分项（skills 80.8 / experience 84.0 / keywords 88.9 / hard_requirements 100.0 / bonus 50.0）；
   点任一「展开证据（n）」→ JD 原文与简历原文两栏显示；「缺失项」里 `keywords/评估体系` 一条；「重新跑一次」→ 出现 84.8 与差值、`input_hash` 一致提示。
   `MATCH_B`（`/matches` 第二张卡，55.0 分）应显示「硬性要求未达标 · 封顶 55」且 3 条 gaps 里 blocker 在最上面，并有一条证据被灰显标注「未通过原文校验」。
3. **看板**：「加入投递看板」→ `/board` 出现「待投」卡 → 下拉选「→ 已投」（自动写 `applied_at`）→「→ 面试」→「→ 挂」；
   「改备注」保存后再刷新仍在；`offer` 卡的下拉应显示「终态，不能再流转」。

mock 下可复现的错误分支（都在前端有对应提示）：

| 触发方式 | 期望 |
|---|---|
| 原文 < 40 字符 | 本地直接拦 `VALIDATION_ERROR`（不发请求） |
| 原文 > 20000 字符 | `PAYLOAD_TOO_LARGE` |
| 原文含 `[extract-fail]` | `EXTRACTION_INVALID_JSON` + 原文已落库，页面给「重新抽取」 |
| 同一份原文再导一次 | `deduped: true`，标题旁出现「已去重」 |
| 同一 (jd, resume) 再建卡 | `CONFLICT` + `details[0].application_id` |
| `offer → interview` | `INVALID_TRANSITION` + `details[].allowed` |

## 6. 窄屏（≤420px）

- 布局全部基于 `grid auto-fit minmax(210px,1fr)` / `flex-wrap` + `min-width: 0` + `overflow-wrap: anywhere`，不出现固定宽度；
- `.evidence` 两栏在 ≤560px 自动竖排（JD / 简历上下堆叠）；
- `@media (max-width: 420px)`：看板与卡片网格单列、卡片内边距收紧、分项头改单列、操作区下拉占满整行；
- `html, body { overflow-x: hidden }` 作为兜底。
- `[未执行]` 没有在真实浏览器 420px 视口量过 `document.documentElement.scrollWidth`。

## 7. 未验证项清单（诚实声明）

`[未执行]`（仍需在能跑 Node 的机器上人工补）：

1. ✅ 已验证（captain 实测）：`npm install` 能装成功（Node 24.16.0）；
2. ✅ 已验证：`npm run dev` 起服务、`npm run build` 生产构建通过（exit 0，7 条路由）；
3. ✅ 已验证：`npm run typecheck`（`tsc --noEmit`）零错误；
4. [未执行] 三条主流程在浏览器里的**逐屏点击**（证据展开、状态流转、备注持久化）；
5. [未执行] ≤420px 无横向滚动的实测（`document.documentElement.scrollWidth`）；
6. 接口级联调✅已验证（captain 2026-12-08：后端 13/13 端点、真 key 下 `POST /jds` 201、`POST /matches` 201、`GET /matches/{id}` 200）；**页面↔真后端联调仍未执行**。

已做的静态核对（这两项是真跑过的）：

- 用 `ops_grep` 把 `@/lib/domain.js`、`@/lib/api` 的**每个具名导入**与这两个文件的**导出清单**逐一对上：
  `lib/domain.js` 39 个导出、`lib/api.js` 9 个导出，14 处导入无悬空引用；
- 用浏览器 REPL 复算 fixtures 分数：`Σ weight×score` → A = 85.1（等于 `total_score`）、C = 42.5（等于）、
  B = 60.0 被 rubric §3 封顶为 55.0（符合「硬性 fail 封顶 55」）；关键词分 88.9 / 77.8 / 33.3 与 `weighted_hit/weighted_total`
  比值（8/9、7/9、3/9）一致。

另附一个零依赖自检页：[`preview/selftest.html`](./preview/selftest.html)。它 `import` 的就是 `lib/domain.js`
（24 条断言：阈值、Σweight×score、状态机、gaps 置顶、证据审计、导入校验、看板列）。ES module 在 `file://` 下会被 CORS 拦，
需要起个静态服务再打开：`npx serve jobfit/web` 或 `cd jobfit/web && python -m http.server 8080` 后访问
`/preview/selftest.html`。**该页同样 `[未执行]`**（本会话起不了 HTTP 服务）。

### 已知风险 / 局限

- mock 的抽取结果是**固定 fixture**（同一个 `extracted`），不代表模型抽取质量；页面上有 mock 横幅明示；
- `jd_span` / `resume_span` 只做展示（契约 §3.10 已注明示例 span 不复现线上偏移），前端不做高亮定位；
- 看板列数：契约 §1.5 有 6 个状态，验收只点名 4 类，因此实现 6 列 —— 「挂」= `rejected`、「失联」= `ghosted` 单独一列，
  保证验收要求的 4 类都在，且不丢 `offer` / `ghosted`；
- 「贴链接」只取 `source_url` + 渠道，正文仍需粘贴：`POST /jds` 的必填字段是 `raw_text`，链接抓正文不在 contract-v1.0.0 范围；
  若后续要做抓取，需要契约新增端点（找 architect 走变更流程）。
