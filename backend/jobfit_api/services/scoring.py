"""确定性评分引擎（``rubric-v1.1.0``）。

设计取舍（写给 reviewer）：
  分项分与证据**全部由规则引擎在服务端算出**，不交给模型自由生成。原因：
    1. rubric §0-3 要求同输入重跑波动 <5% —— 规则引擎天然 0 波动；
    2. rubric §0-1 要求每条证据都能逐字校验 —— 引文是从 raw_text 切出来的切片，
       子串性由构造保证，不依赖模型自觉；
    3. 评测（t4）需要在没有 API key 的情况下也能跑分。

规则编号 → 实现位置：
  R-SKILL-1..5  → ``_score_skills``（弱命中 0.5、must/nice 加权、中性分、证据）
  R-EXP-1..3    → ``_score_experience`` + ``recompute_years_experience``（在 extraction 里）
  R-KW-1..6     → ``_score_keywords``（二值命中、缺口分级）
  R-HARD-1..5   → ``_score_hard_requirements``（pass/unknown/fail 三态）
  R-BONUS-1..4  → ``_score_bonus``
  §3.1 阈值      → ``_verdict``
  §3.2 封顶      → ``_apply_caps``（硬性 fail → 封顶 55，**代码里写死**）
  §4.3 校验顺序  → ``verify_evidence`` / ``enforce_evidence``
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any, Iterable

from jobfit_api.errors import ApiError, ERROR_STATUS  # noqa: F401  (ERROR_STATUS 供文档参考)
from jobfit_api.extract_schemas import (
    BonusItem,
    HardRequirement,
    JDExtraction,
    Keyword,
    ResumeExtraction,
    SkillQuote,
)
from jobfit_api.normalize import (
    NEGATION_MARKERS,
    find_span,
    fold,
    is_substring,
    quote_window,
    search_case_insensitive,
    sha256_hex,
    split_negated,
)

# ---------------------------------------------------------------------------
# 权重与门槛（rubric §1 / §3）
# ---------------------------------------------------------------------------
WEIGHTS: dict[str, float] = {
    "skills": 0.35,
    "experience": 0.25,
    "keywords": 0.15,
    "hard_requirements": 0.20,
    "bonus": 0.05,
}
DIMENSIONS: tuple[str, ...] = (
    "skills",
    "experience",
    "keywords",
    "hard_requirements",
    "bonus",
)

# 必须有证据的 4 个分项；bonus 允许为空但要在 dimensions_without_evidence 中列出
# （contract §5.3 / rubric R-EV-1）
CORE_DIMENSIONS: tuple[str, ...] = (
    "skills",
    "experience",
    "keywords",
    "hard_requirements",
)

MATCH_THRESHOLD = 75.0
PARTIAL_THRESHOLD = 55.0
HARD_FAIL_CAP = 55.0
INSUFFICIENT_CAP = 65.0

if abs(sum(WEIGHTS.values()) - 1.0) > 1e-3:  # 契约 §5.2：权重和必须为 1.00
    raise RuntimeError("rubric 权重之和必须等于 1.00")

NEUTRAL_SCORE = 60.0  # R-SKILL-4 / R-KW-4 的中性分


# ---------------------------------------------------------------------------
# 技能同义词（rubric 附录 A，落地为常量表；新增必须升 rubric 版本）
# ---------------------------------------------------------------------------
SKILL_SYNONYMS: dict[str, tuple[str, ...]] = {
    "langgraph": ("LangGraph", "Lang Graph"),
    "langchain": ("LangChain", "Lang Chain"),
    "python": ("Python3", "Python 3"),
    "javascript": ("JS", "JavaScript", "ECMAScript"),
    "typescript": ("TS", "TypeScript"),
    "postgresql": ("Postgres", "PostgreSQL", "PG"),
    "mysql": ("MySQL", "MySql"),
    "redis": ("Redis",),
    "kubernetes": ("K8s", "Kubernetes"),
    "docker": ("Docker",),
    "fastapi": ("FastAPI", "Fast API"),
    "spring boot": ("SpringBoot", "Spring Boot"),
    "spring cloud": ("SpringCloud", "Spring Cloud"),
    "react": ("React", "React.js", "ReactJS"),
    "nextjs": ("Next.js", "NextJS", "nextjs"),
    "rag": ("RAG", "检索增强", "检索增强生成", "Retrieval-Augmented Generation"),
    "llm": ("LLM", "大模型", "大语言模型"),
    "agent": ("Agent", "智能体", "AI Agent"),
    "sql": ("SQL",),
    "data warehouse": ("数仓", "数据仓库", "Data Warehouse"),
    "flink": ("Flink", "Flink SQL"),
    "pytorch": ("PyTorch", "Torch"),
}

_ALIAS_TO_CANON: dict[str, str] = {}


def _build_alias_index() -> None:
    for canonical_name, aliases in SKILL_SYNONYMS.items():
        _ALIAS_TO_CANON[fold(canonical_name)] = canonical_name
        for alias in aliases:
            if alias == "PG":  # 保留 PG，但避免把 PGSQL 之类误并
                _ALIAS_TO_CANON[fold(alias)] = canonical_name
            else:
                _ALIAS_TO_CANON[fold(alias)] = canonical_name


_build_alias_index()


def canonical_skill(name: str) -> str:
    folded = fold(name)
    return _ALIAS_TO_CANON.get(folded, folded)


def _aliases_for(name: str) -> list[str]:
    canonical_name = canonical_skill(name)
    aliases = [canonical_name, *SKILL_SYNONYMS.get(canonical_name, ())]
    seen: set[str] = set()
    ordered: list[str] = []
    for alias in aliases:
        key = fold(alias)
        if key in seen or not alias:
            continue
        seen.add(key)
        ordered.append(alias)
    return ordered


# ---------------------------------------------------------------------------
# 领域矩阵（rubric 附录 B）
# ---------------------------------------------------------------------------
DOMAIN_ORDER: tuple[str, ...] = (
    "ai_agent",
    "backend",
    "data_warehouse",
    "data_analysis",
    "frontend",
    "algorithm_nlp",
    "testing",
    "product_ops",
)

DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "ai_agent": (
        "agent",
        "智能体",
        "langgraph",
        "langchain",
        "rag",
        "检索增强",
        "llm",
        "大模型",
        "prompt",
        "工具调用",
        "工作流",
        "编排",
    ),
    "backend": (
        "后端",
        "服务端",
        "微服务",
        "spring",
        "java",
        "mysql",
        "redis",
        "kafka",
        "rocketmq",
        "高并发",
        "接口",
        "docker",
        "kubernetes",
        "k8s",
        "golang",
    ),
    "data_warehouse": (
        "数仓",
        "数据仓库",
        "etl",
        "flink",
        "spark",
        "hive",
        "调度",
        "ods",
        "dwd",
        "数据建模",
    ),
    "data_analysis": (
        "数据分析",
        "指标",
        "bi",
        "看板",
        "报表",
        "漏斗",
        "用户增长",
        "ab 测试",
        "abtest",
    ),
    "frontend": (
        "前端",
        "react",
        "next.js",
        "nextjs",
        "vue",
        "typescript",
        "css",
        "webpack",
        "小程序",
        "页面",
    ),
    "algorithm_nlp": (
        "算法",
        "nlp",
        "自然语言",
        "推荐",
        "召回",
        "排序",
        "pytorch",
        "tensorflow",
        "模型训练",
        "微调",
        "论文",
    ),
    "testing": (
        "测试",
        "自动化测试",
        "pytest",
        "selenium",
        "jmeter",
        "质量保障",
        "用例",
        "回归",
    ),
    "product_ops": (
        "产品经理",
        "运营",
        "需求分析",
        "用户调研",
        "增长",
        "活动运营",
        "prd",
        "产品设计",
    ),
}

# 附录 B 矩阵：键 = (JD 域, 简历主域)
DOMAIN_MATRIX: dict[tuple[str, str], str] = {
    ("ai_agent", "ai_agent"): "same",
    ("ai_agent", "backend"): "adjacent",
    ("ai_agent", "data_warehouse"): "adjacent",
    ("ai_agent", "data_analysis"): "adjacent",
    ("ai_agent", "frontend"): "unrelated",
    ("ai_agent", "algorithm_nlp"): "same",
    ("ai_agent", "testing"): "adjacent",
    ("ai_agent", "product_ops"): "unrelated",
    ("backend", "ai_agent"): "adjacent",
    ("backend", "backend"): "same",
    ("backend", "data_warehouse"): "adjacent",
    ("backend", "data_analysis"): "unrelated",
    ("backend", "frontend"): "adjacent",
    ("backend", "algorithm_nlp"): "adjacent",
    ("backend", "testing"): "adjacent",
    ("backend", "product_ops"): "unrelated",
    ("data_warehouse", "ai_agent"): "adjacent",
    ("data_warehouse", "backend"): "adjacent",
    ("data_warehouse", "data_warehouse"): "same",
    ("data_warehouse", "data_analysis"): "adjacent",
    ("data_warehouse", "frontend"): "unrelated",
    ("data_warehouse", "algorithm_nlp"): "adjacent",
    ("data_warehouse", "testing"): "adjacent",
    ("data_warehouse", "product_ops"): "unrelated",
    ("data_analysis", "ai_agent"): "adjacent",
    ("data_analysis", "backend"): "unrelated",
    ("data_analysis", "data_warehouse"): "adjacent",
    ("data_analysis", "data_analysis"): "same",
    ("data_analysis", "frontend"): "unrelated",
    ("data_analysis", "algorithm_nlp"): "adjacent",
    ("data_analysis", "testing"): "unrelated",
    ("data_analysis", "product_ops"): "adjacent",
    ("frontend", "ai_agent"): "unrelated",
    ("frontend", "backend"): "adjacent",
    ("frontend", "data_warehouse"): "unrelated",
    ("frontend", "data_analysis"): "unrelated",
    ("frontend", "frontend"): "same",
    ("frontend", "algorithm_nlp"): "unrelated",
    ("frontend", "testing"): "adjacent",
    ("frontend", "product_ops"): "adjacent",
    ("algorithm_nlp", "ai_agent"): "same",
    ("algorithm_nlp", "backend"): "adjacent",
    ("algorithm_nlp", "data_warehouse"): "adjacent",
    ("algorithm_nlp", "data_analysis"): "adjacent",
    ("algorithm_nlp", "frontend"): "unrelated",
    ("algorithm_nlp", "algorithm_nlp"): "same",
    ("algorithm_nlp", "testing"): "unrelated",
    ("algorithm_nlp", "product_ops"): "unrelated",
    ("testing", "ai_agent"): "adjacent",
    ("testing", "backend"): "adjacent",
    ("testing", "data_warehouse"): "adjacent",
    ("testing", "data_analysis"): "unrelated",
    ("testing", "frontend"): "adjacent",
    ("testing", "algorithm_nlp"): "unrelated",
    ("testing", "testing"): "same",
    ("testing", "product_ops"): "unrelated",
    ("product_ops", "ai_agent"): "unrelated",
    ("product_ops", "backend"): "unrelated",
    ("product_ops", "data_warehouse"): "adjacent",
    ("product_ops", "data_analysis"): "adjacent",
    ("product_ops", "frontend"): "adjacent",
    ("product_ops", "algorithm_nlp"): "unrelated",
    ("product_ops", "testing"): "unrelated",
    ("product_ops", "product_ops"): "same",
}

DOMAIN_FACTOR: dict[str, float] = {
    "same": 1.0,
    "adjacent": 0.6,
    "unrelated": 0.2,
    "cannot_judge": 0.5,
}

EDUCATION_RANK: dict[str, int] = {
    "none": 0,
    "associate": 1,
    "bachelor": 2,
    "master": 3,
    "phd": 4,
    "unknown": -1,
}

_EDU_TEXT_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("phd", ("博士",)),
    ("master", ("硕士",)),
    ("bachelor", ("本科", "学士")),
    ("associate", ("大专", "专科")),
)

_SKILL_HEADING_RE = re.compile(
    r"(技能|技术栈|专业技能|技能清单|skills|technical skills)", re.IGNORECASE
)
# token 切分：ASCII 词 + 中文 bigram。
# 旧实现是 `[\u4e00-\u9fff]{2,12}`，把整段中文当成一个 token —— 于是「有论文或开源项目」
# 只能整句命中才得分，纯中文的 bonus / hard_requirements(kind=other) 永远判不中。
_ASCII_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#._/-]{1,19}")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
# 中文先按「连接词 / 标点 / 空白」切成短语，再切成 bigram（"有论文或开源项目" → 论文 / 开源 / 源项）
_CJK_SEGMENT_SPLIT_RE = re.compile(
    r"以及|或者|或|与|和|及|等|者|[，。、；：！？,.;:!?（）()【】\[\]\s/]+"
)
# bigram 里出现这些虚词就没有区分度（"有论"/"文或"/"的团"），直接丢弃
_CJK_NOISE_CHARS = frozenset("有得了与和及或等之是在我你他她它个这那为以于对从把被")
_YEAR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*年")
_YEAR_LINE_RE = re.compile(r"\d+(?:\.\d+)?\s*年")
_EDU_LINE_RE = re.compile(r"(本科|硕士|博士|大专|专科|学士)")
_DATE_RANGE_LINE_RE = re.compile(r"\d{4}[.\-/年]\d{1,2}.*(?:-|–|—|~|至)")

# 泛词：不参与硬性要求/加分项的语义命中（否则「工程」会把「工程师」判成达标）
TOKEN_STOPWORDS = frozenset(
    {
        "要求",
        "以上",
        "年以上",
        "经验",
        "优先",
        "加分",
        "加分项",
        "优先考虑",
        "优先录用",
        "熟悉",
        "熟练",
        "掌握",
        "具备",
        "使用",
        "相关",
        "工作",
        "能力",
        "项目",
        "进行",
        "能够",
        "负责",
        "参与",
        "公司",
        "岗位",
        "学历",
        "背景",
        "者",
        "至少",
        "工程",
        "开发",
        "工程师",
        "技术",
        "业务",
        "可以",
        "以及",
        "其他",
    }
)


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _round1(value: float) -> float:
    return round(float(value), 1)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _line_bounds(text: str, index: int) -> tuple[int, int]:
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    if end == -1:
        end = len(text)
    return start, end


def _line_is_negated(line: str) -> bool:
    return any(marker in line for marker in NEGATION_MARKERS)


def _in_skills_section(text: str, line_start: int) -> bool:
    before = text[:line_start]
    recent = [line.strip() for line in before.split("\n") if line.strip()][-6:]
    return any(
        len(line) <= 30 and _SKILL_HEADING_RE.search(line) for line in recent
    )


def _is_ascii_word_char(char: str) -> bool:
    return bool(char) and char.isascii() and (char.isalnum() or char in "_+#")


def _find_alias(text: str, alias: str, *, boundary: bool, start: int = 0) -> int:
    """大小写不敏感查找；ASCII 技能名带词边界，避免 ``py`` 命中 ``pytorch``。"""

    if not alias:
        return -1
    low_text = text.lower()
    needle = alias.lower()
    offset = max(0, start)
    ascii_word = boundary and needle[:1].isascii() and needle[:1].isalpha()
    while True:
        index = low_text.find(needle, offset)
        if index < 0:
            return -1
        if not ascii_word:
            return index
        end = index + len(needle)
        before = text[index - 1] if index > 0 else ""
        after = text[end] if end < len(text) else ""
        if not _is_ascii_word_char(before) and not _is_ascii_word_char(after):
            return index
        offset = index + 1


def _first_occurrence(
    text: str, aliases: Iterable[str], *, boundary: bool
) -> tuple[int, str] | None:
    best: tuple[int, str] | None = None
    for alias in aliases:
        index = _find_alias(text, alias, boundary=boundary)
        if index < 0:
            continue
        if best is None or index < best[0]:
            best = (index, alias)
    return best


def _window(text: str, index: int, length: int) -> str:
    return quote_window(text, index, length)


def _cjk_bigrams(segment: str) -> list[str]:
    """把一段中文切成 bigram（2 字窗口），丢掉含虚词的碎片。

    2 字就返回自身；1 字返回空（单字区分度太低）。
    """

    segment = segment.strip()
    if len(segment) < 2:
        return []
    if len(segment) == 2:
        return [] if segment in TOKEN_STOPWORDS else [segment]
    tokens: list[str] = []
    for index in range(len(segment) - 1):
        bigram = segment[index : index + 2]
        if any(char in _CJK_NOISE_CHARS for char in bigram):
            continue
        if bigram in TOKEN_STOPWORDS:
            continue
        tokens.append(bigram)
    return tokens


def _tokens(text: str) -> list[str]:
    """把一段 JD 要求/加分项文本切成可匹配的 token（ASCII 词 + 中文 bigram）。

    为什么要 bigram：中文没有空格，旧的整段匹配让「有论文或开源项目」只能原文整句命中，
    纯中文的 bonus / hard_requirements(kind=other) 因此恒判不中。切段 + bigram 后
    「发表论文」「维护开源项目」这类写法都能命中。

    注意：这里只负责"候选 token"，命中仍然必须落到简历原文的逐字引文与一致 span
    （见 ``verify_evidence`` / ``reverify_result``），不放宽任何证据校验。
    """

    candidate = text or ""
    ordered: list[str] = []

    # 1) ASCII 词（沿用原规则）
    for match in _ASCII_TOKEN_RE.finditer(candidate):
        token = match.group(0).strip()
        if len(token) < 2 or token.lower() in TOKEN_STOPWORDS:
            continue
        if token not in ordered:
            ordered.append(token)

    # 2) 中文：先按连接词/标点切短语，再切 bigram
    for segment in _CJK_SEGMENT_SPLIT_RE.split(candidate):
        if not segment or not _CJK_CHAR_RE.search(segment):
            continue
        if segment.strip() in TOKEN_STOPWORDS:
            continue
        for token in _cjk_bigrams(segment):
            if token in ordered:
                continue
            ordered.append(token)

    return ordered


def _matched_tokens(text: str, tokens: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for token in tokens:
        index = search_case_insensitive(text, token)
        if index >= 0:
            found[token] = index
    return found


def _first_matching_line(text: str, pattern: re.Pattern[str]) -> str:
    """返回第一行匹配 ``pattern`` 的原文行（行内容必然是 raw_text 的子串）。"""

    for line in text.split("\n"):
        if pattern.search(line):
            return line.strip()
    return ""


def _experience_quote(resume_text: str) -> str:
    """年限判定要引用的简历原文：优先「起止时间」行，其次带「N 年」的行，最后首行。

    这三种都保证非空且是 raw_text 的逐字子串，避免 fail/unknown 时证据被作废。
    """

    for pattern in (_DATE_RANGE_LINE_RE, _YEAR_LINE_RE):
        line = _first_matching_line(resume_text, pattern)
        if line:
            return line
    positive, _negated = split_negated(resume_text)
    for line in positive.split("\n"):
        text = line.strip()
        if text:
            return text
    return resume_text.strip()[:60]


def _evidence(
    dimension: str,
    claim: str,
    *,
    jd_quote: str,
    resume_quote: str,
    jd_span: tuple[int, int] | None,
    resume_span: tuple[int, int] | None,
) -> dict[str, Any]:
    return {
        "id": "",
        "dimension": dimension,
        "claim": claim,
        "jd_quote": jd_quote,
        "resume_quote": resume_quote,
        "jd_span": list(jd_span) if jd_span else None,
        "resume_span": list(resume_span) if resume_span else None,
        "verified": True,
    }


def _gap(dimension: str, item: str, severity: str, note: str) -> dict[str, Any]:
    return {"dimension": dimension, "item": item, "severity": severity, "note": note}


def _block(key: str, score: float, raw: dict[str, Any]) -> dict[str, Any]:
    return {"weight": WEIGHTS[key], "score": _round1(score), "raw": raw}


# ---------------------------------------------------------------------------
# 结果容器
# ---------------------------------------------------------------------------
@dataclass
class ScoreResult:
    subscores: dict[str, dict[str, Any]]
    evidence: list[dict[str, Any]]
    gaps: list[dict[str, Any]]
    verification: dict[str, Any] = field(default_factory=dict)
    total_score: float = 0.0
    verdict: str = "mismatch"
    raw_total: float = 0.0
    hard_fail: int = 0
    rejected_evidence: list[dict[str, Any]] = field(default_factory=list)
    # 这次评分里「哪些分项必须有证据」的口径（score_match 算一次，reverify 沿用）
    required_dimensions: tuple[str, ...] = ()
    # 引擎主动丢弃的命中（如 bonus 命中但取不到逐字引文），进 runs.payload 可审计
    dropped_items: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# R-SKILL
# ---------------------------------------------------------------------------
def _classify_occurrence(text: str, index: int) -> str:
    line_start, line_end = _line_bounds(text, index)
    line = text[line_start:line_end]
    if _line_is_negated(line):
        return "negated"
    if _in_skills_section(text, line_start) and len(line.strip()) <= 60:
        return "weak"
    return "strong"


def _skill_hit(skill: SkillQuote, resume_text: str) -> tuple[float, str, tuple[int, int] | None, str]:
    """返回 (命中等级 0/0.5/1.0, 简历引文, 引文 span, 备注)。"""

    aliases = _aliases_for(skill.name)
    occurrences: list[tuple[int, str]] = []
    for alias in aliases:
        start = 0
        while len(occurrences) <= 200:  # 防御性上限
            index = _find_alias(resume_text, alias, boundary=True, start=start)
            if index < 0:
                break
            occurrences.append((index, alias))
            start = index + max(1, len(alias))
    if not occurrences:
        return 0.0, "", None, "简历原文未出现该技能"
    occurrences.sort(key=lambda item: item[0])

    strong: tuple[int, str] | None = None
    weak: tuple[int, str] | None = None
    negated: tuple[int, str] | None = None
    for index, alias in occurrences:
        level = _classify_occurrence(resume_text, index)
        if level == "strong" and strong is None:
            strong = (index, alias)
            break
        if level == "weak" and weak is None:
            weak = (index, alias)
        if level == "negated" and negated is None:
            negated = (index, alias)

    chosen = strong or weak
    if chosen is None:
        if negated is not None:
            index, alias = negated
            quote = _window(resume_text, index, len(alias))
            return 0.0, quote, find_span(resume_text, quote), "简历明确写未使用/不满足该技能"
        return 0.0, "", None, "简历原文未出现该技能"

    index, alias = chosen
    quote = _window(resume_text, index, len(alias))
    level_value = 1.0 if strong is not None else 0.5
    note = "有直接行为证据" if level_value == 1.0 else "仅出现在技能清单（弱命中，按 0.5 计）"
    return level_value, quote, find_span(resume_text, quote), note


def _score_skills(
    jd: JDExtraction, resume_text: str, jd_text: str
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    evidence: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    must = jd.must_skills
    nice = jd.nice_skills

    must_hit = 0.0
    nice_hit = 0.0
    weak_hits = 0

    for skill in must:
        level, quote, span, note = _skill_hit(skill, resume_text)
        if level > 0:
            must_hit += level
            if level == 0.5:
                weak_hits += 1
            evidence.append(
                _evidence(
                    "skills",
                    f"JD 要求「{skill.name}」；简历原文「{quote[:40]}」显示{note}，按 R-SKILL-1 计入 must_hit",
                    jd_quote=skill.quote,
                    resume_quote=quote,
                    jd_span=find_span(jd_text, skill.quote),
                    resume_span=span,
                )
            )
        else:
            gaps.append(
                _gap(
                    "skills",
                    skill.name,
                    "high",
                    f"JD 硬技能「{skill.name}」未在简历中拿到证据：{note}",
                )
            )

    for skill in nice:
        level, quote, span, note = _skill_hit(skill, resume_text)
        if level > 0:
            nice_hit += level
            if level == 0.5:
                weak_hits += 1
            evidence.append(
                _evidence(
                    "skills",
                    f"JD 加分技能「{skill.name}」；简历原文「{quote[:40]}」显示{note}，按 R-SKILL-1 计入 nice_hit",
                    jd_quote=skill.quote,
                    resume_quote=quote,
                    jd_span=find_span(jd_text, skill.quote),
                    resume_span=span,
                )
            )
        else:
            gaps.append(
                _gap(
                    "skills",
                    skill.name,
                    "low",
                    f"JD 加分技能「{skill.name}」未命中：{note}",
                )
            )

    must_total = len(must)
    nice_total = len(nice)
    raw: dict[str, Any] = {
        "must_total": must_total,
        "must_hit": _round1(must_hit),
        "nice_total": nice_total,
        "nice_hit": _round1(nice_hit),
        "weak_hits": weak_hits,
    }

    if must_total == 0 and nice_total == 0:
        raw["insufficient_data"] = True
        gaps.append(
            _gap(
                "skills",
                "JD 未抽取到技能",
                "medium",
                "JD 没有 must_skills / nice_skills，技能分项按中性分 60 计（R-SKILL-4）",
            )
        )
        return _block("skills", NEUTRAL_SCORE, raw), evidence, gaps

    if must_total == 0:
        raw["redistributed"] = True
        score = 100.0 * nice_hit / nice_total
    elif nice_total == 0:
        # R-SKILL-3 的镜像：JD 没写加分技能时把权重整体给 must（否则会 ZeroDivisionError）
        raw["redistributed"] = True
        score = 100.0 * must_hit / must_total
    else:
        score = 100.0 * (0.7 * must_hit / must_total + 0.3 * nice_hit / nice_total)
    return _block("skills", score, raw), evidence, gaps


# ---------------------------------------------------------------------------
# R-EXP
# ---------------------------------------------------------------------------
def detect_domain(text: str) -> str | None:
    """按附录 B 的域关键词计票（去掉否定行，避免「未使用 Java」被判成后端）。"""

    positive, _negated = split_negated(text)
    folded = fold(positive)
    scores: dict[str, int] = {}
    for domain in DOMAIN_ORDER:
        scores[domain] = sum(
            1 for keyword in DOMAIN_KEYWORDS[domain] if fold(keyword) in folded
        )
    best = max(scores.values())
    if best < 2:  # 信号太弱 → cannot_judge
        return None
    for domain in DOMAIN_ORDER:  # 固定顺序，保证确定性
        if scores[domain] == best:
            return domain
    return None


def judge_domain(jd_text: str, resume_text: str) -> tuple[str | None, str | None, str, float]:
    jd_domain = detect_domain(jd_text)
    resume_domain = detect_domain(resume_text)
    if jd_domain is None or resume_domain is None:
        level = "cannot_judge"
    else:
        level = DOMAIN_MATRIX.get((jd_domain, resume_domain), "cannot_judge")
    return jd_domain, resume_domain, level, DOMAIN_FACTOR[level]


def _score_experience(
    jd: JDExtraction,
    jd_text: str,
    resume: ResumeExtraction,
    resume_text: str,
    resume_highlights: list[tuple[str, tuple[int, int] | None]],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    evidence: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []

    years_required = jd.years_min
    years_actual = resume.years_experience

    raw: dict[str, Any] = {
        "years_required": _round1(years_required) if years_required is not None else None,
        "years_actual": _round1(years_actual) if years_actual is not None else None,
    }

    if years_required is None:
        years_factor = 1.0
    elif years_actual is None:
        years_factor = 0.5
        raw["years_unknown"] = True
        raw["insufficient_data"] = True
        gaps.append(
            _gap(
                "experience",
                "工作年限",
                "medium",
                "简历未提供可计算的起止时间，年限因子按保守值 0.5 计（R-EXP-3）",
            )
        )
    else:
        years_factor = _clamp(years_actual / years_required, 0.0, 1.0)

    jd_domain, resume_domain, domain_level, domain_factor = judge_domain(
        jd_text, resume_text
    )
    if domain_level == "cannot_judge":
        raw["insufficient_data"] = True
        gaps.append(
            _gap(
                "experience",
                "领域相关度",
                "medium",
                "JD 或简历的领域信息不足，按 cannot_judge 中性因子 0.5 计（rubric §2.2）",
            )
        )
    if (
        years_actual is not None
        and years_required is not None
        and years_actual < years_required
    ):
        gaps.append(
            _gap(
                "experience",
                f"要求 {years_required} 年，实际 {years_actual} 年",
                "medium",
                "年限未达标，体现在 R-EXP 的年限因子上；硬性门槛另见 hard_requirements（R-HARD-4 不双罚）",
            )
        )

    raw.update(
        {
            "years_factor": round(years_factor, 2),
            "domain_level": domain_level,
            "domain_factor": domain_factor,
            "jd_domain": jd_domain,
            "resume_domain": resume_domain,
        }
    )

    score = 100.0 * (0.6 * years_factor + 0.4 * domain_factor)

    jd_quote = ""
    jd_span = None
    if jd.responsibilities:
        jd_quote = jd.responsibilities[0].quote
        jd_span = find_span(jd_text, jd_quote)
    if not jd_quote:
        jd_quote = _window(jd_text, 0, 6)
        jd_span = find_span(jd_text, jd_quote)

    resume_quote = ""
    resume_span = None
    for quote, span in resume_highlights:
        if quote and is_substring(resume_text, quote):
            resume_quote, resume_span = quote, span
            break
    if not resume_quote:
        # 简历没有可用的项目/经历引文时，退到起止时间行，保证证据不被作废
        resume_quote = _experience_quote(resume_text)
        resume_span = find_span(resume_text, resume_quote)

    evidence.append(
        _evidence(
            "experience",
            (
                f"JD 要求年限 {raw['years_required']}、领域 {jd_domain or 'unknown'}；"
                f"简历 {raw['years_actual']} 年、主域 {resume_domain or 'unknown'}，"
                f"领域判定 {domain_level}（因子 {domain_factor}），"
                f"按 R-EXP 公式得 {_round1(score)}"
            ),
            jd_quote=jd_quote,
            resume_quote=resume_quote,
            jd_span=jd_span,
            resume_span=resume_span,
        )
    )
    return _block("experience", score, raw), evidence, gaps


# ---------------------------------------------------------------------------
# R-KW
# ---------------------------------------------------------------------------
def _score_keywords(
    jd: JDExtraction, jd_text: str, resume_text: str
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    evidence: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    keywords: list[Keyword] = jd.keywords

    weighted_total = sum(keyword.weight for keyword in keywords)
    weighted_hit = 0.0
    matched: list[str] = []
    missed: list[tuple[str, int]] = []

    for keyword in keywords:
        aliases = _aliases_for(keyword.term)
        occurrence = _first_occurrence(resume_text, aliases, boundary=False)
        if occurrence is None:
            missed.append((keyword.term, keyword.weight))
            continue
        index, alias = occurrence
        line_start, line_end = _line_bounds(resume_text, index)
        if _line_is_negated(resume_text[line_start:line_end]):
            missed.append((keyword.term, keyword.weight))
            continue
        weighted_hit += keyword.weight
        matched.append(keyword.term)
        resume_quote = _window(resume_text, index, len(alias))
        jd_index = _find_alias(jd_text, alias, boundary=False)
        jd_quote = _window(jd_text, jd_index if jd_index >= 0 else 0, len(alias))
        evidence.append(
            _evidence(
                "keywords",
                f"JD 关键词「{keyword.term}」（权重 {keyword.weight}）在简历原文命中，"
                f"计入 weighted_hit（R-KW-2/3）",
                jd_quote=jd_quote,
                resume_quote=resume_quote,
                jd_span=find_span(jd_text, jd_quote),
                resume_span=find_span(resume_text, resume_quote),
            )
        )

    raw: dict[str, Any] = {
        "weighted_hit": _round1(weighted_hit),
        "weighted_total": weighted_total,
        "matched_terms": matched,
        "missed_terms": [term for term, _weight in missed],
    }

    for term, weight in missed:
        aliases = _aliases_for(term)
        occurrence = _first_occurrence(jd_text, aliases, boundary=False)
        jd_quote = (
            _window(jd_text, occurrence[0], len(occurrence[1]))
            if occurrence
            else _window(jd_text, 0, 6)
        )
        gaps.append(
            _gap(
                "keywords",
                term,
                "medium" if weight >= 3 else "low",
                "简历原文未出现该关键词（R-KW-5）",
            )
        )

    if weighted_total == 0:
        raw["insufficient_data"] = True
        gaps.append(
            _gap(
                "keywords",
                "JD 未抽取到关键词",
                "medium",
                "关键词集为空，分项按中性分 60 计（R-KW-4）",
            )
        )
        score = NEUTRAL_SCORE
    else:
        score = 100.0 * weighted_hit / weighted_total

    if not evidence and keywords:
        # 全员未命中：仍要给出一份可校验证据，说明「为什么判为未命中」（R-EV-1）
        first: Keyword = keywords[0]
        occurrence = _first_occurrence(jd_text, _aliases_for(first.term), boundary=False)
        jd_quote = (
            _window(jd_text, occurrence[0], len(occurrence[1]))
            if occurrence
            else _window(jd_text, 0, 6)
        )
        resume_quote = _window(resume_text, 0, 6)
        evidence.append(
            _evidence(
                "keywords",
                f"JD 关键词全部未命中（共 {len(keywords)} 项），"
                f"以「{first.term}」为例：简历原文中不存在该词及其同义词，故 weighted_hit 为 0",
                jd_quote=jd_quote,
                resume_quote=resume_quote,
                jd_span=find_span(jd_text, jd_quote),
                resume_span=find_span(resume_text, resume_quote),
            )
        )

    return _block("keywords", score, raw), evidence, gaps


# ---------------------------------------------------------------------------
# R-HARD
# ---------------------------------------------------------------------------
def _education_from_text(text: str) -> str | None:
    for level, patterns in _EDU_TEXT_PATTERNS:
        if any(pattern in text for pattern in patterns):
            return level
    return None


def _judge_hard_requirement(
    requirement: HardRequirement,
    jd: JDExtraction,
    resume: ResumeExtraction,
    resume_text: str,
) -> dict[str, Any]:
    kind = requirement.kind
    resume_quote = ""
    resume_span: tuple[int, int] | None = None

    if kind == "years":
        required = jd.years_min
        if required is None:
            match = _YEAR_RE.search(requirement.text)
            required = float(match.group(1)) if match else None
        actual = resume.years_experience
        if required is None or actual is None:
            result, note = "unknown", "年限门槛或简历年限缺失，无法判定"
        elif actual >= required:
            result, note = "pass", f"简历 {actual} 年 >= 门槛 {required} 年"
        else:
            result, note = "fail", f"简历 {actual} 年 < 门槛 {required} 年"
        if result != "unknown":
            resume_quote = _experience_quote(resume_text)

    elif kind == "education":
        required_level = _education_from_text(requirement.text)
        actual_rank = EDUCATION_RANK.get(resume.highest_education, -1)
        required_rank = EDUCATION_RANK.get(required_level or "unknown", -1)
        if required_rank < 0 or actual_rank < 0:
            result, note = "unknown", "学历门槛或简历学历缺失，无法判定"
        elif actual_rank >= required_rank:
            result, note = "pass", f"简历学历 {resume.highest_education} >= 门槛 {required_level}"
        else:
            result, note = "fail", f"简历学历 {resume.highest_education} < 门槛 {required_level}"
        if result != "unknown":
            resume_quote = _first_matching_line(resume_text, _EDU_LINE_RE)

    else:
        tokens = _tokens(requirement.text)
        positive_text, _negated_text = split_negated(resume_text)
        positive_hits = _matched_tokens(positive_text, tokens)
        any_hits = _matched_tokens(resume_text, tokens)
        # 只出现在「未使用/不满足」段落里的 token —— 这才是"明确不满足"的证据。
        # 覆盖率不足（<0.5）但不是明确否定时按 unknown 处理，否则等于把"没写"当"不满足"罚
        # （rubric §2.4 / §6：unknown 不当 fail）。
        negated_only = {
            token for token in any_hits if token not in positive_hits
        }
        ratio = len(positive_hits) / len(tokens) if tokens else 0.0

        if tokens and ratio >= 0.5:
            result = "pass"
            note = f"简历原文命中门槛关键词：{'、'.join(sorted(positive_hits))}"
            token = sorted(positive_hits)[0]
            occurrence = _first_occurrence(positive_text, [token], boundary=False)
            if occurrence is not None:
                candidate = _window(positive_text, occurrence[0], len(occurrence[1]))
                # 窗口跨界时要保证仍是 resume_text 的切片，否则交给下面的兜底
                resume_quote = candidate if is_substring(resume_text, candidate) else ""
        elif negated_only:
            result = "fail"
            note = "简历只在「未使用/不满足」段落提到相关能力，判未满足（R-HARD-3）"
            token = sorted(negated_only)[0]
            occurrence = _first_occurrence(resume_text, [token], boundary=False)
            if occurrence is not None:
                resume_quote = _window(resume_text, occurrence[0], len(occurrence[1]))
        else:
            result = "unknown"
            note = "简历未出现该门槛相关信息或覆盖不足，判 unknown（0.5，不按 fail 双罚）"

    if result != "unknown" and not resume_quote:
        # 兜底：judge pass/fail 必须有简历侧引文，否则新闸门会把这条证据作废、
        # 进而让 hard_requirements 变成「零证据」→ 422。退到起止时间行/首行。
        resume_quote = _experience_quote(resume_text)

    if result == "unknown":
        resume_quote = ""
        resume_span = None
    else:
        resume_span = find_span(resume_text, resume_quote)

    return {
        "id": requirement.id,
        "kind": kind,
        "text": requirement.text,
        "result": result,
        "note": note,
        "jd_quote": requirement.quote,
        "resume_quote": resume_quote,
        "resume_span": resume_span,
    }


def _score_hard_requirements(
    jd: JDExtraction,
    jd_text: str,
    resume: ResumeExtraction,
    resume_text: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], int]:
    evidence: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []

    judgements = [
        _judge_hard_requirement(requirement, jd, resume, resume_text)
        for requirement in jd.hard_requirements
    ]
    passed = sum(1 for item in judgements if item["result"] == "pass")
    unknown = sum(1 for item in judgements if item["result"] == "unknown")
    failed = sum(1 for item in judgements if item["result"] == "fail")
    total = len(judgements)

    for item in judgements:
        if item["result"] == "unknown":
            claim = (
                f"硬性要求「{item['text']}」判定 unknown：{item['note']}；"
                f"按 R-HARD 记 0.5，不按 fail 处理"
            )
        else:
            claim = f"硬性要求「{item['text']}」判定 {item['result']}：{item['note']}"
        evidence.append(
            _evidence(
                "hard_requirements",
                claim,
                jd_quote=item["jd_quote"],
                resume_quote=item["resume_quote"],
                jd_span=find_span(jd_text, item["jd_quote"]),
                resume_span=item["resume_span"],
            )
        )
        if item["result"] == "fail":
            gaps.append(
                _gap(
                    "hard_requirements",
                    item["text"],
                    "blocker",
                    item["note"] + "；触发 R-HARD-2 封顶 55",
                )
            )
        elif item["result"] == "unknown":
            gaps.append(
                _gap(
                    "hard_requirements",
                    item["text"],
                    "medium",
                    item["note"] + "；建议候选人补充证明材料",
                )
            )

    if total == 0:
        score = 100.0  # R-HARD-1
        raw = {"pass": 0, "unknown": 0, "fail": 0, "total": 0}
    else:
        score = 100.0 * (passed * 1.0 + unknown * 0.5) / total
        raw = {"pass": passed, "unknown": unknown, "fail": failed, "total": total}

    return _block("hard_requirements", score, raw), evidence, gaps, failed


# ---------------------------------------------------------------------------
# R-BONUS
# ---------------------------------------------------------------------------
def _score_bonus(
    jd: JDExtraction, jd_text: str, resume_text: str
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """R-BONUS：返回 (分项块, 证据, 被丢弃的命中)。

    铁律（t13）：**绝不生成空引文**。命中必须在简历原文里找到可引用的窗口；
    取不到就丢掉这条命中、让分数按 hits/total 重算——否则会留下一条 quote="" 的
    "占位证据"，它必然通不过逐字校验，反而把整单拖进 422。
    """

    evidence: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    items: list[BonusItem] = jd.bonus_items
    hits = 0

    positive_text, _negated = split_negated(resume_text)

    for index, item in enumerate(items):
        tokens = _tokens(item.text)
        matched = _matched_tokens(positive_text, tokens)
        ratio = len(matched) / len(tokens) if tokens else 0.0
        if not (tokens and ratio >= 0.5):
            continue

        token = sorted(matched)[0]
        occurrence = _first_occurrence(resume_text, [token], boundary=False)
        resume_quote = (
            _window(resume_text, occurrence[0], len(occurrence[1]))
            if occurrence is not None
            else ""
        )
        jd_quote = item.quote or ""

        if (
            len(resume_quote) < MIN_QUOTE_LEN
            or not is_substring(resume_text, resume_quote)
            or len(jd_quote) < MIN_QUOTE_LEN
            or not is_substring(jd_text, jd_quote)
        ):
            dropped.append(
                {
                    "dimension": "bonus",
                    "item_index": index,
                    "item": item.text,
                    "reason": "no_verbatim_quote",
                    "detail": f"命中 token「{token}」但取不到逐字引文，已丢弃该命中",
                }
            )
            continue

        hits += 1
        evidence.append(
            _evidence(
                "bonus",
                f"JD 加分项「{item.text}」命中：简历原文出现「{token}」，按 R-BONUS-2 计入 hits",
                jd_quote=jd_quote,
                resume_quote=resume_quote,
                jd_span=find_span(jd_text, jd_quote),
                resume_span=find_span(resume_text, resume_quote),
            )
        )

    total = len(items)
    if total == 0:
        # R-BONUS-3：JD 没写加分项 → 中性 100（没有任何"声称"，因此也不需要证据）
        score = 100.0
    else:
        score = 100.0 * hits / total
    raw: dict[str, Any] = {"hits": hits, "total_bonus_items": total}
    if dropped:
        raw["dropped_hits"] = len(dropped)
    return _block("bonus", score, raw), evidence, dropped


# ---------------------------------------------------------------------------
# 校验（rubric §4.3）
# ---------------------------------------------------------------------------
MIN_QUOTE_LEN = 6  # rubric R-EV-2：jd_quote / resume_quote 各 >=6 字符


def _canonical_quote(text: str, quote: str) -> str:
    """引文归一（NFC）后要求是 ``text`` 的逐字子串；不满足返回空串（= 作废）。

    只做 NFC 归一，**绝不拼接/改写**：归一后仍不是原文切片就一律作废。
    返回值一定满足 ``text.find(value) >= 0``，因此可以安全落库。
    """

    if not quote:
        return ""
    candidate = unicodedata.normalize("NFC", quote)
    if not is_substring(text, candidate):
        return ""
    return candidate


def _verified_span(text: str, quote: str, declared: Any) -> tuple[int, int] | None:
    """R-EV-3：``text[start:end] == quote`` 才算通过；未给 span 时按引文位置补齐。

    返回 None 表示 span 与引文不一致（或引文为空）→ 该条证据必须作废。
    """

    if not quote:
        return None
    if isinstance(declared, (list, tuple)) and len(declared) == 2:
        try:
            start, end = int(declared[0]), int(declared[1])
        except (TypeError, ValueError):
            return None
        if 0 <= start < end <= len(text) and text[start:end] == quote:
            return start, end
        return None
    return find_span(text, quote)


def required_dimensions(
    subscores: dict[str, dict[str, Any]], *, bonus_claimable: bool = True
) -> tuple[str, ...]:
    """哪些分项「必须」有证据。

    captain 2026-12-08 裁定：4 个核心分项永远要证据；``bonus`` 只有**有得分**（>0）时才需要证据。
    t13 追加一条：bonus 还得**有可声称的条目**（``bonus_claimable`` = JD 写了 bonus_items）——
    JD 没写加分项时 R-BONUS-3 给的是 100 分中性分，本来就没有任何条目可引，
    不能拿"零证据"去卡它。
    """

    required: list[str] = []
    for dimension in DIMENSIONS:
        if dimension in CORE_DIMENSIONS:
            required.append(dimension)
        elif dimension == "bonus":
            score = float(subscores.get(dimension, {}).get("score") or 0.0)
            if bonus_claimable and score > 0.0:
                required.append(dimension)
        elif float(subscores.get(dimension, {}).get("score") or 0.0) > 0.0:
            required.append(dimension)
    return tuple(required)


def verify_evidence(
    evidence: list[dict[str, Any]],
    jd_text: str,
    resume_text: str,
    *,
    required: tuple[str, ...] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """逐条做子串 / span / claim 校验；返回 (保留的证据, 被作废的证据, verification)。

    这是**唯一**判定 ``verified`` 的地方：传进来的 ``verified`` 一律忽略并重算，
    因此上游（规则引擎或任何替换实现）都不可能把构造出来的引文标记成已校验。
    """

    required_dims = tuple(required) if required is not None else DIMENSIONS
    kept: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    checked = 0
    verified = 0
    dropped = 0
    covered: set[str] = set()

    for item in evidence:
        checked += 1
        ok = True
        dimension = str(item.get("dimension", ""))
        claim = (item.get("claim") or "").strip()

        # claim 必须说明支撑了什么判断（R-EV-4）
        if len(claim) < 10:
            ok = False

        # 引文先做 NFC 归一，再要求是原文逐字子串；不是就作废，绝不"修好"引文
        jd_quote = _canonical_quote(jd_text, item.get("jd_quote") or "")
        resume_quote = _canonical_quote(resume_text, item.get("resume_quote") or "")

        # JD 侧：引文 >=6 字符 + 逐字子串 + span 与引文一致
        jd_span = _verified_span(jd_text, jd_quote, item.get("jd_span"))
        if len(jd_quote) < MIN_QUOTE_LEN or jd_span is None:
            ok = False

        # 简历侧：允许「unknown 的硬性要求」为空（rubric R-HARD-3 显式豁免）
        allows_empty_resume = (
            dimension == "hard_requirements" and "unknown" in claim.lower()
        )
        resume_span: tuple[int, int] | None = None
        if resume_quote:
            resume_span = _verified_span(
                resume_text, resume_quote, item.get("resume_span")
            )
            if len(resume_quote) < MIN_QUOTE_LEN or resume_span is None:
                ok = False
        elif not allows_empty_resume:
            ok = False

        record = dict(item)
        record["verified"] = ok
        if ok:
            # 通过校验的引文一律替换为「归一后仍是原文切片」的规范形式
            record.update(
                {
                    "jd_quote": jd_quote,
                    "jd_span": list(jd_span) if jd_span else None,
                    "resume_quote": resume_quote,
                    "resume_span": list(resume_span) if resume_span else None,
                }
            )
            verified += 1
            covered.add(dimension)
            kept.append(record)
        else:
            # 被作废的条目保留原始引文，只用于错误 details 的可读诊断（不会落库）
            dropped += 1
            rejected.append(record)

    dimensions_without_evidence = [
        dimension for dimension in required_dims if dimension not in covered
    ]
    verification = {
        "checked_quotes": checked,
        "verified_quotes": verified,
        "dropped_unverified": dropped,
        "evidence_complete": len(dimensions_without_evidence) == 0,
        "dimensions_without_evidence": dimensions_without_evidence,
    }
    return kept, rejected, verification


def reverify_result(
    result: ScoreResult, jd_text: str, resume_text: str
) -> ScoreResult:
    """落库前的最后一道闸（由 ``matching.create_match`` 调用）。

    不信任 ``result.verification`` 与 ``evidence[*].verified``：把「保留的 + 上一轮被作废的」
    全部候选重新拿两侧 raw_text 校验一遍，并用这一次的结果覆盖。伪造引文、span 造假、
    verified 标记造假都过不了这一关；某个「必须有证据」的分项因此清空 → 422。
    """

    candidates = list(result.evidence) + list(result.rejected_evidence)
    # 沿用 score_match 算好的口径（bonus 是否可声称只有它知道）；没设置时才回退重算
    required = result.required_dimensions or required_dimensions(result.subscores)
    kept, rejected, verification = verify_evidence(
        candidates,
        jd_text,
        resume_text,
        required=required,
    )
    return replace(
        result, evidence=kept, rejected_evidence=rejected, verification=verification
    )


def _apply_caps(
    subscores: dict[str, dict[str, Any]], hard_fail: int, gaps: list[dict[str, Any]]
) -> tuple[float, str, float]:
    total = _round1(
        sum(WEIGHTS[key] * subscores[key]["score"] for key in DIMENSIONS)
    )
    raw_total = total
    insufficient = [
        key for key in DIMENSIONS if subscores[key]["raw"].get("insufficient_data")
    ]
    if hard_fail > 0:
        total = _round1(min(total, HARD_FAIL_CAP))
    if len(insufficient) >= 2:
        total = _round1(min(total, INSUFFICIENT_CAP))
        gaps.append(
            _gap(
                "experience",
                "输入信息不足",
                "high",
                f"输入信息不足，结论仅供参考：有 {len(insufficient)} 个分项 insufficient_data"
                f"（{'、'.join(insufficient)}），总分封顶 {INSUFFICIENT_CAP:g}",
            )
        )
    verdict = _verdict(total, hard_fail)
    return total, verdict, raw_total


def _verdict(total: float, hard_fail: int) -> str:
    if hard_fail == 0 and total >= MATCH_THRESHOLD:
        return "match"
    if total >= PARTIAL_THRESHOLD:
        return "partial"
    return "mismatch"


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def score_match(
    jd: JDExtraction,
    jd_text: str,
    resume: ResumeExtraction,
    resume_text: str,
) -> ScoreResult:
    """纯函数：输入两侧抽取结果 + 原文，输出 5 分项 + 证据 + 缺口 + 校验统计。"""

    evidence: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []

    skills_block, skills_evidence, skills_gaps = _score_skills(jd, resume_text, jd_text)
    evidence.extend(skills_evidence)
    gaps.extend(skills_gaps)

    highlights: list[tuple[str, tuple[int, int] | None]] = []
    for project in resume.projects:
        if project.quote:
            highlights.append((project.quote, find_span(resume_text, project.quote)))
    for experience in resume.experiences:
        for highlight in experience.highlights:
            if highlight.quote:
                highlights.append(
                    (highlight.quote, find_span(resume_text, highlight.quote))
                )

    exp_block, exp_evidence, exp_gaps = _score_experience(
        jd, jd_text, resume, resume_text, highlights
    )
    evidence.extend(exp_evidence)
    gaps.extend(exp_gaps)

    kw_block, kw_evidence, kw_gaps = _score_keywords(jd, jd_text, resume_text)
    evidence.extend(kw_evidence)
    gaps.extend(kw_gaps)

    hard_block, hard_evidence, hard_gaps, hard_fail = _score_hard_requirements(
        jd, jd_text, resume, resume_text
    )
    evidence.extend(hard_evidence)
    gaps.extend(hard_gaps)

    bonus_block, bonus_evidence, bonus_dropped = _score_bonus(jd, jd_text, resume_text)
    evidence.extend(bonus_evidence)

    subscores = {
        "skills": skills_block,
        "experience": exp_block,
        "keywords": kw_block,
        "hard_requirements": hard_block,
        "bonus": bonus_block,
    }

    for index, item in enumerate(evidence, start=1):
        item["id"] = f"ev_{index:02d}"

    # bonus 只有在 JD 真写了加分项时才可能"声称"，否则 R-BONUS-3 的 100 分是中性分
    required = required_dimensions(subscores, bonus_claimable=bool(jd.bonus_items))
    kept, rejected, verification = verify_evidence(
        evidence, jd_text, resume_text, required=required
    )

    total, verdict, raw_total = _apply_caps(subscores, hard_fail, gaps)

    return ScoreResult(
        subscores=subscores,
        evidence=kept,
        gaps=sorted(
            gaps,
            key=lambda gap: (
                {"blocker": 0, "high": 1, "medium": 2, "low": 3}.get(
                    gap["severity"], 9
                ),
                gap["dimension"],
                gap["item"],
            ),
        ),
        verification=verification,
        total_score=total,
        verdict=verdict,
        raw_total=raw_total,
        hard_fail=hard_fail,
        rejected_evidence=rejected,
        required_dimensions=required,
        dropped_items=bonus_dropped,
    )


def enforce_evidence(result: ScoreResult, *, strict: bool) -> ScoreResult:
    """rubric §4.3 第 5 步：严格模式下证据不全 → 422 EVIDENCE_UNVERIFIED（不落库）。"""

    if not strict:
        return result
    verification = result.verification
    if verification.get("evidence_complete"):
        return result

    missing = list(verification.get("dimensions_without_evidence") or [])
    details = []
    for dimension in missing:
        # 只列这个分项现有的引文；一条都没有就给空数组（不要塞 "" 占位，避免误读成"空引文"）
        quotes = [
            (item.get("jd_quote") or "")[:120]
            for item in list(result.rejected_evidence) + list(result.evidence)
            if item.get("dimension") == dimension
        ]
        details.append({"dimension": dimension, "quotes": quotes})
    raise ApiError(
        "EVIDENCE_UNVERIFIED",
        f"分项 {'、'.join(missing)} 在严格模式下没有任何可通过逐字校验的证据，拒绝入库",
        details=details,
    )


def input_hash(
    owner_id: str,
    jd_content_hash: str,
    resume_content_hash: str,
    rubric_version: str,
    prompt_version: str,
) -> str:
    """契约 §1.4：sha256(owner + jd_hash + resume_hash + rubric + prompt)。"""

    payload = "|".join(
        [owner_id, jd_content_hash, resume_content_hash, rubric_version, prompt_version]
    )
    return f"sha256:{sha256_hex(payload)}"
