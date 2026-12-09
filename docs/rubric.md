# JobFit 评分 Rubric（`rubric-v1.1.0`）

> 本文是打分的**唯一规则源**。`docs/contracts.md` §5 只固定输出结构；分数怎么来，全看这里。
> 后端实现、前端展示、评测归因都必须能逐条回指到本文的编号（如 `R-SKILL-2`）。
>
> **版本状态（2026-12-08，captain 裁定）**：文档已升到 `rubric-v1.1.0`，含两处规则澄清（领域矩阵为准、零分分项不计入证据缺口）。
> **运行时常量仍是 `rubric-v1.0.0`**——`backend/config.py`、`models.py` 的 server_default、前端请求体、`eval/run_eval.py` 与 20 条标注都写着旧值。
> 升版传播需在 t7（后端修用例）完成后一次性执行，清单见 §7.1；在此之前接口传 `rubric-v1.1.0` 会被 422 `unsupported_version` 拒绝（这是当前正确行为，不是 bug）。

## 0. 五条不可协商的原则

1. **分数必须带证据**：任何**得分 > 0** 的分项的得分，都必须给出至少 1 条 `evidence`，同时引用 JD 原文（`jd_quote`）与简历原文（`resume_quote`），且两段引文必须是各自 `raw_text` 的**逐字子串**。校验不过 → 该条证据作废；某得分 > 0 的分项证据全被作废 → 整条匹配不落库（`422 EVIDENCE_UNVERIFIED`）。命中 0 条、得分为 0 的分项**不计入** `dimensions_without_evidence`（R-EV-8）。
2. **宁可给中性分，不许编**：拿不到证据时用中性分 + `gaps` 说明，禁止“看起来像”就判命中。
3. **确定性优先**：同输入、同 `rubric_version`、同 `prompt_version`、`temperature=0`，重跑 3 次总分波动必须 <5%（口径见 `eval/README.md`）。规则里凡涉及主观判断（领域相关度），必须落到固定枚举 + 证据，避免“感觉”。
4. **可复核**：每个分项的 `raw` 字段必须能让第三方用纸笔复算出 `score`（本文 §2 给了算例）。
5. **硬性要求一票否决**：任一硬性要求 `fail`，总分封顶 55、`verdict` 不得为 `match`（§3.2）。

---

## 1. 权重与总分

| 编号 | 分项 key | 中文名 | 权重 | 一句话定义 |
|---|---|---|---|---|
| R-SKILL | `skills` | 技能命中 | **0.35** | JD 要求的硬技能，简历是否真的做过 |
| R-EXP | `experience` | 经验相关 | **0.25** | 年限是否够 + 领域是否同一类工作 |
| R-KW | `keywords` | 关键词覆盖 | **0.15** | JD 关键词在简历文本里的加权覆盖率 |
| R-HARD | `hard_requirements` | 硬性要求 | **0.20** | 学历/年限/证书/语言/地点等门槛逐条判定 |
| R-BONUS | `bonus` | 加分项 | **0.05** | JD 明确写的“优先/加分”是否命中 |
| | | **合计** | **1.00** | |

**总分**

```
total_score = round( 0.35·S_skill + 0.25·S_exp + 0.15·S_kw + 0.20·S_hard + 0.05·S_bonus , 1 )
```

- 各分项 `S_* ∈ [0,100]`，保留 1 位小数后再代入（避免二次舍入差异）。
- 权重和必须恰为 1.00；不等即视为实现 bug（服务端 `INTERNAL_ERROR`）。
- 封顶规则（§3.2）在加权求和**之后**应用。

---

## 2. 分项计分规则

统一的技能归一化（所有分项共用）：大小写不敏感、去首尾空白、全角转半角、`JavaScript/JS`、`LangChain/LangGraph 框架`、`Postgres/PostgreSQL` 等按附录 A 的同义词表折叠为同一个 canonical 名；中文技能名按字面匹配，允许“熟悉/熟练/精通”等修饰词差异。

### 2.1 R-SKILL 技能命中（0.35）

候选集合来自 JD 抽取的 `must_skills` 与 `nice_skills`。

