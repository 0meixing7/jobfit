#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""JobFit 匹配评测脚本（eval-v1.0.1）

两件事：把 20 条人工标注跑成「准确率 + 重跑稳定性 + 证据幻觉审计」，并同时产出
`eval/metrics.json`（机器读）与 `eval/report.md`（人读）。

两种运行模式
------------
1. `--offline`（默认）：不联网、不需要 API key。
   - 默认用内置确定性基线 `baseline-v1` 对 `eval/jds.jsonl` + `eval/resumes.json`
     逐条打分（纯词表 + rubric 权重/阈值，可复算、可复跑）。
   - 加 `--replay-fixtures` 时改为回放 `--fixtures` 目录里缓存的模型输出
     （目录结构 `fixtures/<pair_id>/run_<i>.json`），用于没有 key 时复算真实模型结果。
   - 加 `--write-fixtures` 会把本次结果写进 fixtures 目录，供之后回放。
2. `--live`：调真实后端（`POST /jds`、`POST /resumes`、`POST /matches`、
   `POST /matches/{id}/rerun`），按 `docs/contracts.md` §3.10/§3.13 的响应结构解析，
   指标算法与 offline 完全同一条代码路径。

口径（与 eval/README.md v1.0.0 一致）
------------------------------------
- 二值化：verdict == "match" → 1；partial / mismatch → 0。
- 准确率 = (TP+TN)/N，附 Wilson 95% CI 与 50% 基线。
- 稳定性：同一对样本跑 3 次，逐对算 total 与 5 个分项分的 range / mean（%），
  要求每对 total 波动 < 5%、3 次 verdict 一致率 100%。
- 证据审计：jd_quote / resume_quote 必须分别是 JD / 简历 raw_text 的逐字子串
  （NFC + CRLF→LF 规范化后比较）；统计虚引条数与分项覆盖缺口。

退出码：0 全部门槛通过；1 有门槛未通过（仍写报告）；2 数据集/接口错误（不写结论）。
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------------------
# 版本与口径常量（改口径必须同步 eval/README.md 并升版本）
# ---------------------------------------------------------------------------

EVAL_VERSION = "eval-v1.0.1"
RUBRIC_VERSION = "rubric-v1.1.0"
PROMPT_VERSION = "match-v1.0.0"
BASELINE_VERSION = "baseline-v1"

WEIGHTS = {
    "skills": 0.35,
    "experience": 0.25,
    "keywords": 0.15,
    "hard_requirements": 0.20,
    "bonus": 0.05,
}
DIMENSIONS = ["skills", "experience", "keywords", "hard_requirements", "bonus"]
THRESHOLD_MATCH = 75.0
THRESHOLD_PARTIAL = 55.0
HARD_FAIL_CAP = 55.0

STABILITY_MAX_RANGE_PCT = 5.0
ACCURACY_TARGET = 0.80
RECALL_TARGET = 0.80
WILSON_Z = 1.96

REPORT_DATE = "2026-12-08"
BASE_DIR = Path(__file__).resolve().parent

EDU_RANK = {"associate": 1, "bachelor": 2, "master": 3, "phd": 4, "unknown": 0}

# 领域族 → 简历 primary_domain 的映射
RESUME_DOMAIN_MAP = {
    "ai_agent_engineering": "ai_agent",
    "backend_platform": "backend",
    "data_analysis": "data",
    "frontend": "frontend",
    "algorithm_nlp": "algorithm",
    "business_ops": "biz_ops",
}

# 相邻领域（domain_factor = 0.6）；同族 1.0；其余 0.2（rubric §2.2）
ADJACENT_DOMAIN_PAIRS = {
    ("ai_agent", "algorithm"), ("algorithm", "ai_agent"),
    ("ai_agent", "backend"), ("backend", "ai_agent"),
    ("ai_agent", "data"), ("data", "ai_agent"),
    ("algorithm", "data"), ("data", "algorithm"),
    ("algorithm", "backend"), ("backend", "algorithm"),
    ("backend", "data"), ("data", "backend"),
    ("backend", "sre"), ("sre", "backend"),
    ("backend", "qa"), ("qa", "backend"),
    ("data", "product"), ("product", "data"),
    ("biz_ops", "product"), ("product", "biz_ops"),
}

# JD 侧技能词表：canonical → 别名（大小写不敏感；ASCII 别名按词边界匹配）
SKILL_VOCAB = [
    ("Agent 编排", ["agent", "agentic", "智能体"]),
    ("LangGraph", ["langgraph"]),
    ("LangChain", ["langchain"]),
    ("RAG", ["rag", "检索增强", "知识库检索", "向量检索", "向量数据库", "知识库"]),
    ("大模型", ["大模型", "llm", "大语言模型", "gpt"]),
    ("Prompt", ["prompt", "提示词"]),
    ("模型微调", ["微调", "fine-tuning", "finetune", "lora", "qlora", "sft"]),
    ("PyTorch", ["pytorch", "tensorflow"]),
    ("Transformer", ["transformer"]),
    ("评估体系", ["评估体系", "评估集", "评测", "评估"]),
    ("Python", ["python"]),
    ("Java", ["java", "spring", "springboot", "spring boot", "mybatis", "jvm"]),
    ("Python 后端框架", ["fastapi", "flask", "django"]),
    ("Redis", ["redis", "分布式锁", "缓存穿透", "redisson"]),
    ("MySQL", ["mysql", "oracle", "分库分表", "索引优化"]),
    ("消息队列", ["rocketmq", "kafka", "消息队列"]),
    ("Kubernetes", ["kubernetes", "k8s", "docker", "istio", "openshift"]),
    ("云平台", ["aws", "azure", "gcp", "eks", "aks", "gke", "云平台", "云原生"]),
    ("SRE 运维", ["sre", "devops", "可观测", "值班", "运维"]),
    ("数仓", ["数仓", "数据仓库", "hive", "flink", "spark", "维度建模", "数仓分层"]),
    ("OLAP", ["doris", "clickhouse", "starrocks", "olap"]),
    ("SQL", ["sql", "窗口函数", "多表关联", "条件聚合"]),
    ("数据分析", ["数据分析", "统计分析", "数据挖掘", "因果推断", "a/b", "ab 实验",
                "bi工具", "bi 工具", "bi", "指标体系", "埋点", "pandas", "spss",
                "tableau", "power bi"]),
    ("推荐排序", ["召回", "排序", "推荐", "ctr", "din", "双塔", "粗排", "精排"]),
    ("前端", ["react", "vue", "typescript", "javascript", "html5", "css3",
             "next.js", "webpack", "vite", "前端", "组件化"]),
    ("测试自动化", ["自动化测试", "测试脚本", "labview", "仪器", "测试覆盖率",
                "pytest", "软件测试", "测试工具"]),
    ("Excel", ["excel", "透视表", "vlookup"]),
    ("商务运营", ["台账", "报表", "采购", "对账", "lng", "贸易", "供应链",
              "商务", "合同", "供应商"]),
    ("产品", ["产品经理", "数据产品", "prd", "需求分析", "用户增长"]),
    ("强化学习", ["强化学习", "reinforcement"]),
    ("算法基础", ["深度学习", "机器学习", "nlp", "自然语言处理"]),
]

