# 评测口径（准确率 + 重跑稳定性）

> 版本 `eval-v1.0.0` ｜ 对齐文档：[`docs/rubric.md`](../docs/rubric.md)（`rubric-v1.1.0`）、[`docs/contracts.md`](../docs/contracts.md)（`contract-v1.0.0`）
> 本文回答两件事：**准确率怎么算**、**「同一输入重跑 3 次、总分波动 <5%」怎么判定**。所有数字必须能由 `eval/run_eval.py` 复跑得到。

---

## 0. 数据集与来源（先看这里，别跳过）

| 文件 | 内容 |
|---|---|
| [`annotations.jsonl`](./annotations.jsonl) | 20 条 JD-简历对，人工标注 `match` / `mismatch` + 标注理由 + 决定维度 |
| [`jds.jsonl`](./jds.jsonl) | 16 条 JD 原文节选（含真实公开职位链接），评测时作为 `raw_text` 输入 |
| [`resumes.json`](./resumes.json) | 6 份简历画像（`raw_text = raw_text_lines` 以 `\n` 连接） |

**来源与诚实声明**（影响这些数字能怎么用，必须原样写进 `eval/report.md`）：

1. **JD 侧是真实公开发布的职位**：来自美团、滴滴、腾讯云智、华夏基金、淘天、百度昆仑芯、好未来、Naraku/Nagarro、天孚通信、梧桐港、牛角科技等招聘页面，`source_url` 可回溯。每条的 `raw_text` 是**页面可见文本的逐字节选**（部分页面 JS 渲染，只取到可见片段），不是完整 JD。
2. **简历侧**：`r1` 取自本工作区真实简历的技术事实（已去标识化）；`r2`–`r6` 是**去标识化的合成画像**（Java 后端 / 数据分析 / 前端 / 大模型算法 / 商务运营），只保留岗位族与技术事实，不含任何真实个人信息。
3. **标注**：由 architect 按 `rubric-v1.1.0` 的规则逐条判定，每条都写了 `label_reason`、`decisive_dimension`，并给出 `jd.excerpt` 与 `resume.quote` 作为锚点。**尚未经第二位人工独立复核** → 对外发布数字前必须做一次人工抽检（见 §7）。在这之前，报告里的准确率只能标注为「单标注员、未复核」。
4. 20 条中 `match` / `mismatch` 各 10 条（平衡），其中 4 条是**对抗样本**：技能方向很对但年限或背景门槛不满足（`a01`↔`a03` 同简历不同 JD、`a07` partial 边界、`a20` 大厂门槛），专门用来测 rubric 的封顶规则是否真的生效。

字段最小约定（缺字段视为数据集损坏，脚本必须报错而不是静默跳过）：

```json
{"pair_id":"a08","jd_id":"jd06","resume_id":"r3","label":"match","decisive_dimension":"skills",
 "label_reason":"…","rubric_refs":["R-SKILL-2"],"jd":{"years_required":null},"resume":{"years_experience":6.0}}
```

---

## 1. 二值化口径（唯一，改了必须升版本）

模型输出 `verdict ∈ {match, partial, mismatch}`，评测只比二值：

| 模型输出 | 二值预测 | 说明 |
|---|---|---|
| `verdict = match` | **1**（匹配） | 总分 ≥75 且无硬性 fail |
| `verdict = partial` | **0**（不匹配） | 55–75 或触发封顶；演示产品宁可漏判也不误报 |
| `verdict = mismatch` | **0**（不匹配） | <55 |

```
pred_i = 1 if verdict_i == "match" else 0
y_i    = 1 if label_i   == "match" else 0
```

> 为什么 `partial` 算负例：候选人的动作是「投不投」，`partial` 在推荐产品里表现为「低置信度，人工再看」，不计入正向推荐。若想看宽松口径，报告附录里可给一份 `partial` 计 1 的数字，但**主指标只用严格口径**。

---

## 2. 准确率

混淆矩阵（20 条）：

| | 预测匹配 | 预测不匹配 |
|---|---|---|
| **标注匹配**（10） | TP | FN |
| **标注不匹配**（10） | FP | TN |