| 编号 | 规则 |
|---|---|
| R-SKILL-1 | `must_hit` = 简历中有**行为证据**的硬技能数（简历原文出现该技能，且上下文能说明“做过”，如项目段落、职责句）；仅出现在“技能清单”列表里算**弱命中**，记为 0.5 |
| R-SKILL-2 | `S_skill = 100 × (0.7 × must_hit / must_total + 0.3 × nice_hit / nice_total)`，`must_hit`/`nice_hit` 可用 0.5 步长 |
| R-SKILL-3 | `must_total = 0 且 nice_total > 0`：权重整体给 nice → `S_skill = 100 × nice_hit/nice_total`，`raw.redistributed = true` |
| R-SKILL-4 | 两者都为 0（JD 没抽到技能）：`S_skill = 60`（中性分），`raw.insufficient_data = true`，且**必须**写 `gaps` 一条 `dimension=skills, severity=medium` |
| R-SKILL-5 | 每个 `must_hit` 都要有一条证据，`claim` 里点明“JD 要求 X，简历在 Y 处做过” |

`raw` 必填：`must_total, must_hit, nice_total, nice_hit`（+ 可选 `weak_hits, redistributed, insufficient_data`）。

### 2.2 R-EXP 经验相关（0.25）

两个因子，年限占 0.6，领域占 0.4。

**年限因子**

| 编号 | 规则 |
|---|---|
| R-EXP-1 | 简历年限 `Y_resume` 由服务端按经历重算：全职月数 × 1.0 + 实习月数 **× 0.5**；项目/开源/课程不计年限（只作领域证据） |
| R-EXP-2 | `years_factor = clamp(Y_resume / years_min, 0, 1)`；JD 未写年限（`years_min=null`）时 `years_factor = 1.0` |
| R-EXP-3 | `Y_resume` 无法算（简历没写时间）：`years_factor = 0.5`（保守），`raw.years_unknown = true` |

**领域因子**（必须给枚举 + 证据，禁止“差不多”）

| 等级 | 因子 | 判定标准 |
|---|---|---|
| `same` | 1.0 | 岗位职责与简历主项目是同一类交付物（如都做 Agent 编排、都做数仓建设） |
| `adjacent` | 0.6 | 技术栈可迁移、业务域不同（Agent 工程 ↔ 后端/数据平台；数据分析 ↔ 数据产品） |
| `unrelated` | 0.2 | 需要重新学一整套东西（Agent 工程 ↔ 商务运营/财务） |
| `cannot_judge` | 0.5 | JD 或简历信息不足，须写 `gaps` |

**公式**

```
S_exp = 100 × (0.6 × years_factor + 0.4 × domain_factor)
```

`raw` 必填：`years_required, years_actual, years_factor, domain_level, domain_factor`。领域判定必须附至少一条证据（JD 职责原文 + 简历项目原文）。

### 2.3 R-KW 关键词覆盖（0.15）

| 编号 | 规则 |
|---|---|
| R-KW-1 | 关键词集 = JD 抽取的 `keywords[]`，每条有权重 `w ∈ {1,2,3}` |
| R-KW-2 | 命中判定：canonical 名在**规范化后的简历原文**中出现（含同义词/词形变化），并且记录 `resume_span` |
| R-KW-3 | `S_kw = 100 × Σ(w_i × hit_i) / Σ(w_i)`，`hit_i ∈ {0,1}`；无部分命中，**不做**“出现在技能清单算半分”的弱化，因为这会与 R-SKILL 重复计分 |
| R-KW-4 | 关键词集为空：`S_kw = 60` 中性 + `gaps(severity=medium)` |
| R-KW-5 | 未命中项写进 `raw.missed_terms`，并各给一条 `gaps`（`severity=low`，除非该词是 JD 反复强调的 `weight=3`，则 `medium`） |
| R-KW-6 | 关键词只能来自 JD 原文（抽取时已校验 term 出现在 JD 里），**不得**模型自创同义词充当关键词 |

`raw` 必填：`weighted_hit, weighted_total, matched_terms[], missed_terms[]`。