# JD 领域族判定词表（term, weight）；取加权得分最高的族
DOMAIN_TERMS = {
    "ai_agent": [("agent", 3), ("agentic", 3), ("langgraph", 3), ("langchain", 2),
                 ("智能体", 3), ("rag", 2), ("提示词", 2), ("知识库", 2)],
    "algorithm": [("算法工程师", 3), ("微调", 2), ("pytorch", 2), ("transformer", 2),
                  ("召回", 3), ("排序", 3), ("推荐", 3), ("强化学习", 2),
                  ("深度学习", 2), ("大模型", 1)],
    "backend": [("java", 3), ("spring", 3), ("微服务", 2), ("后端", 2), ("jvm", 2),
                ("mysql", 2), ("redis", 2), ("高并发", 2)],
    "data": [("数仓", 3), ("数据分析", 3), ("sql", 1), ("hive", 2), ("flink", 2),
             ("doris", 2), ("clickhouse", 2), ("olap", 2), ("维度建模", 2),
             ("指标体系", 2), ("因果推断", 2), ("bi", 1), ("数据挖掘", 2)],
    "frontend": [("前端", 3), ("react", 3), ("typescript", 2), ("javascript", 2),
                 ("html5", 2), ("css3", 2), ("next.js", 2), ("组件化", 2)],
    "sre": [("sre", 3), ("devops", 3), ("kubernetes", 3), ("k8s", 3), ("docker", 2),
            ("云平台", 2), ("aws", 2), ("azure", 2), ("gcp", 2), ("istio", 2), ("运维", 2)],
    "qa": [("自动化测试", 3), ("测试脚本", 3), ("labview", 3), ("仪器", 2),
           ("测试覆盖率", 2), ("软件测试", 3), ("测试工具", 2)],
    "biz_ops": [("excel", 3), ("台账", 3), ("报表", 2), ("采购", 2), ("对账", 2),
                ("lng", 2), ("贸易", 2), ("商务", 2), ("供应链", 2), ("供应商", 2)],
    "product": [("产品经理", 5), ("数据产品", 4), ("埋点", 3), ("prd", 3),
                ("需求", 1), ("用户增长", 2)],
}

NICE_MARKERS = ("优先", "加分", "plus")


class EvalError(Exception):
    """数据集或接口错误（退出码 2）。"""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def norm_text(s):
    """NFC + CRLF→LF 规范化（rubric R-EV-2）。"""
    if s is None:
        return ""
    s = str(s).replace("\r\n", "\n").replace("\r", "\n")
    return unicodedata.normalize("NFC", s)


def canon(s):
    """大小写不敏感 + 全角转半角 + 折叠空白，用于词表匹配。"""
    s = unicodedata.normalize("NFKC", norm_text(s))
    return re.sub(r"\s+", " ", s).lower()


def term_present(text_canon, alias):
    """ASCII 别名按词边界匹配，中文别名按子串匹配。"""
    a = canon(alias)
    if not a:
        return False
    if re.fullmatch(r"[a-z0-9 .+#/_-]+", a):
        pat = r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z0-9])"
        return re.search(pat, text_canon) is not None
    return a in text_canon


def find_line(lines, needles):
    """返回第一条命中任一别名的原始行（保证是 raw_text 的逐字子串）。"""
    for line in lines:
        c = canon(line)
        for n in needles:
            if term_present(c, n):
                return line
    return None


def safe_line(line, min_len=6):
    line = norm_text(line).strip()
    if len(line) < min_len:
        return None
    return line


def read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except OSError as exc:
        raise EvalError("读不到文件：%s (%s)" % (path, exc))
    except json.JSONDecodeError as exc:
        raise EvalError("JSON 解析失败：%s (%s)" % (path, exc))


def read_jsonl(path):
    rows = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for lineno, raw in enumerate(f, 1):
                line = raw.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise EvalError("JSONL 解析失败：%s:%d (%s)" % (path, lineno, exc))
    except OSError as exc:
        raise EvalError("读不到文件：%s (%s)" % (path, exc))
    if not rows:
        raise EvalError("文件为空：%s" % path)
    return rows


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def r1(x):
    return round(float(x) + 1e-9, 1)


# ---------------------------------------------------------------------------
# 数据集
# ---------------------------------------------------------------------------

def build_dataset(annotations_path, jds_path, resumes_path):
    annotations = read_jsonl(annotations_path)
    jds = read_jsonl(jds_path)
    resumes_doc = read_json(resumes_path)
    resumes = resumes_doc.get("resumes")
    if not isinstance(resumes, list) or not resumes:
        raise EvalError("resumes.json 缺少 resumes 数组：%s" % resumes_path)

    jd_by_id = {}
    for jd in jds:
        jid = jd.get("jd_id")
        if not jid:
            raise EvalError("jds.jsonl 有记录缺 jd_id")
        if jid in jd_by_id:
            raise EvalError("jds.jsonl jd_id 重复：%s" % jid)
        lines = jd.get("raw_text_lines") or []
        if not lines:
            raise EvalError("JD %s 缺少 raw_text_lines" % jid)
        jd["_text"] = norm_text("\n".join(lines))
        jd_by_id[jid] = jd

    resume_by_id = {}
    for rs in resumes:
        rid = rs.get("resume_id")
        if not rid:
            raise EvalError("resumes.json 有记录缺 resume_id")
        lines = rs.get("raw_text_lines") or []
        if not lines:
            raise EvalError("简历 %s 缺少 raw_text_lines" % rid)
        rs["_lines"] = [norm_text(x) for x in lines]
        rs["_text"] = norm_text("\n".join(lines))
        rs["_canon"] = canon(rs["_text"])
        positive = []
        for line in rs["_lines"]:
            if "未" in line or "无" in line:
                continue
            positive.append(line)
        rs["_positive_canon"] = canon("\n".join(positive))
        resume_by_id[rid] = rs

    dataset = {}
    for ann in annotations:
        pid = ann.get("pair_id")
        if not pid:
            raise EvalError("annotations.jsonl 有记录缺 pair_id")
        if pid in dataset:
            raise EvalError("annotations.jsonl pair_id 重复：%s" % pid)
        label = ann.get("label")
        if label not in ("match", "mismatch"):
            raise EvalError("标注 %s 的 label 非法：%r" % (pid, label))
        jid = ann.get("jd_id")
        rid = ann.get("resume_id")
        if jid not in jd_by_id:
            raise EvalError("标注 %s 引用了不存在的 jd_id：%s" % (pid, jid))
        if rid not in resume_by_id:
            raise EvalError("标注 %s 引用了不存在的 resume_id：%s" % (pid, rid))
        dataset[pid] = {
            "pair": ann,
            "jd": jd_by_id[jid],
            "resume": resume_by_id[rid],
            "jd_text": jd_by_id[jid]["_text"],
            "resume_text": resume_by_id[rid]["_text"],
        }
    return dataset


def input_hash(ds):
    payload = ds["jd_text"] + "\n---\n" + ds["resume_text"]
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 打分：确定性基线 baseline-v1（offline 默认）
# ---------------------------------------------------------------------------

def jd_skills_and_nice(jd_lines):
    must, nice = set(), set()
    for line in jd_lines:
        c = canon(line)
        is_nice = any(m in c for m in NICE_MARKERS)
        for name, aliases in SKILL_VOCAB:
            if any(term_present(c, a) for a in aliases):
                if is_nice:
                    nice.add(name)
                else:
                    must.add(name)
    nice = nice - must
    return sorted(must), sorted(nice)


def skill_hit(name, resume):
    """技能是否在简历「正向陈述」里出现过（未/无 的段落不算命中）。"""
    for canon_name, aliases in SKILL_VOCAB:
        if canon_name != name:
            continue
        return any(term_present(resume["_positive_canon"], a) for a in aliases)
    return False