```
accuracy    = (TP + TN) / N              N = 20
precision   = TP / (TP + FP)             若 TP+FP = 0 → 记为 n/a
recall      = TP / (TP + FN)
f1          = 2·P·R / (P + R)
baseline    = 全判 match = 10/20 = 50%   （必须写进报告，否则准确率没有意义）
```

**准确率的 95% 置信区间（Wilson，必须报告）**：

```
p̂ = accuracy, n = 20, z = 1.96
center = (p̂ + z²/(2n)) / (1 + z²/n)
half   = z·sqrt( p̂(1-p̂)/n + z²/(4n²) ) / (1 + z²/n)
CI     = [center - half, center + half]
```

`n = 20` 时 Wilson 区间很宽（±0.18 左右），所以**禁止只写一个准确率数字**：报告要写成「17/20 = 85.0%，95% CI [64.0%, 94.8%]」，并说明样本量小。

**目标线（demo 验收）**：`accuracy ≥ 0.80` 且 `recall ≥ 0.80`（不漏掉真匹配）。达不到就写「未达标 + 失败样本清单」，不许改口径凑数。

必须同时报告：
- 混淆矩阵四格数字与 4 个指标；
- 错判样本明细（`pair_id`、`label`、`pred verdict`、`total_score`、错在哪个分项）；
- 按 `decisive_dimension` 分组的错误分布（判断 rubric 哪一项最不稳）。

---

## 3. 稳定性（「同一输入重跑 3 次，总分波动 <5%」）

### 3.1 跑法（固定条件，缺一不可）

| 固定项 | 值 |
|---|---|
| 输入 | 同一 `jd_id + resume_id`（raw_text 逐字一致） |
| 模型 | 同一 `model`（如 `deepseek-chat`） |
| 采样 | `temperature = 0`，`top_p = 1`，不设随机种子以外的变量 |
| 版本 | 同一 `prompt_version` + `rubric_version` + 同一 git commit |
| 次数 | **3 次**，串行执行；每轮把 20 条全跑完再跑下一轮（避免时间漂移集中在同一对） |
| 记录 | 每次落一条 `runs` 记录（`run_id`、`input_hash`、`latency_ms`、`tokens`、`model`） |

### 3.2 波动定义

对每一对样本 `i` 与每个指标 `m`（`total_score` 与 5 个 `subscores.*.score`）：

```
mean_i,m   = (s1 + s2 + s3) / 3
range_i,m  = max(s1,s2,s3) - min(s1,s2,s3)
波动%_i,m  = round( range_i,m / mean_i,m × 100 , 2 )        mean > 0
             若 mean = 0 → 波动记 0（三次都为 0 才算一致，否则记 100 并单独列出）
```

### 3.3 判定门槛（验收口径）

| 指标 | 门槛 | 判定 |
|---|---|---|
| 每对样本的 `total_score` 波动% | **< 5.0%** | 20 条必须全部满足；任一条 ≥5% → 整体判「稳定性未达标」 |
| 5 个分项各自的 `P90(波动%)` | < 5.0% | 参考项，超标要在报告里解释是哪一分项在漂 |
| 3 次 `verdict` 一致率 | = 100% | 任一样本 verdict 在 3 次里变动（如 match↔partial）→ 直接判不稳定 |
| 3 次 `evidence` 引文集合的 Jaccard | ≥ 0.80 | 参考项：引文在跳说明证据选取不稳 |

聚合写法（报告必须给这三行）：

```
总分波动：P50 = x.xx% ｜ P90 = x.xx% ｜ max = x.xx%（pair_id）   → 通过 / 未通过
分项波动：skills … ｜ experience … ｜ keywords … ｜ hard_requirements … ｜ bonus …
verdict 一致率：20/20 = 100%（不一致清单：无）
```

> 门槛写在数据上而不是感觉上：`<5%` 是**每一条**都要过，不是平均值过。平均值好看但某条抖 30% 的模型不能上 demo。

### 3.4 熔断