### 2.4 R-HARD 硬性要求（0.20）

JD 抽取的 `hard_requirements[]`（`kind ∈ years/education/certificate/language/location/work_auth/other`）逐条判定：

| 判定 | 计分 | 说明 |
|---|---|---|
| `pass` | 1 | 简历有直接证据满足 |
| `unknown` | 0.5 | 简历没写、无法判断（不是 fail；要求写 `gaps` 提示候选人补充） |
| `fail` | 0 | 简历明确不满足（如要求本科、简历写大专；要求 3 年、简历 1 年） |

```
S_hard = 100 × (pass·1 + unknown·0.5 + fail·0) / total
```

| 编号 | 规则 |
|---|---|
| R-HARD-1 | `total = 0`（JD 无硬性要求）：`S_hard = 100`（不惩罚），`raw.total = 0` |
| R-HARD-2 | **任一 `fail` → 总分封顶 55，`verdict` 最高 `partial`**（§3.2） |
| R-HARD-3 | 每条判定都要证据：`pass/unknown/fail` 三态都必须引用 JD 要求原文 + 简历对应原文（`unknown` 时简历侧引用可指向“简历未出现相关表述”所依据的段落，允许 `resume_quote` 为空**仅当** `result=unknown`，且必须在 `claim` 写明） |
| R-HARD-4 | 年限类只判一次，避免与 R-EXP 双重惩罚：R-HARD 只看“是否达到门槛”（二值），梯度体现在 R-EXP |
| R-HARD-5 | 学历映射：`associate=专科, bachelor=本科, master=硕士, phd=博士`；`unknown` 学历不判 `fail`，记 `unknown` |

`raw` 必填：`pass, unknown, fail`（+ `total`）。

### 2.5 R-BONUS 加分项（0.05）

| 编号 | 规则 |
|---|---|
| R-BONUS-1 | 加分项来自 JD 抽取的 `bonus_items[]`（原文含“优先/加分/plus/加分项”） |
| R-BONUS-2 | `S_bonus = 100 × hits / total_bonus_items`，无部分命中 |
| R-BONUS-3 | `total_bonus_items = 0`：`S_bonus = 100`（JD 没写加分项，不惩罚） |
| R-BONUS-4 | 每条命中都要证据；未命中的加分项不进 `gaps`（加分项本就可有可无），只体现在 `raw.hits` |

`raw` 必填：`hits, total_bonus_items`。

---

## 3. 判定（verdict）与封顶

### 3.1 阈值

| `verdict` | 条件 |
|---|---|
| `match` | `total_score >= 75` 且无硬性要求 `fail` |
| `partial` | `55 <= total_score < 75`，或有 `fail` 但总分仍 ≥ 55 |
| `mismatch` | `total_score < 55` |

### 3.2 封顶（cap）

| 触发条件 | 处理 |
|---|---|
| 任一硬性要求 `fail` | `total_score = min(total_score, 55)`；`verdict` 不得为 `match` |
| `evidence_complete = false`（严格模式） | 请求失败 `422 EVIDENCE_UNVERIFIED`，不产生 match |
| 两个及以上分项 `insufficient_data` | `total_score = min(total_score, 65)`，并写 `gaps(severity=high)`“输入信息不足，结论仅供参考” |

封顶与 `min()` 都在加权求和之后应用；封顶后仍保留 1 位小数。

### 3.3 与评测的关系

`eval/README.md` 的准确率用 `verdict` 二值化（`match` → 正向，`partial/mismatch` → 负向）。因此 **`partial` 的边界（75）是评测的核心阈值**，改动阈值必须同时改 `eval/annotations.jsonl` 的标注口径说明并升 rubric 版本。

---

## 4. 证据引用的强制要求（验收硬指标）

### 4.1 每条证据的结构

```json
{
  "id": "ev_03",
  "dimension": "experience",
  "claim": "JD 是 Agent 工程岗，简历项目即 Agent 编排，属同一类交付物",
  "jd_quote": "推动 AI Agent 的工程化落地，设计和实现高效的 Agentic 工作流",
  "resume_quote": "LangGraph 分支图（路由 / 闲聊 / ReAct 工具循环 / 人工审批）",
  "jd_span": [60, 92],
  "resume_span": [140, 180],
  "verified": true
}
```