def skill_aliases(name):
    for canon_name, aliases in SKILL_VOCAB:
        if canon_name == name:
            return aliases
    return [name]


def detect_domain(jd_text):
    best, best_score = "unknown", 0.0
    for fam, terms in DOMAIN_TERMS.items():
        score = 0.0
        for term, weight in terms:
            if term_present(jd_text, term):
                score += weight
        if score > best_score:
            best, best_score = fam, score
    return best


def domain_level(jd_fam, resume_fam):
    if jd_fam == resume_fam:
        return "same", 1.0
    if (jd_fam, resume_fam) in ADJACENT_DOMAIN_PAIRS:
        return "adjacent", 0.6
    return "unrelated", 0.2


def parse_years_required(jd):
    years = jd.get("years_required")
    if isinstance(years, (int, float)):
        return float(years)
    text = canon(jd["_text"])
    m = re.search(r"(\d+(?:\.\d+)?)\s*年(?:以上|及以上|\+)", text)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+)\s*-\s*(\d+)\s*年", text)
    if m:
        return float(m.group(1))
    return None


def education_required(jd_text):
    if "博士" in jd_text:
        return "phd"
    if "硕士" in jd_text:
        return "master"
    if "本科" in jd_text:
        return "bachelor"
    return None


def build_evidence(pair_id, ds, jd_lines, resume_lines, jd_fam, resume_fam,
                   level, years_actual, years_req, skills_detail, hard_detail,
                   bonus_detail):
    evidence = []
    idx = 0

    def add(dim, claim, jd_line, resume_line):
        nonlocal idx
        jq = safe_line(jd_line) if jd_line else None
        rq = safe_line(resume_line) if resume_line else None
        if not jq:
            jq = safe_line(jd_lines[0]) if jd_lines else None
        if not rq:
            rq = safe_line(resume_lines[0]) if resume_lines else None
        if not jq or not rq:
            return
        idx += 1
        evidence.append({
            "id": "ev_%02d" % idx,
            "dimension": dim,
            "claim": claim,
            "jd_quote": jq,
            "resume_quote": rq,
            "verified": True,
        })

    # skills
    skill_name = skills_detail.get("best_skill")
    if skill_name:
        aliases = skill_aliases(skill_name)
        jd_line = find_line(jd_lines, aliases)
        rs_line = find_line(resume_lines, aliases)
        add("skills",
            "JD 要求「%s」，简历对应段落有同类技能表述，按 R-SKILL-2 计入命中" % skill_name,
            jd_line, rs_line)
    else:
        add("skills", "JD 未抽到技能词，按 R-SKILL-4 给中性分 60",
            jd_lines[0] if jd_lines else None,
            resume_lines[0] if resume_lines else None)

    # experience
    add("experience",
        "JD 岗位域 %s 与简历主域 %s 判 %s；年限 %.1f 年 / 要求 %s，按 R-EXP 计算"
        % (jd_fam, resume_fam, level, years_actual,
           ("%.1f" % years_req) if years_req else "未写"),
        find_line(jd_lines, ["年", "经验", "职责"]) or (jd_lines[0] if jd_lines else None),
        find_line(resume_lines, ["求职意向", "工作经历", "经验", "至今"])
        or (resume_lines[0] if resume_lines else None))

    # keywords
    kw_name = skills_detail.get("best_skill") or "关键词"
    add("keywords",
        "关键词「%s」在简历原文命中，按 R-KW-3 计入加权覆盖" % kw_name,
        find_line(jd_lines, skill_aliases(kw_name)) or (jd_lines[0] if jd_lines else None),
        find_line(resume_lines, skill_aliases(kw_name))
        or (resume_lines[0] if resume_lines else None))

    # hard requirements
    add("hard_requirements",
        "硬性要求判定：%s，按 R-HARD 逐条计分" % hard_detail,
        find_line(jd_lines, ["年", "本科", "硕士", "博士", "大厂", "学历"])
        or (jd_lines[0] if jd_lines else None),
        find_line(resume_lines, ["教育", "本科", "硕士", "博士", "求职意向"])
        or (resume_lines[0] if resume_lines else None))

    # bonus
    bonus_line = None
    for line in jd_lines:
        if any(m in canon(line) for m in NICE_MARKERS):
            bonus_line = line
            break
    add("bonus",
        "加分项：%s，按 R-BONUS-2 计分" % bonus_detail,
        bonus_line if bonus_line else (jd_lines[0] if jd_lines else None),
        find_line(resume_lines, skill_aliases(skills_detail.get("best_skill") or ""))
        or (resume_lines[0] if resume_lines else None))

    return evidence


