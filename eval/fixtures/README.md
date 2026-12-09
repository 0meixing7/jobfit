# fixtures/ — 缓存打分的回放目录（`eval/run_eval.py --replay-fixtures`）

当前为空：本会话无法执行 shell / 没有模型 key，**尚未产生任何真实模型输出**，所以这里没有缓存文件。

## 目录结构（脚本约定）

```
eval/fixtures/
  a01/
    run_1.json      # 第 1 次打分（POST /matches 的响应，原样存）
    run_2.json      # 第 2 次（POST /matches/{id}/rerun）
    run_3.json
  a02/
    ...
  a20/
    run_3.json
```

每个 `run_<i>.json` 是 `docs/contracts.md` §3.10 的响应结构里评测需要的字段：

```json
{
  "pair_id": "a01",
  "jd_id": "jd01",
  "resume_id": "r1",
  "run_index": 1,
  "input_hash": "sha256:...",
  "total_score": 83.3,
  "verdict": "match",
  "subscores": {
    "skills":            {"weight": 0.35, "score": 66.7, "raw": {}},
    "experience":        {"weight": 0.25, "score": 100.0, "raw": {}},
    "keywords":          {"weight": 0.15, "score": 66.7, "raw": {}},
    "hard_requirements": {"weight": 0.20, "score": 100.0, "raw": {"pass": 0, "unknown": 0, "fail": 0, "total": 0}},
    "bonus":             {"weight": 0.05, "score": 100.0, "raw": {"hits": 0, "total_bonus_items": 0}}
  },
  "evidence": [
    {"id": "ev_01", "dimension": "skills", "claim": "...",
     "jd_quote": "（JD raw_text 的逐字子串）", "resume_quote": "（简历 raw_text 的逐字子串）",
     "verified": true}
  ]
}
```

## 怎么产生

```bash
# 跑真实后端并顺手落盘缓存（之后无网/无 key 也能复算同一批结果）
python eval/run_eval.py --live --base-url http://127.0.0.1:8000/api/v1 --runs 3 --write-fixtures
# 回放
python eval/run_eval.py --offline --replay-fixtures
```

脚本不会自己造数：`--replay-fixtures` 发现缺文件会以退出码 2 报错并列出缺哪个文件。