同一对样本若出现 `422 EVIDENCE_UNVERIFIED` 或 5xx，该轮记为失败（`runs.status=failed`），**不得**用上一轮结果顶替；失败率 >10% 时报告结论直接写「本次评测无效」，先修链路再谈分数。

---

## 4. 证据审计（防幻觉，必须与准确率同页出现）

对每次输出的每条 `evidence`：

| 检查 | 判定 |
|---|---|
| `jd_quote` 是否为该 JD `raw_text` 的逐字子串 | 不是 → 虚引 |
| `resume_quote` 是否为该简历 `raw_text` 的逐字子串 | 不是 → 虚引 |
| `jd_span/resume_span` 与引文是否一致 | 不一致 → 虚引 |
| 5 个分项是否都有证据（`dimensions_without_evidence` 为空，`bonus` 无加分项除外） | 缺 → 记覆盖缺口 |

```
虚引率 = 虚引证据条数 / 全部证据条数
门槛：虚引率 = 0（strict_evidence=true 时应天然为 0），且覆盖缺口 = 0
```

报告必须贴 1 条**通过校验的真实证据**（JD 引文 + 简历引文 + claim），让读的人一眼看到证据长什么样。

---

## 5. 脚本契约（`eval/run_eval.py`，由 eval 成员实现）

```bash
python eval/run_eval.py \
  --annotations eval/annotations.jsonl \
  --jds         eval/jds.jsonl \
  --resumes     eval/resumes.json \
  --runs        3 \
  --base-url    http://127.0.0.1:8000/api/v1 \
  --fixtures    eval/fixtures \
  --out         eval/report.md \
  --metrics-out eval/metrics.json \
  [--replay-fixtures]          # 无网络/无 key 时按 input_hash 回放缓存
```

- 走真实 API（`POST /jds`、`POST /matches`、`POST /matches/{id}/rerun`），不直连数据库；`--replay-fixtures` 时读 `eval/fixtures/<input_hash>/run_i.json`。
- 同一 `input_hash` 的 3 次结果写进 `eval/fixtures/<input_hash>/`，保证二次执行结果一致。
- 退出码：`0` 全部门槛通过；`1` 有门槛未通过（仍写报告）；`2` 数据集/接口错误（不写结论）。

`metrics.json` 最小结构（前端/负责人直接读这个）：

```json
{
  "eval_version": "eval-v1.0.0",
  "rubric_version": "rubric-v1.1.0",
  "model": "deepseek-chat",
  "n": 20,
  "label_balance": { "match": 10, "mismatch": 10 },
  "accuracy": { "correct": 0, "value": 0.0, "ci95": [0.0, 0.0], "baseline": 0.5,
                "confusion": { "tp": 0, "fp": 0, "tn": 0, "fn": 0 },
                "precision": 0.0, "recall": 0.0, "f1": 0.0 },
  "stability": { "runs": 3, "total_max_range_pct": 0.0, "total_p90_range_pct": 0.0,
                 "per_pair": [{ "pair_id": "a01", "mean": 0.0, "range_pct": 0.0 }],
                 "verdict_agreement": 1.0, "passed": true },
  "evidence_audit": { "quotes_checked": 0, "hallucinated": 0, "hallucination_rate": 0.0,
                      "coverage_gaps": 0, "passed": true },
  "gates": { "accuracy_pass": true, "stability_pass": true, "evidence_pass": true, "overall_pass": true }
}
```

---

### 5.1 实现补充（`eval-v1.0.1`）

`eval/run_eval.py` 按上面的契约实现，另外补了两条可执行的路径（口径不变）：

| 模式 | 命令 | 说明 |
|---|---|---|
| offline（默认） | `python eval/run_eval.py --offline --runs 3` | 用内置确定性基线 `baseline-v1`（词表 + rubric 权重/阈值）对 `jds.jsonl` + `resumes.json` 打分。不联网、不需要 key，二次执行逐字节一致 |
| offline 回放 | `python eval/run_eval.py --offline --replay-fixtures` | 读 `eval/fixtures/<pair_id>/run_<i>.json` 缓存（真实模型结果）；加 `--write-fixtures` 可把本次结果落成缓存 |
| live | `python eval/run_eval.py --live --base-url http://127.0.0.1:8000/api/v1 --runs 3` | 走 `POST /jds` → `/resumes` → `/matches` → `/matches/{id}/rerun`，指标算法与 offline 同一代码路径 |