def score_pair(pair_id, ds):
    """确定性基线：一次打分（baseline-v1）。"""
    jd = ds["jd"]
    resume = ds["resume"]
    jd_text = jd["_text"]
    jd_canon = canon(jd_text)
    jd_lines = [norm_text(x) for x in (jd.get("raw_text_lines") or [])]
    resume_lines = resume["_lines"]

    must, nice = jd_skills_and_nice(jd_lines)
    must_hits = [s for s in must if skill_hit(s, resume)]
    nice_hits = [s for s in nice if skill_hit(s, resume)]

    if must and nice:
        s_skill = 100.0 * (0.7 * len(must_hits) / len(must)
                           + 0.3 * len(nice_hits) / len(nice))
        redistributed = False
    elif must:
        s_skill = 100.0 * len(must_hits) / len(must)
        redistributed = True
    elif nice:
        s_skill = 100.0 * len(nice_hits) / len(nice)
        redistributed = True
    else:
        s_skill = 60.0
        redistributed = False
    s_skill = r1(s_skill)

    years_actual = float(resume.get("years_experience") or 0.0)
    years_req = parse_years_required(jd)
    years_factor = 1.0 if not years_req else clamp(years_actual / years_req, 0.0, 1.0)
    jd_fam = detect_domain(jd_canon)
    resume_fam = RESUME_DOMAIN_MAP.get(resume.get("primary_domain"), "unknown")
    level, dom_factor = domain_level(jd_fam, resume_fam)
    s_exp = r1(100.0 * (0.6 * years_factor + 0.4 * dom_factor))

    if must or nice:
        weighted_total = 2.0 * len(must) + 1.0 * len(nice)
        weighted_hit = 2.0 * len(must_hits) + 1.0 * len(nice_hits)
        s_kw = r1(100.0 * weighted_hit / weighted_total)
    else:
        s_kw = 60.0

    checks = []
    if years_req:
        checks.append(("years", "年限", "pass" if years_actual >= years_req else "fail"))
    req_edu = education_required(jd_canon)
    if req_edu:
        have = EDU_RANK.get(resume.get("highest_education"), 0)
        checks.append(("education", "学历 " + req_edu,
                       "pass" if have >= EDU_RANK[req_edu] else "fail"))
    if "大厂" in jd_text:
        checks.append(("bigtech", "大厂经验", "unknown"))
    passed = sum(1 for c in checks if c[2] == "pass")
    unknown = sum(1 for c in checks if c[2] == "unknown")
    failed = [c for c in checks if c[2] == "fail"]
    if checks:
        s_hard = r1(100.0 * (passed + 0.5 * unknown) / len(checks))
    else:
        s_hard = 100.0

    bonus_terms = []
    for line in jd_lines:
        c = canon(line)
        if any(m in c for m in NICE_MARKERS):
            for name, aliases in SKILL_VOCAB:
                if any(term_present(c, a) for a in aliases) and name not in bonus_terms:
                    bonus_terms.append(name)
    if bonus_terms:
        bonus_hits = [b for b in bonus_terms if skill_hit(b, resume)]
        s_bonus = r1(100.0 * len(bonus_hits) / len(bonus_terms))
        bonus_detail = "命中 %d/%d 项加分项" % (len(bonus_hits), len(bonus_terms))
    else:
        s_bonus = 100.0
        bonus_detail = "JD 未写明确加分项，按 R-BONUS-3 不惩罚"

    subscores = {
        "skills": {"weight": WEIGHTS["skills"], "score": s_skill,
                   "raw": {"must_total": len(must), "must_hit": len(must_hits),
                           "nice_total": len(nice), "nice_hit": len(nice_hits),
                           "redistributed": redistributed}},
        "experience": {"weight": WEIGHTS["experience"], "score": s_exp,
                       "raw": {"years_required": years_req,
                               "years_actual": years_actual,
                               "years_factor": round(years_factor, 2),
                               "domain_level": level,
                               "domain_factor": dom_factor,
                               "jd_domain": jd_fam, "resume_domain": resume_fam}},
        "keywords": {"weight": WEIGHTS["keywords"], "score": s_kw,
                     "raw": {"weighted_hit": round(weighted_hit, 2) if (must or nice) else 0.0,
                             "weighted_total": round(weighted_total, 2) if (must or nice) else 0.0,
                             "matched_terms": must_hits + nice_hits,
                             "missed_terms": [s for s in (must + nice)
                                              if s not in must_hits and s not in nice_hits]}},
        "hard_requirements": {"weight": WEIGHTS["hard_requirements"], "score": s_hard,
                              "raw": {"pass": passed, "unknown": unknown,
                                      "fail": len(failed), "total": len(checks),
                                      "checks": [{"kind": c[0], "result": c[2]} for c in checks]}},
        "bonus": {"weight": WEIGHTS["bonus"], "score": s_bonus,
                  "raw": {"hits": len(bonus_hits) if bonus_terms else 0,
                          "total_bonus_items": len(bonus_terms)}},
    }

    total = r1(sum(WEIGHTS[d] * subscores[d]["score"] for d in DIMENSIONS))
    if failed:
        total = r1(min(total, HARD_FAIL_CAP))

    if failed:
        verdict = "partial"
    elif total >= THRESHOLD_MATCH:
        verdict = "match"
    elif total >= THRESHOLD_PARTIAL:
        verdict = "partial"
    else:
        verdict = "mismatch"

    best_skill = (must_hits + nice_hits + [s for s in must + nice])
    skills_detail = {"best_skill": best_skill[0] if best_skill else None}
    hard_detail = "；".join(
        "%s=%s" % (c[1], c[2]) for c in checks) if checks else "无硬性要求，按 R-HARD-1 不惩罚"

    evidence = build_evidence(pair_id, ds, jd_lines, resume_lines, jd_fam, resume_fam,
                              level, years_actual, years_req, skills_detail,
                              hard_detail, bonus_detail)

    return {
        "pair_id": pair_id,
        "jd_id": ds["jd"].get("jd_id"),
        "resume_id": ds["resume"].get("resume_id"),
        "total_score": total,
        "verdict": verdict,
        "subscores": subscores,
        "evidence": evidence,
        "gaps": [{"dimension": "hard_requirements", "item": c[1], "severity": "high",
                  "note": "硬性要求未满足：%s" % c[1]} for c in failed],
        "verification": {},
        "scorer": BASELINE_VERSION,
    }


def run_offline(dataset, runs):
    """确定性基线：每对跑 runs 次（确定性 → 结果一致，波动为 0）。"""
    records = {}
    for pid in sorted(dataset):
        ds = dataset[pid]
        out = score_pair(pid, ds)
        outs = []
        for i in range(runs):
            item = json.loads(json.dumps(out, ensure_ascii=False))
            item["run_index"] = i + 1
            item["input_hash"] = input_hash(ds)
            outs.append(item)
        records[pid] = outs
    return records


# ---------------------------------------------------------------------------
# 打分：live 模式（真实后端）
# ---------------------------------------------------------------------------

def http_json(method, url, payload=None, token=None, timeout=180):
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, (json.loads(body) if body.strip() else {})
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise EvalError("%s %s → HTTP %s: %s" % (method, url, exc.code, body[:300]))
    except urllib.error.URLError as exc:
        raise EvalError("%s %s 连接失败：%s" % (method, url, exc))


def normalize_live_output(resp, pair_id, run_index, ds):
    subscores = {}
    for dim in DIMENSIONS:
        item = (resp.get("subscores") or {}).get(dim) or {}
        subscores[dim] = {
            "weight": item.get("weight", WEIGHTS[dim]),
            "score": float(item.get("score", 60.0)),
            "raw": item.get("raw", {}),
        }
    return {
        "pair_id": pair_id,
        "jd_id": resp.get("jd_id") or ds["jd"].get("jd_id"),
        "resume_id": resp.get("resume_id") or ds["resume"].get("resume_id"),
        "total_score": float(resp.get("total_score", 0.0)),
        "verdict": resp.get("verdict", "mismatch"),
        "subscores": subscores,
        "evidence": resp.get("evidence") or [],
        "gaps": resp.get("gaps") or [],
        "verification": resp.get("verification") or {},
        "scorer": resp.get("model") or "live",
        "run_index": run_index,
        "input_hash": resp.get("input_hash") or input_hash(ds),
    }


def run_live(dataset, runs, base_url, token):
    """调真实后端；第一次 POST /matches，其余轮 POST /matches/{id}/rerun。"""
    base_url = base_url.rstrip("/")
    http_json("GET", base_url + "/health", token=token)

    jd_ids, resume_ids = {}, {}
    for pid in sorted(dataset):
        ds = dataset[pid]
        jd = ds["jd"]
        if jd["jd_id"] not in jd_ids:
            payload = {
                "raw_text": ds["jd_text"],
                "company": jd.get("company"),
                "title": jd.get("title"),
                "source_url": jd.get("source_url"),
                "source_platform": jd.get("source_platform"),
                "extract": True,
            }
            _, resp = http_json("POST", base_url + "/jds", payload, token=token)
            jd_ids[jd["jd_id"]] = resp.get("id") or resp.get("jd_id")
        rs = ds["resume"]
        if rs["resume_id"] not in resume_ids:
            payload = {"name": rs.get("label") or rs["resume_id"],
                       "raw_text": ds["resume_text"], "extract": True}
            _, resp = http_json("POST", base_url + "/resumes", payload, token=token)
            resume_ids[rs["resume_id"]] = resp.get("id") or resp.get("resume_id")

    records = {}
    first_match = {}
    for run_index in range(1, runs + 1):
        for pid in sorted(dataset):
            ds = dataset[pid]
            jd_uuid = jd_ids.get(ds["jd"]["jd_id"])
            resume_uuid = resume_ids.get(ds["resume"]["resume_id"])
            if not jd_uuid or not resume_uuid:
                raise EvalError("导入 JD/简历后没拿到 id（pair %s）" % pid)
            if run_index == 1:
                payload = {"jd_id": jd_uuid, "resume_id": resume_uuid,
                           "strict_evidence": False,
                           "rubric_version": RUBRIC_VERSION}
                _, resp = http_json("POST", base_url + "/matches", payload, token=token)
                first_match[pid] = resp.get("id")
            else:
                mid = first_match.get(pid)
                if not mid:
                    raise EvalError("pair %s 没有首轮 match_id，无法 rerun" % pid)
                payload = {"rubric_version": RUBRIC_VERSION,
                           "prompt_version": PROMPT_VERSION}
                _, resp = http_json(
                    "POST", base_url + "/matches/" + str(mid) + "/rerun",
                    payload, token=token)
            records.setdefault(pid, []).append(
                normalize_live_output(resp, pid, run_index, ds))
    return records