### 4.2 硬性规则

| 编号 | 要求 | 违背后果 |
|---|---|---|
| R-EV-1 | **得分 > 0** 的每个分项 ≥1 条证据（`bonus` 在无加分项时除外，须记入 `dimensions_without_evidence`）；得分为 0 的分项不要求证据、也不计入缺口（R-EV-8） | 得分 > 0 却零证据 → `422 EVIDENCE_UNVERIFIED` |
| R-EV-2 | `jd_quote`、`resume_quote` 各 ≥6 字符，且是各自 `raw_text` 的逐字子串（NFC + `\r\n→\n` 规范化后比较） | 该条作废，`verified=false`，计入 `dropped_unverified` |
| R-EV-3 | `jd_span / resume_span` 必须与引文一致（`raw_text[start:end] == quote`） | 该条作废 |
| R-EV-4 | `claim` 必须写明“哪个 JD 要求 / 哪段简历经历 → 支持了什么分数判断”，禁止空泛（“匹配良好”直接判违规） | 该条作废 |
| R-EV-5 | 一条证据只能支撑一个 `dimension`；跨维度复用需各写一条 | 记为重复证据，只算首次 |
| R-EV-6 | 引文不得跨段落截断造成语义倒置（如把“不要求 3 年”截成“要求 3 年”） | 人工审计判违规，整条 match 作废 |
| R-EV-7 | 缺失项（`gaps`）里出现的每个 JD 要求，也必须能在 JD 原文找到（`item` 需可回指） | 计入幻觉审计 |
| R-EV-8 | **零分豁免**：某分项命中 0 条（关键词全不命中、加分项无命中等）且得分为 0 时，**不算证据缺口**——不进 `dimensions_without_evidence`、不阻止落库、不计入虚引率；仅当该分项得分 > 0 却无可用证据时才算缺口 | 误把零分分项算缺口 → 大批负例被判 422 拒收，评测集被系统性污染 |

### 4.3 服务端校验顺序（backend 按此实现）

1. schema 校验（`subscores` 5 键、`evidence` 数组、分数范围）；
2. 逐条 `quote` 子串校验 → 打 `verified`；
3. `verified=false` 且 `strict_evidence=true` 的证据被删除；
4. 重算每个分项的证据覆盖 → 生成 `verification`；
5. 有**得分 > 0** 的分项零证据 → `EVIDENCE_UNVERIFIED`；得分为 0 的分项不计入缺口（R-EV-8）→ 否则 `evidence_complete=true`；
6. 落库（`matches.evidence` 只存**通过校验**的证据）。

### 4.4 前端展示要求

- 5 个分项旁显示“证据 N 条”，点击展开两栏对照（JD / 简历）；
- `verified=false` 的证据灰显 + “未通过原文校验”角标（仅 `strict_evidence=false` 的评测对比场景会出现）；
- `gaps` 里 `severity=blocker` 置顶并红色标记；
- 总分旁必须显示 `rubric_version`，避免不同版本分数混比。

---

## 5. 完整算例（演示 `adjacent` 的算法；实际判定以附录 B 矩阵为准）

输入：美团「AI Agent 研发工程师」× 简历「李工-AI Agent 工程师（3.5 年）」（与 `docs/contracts.md` §3.8/§3.10 同一份示例）。

> **captain 裁定（2026-12-08）**：本算例仅演示 **adjacent(0.6)** 的分值计算流程；**实际领域判定以附录 B 矩阵为准**——AI/Agent 岗 × AI/Agent 简历应判 `same`(1.0)，故同一对输入的真实输出会**高于**下表 85.1（experience 84.0 → 100.0，总分约 89.1）。矩阵与算例冲突时以矩阵为准，算例不重算（保留用于展示因子算法）。