- 输出：`--out eval/report.md`（人读）+ `--metrics-out eval/metrics.json`（机器读，结构见上）。
- **数字以 `--live` 为准**；offline 基线只证明「评测管线可复跑」，`baseline-v1` 的稳定性天然为 0（确定性）。
- 退出码：`0` 全部门槛通过；`1` 有门槛未通过（仍写报告）；`2` 数据集/接口错误（不写结论）。

---

## 6. `eval/report.md` 必含结构

```markdown
# JobFit 匹配评测报告（<日期>，<commit>）
## 1. 结论（一段话：准确率 / 稳定性 / 虚引率 / 是否通过门槛）
## 2. 数据集（20 条，10/10；来源与局限：单标注员未复核、JD 为节选）
## 3. 准确率（混淆矩阵 + 4 指标 + Wilson CI + 50% 基线）
## 4. 错判明细（pair_id / 期望 / 实际 / total_score / 错在哪个分项 / 初判原因）
## 5. 稳定性（3 次、每对 range%、P50/P90/max、verdict 一致率、分项波动）
## 6. 证据审计（虚引率、覆盖缺口、1 条真实证据示例）
## 7. 复跑方式（≤15 行命令）
## 8. 已知局限与下一步
```

**禁止**：占位值（`TBD`、`0.00` 未跑就写）、只写平均值不写 max、把 `partial` 偷偷算成 match、跨 `rubric_version` 比较历史数字。

---

## 7. 发布前必须补的一步（人工抽检）

1. 从 20 条里抽 6 条（含 2 条对抗样本），由**非标注人**只看 `label_reason` 与引文，判断标注是否成立；
2. 记录抽检一致率；若 <100%，先修标注/规则再谈模型分数；
3. 报告首页写明「单标注员 + 抽检 N 条一致率 X%」。

---

## 8. 复跑（15 行以内）

```bash
cd jobfit
# 1) 起后端（另一终端）  uvicorn app.main:app --port 8000
# 2) 导入 JD 与简历（脚本内部批量 POST /jds 与 /resumes）
python eval/run_eval.py \
  --annotations eval/annotations.jsonl \
  --jds         eval/jds.jsonl \
  --resumes     eval/resumes.json \
  --runs        3 \
  --base-url    http://127.0.0.1:8000/api/v1 \
  --fixtures    eval/fixtures \
  --out         eval/report.md \
  --metrics-out eval/metrics.json
# 3) 无网络/无 key 时加 --replay-fixtures，用已缓存结果复算（结论一致）
# 4) 二次执行结果应完全一致（fixtures 命中 → 不重新调模型）
```

---

## 9. 版本与变更

| 版本 | 日期 | 变更 |
|---|---|---|
| `eval-v1.0.0` | 2026-12-08 | 首版：20 条标注（10/10）、二值化口径（partial→负例）、Wilson CI、每对总分波动 <5%、虚引率 = 0 |

改口径必须同时改：本文 §1/§3 → `metrics.json` 结构 → `eval/report.md` 模板 → 升 `eval-vX.Y.Z`；历史报告保留原版本号，禁止混比。

---

## 10. 已知局限（写进报告，不藏）

1. **样本量 20**：Wilson 区间 ±0.18，只能证明「方向对不对」，不足以下「模型好坏」的强结论。
2. **JD 为节选**：技能/关键词抽取的候选集会比完整 JD 少，绝对分会偏低；但同一条 JD 的所有重跑都用同一份节选，**准确率与稳定性的比较仍然有效**。
3. **简历画像合成**：`r2`–`r6` 不是真实投递者，覆盖率不代表真实人群分布。
4. **单标注员**：见 §7，抽检前对外只能说「内部评测」。
5. **rubric 权重是拍的**：0.35/0.25/0.15/0.20/0.05 是先验设定，没有用数据调过；调权重必须重新标注 + 全量重跑。