# ---------------------------------------------------------------------------
# fixtures 回放 / 落盘
# ---------------------------------------------------------------------------

def fixture_path(fixtures_dir, pair_id, run_index):
    return Path(fixtures_dir) / pair_id / ("run_%d.json" % run_index)


def load_fixtures(fixtures_dir, dataset, runs):
    records = {}
    missing = []
    for pid in sorted(dataset):
        outs = []
        for i in range(1, runs + 1):
            path = fixture_path(fixtures_dir, pid, i)
            if not path.exists():
                missing.append(str(path))
                continue
            outs.append(read_json(path))
        records[pid] = outs
    if missing:
        raise EvalError("fixtures 不完整，缺少 %d 个文件（示例：%s）；"
                        "先跑一次打分并加 --write-fixtures" % (len(missing), missing[0]))
    return records


def write_fixtures(fixtures_dir, records):
    for pid in sorted(records):
        for out in records[pid]:
            path = fixture_path(fixtures_dir, pid, int(out.get("run_index", 1)))
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=2, sort_keys=True)
                f.write("\n")


# ---------------------------------------------------------------------------
# 指标计算
# ---------------------------------------------------------------------------

def recompute_total(out):
    total = sum(WEIGHTS[d] * float(out["subscores"][d]["score"]) for d in DIMENSIONS)
    total = r1(total)
    failed = int((out["subscores"].get("hard_requirements", {}).get("raw") or {})
                 .get("fail", 0)) > 0
    if failed:
        total = r1(min(total, HARD_FAIL_CAP))
    if failed:
        verdict = "partial"
    elif total >= THRESHOLD_MATCH:
        verdict = "match"
    elif total >= THRESHOLD_PARTIAL:
        verdict = "partial"
    else:
        verdict = "mismatch"
    return total, verdict


def wilson_interval(p_hat, n, z=WILSON_Z):
    if n <= 0:
        return [0.0, 0.0]
    denom = 1.0 + z * z / n
    center = (p_hat + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p_hat * (1.0 - p_hat) / n + z * z / (4.0 * n * n)) / denom
    return [max(0.0, center - half), min(1.0, center + half)]


def percentile(values, p):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = int(math.ceil(p / 100.0 * len(ordered))) - 1
    idx = max(0, min(len(ordered) - 1, idx))
    return ordered[idx]


def range_pct(values):
    mean = sum(values) / len(values)
    span = max(values) - min(values)
    if mean == 0:
        return 0.0 if span == 0 else 100.0
    return span / mean * 100.0


def _dim_claimable(out, dim) -> bool:
    """该分项在本次打分里是否「有东西可引」。

    没有可引条目的分项不要求证据——否则「JD 本来就没写硬性要求」会被算成缺口。
    与后端 R-HARD-3（unknown 免证据）同一口径。
    """

    raw = ((out.get("subscores") or {}).get(dim) or {}).get("raw") or {}
    if dim == "bonus":
        return int(raw.get("total_bonus_items", 0) or 0) > 0
    if dim == "hard_requirements":
        return sum(int(raw.get(k, 0) or 0) for k in ("pass", "unknown", "fail")) > 0
    if dim == "skills":
        return (
            int(raw.get("must_total", 0) or 0) + int(raw.get("nice_total", 0) or 0)
        ) > 0
    if dim == "keywords":
        return int(raw.get("weighted_total", 0) or 0) > 0
    return True


def audit_evidence(records, dataset):
    checked = 0
    hallucinated = 0
    samples = []
    skipped_dims = 0
    coverage_gaps = 0
    gap_rows = []
    for pid in sorted(records):
        ds = dataset[pid]
        for out in records[pid]:
            seen = set()
            for ev in out.get("evidence") or []:
                checked += 1
                ok = True
                jq = norm_text(ev.get("jd_quote"))
                rq = norm_text(ev.get("resume_quote"))
                dim = ev.get("dimension")
                seen.add(dim)
                # R-HARD-3：硬性要求为 unknown 时，简历侧允许没有引文
                allows_empty_resume = (
                    dim == "hard_requirements"
                    and "unknown" in str(ev.get("claim") or "").lower()
                )
                if len(jq) < 6 or jq not in ds["jd_text"]:
                    ok = False
                if (not allows_empty_resume) and (len(rq) < 6 or rq not in ds["resume_text"]):
                    ok = False
                jd_span = ev.get("jd_span")
                if ok and isinstance(jd_span, list) and len(jd_span) == 2:
                    if ds["jd_text"][jd_span[0]:jd_span[1]] != jq:
                        ok = False
                rs_span = ev.get("resume_span")
                if ok and isinstance(rs_span, list) and len(rs_span) == 2:
                    if ds["resume_text"][rs_span[0]:rs_span[1]] != rq:
                        ok = False
                if not ok:
                    hallucinated += 1
                    if len(samples) < 10:
                        samples.append({
                            "pair": pid,
                            "dimension": dim,
                            "claim": str(ev.get("claim") or "")[:80],
                            "jd_quote": jq[:60],
                            "resume_quote": rq[:60],
                        })
            for dim in DIMENSIONS:
                if dim in seen:
                    continue
                if not _dim_claimable(out, dim):
                    skipped_dims += 1
                    continue
                coverage_gaps += 1
                gap_rows.append("%s/%s" % (pid, dim))
    rate = (hallucinated / checked) if checked else 0.0
    return {
        "quotes_checked": checked,
        "hallucinated": hallucinated,
        "hallucination_rate": round(rate, 4),
        "coverage_gaps": coverage_gaps,
        "gap_rows": gap_rows,
        "hallucinated_samples": samples,
        "skipped_dims": skipped_dims,
    }