| 分项 | 中间量 | 计算 | 得分 | 加权 |
|---|---|---|---|---|
| skills | must 6 项命中 5，nice 4 项命中 3 | `100×(0.7×5/6 + 0.3×3/4)` = `100×(0.5833+0.225)` | **80.8** | 28.28 |
| experience | 要求 3 年，实际 3.5 年；领域 `adjacent` | `100×(0.6×1.0 + 0.4×0.6)` = `100×(0.6+0.24)` | **84.0** | 21.00 |
| keywords | 总权重 9（Agent 3/RAG 2/LangGraph 2/向量数据库 1/评估体系 1），命中权重 8 | `100×8/9` | **88.9** | 13.34 |
| hard_requirements | 2 条，2 pass | `100×2/2` | **100.0** | 20.00 |
| bonus | 2 项加分，命中 1 | `100×1/2` | **50.0** | 2.50 |
| | | 合计 | | **85.12 → 85.1** |

无硬性要求 `fail` → 不触发封顶；`85.1 ≥ 75` → `verdict = match`。

> 复算要求：评测/审计方用 `subscores[*].raw` 按上表重算，必须得到同一 `total_score`（容差 ±0.05，见 `db/schema.sql` §7.1 自检 SQL）。

---

## 6. 常见错误（踩了就是 bug）

| 错误 | 为什么错 | 正确做法 |
|---|---|---|
| 简历写了 “LangChain” 就判命中 “LangGraph” | 同族不同件，能力不等价 | 附录 A 同义词表未合并的，不命中 |
| 用 JD 里的技能词去检索简历没写的东西 | 幻觉 | 命中必须有简历原文 `resume_quote` |
| 年份直接取简历自称“3 年经验” | 简历常虚标 | 按经历重算，实习 ×0.5（R-EXP-1） |
| 硬性要求 `unknown` 当 `fail` | 过度惩罚 | `unknown` 记 0.5，并写 `gaps` |
| 关键词分项给“部分命中” | 与技能分项重复计分 | 二值命中（R-KW-3） |
| 没有加分项就扣分 | JD 未要求 | `S_bonus=100`（R-BONUS-3） |
| 总分先封顶再算加权 | 舍入不一致 | 先加权后封顶（§3.2） |
| 证据写“简历体现较强工程能力” | 无法校验 | 引原文 + 说明支撑哪个判断 |

---

## 7. 版本与变更

| 版本 | 日期 | 变更 |
|---|---|---|
| `rubric-v1.0.0` | 2026-12-08 | 首版：5 分项权重 0.35/0.25/0.15/0.20/0.05；阈值 75/55；硬性要求 fail 封顶 55；证据逐字强制 |
| `rubric-v1.1.0` | 2026-12-08 | captain 裁定两条：① 领域相关度**以附录 B 矩阵为准**（AI/Agent × AI/Agent = `same`），§5 算例降级为「adjacent 算法演示」且不重算；② 新增 **R-EV-8 零分豁免**——命中 0 条、得分 0 的分项不计入 `dimensions_without_evidence`，仅得分 > 0 的分项要求证据（同步修订 §0-1、R-EV-1、§4.3-5） |

### 7.1 版本传播清单（`rubric-v1.1.0`，**状态：[未执行]**）

| # | 文件 / 位置 | 现值 | 改成 | 改漏的后果 |
|---|---|---|---|---|
| 1 | `backend/jobfit_api/config.py` `RUBRIC_VERSION` | `rubric-v1.0.0` | `rubric-v1.1.0` | 接口拒绝新版本号 |
| 2 | `backend/jobfit_api/models.py` `matches.rubric_version` server_default | 同上 | 同上 | 新表默认旧版本 |
| 3 | `backend/jobfit_api/main.py` OpenAPI 描述、`services/scoring.py` docstring | 文案 | 文案 | 仅展示/注释 |
| 4 | `backend/tests/test_matches.py:39`、`:206`、`tests/data.py:373/419` | 同上 | 同上 | **两个用例直接失败**（t7 正在改这个文件，必须等它合完） |
| 5 | `web/lib/api.js:147`、`web/app/import/page.tsx:126` | 同上 | 同上 | 真实后端 422，匹配/重跑发不出去 |
| 6 | `web/lib/mock/match.js:116/208/305`、`web/app/page.tsx:49` | 同上 | 同上 | mock 与真值不一致 |
| 7 | `eval/run_eval.py` `RUBRIC_VERSION` + `eval/annotations.jsonl` ×20 | 同上 | 同上 | 评测口径与标注版本不一致 |
| 8 | `eval/README.md`、`eval/report.md`、`eval/metrics.json` | 同上 | 同上 | **必须重跑后重写，禁止手改数字** |
| 9 | `db/schema.sql:202`、`docs/contracts.md` §1.4/§3.10/§3.13 示例 | 同上 | 同上 | 参考实现与契约示例过期 |