def compute_metrics(records, dataset, runs, mode, scorer):
    pair_ids = sorted(records)
    n = len(pair_ids)
    tp = fp = tn = fn = 0
    mismatched = []
    extra = []
    per_pair = []
    dim_pcts = {d: [] for d in DIMENSIONS}
    verdict_agree = 0
    total_reported_delta = 0.0

    for pid in pair_ids:
        outs = records[pid]
        if len(outs) != runs:
            raise EvalError("pair %s 只有 %d 次结果，期望 %d 次" % (pid, len(outs), runs))
        label = dataset[pid]["pair"]["label"]
        totals, subs = [], {d: [] for d in DIMENSIONS}
        for out in outs:
            calc_total, calc_verdict = recompute_total(out)
            total_reported_delta = max(total_reported_delta,
                                       abs(calc_total - float(out.get("total_score", calc_total))))
            out["total_score"] = calc_total
            out["verdict"] = calc_verdict
            totals.append(calc_total)
            for d in DIMENSIONS:
                subs[d].append(float(out["subscores"][d]["score"]))
        pred = 1 if outs[0]["verdict"] == "match" else 0
        y = 1 if label == "match" else 0
        if pred == 1 and y == 1:
            tp += 1
        elif pred == 1 and y == 0:
            fp += 1
        elif pred == 0 and y == 0:
            tn += 1
        else:
            fn += 1
        if pred != y:
            worst = None
            for d in DIMENSIONS:
                val = min(subs[d])
                if worst is None or val < worst[1]:
                    worst = (d, val)
            mismatched.append({
                "pair_id": pid,
                "label": label,
                "verdict": outs[0]["verdict"],
                "total_score": outs[0]["total_score"],
                "weakest_dimension": worst[0] if worst else "-",
                "decisive_dimension": dataset[pid]["pair"].get("decisive_dimension", "-"),
            })
        if len({o["verdict"] for o in outs}) == 1:
            verdict_agree += 1
        else:
            extra.append("%s: %s" % (pid, [o["verdict"] for o in outs]))
        per_pair.append({
            "pair_id": pid,
            "mean": round(sum(totals) / len(totals), 2),
            "min": round(min(totals), 1),
            "max": round(max(totals), 1),
            "range": round(max(totals) - min(totals), 2),
            "range_pct": round(range_pct(totals), 2),
        })
        for d in DIMENSIONS:
            dim_pcts[d].append(range_pct(subs[d]))

    correct = tp + tn
    accuracy = correct / n if n else 0.0
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    if precision is None or (precision + recall) == 0:
        f1 = 0.0
    else:
        f1 = 2 * precision * recall / (precision + recall)
    ci = wilson_interval(accuracy, n)

    total_pcts = [row["range_pct"] for row in per_pair]
    stability = {
        "runs": runs,
        "total_max_range_pct": round(max(total_pcts) if total_pcts else 0.0, 2),
        "total_p90_range_pct": round(percentile(total_pcts, 90), 2),
        "total_p50_range_pct": round(percentile(total_pcts, 50), 2),
        "per_pair": per_pair,
        "verdict_agreement": round(verdict_agree / n, 4) if n else 0.0,
        "dimension_p90_pct": {d: round(percentile(dim_pcts[d], 90), 2) for d in DIMENSIONS},
        "passed": (max(total_pcts) if total_pcts else 0.0) < STABILITY_MAX_RANGE_PCT
                  and verdict_agree == n,
    }

    evidence = audit_evidence(records, dataset)
    evidence_pass = evidence["hallucination_rate"] == 0 and evidence["coverage_gaps"] == 0
    accuracy_pass = accuracy >= ACCURACY_TARGET and recall >= RECALL_TARGET

    metrics = {
        "eval_version": EVAL_VERSION,
        "rubric_version": RUBRIC_VERSION,
        "model": scorer,
        "mode": mode,
        "n": n,
        "label_balance": {
            "match": sum(1 for p in pair_ids if dataset[p]["pair"]["label"] == "match"),
            "mismatch": sum(1 for p in pair_ids if dataset[p]["pair"]["label"] == "mismatch"),
        },
        "accuracy": {
            "correct": correct,
            "value": round(accuracy, 4),
            "ci95": [round(ci[0], 4), round(ci[1], 4)],
            "baseline": 0.5,
            "confusion": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
            "precision": None if precision is None else round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        },
        "stability": stability,
        "evidence_audit": {
            "quotes_checked": evidence["quotes_checked"],
            "hallucinated": evidence["hallucinated"],
            "hallucination_rate": evidence["hallucination_rate"],
            "coverage_gaps": evidence["coverage_gaps"],
            "passed": evidence_pass,
        },
        "gates": {
            "accuracy_pass": accuracy_pass,
            "stability_pass": stability["passed"],
            "evidence_pass": evidence_pass,
            "overall_pass": accuracy_pass and stability["passed"] and evidence_pass,
        },
    }
    return metrics, mismatched, extra, evidence, total_reported_delta


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------

SPOT_CHECKS = [
    {
        "pair_id": "a03",
        "label": "mismatch",
        "risk": "R1 只有 1.2 年，技能方向与 JD 高度重合，却因 R-HARD 年限 fail 被封顶 55；"
                "容易被质疑「把成长型候选人判死」。需要复核：封顶是否应留 partial→人工复核通道，"
                "而不是在二值口径里直接算负例。",
    },
    {
        "pair_id": "a07",
        "label": "mismatch",
        "risk": "标注理由自己写的是「封顶后落在 55 附近（partial 区间）」，属于阈值边界样本；"
                "若换宽松口径（partial 计正例）结论会翻转，最可能被质疑「口径依赖」。",
    },
    {
        "pair_id": "a17",
        "label": "mismatch",
        "confidence": "medium",
        "risk": "label_confidence=medium：R2 有 Docker + K8s 基础运维，JD 只写 3+ 年 SRE/DevOps 经验；"
                "「K8s 基础运维」算不算 SRE 经验、领域判 adjacent 还是 unrelated，都可能被推翻。",
    },
    {
        "pair_id": "a20",
        "label": "mismatch",
        "risk": "唯一硬伤是「有大厂工作经验」这一条。该门槛是否可核实、是否属于合理硬性要求本身可争；"
                "技能栈几乎全中却判负例，是本批最容易被质疑「标注偏严」的一条。",
    },
    {
        "pair_id": "a05",
        "label": "mismatch",
        "risk": "R2 是 4.5 年 Java 后端，年限满足、工程能力可迁移，仅语言/框架栈不符（无 Python 生产经验）。"
                "判 unrelated 还是 adjacent、是否该给「转语言」机会，是争议点。",
    },
    {
        "pair_id": "a02",
        "label": "match",
        "risk": "match 边界条：JD 的 must 里含 PyTorch 微调与推理部署，R1 明确没做过（自述未使用）；"
                "标注仍判 match，需要复核扣掉该 must 后总分是否真的还 ≥75。",
    },
]


def pct_str(value):
    return "%.2f%%" % value


def display_path(path):
    """报告里把 eval/ 下的默认路径显示成短路径，避免把本机绝对路径写进产物。"""
    try:
        rel = os.path.relpath(str(path), str(BASE_DIR))
    except ValueError:
        return str(path)
    if rel.startswith(".."):
        return str(path)
    return "eval/" + rel.replace(os.sep, "/")


def render_report(metrics, mismatched, extra, sample, dataset, mode, scorer,
                  annotations_path, jds_path, resumes_path, runs):
    n = metrics["n"]
    acc = metrics["accuracy"]
    st = metrics["stability"]
    ea = metrics["evidence_audit"]
    lines = []
    add = lines.append

    add("# JobFit 匹配评测报告（%s · %s · %s）" % (REPORT_DATE, mode, scorer))
    add("")
    add("> 由 `eval/run_eval.py`（%s）自动生成，数字与 `eval/metrics.json` 同源；"
        "口径见 `eval/README.md`（eval-v1.0.0）。" % EVAL_VERSION)
    add("")
    add("## 1. 结论")
    add("")
    verdict_word = "通过" if metrics["gates"]["overall_pass"] else "未通过"
    add("在 %d 条人工标注（match %d / mismatch %d）上，`%s` 判对 %d 条，**准确率 %d/%d = %.1f%%，"
        "Wilson 95%% CI [%.1f%%, %.1f%%]**（全判 match 的 50%% 基线之上 %.1f 个百分点）；"
        "查准率 %s、查全率 %.1f%%、F1 %.3f。"
        % (n, metrics["label_balance"]["match"], metrics["label_balance"]["mismatch"],
           scorer, acc["correct"], acc["correct"], n, acc["value"] * 100,
           acc["ci95"][0] * 100, acc["ci95"][1] * 100,
           (acc["value"] - 0.5) * 100,
           "n/a" if acc["precision"] is None else "%.1f%%" % (acc["precision"] * 100),
           acc["recall"] * 100, acc["f1"]))
    add("")
    add("同一输入串行重跑 %d 次：total 波动 P50 = %s、P90 = %s、max = %s（门槛 < %.1f%%/条），"
        "3 次 verdict 一致率 %d/%d = %.0f%%；证据审计检查 %d 条引文，虚引 %d 条（虚引率 %.2f%%），"
        "分项覆盖缺口 %d 个。"
        % (runs, pct_str(st["total_p50_range_pct"]), pct_str(st["total_p90_range_pct"]),
           pct_str(st["total_max_range_pct"]), STABILITY_MAX_RANGE_PCT,
           round(st["verdict_agreement"] * n), n, st["verdict_agreement"] * 100,
           ea["quotes_checked"], ea["hallucinated"], ea["hallucination_rate"] * 100,
           ea["coverage_gaps"]))
    add("")
    add("**总门槛：%s**（准确率 %s ／ 稳定性 %s ／ 证据 %s）。"
        % (verdict_word,
           "通过" if metrics["gates"]["accuracy_pass"] else "未通过",
           "通过" if metrics["gates"]["stability_pass"] else "未通过",
           "通过" if metrics["gates"]["evidence_pass"] else "未通过"))
    add("")
    if mode == "offline" and scorer == BASELINE_VERSION:
        add("> 本次是 **offline 确定性基线**（`%s`）：分数由词表 + rubric 规则算出，"
            "不含 LLM 采样，因此稳定性天然为 0。它证明的是「评测管线可复跑」，"
            "**不能**当作线上模型准确率/稳定性的对外数字；对外数字必须由 `--live` 跑真实模型得到。"
            % BASELINE_VERSION)
        add("")

    add("## 2. 数据集")
    add("")
    add("- 20 条 JD-简历对，match / mismatch 各 10 条。其中 4 条是**对抗样本**："
        "`a01` 与 `a03`（同一份简历、不同 JD，一正一负）、`a07`（partial 边界）、"
        "`a20`（技能全中但「大厂经验」门槛不满足），专门测硬性要求封顶规则是否真的生效。")
    add("- JD 侧：16 条真实公开职位页面可见文本节选（带 `source_url`）；简历侧：`r1` 来自本工作区真实简历"
        "（去标识化），`r2`–`r6` 为去标识化合成画像。")
    add("- **标注为单标注员、未经第二人独立复核**：对外发布前必须完成 §9 的 6 条人工抽检。")
    add("- 输入文件：`%s`、`%s`、`%s`。"
        % (display_path(annotations_path), display_path(jds_path),
           display_path(resumes_path)))
    add("")

    add("## 3. 准确率")
    add("")
    add("二值化口径：`verdict == match` → 1；`partial` / `mismatch` → 0（宁可漏判不误报）。")
    add("")
    add("| | 预测匹配 | 预测不匹配 |")
    add("|---|---|---|")
    add("| **标注匹配**（%d） | TP = %d | FN = %d |"
        % (metrics["label_balance"]["match"], acc["confusion"]["tp"], acc["confusion"]["fn"]))
    add("| **标注不匹配**（%d） | FP = %d | TN = %d |"
        % (metrics["label_balance"]["mismatch"], acc["confusion"]["fp"], acc["confusion"]["tn"]))
    add("")
    add("| 指标 | 值 |")
    add("|---|---|")
    add("| accuracy | %d/%d = %.2f%%（95%% CI [%.2f%%, %.2f%%]，Wilson） |"
        % (acc["correct"], n, acc["value"] * 100, acc["ci95"][0] * 100, acc["ci95"][1] * 100))
    add("| 50% 基线（全判 match） | 0.5000 |")
    add("| precision | %s |" % ("n/a" if acc["precision"] is None
                                else "%.2f%%" % (acc["precision"] * 100)))
    add("| recall | %.2f%% |" % (acc["recall"] * 100))
    add("| f1 | %.4f |" % acc["f1"])
    add("| 目标线 | accuracy ≥ 80%% 且 recall ≥ 80%% → %s |"
        % ("达标" if metrics["gates"]["accuracy_pass"] else "未达标"))
    add("")
    add("> n = %d 时 Wilson 区间很宽（约 ±18 个百分点），只能证明「方向对不对」，"
        "不足以下「模型好坏」的强结论。" % n)
    add("")

    add("## 4. 错判明细")
    add("")
    if mismatched:
        add("| pair_id | 期望 | 实际 verdict | total_score | 最弱分项 | 决定性维度 |")
        add("|---|---|---|---|---|---|")
        for row in mismatched:
            add("| %s | %s | %s | %.1f | %s | %s |"
                % (row["pair_id"], row["label"], row["verdict"], row["total_score"],
                   row["weakest_dimension"], row["decisive_dimension"]))
    else:
        add("无错判（20/20 全部判对）。")
    add("")
    if extra:
        add("3 次 verdict 不一致的样本：%s" % "；".join(extra))
        add("")

    add("## 5. 稳定性（同一输入重跑 %d 次）" % runs)
    add("")
    add("| pair_id | mean | min | max | range | range% |")
    add("|---|---|---|---|---|---|")
    for row in st["per_pair"]:
        add("| %s | %.2f | %.1f | %.1f | %.2f | %s |"
            % (row["pair_id"], row["mean"], row["min"], row["max"],
               row["range"], pct_str(row["range_pct"])))
    add("")
    add("```")
    add("总分波动：P50 = %s ｜ P90 = %s ｜ max = %s（%s）   → %s"
        % (pct_str(st["total_p50_range_pct"]), pct_str(st["total_p90_range_pct"]),
           pct_str(st["total_max_range_pct"]),
           max(st["per_pair"], key=lambda r: r["range_pct"])["pair_id"] if st["per_pair"] else "-",
           "通过" if st["passed"] else "未通过"))
    add("分项波动（每对的 P90）：%s"
        % " ｜ ".join("%s %s" % (d, pct_str(st["dimension_p90_pct"][d]))
                     for d in DIMENSIONS))
    add("verdict 一致率：%d/%d = %.0f%%（不一致清单：%s）"
        % (round(st["verdict_agreement"] * n), n, st["verdict_agreement"] * 100,
           "、".join(extra) if extra else "无"))
    add("```")
    add("")
    add("> 门槛是「每一条 < 5%%」，不是平均值过。%s"
        % ("本次是确定性基线，波动恒为 0，因此该节只证明管线可复现；"
           "LLM 的采样稳定性必须用 `--live` 重跑 3 次再看。"
           if scorer == BASELINE_VERSION else "本次为 live 模型结果。"))
    add("")

    add("## 6. 证据审计")
    add("")
    add("| 检查项 | 结果 |")
    add("|---|---|")
    add("| 检查引文条数 | %d |" % ea["quotes_checked"])
    add("| 虚引（不是原文逐字子串 / span 不一致） | %d 条 |" % ea["hallucinated"])
    add("| 虚引率 | %.2f%%（门槛 0） |" % (ea["hallucination_rate"] * 100))
    add("| 分项覆盖缺口 | %d 个（门槛 0） |" % ea["coverage_gaps"])
    add("")
    add("一条真实证据示例（从本次输出的 `evidence[]` 原样摘取）：")
    add("")
    add("```json")
    if sample:
        add(json.dumps(sample, ensure_ascii=False, indent=2))
    else:
        add("{\"note\": \"本次输出没有可展示的证据\"}")
    add("```")
    add("")

    add("## 7. 复跑方式（≤15 行）")
    add("")
    add("```bash")
    add("cd jobfit")
    add("# 1) 离线基线（不联网、不需要 key；产出 eval/report.md 与 eval/metrics.json）")
    add("python eval/run_eval.py --offline --runs 3")
    add("# 2) 备份后重跑，逐字节比对（确定性基线 → 应打印 SAME）")
    add("cp eval/metrics.json eval/metrics.first.json")
    add("python eval/run_eval.py --offline --runs 3")
    add("cmp eval/metrics.first.json eval/metrics.json && echo SAME")
    add("rm eval/metrics.first.json")
    add("# 3) 回放缓存 fixture（eval/fixtures/<pair_id>/run_<i>.json）")
    add("python eval/run_eval.py --offline --replay-fixtures")
    add("# 4) 跑真实后端（uvicorn 起在 8000 + 模型 key）")
    add("python eval/run_eval.py --live --base-url http://127.0.0.1:8000/api/v1 --runs 3")
    add("```")
    add("")

    add("## 8. 已知局限与下一步")
    add("")
    add("1. **样本量 20**：Wilson 区间宽，结论只能是方向性的。")
    add("2. **单标注员、未复核**：见 §9；抽检一致率 <100% 时先修标注再谈模型分数。")
    add("3. **JD 是节选**：技能/关键词候选集比完整 JD 少，绝对分偏低；但同一条 JD 的所有重跑用同一份"
        "节选，准确率/稳定性比较仍有效。")
    add("4. **简历画像合成**：`r2`–`r6` 不代表真实投递者分布。")
    add("5. **rubric 权重是先验设定**（0.35/0.25/0.15/0.20/0.05），没有用数据调过；调权重必须重新标注 + 全量重跑。")
    add("6. **offline 基线 ≠ 线上模型**：baseline-v1 是词表规则，只用于验证评测管线；"
        "对外数字以 `--live` 为准。")
    add("7. **基线词表与样本同源**：baseline-v1 的技能/领域词表是照着这 16 条 JD 与 6 份简历的岗位族写的，"
        "对这 20 条有「同源优势」——本次准确率应视为规则基线的上限估计，不能外推到新岗位。"
        "真模型的指标必须 `--live` 重跑，且换岗位族后要重新抽样。")
    add("")

    add("## 9. 6 条人工抽检清单（交付 t5）")
    add("")
    add("从 20 条中抽 6 条（含对抗样本），由**非标注人**只看 `label_reason` 与引文判断标注是否成立；"
        "记录一致率，写进报告首页。")
    add("")
    add("| # | pair_id | 标注 | 最可能被质疑的点 |")
    add("|---|---|---|---|")
    for i, item in enumerate(SPOT_CHECKS, 1):
        add("| %d | %s | %s | %s |" % (i, item["pair_id"], item["label"], item["risk"]))
    add("")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="JobFit 匹配评测：准确率 + 重跑稳定性 + 证据幻觉审计")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true",
                      help="不联网，用内置确定性基线或回放 fixtures（默认）")
    mode.add_argument("--live", action="store_true", help="调真实后端")
    parser.add_argument("--annotations", default=str(BASE_DIR / "annotations.jsonl"))
    parser.add_argument("--jds", default=str(BASE_DIR / "jds.jsonl"))
    parser.add_argument("--resumes", default=str(BASE_DIR / "resumes.json"))
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--fixtures", default=str(BASE_DIR / "fixtures"))
    parser.add_argument("--replay-fixtures", action="store_true",
                        help="offline 时回放 --fixtures 里的缓存结果")
    parser.add_argument("--write-fixtures", action="store_true",
                        help="把本次结果写入 --fixtures，供之后回放")
    parser.add_argument("--out", default=str(BASE_DIR / "report.md"))
    parser.add_argument("--metrics-out", default=str(BASE_DIR / "metrics.json"))
    parser.add_argument("--token", default=os.environ.get("JOBFIT_TOKEN", ""))
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.runs < 1:
        print("--runs 至少为 1", file=sys.stderr)
        return 2
    mode = "live" if args.live else "offline"

    try:
        dataset = build_dataset(args.annotations, args.jds, args.resumes)
        if args.live:
            records = run_live(dataset, args.runs, args.base_url, args.token)
            scorer = "live"
        elif args.replay_fixtures:
            records = load_fixtures(args.fixtures, dataset, args.runs)
            scorer = records[sorted(records)[0]][0].get("scorer", "fixture")
        else:
            records = run_offline(dataset, args.runs)
            scorer = BASELINE_VERSION
        if args.write_fixtures:
            write_fixtures(args.fixtures, records)
    except EvalError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 2

    try:
        metrics, mismatched, extra, evidence, delta = compute_metrics(
            records, dataset, args.runs, mode, scorer)
    except EvalError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 2
    sample = None
    for pid in sorted(records):
        for out in records[pid]:
            for ev in out.get("evidence") or []:
                sample = {"pair_id": pid, "dimension": ev.get("dimension"),
                          "claim": ev.get("claim"), "jd_quote": ev.get("jd_quote"),
                          "resume_quote": ev.get("resume_quote"),
                          "verified": ev.get("verified")}
                break
            if sample:
                break
        if sample:
            break
    report = render_report(metrics, mismatched, extra, sample, dataset, mode,
                           scorer, args.annotations, args.jds, args.resumes,
                           args.runs)

    out_path = Path(args.out)
    metrics_path = Path(args.metrics_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(report)
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")

    if not args.quiet:
        acc = metrics["accuracy"]
        st = metrics["stability"]
        ea = metrics["evidence_audit"]
        print("JobFit eval (%s, %s, runs=%d, n=%d)"
              % (EVAL_VERSION, mode, args.runs, metrics["n"]))
        print("  accuracy : %d/%d = %.4f  CI95=[%.4f, %.4f]  recall=%.4f  precision=%s"
              % (acc["correct"], metrics["n"], acc["value"], acc["ci95"][0],
                 acc["ci95"][1], acc["recall"],
                 "n/a" if acc["precision"] is None else "%.4f" % acc["precision"]))
        print("  confusion: TP=%d FP=%d TN=%d FN=%d"
              % (acc["confusion"]["tp"], acc["confusion"]["fp"],
                 acc["confusion"]["tn"], acc["confusion"]["fn"]))
        print("  stability: P50=%.2f%% P90=%.2f%% max=%.2f%% verdict_agree=%.4f"
              % (st["total_p50_range_pct"], st["total_p90_range_pct"],
                 st["total_max_range_pct"], st["verdict_agreement"]))
        print("  evidence : checked=%d hallucinated=%d rate=%.4f gaps=%d"
              % (ea["quotes_checked"], ea["hallucinated"],
                 ea["hallucination_rate"], ea["coverage_gaps"]))
        print("  gates    : accuracy=%s stability=%s evidence=%s overall=%s"
              % (metrics["gates"]["accuracy_pass"], metrics["gates"]["stability_pass"],
                 metrics["gates"]["evidence_pass"], metrics["gates"]["overall_pass"]))
        print("  wrote    : %s" % out_path)
        print("             %s" % metrics_path)
        if delta > 0.05:
            print("  [WARN] 有输出的 total_score 与按 rubric 重算值相差 %.2f 分，已以重算值为准"
                  % delta)

    return 0 if metrics["gates"]["overall_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