建议顺序：t7 合并并跑绿 pytest → 同一 commit 改 1–6 → `python eval/run_eval.py --offline --runs 3` 重跑并提交 7–8 → 最后改 9。

改权重的流程：改本文 §1 → 升版本（`rubric-vX.Y.Z`）→ 同步 `docs/contracts.md` §5 与 `eval/README.md` 的口径说明 → 评测集用新版本**全量重跑**，旧报告标注版本，禁止跨版本比较数字。

---

## 附录 A：技能同义词归一表（`v1`，backend 落地为常量表）

| canonical | 别名 |
|---|---|
| `langgraph` | LangGraph, Lang Graph |
| `langchain` | LangChain, Lang Chain |
| `python` | Python3, Python 3, py |
| `javascript` | JS, JavaScript, ECMAScript |
| `typescript` | TS, TypeScript |
| `postgresql` | Postgres, PostgreSQL, PG |
| `mysql` | MySQL, MySql |
| `redis` | Redis, redis |
| `kubernetes` | K8s, Kubernetes |
| `docker` | Docker, docker |
| `fastapi` | FastAPI, Fast API |
| `spring boot` | SpringBoot, Spring Boot |
| `spring cloud` | SpringCloud, Spring Cloud |
| `react` | React, React.js, ReactJS |
| `nextjs` | Next.js, NextJS, nextjs |
| `rag` | RAG, 检索增强, 检索增强生成, Retrieval-Augmented Generation |
| `llm` | LLM, 大模型, 大语言模型 |
| `agent` | Agent, 智能体, AI Agent |
| `sql` | SQL, sql |
| `data warehouse` | 数仓, 数据仓库, Data Warehouse |
| `flink` | Flink, Flink SQL |
| `pytorch` | PyTorch, pytorch, Torch |

> 未列入的等价关系，视为**不等价**；要新增必须改本表并升 `rubric-vX.Y.Z`，避免实现各自加别名导致分数漂移。

## 附录 B：领域相关度判定矩阵（示例，`same/adjacent/unrelated`）

| JD 域 \ 简历主域 | AI/Agent 工程 | 后端/平台 | 数据/数仓 | 数据分析 | 前端 | 算法/NLP | 测试 | 产品/运营 |
|---|---|---|---|---|---|---|---|---|
| AI/Agent 工程 | same | adjacent | adjacent | adjacent | unrelated | same | adjacent | unrelated |
| 后端/平台 | adjacent | same | adjacent | unrelated | adjacent | adjacent | adjacent | unrelated |
| 数据/数仓 | adjacent | adjacent | same | adjacent | unrelated | adjacent | adjacent | unrelated |
| 数据分析 | adjacent | unrelated | adjacent | same | unrelated | adjacent | unrelated | adjacent |
| 前端 | unrelated | adjacent | unrelated | unrelated | same | unrelated | adjacent | adjacent |
| 算法/NLP | same | adjacent | adjacent | adjacent | unrelated | same | unrelated | unrelated |
| 测试 | adjacent | adjacent | adjacent | unrelated | adjacent | unrelated | same | unrelated |
| 产品/运营 | unrelated | unrelated | adjacent | adjacent | adjacent | unrelated | unrelated | same |

判定必须结合 JD 职责原文与简历项目原文，矩阵只作一致性锚点；同一对输入在同一 `rubric_version` 下必须得到同一个格子。
