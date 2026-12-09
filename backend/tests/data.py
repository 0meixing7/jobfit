"""测试数据与直接入库的种子函数。

说明：MVP 没有 POST /resumes、POST /applications 端点（captain 定的范围），
所以简历/投递记录由这里的种子函数通过数据层写入，供端点测试使用。
所有 quote 都是对应 raw_text 的逐字子串（否则评分器会把证据判为未通过）。
"""

from __future__ import annotations

import uuid
from typing import Any

from jobfit_api.config import DEV_USER_ID
from jobfit_api.models import (
    ApplicationRow,
    JDRow,
    MatchRow,
    ResumeRow,
    RunRow,
    utcnow,
)
from jobfit_api.normalize import normalize_text


def unique_hash() -> str:
    """``sha256:<64 hex>`` 形式的唯一摘要（便于同一测试里造多条记录）。"""

    return "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex


# ---------------------------------------------------------------------------
# JD 原文 + 抽取结果（与 docs/contracts.md §3.3 示例同一对输入）
# ---------------------------------------------------------------------------
JD_TEXT = """AI Agent 研发工程师
美团 · 北京
岗位职责
1. 负责 AI Agent 应用的创新架构设计与核心模块研发，构建和优化 Agentic 交互逻辑与智能决策引擎。
2. 推动 AI Agent 的工程化落地，设计和实现高效的 Agentic 工作流。
3. 构建和探索面向 Agent 的评估体系与方法。
岗位基本要求
1. 3 年以上后端或算法工程经验。
2. 熟练掌握 Python，熟悉 LangChain / LangGraph 等 Agent 框架。
3. 有 RAG 检索增强与向量数据库实战经验。
加分项
1. 有 LLM 应用线上稳定性治理经验。
2. 有论文或开源项目。"""

JD_EXTRACTION: dict[str, Any] = {
    "company": "美团",
    "title": "AI Agent 研发工程师",
    "location": "北京",
    "seniority": "senior",
    "employment_type": "full_time",
    "years_min": 3,
    "years_max": None,
    "education_min": "bachelor",
    "must_skills": [
        {"name": "Python", "quote": "熟练掌握 Python"},
        {
            "name": "LangGraph",
            "quote": "熟悉 LangChain / LangGraph 等 Agent 框架",
        },
        {"name": "RAG", "quote": "有 RAG 检索增强与向量数据库实战经验"},
    ],
    "nice_skills": [
        {"name": "LLM 稳定性治理", "quote": "有 LLM 应用线上稳定性治理经验"}
    ],
    "hard_requirements": [
        {
            "id": "hr_1",
            "text": "3 年以上后端或算法工程经验",
            "kind": "years",
            "quote": "3 年以上后端或算法工程经验",
        },
        {
            "id": "hr_2",
            "text": "熟悉 LangChain / LangGraph 等 Agent 框架",
            "kind": "other",
            "quote": "熟悉 LangChain / LangGraph 等 Agent 框架",
        },
    ],
    "bonus_items": [{"text": "有论文或开源项目", "quote": "有论文或开源项目"}],
    "keywords": [
        {"term": "Agent", "weight": 3},
        {"term": "RAG", "weight": 2},
        {"term": "LangGraph", "weight": 2},
        {"term": "评估体系", "weight": 1},
        {"term": "向量数据库", "weight": 1},
    ],
    "responsibilities": [
        {
            "text": "Agentic 交互逻辑与智能决策引擎",
            "quote": "构建和优化 Agentic 交互逻辑与智能决策引擎",
        }
    ],
    "language": "zh",
}

OTHER_JD_TEXT = """数据分析师
某电商公司 · 上海
岗位职责
1. 负责业务指标体系建设与看板搭建。
2. 支持用户增长分析与 AB 测试复盘。
岗位基本要求
1. 3 年以上数据分析相关经验。
2. 熟练掌握 SQL 与 BI 工具。"""


# ---------------------------------------------------------------------------
# 简历：弱画像（1.2 年，实习为主，技能多在清单里）
# ---------------------------------------------------------------------------
RESUME_TEXT = """梅兴（去标识化画像：本人简历，仅保留技术事实）
求职意向：AI Agent 开发工程师（实习 / 应届）｜本科 · 2025 届 · 南京
教育
三江学院 · 本科 · 2021.09 - 2025.06
实习
2024.06 - 2025.02 某电商 SaaS 公司 · 算法应用开发实习生
- 搭建 text2sql Agent：自然语言 → SQL → 执行 → 图表，面向 12 张表的电商库
- 用 Streamlit 做单页界面，配 CLI 与评测脚本
项目
2025.03 - 至今 个人项目 unified_agent
- LangGraph 分支图（路由 / 闲聊 / ReAct 工具循环 / 人工审批）
- 落盘状态与长期记忆生命周期，幂等主动触发，风险分级审批
技能
- Python 3.10+（类型注解、TypedDict 管状态）
- LangGraph / LangChain：StateGraph、条件边、Checkpointer
- RAG：向量检索 schema 索引（OpenAIEmbeddings / DashScopeEmbeddings）
- prompt 工程、JSON 输出硬约束、temperature=0 确定性生成
明确未使用
- 未使用 Java / Spring、React / Next.js、Kubernetes、Flink 与 PyTorch 微调"""

RESUME_EXTRACTION: dict[str, Any] = {
    "name": "梅兴（去标识化画像）",
    "years_experience": 1.2,
    "highest_education": "bachelor",
    "skills": [
        {
            "name": "Python",
            "years": 1.0,
            "evidence_quote": "Python 3.10+（类型注解、TypedDict 管状态）",
        },
        {
            "name": "LangGraph",
            "years": 1.0,
            "evidence_quote": "LangGraph / LangChain：StateGraph、条件边、Checkpointer",
        },
        {
            "name": "RAG",
            "years": 1.0,
            "evidence_quote": "RAG：向量检索 schema 索引（OpenAIEmbeddings / DashScopeEmbeddings）",
        },
    ],
    "experiences": [
        {
            "company": "某电商 SaaS 公司",
            "title": "算法应用开发实习生",
            "start": "2024-06",
            "end": "2025-02",
            "highlights": [
                {
                    "text": "搭建 text2sql Agent",
                    "quote": "搭建 text2sql Agent：自然语言 → SQL → 执行 → 图表，面向 12 张表的电商库",
                }
            ],
        }
    ],
    "projects": [
        {
            "name": "unified_agent",
            "summary": "LangGraph 分支图编排 + 人工审批",
            "quote": "LangGraph 分支图（路由 / 闲聊 / ReAct 工具循环 / 人工审批）",
        }
    ],
    "certificates": [],
    "languages": ["中文"],
}


# ---------------------------------------------------------------------------
# 简历：强画像（4 年，技能有行为证据，加分项命中）
# ---------------------------------------------------------------------------
STRONG_RESUME_TEXT = """李工（去标识化画像）
求职意向：AI Agent 应用开发工程师｜本科 · 4 年经验
工作经历
2022-06 - 至今 某 SaaS 公司 · AI 应用开发工程师
- 用 LangGraph 编排 Agent 工作流（7 节点 + 条件边回环），接入 RAG 检索与向量数据库
- 负责 Python 服务端与 FastAPI 接口，prompt 工程与 JSON 输出硬约束
- 构建 Agent 评估体系与回归脚本，线上 LLM 稳定性治理
项目
- 开源项目 agent-bench：论文《Agent Evaluation》作者之一
技能
- Python、LangChain、LangGraph、RAG、向量数据库、PostgreSQL、Docker"""

STRONG_RESUME_EXTRACTION: dict[str, Any] = {
    "name": "李工（去标识化画像）",
    "years_experience": 4.0,
    "highest_education": "bachelor",
    "skills": [
        {
            "name": "Python",
            "years": 4.0,
            "evidence_quote": "负责 Python 服务端与 FastAPI 接口，prompt 工程与 JSON 输出硬约束",
        },
        {
            "name": "LangGraph",
            "years": 3.0,
            "evidence_quote": "用 LangGraph 编排 Agent 工作流（7 节点 + 条件边回环），接入 RAG 检索与向量数据库",
        },
        {
            "name": "RAG",
            "years": 2.0,
            "evidence_quote": "接入 RAG 检索与向量数据库",
        },
    ],
    "experiences": [
        {
            "company": "某 SaaS 公司",
            "title": "AI 应用开发工程师",
            "start": "2022-06",
            "end": None,
            "highlights": [
                {
                    "text": "LangGraph Agent 工作流编排",
                    "quote": "用 LangGraph 编排 Agent 工作流（7 节点 + 条件边回环），接入 RAG 检索与向量数据库",
                },
                {
                    "text": "Agent 评估体系与 LLM 稳定性治理",
                    "quote": "构建 Agent 评估体系与回归脚本，线上 LLM 稳定性治理",
                },
            ],
        }
    ],
    "projects": [
        {
            "name": "agent-bench",
            "summary": "开源 Agent 评测基准",
            "quote": "开源项目 agent-bench：论文《Agent Evaluation》作者之一",
        }
    ],
    "certificates": [],
    "languages": ["中文"],
}

OTHER_RESUME_TEXT = """李工（去标识化画像）
求职意向：Java 后端开发工程师｜本科 · 4.5 年经验
工作经历
2021-07 - 2023-08 某支付科技公司 · Java 后端工程师
- 基于 Spring Boot + MyBatis 搭建对账服务，日均 200 万笔
技能
- Java、Spring Boot、MySQL、Redis、Docker"""


# ---------------------------------------------------------------------------
# 中文打分用例（t9）：纯中文的 bonus 项与 hard_requirements(kind=other) 必须能判中
#   —— 旧实现把整段中文当一个 token，"有论文或开源项目" 只能原文整句命中才得分。
# ---------------------------------------------------------------------------
CJK_JD_TEXT = """AI 平台工程师
某科技公司 · 杭州
岗位职责
1. 负责平台侧 Agent 工具链的建设。
2. 参与团队协作与跨部门沟通，推动方案落地。
岗位基本要求
1. 3 年以上后端或算法工程经验。
2. 有团队协作与沟通能力。
加分项
1. 有论文或开源项目。"""

CJK_JD_EXTRACTION: dict[str, Any] = {
    "company": "某科技公司",
    "title": "AI 平台工程师",
    "location": "杭州",
    "seniority": "mid",
    "employment_type": "full_time",
    "years_min": 3,
    "years_max": None,
    "education_min": "bachelor",
    "must_skills": [{"name": "Agent", "quote": "负责平台侧 Agent 工具链的建设"}],
    "nice_skills": [],
    "hard_requirements": [
        {
            "id": "hr_1",
            "text": "3 年以上后端或算法工程经验",
            "kind": "years",
            "quote": "3 年以上后端或算法工程经验",
        },
        {
            "id": "hr_2",
            "text": "有团队协作与沟通能力",
            "kind": "other",
            "quote": "有团队协作与沟通能力",
        },
    ],
    "bonus_items": [{"text": "有论文或开源项目", "quote": "有论文或开源项目"}],
    "keywords": [
        {"term": "Agent", "weight": 2},
        {"term": "工具链", "weight": 1},
        {"term": "沟通", "weight": 1},
    ],
    "responsibilities": [
        {"text": "平台侧 Agent 工具链建设", "quote": "负责平台侧 Agent 工具链的建设"}
    ],
    "language": "zh",
}

CJK_RESUME_TEXT = """王工（去标识化画像）
求职意向：AI 平台工程师｜本科 · 4 年经验
工作经历
2021-07 - 至今 某科技公司 · 平台工程师
- 主导 Agent 工具链建设，发表论文 1 篇，维护开源项目 2 个
- 负责团队协作与跨部门沟通，推动 3 个跨团队方案落地
技能
- Python、Docker、PostgreSQL"""

CJK_RESUME_EXTRACTION: dict[str, Any] = {
    "name": "王工（去标识化画像）",
    "years_experience": 4.0,
    "highest_education": "bachelor",
    "skills": [
        {
            "name": "Python",
            "years": 4.0,
            "evidence_quote": "Python、Docker、PostgreSQL",
        }
    ],
    "experiences": [
        {
            "company": "某科技公司",
            "title": "平台工程师",
            "start": "2021-07",
            "end": None,
            "highlights": [
                {
                    "text": "Agent 工具链与开源产出",
                    "quote": "主导 Agent 工具链建设，发表论文 1 篇，维护开源项目 2 个",
                },
                {
                    "text": "团队协作与跨部门沟通",
                    "quote": "负责团队协作与跨部门沟通，推动 3 个跨团队方案落地",
                },
            ],
        }
    ],
    "projects": [],
    "certificates": [],
    "languages": ["中文"],
}


# ---------------------------------------------------------------------------
# 种子函数（直接走数据层，不经 HTTP）
# ---------------------------------------------------------------------------
def seed_jd(
    session,
    *,
    owner_id: str = DEV_USER_ID,
    raw_text: str = JD_TEXT,
    extraction: dict[str, Any] | None = JD_EXTRACTION,
    extract_status: str = "succeeded",
    **overrides: Any,
) -> JDRow:
    normalized = normalize_text(raw_text)
    stored = extraction if extract_status == "succeeded" else None
    values: dict[str, Any] = {
        "owner_id": owner_id,
        "company": (stored or {}).get("company"),
        "title": (stored or {}).get("title") or "测试岗位",
        "location": (stored or {}).get("location"),
        "seniority": (stored or {}).get("seniority", "unknown"),
        "employment_type": (stored or {}).get("employment_type", "unknown"),
        "years_min": (stored or {}).get("years_min"),
        "years_max": (stored or {}).get("years_max"),
        "education_min": (stored or {}).get("education_min", "unknown"),
        "raw_text": normalized,
        "source_url": "https://example.com/jd/test",
        "source_platform": "test",
        "content_hash": unique_hash(),
        "extract_status": extract_status,
        "extract_error": None,
        "extract_model": "fake-deepseek-chat" if stored else None,
        "prompt_version": "jd-extract-v1.0.0",
        "extracted": stored,
    }
    values.update(overrides)
    row = JDRow(**values)
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def seed_resume(
    session,
    *,
    owner_id: str = DEV_USER_ID,
    raw_text: str = RESUME_TEXT,
    extraction: dict[str, Any] | None = RESUME_EXTRACTION,
    extract_status: str = "succeeded",
    name: str = "测试简历",
    years_experience: float | None = 1.2,
    highest_education: str = "bachelor",
    is_default: bool = True,
    **overrides: Any,
) -> ResumeRow:
    normalized = normalize_text(raw_text)
    stored = extraction if extract_status == "succeeded" else None
    values: dict[str, Any] = {
        "owner_id": owner_id,
        "name": name,
        "file_path": None,
        "raw_text": normalized,
        "content_hash": unique_hash(),
        "years_experience": years_experience,
        "highest_education": highest_education,
        "skills": (stored or {}).get("skills"),
        "experiences": (stored or {}).get("experiences"),
        "extracted": stored,
        "extract_status": extract_status,
        "extract_error": None,
        "is_default": is_default,
    }
    values.update(overrides)
    row = ResumeRow(**values)
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def seed_weak_resume(session, **kwargs: Any) -> ResumeRow:
    return seed_resume(session, **kwargs)


def seed_strong_resume(session, **kwargs: Any) -> ResumeRow:
    kwargs.setdefault("raw_text", STRONG_RESUME_TEXT)
    kwargs.setdefault("extraction", STRONG_RESUME_EXTRACTION)
    kwargs.setdefault("name", "李工-AI Agent 工程师（4 年）")
    kwargs.setdefault("years_experience", 4.0)
    kwargs.setdefault("is_default", False)
    return seed_resume(session, **kwargs)


def seed_other_resume(session, **kwargs: Any) -> ResumeRow:
    kwargs.setdefault("raw_text", OTHER_RESUME_TEXT)
    kwargs.setdefault("extraction", None)
    kwargs.setdefault("extract_status", "pending")
    kwargs.setdefault("name", "李工-Java 后端（4.5 年）")
    kwargs.setdefault("years_experience", 4.5)
    kwargs.setdefault("is_default", False)
    return seed_resume(session, **kwargs)


def seed_match(
    session,
    *,
    jd: JDRow,
    resume: ResumeRow,
    owner_id: str = DEV_USER_ID,
    total_score: float = 85.1,
    verdict: str = "match",
) -> MatchRow:
    run = RunRow(
        owner_id=owner_id,
        purpose="match",
        status="succeeded",
        jd_id=jd.id,
        resume_id=resume.id,
        model="test",
        prompt_version="match-v1.0.0",
        rubric_version="rubric-v1.0.0",
        input_hash=unique_hash(),
        attempt=1,
    )
    session.add(run)
    session.commit()
    session.refresh(run)

    subscores = {
        key: {"weight": weight, "score": 80.0, "raw": {}}
        for key, weight in (
            ("skills", 0.35),
            ("experience", 0.25),
            ("keywords", 0.15),
            ("hard_requirements", 0.2),
            ("bonus", 0.05),
        )
    }
    match = MatchRow(
        owner_id=owner_id,
        jd_id=jd.id,
        resume_id=resume.id,
        run_id=run.id,
        total_score=total_score,
        verdict=verdict,
        subscores=subscores,
        evidence=[
            {
                "id": "ev_01",
                "dimension": "skills",
                "claim": "测试用证据，占位说明命中判断",
                "jd_quote": jd.raw_text[:10],
                "resume_quote": resume.raw_text[:10],
                "jd_span": [0, 10],
                "resume_span": [0, 10],
                "verified": True,
            }
        ],
        gaps=[],
        verification={
            "checked_quotes": 1,
            "verified_quotes": 1,
            "dropped_unverified": 0,
            "evidence_complete": True,
            "dimensions_without_evidence": [],
        },
        rubric_version="rubric-v1.0.0",
        prompt_version="match-v1.0.0",
        model="test",
        input_hash=unique_hash(),
        created_at=utcnow(),
    )
    session.add(match)
    session.commit()
    session.refresh(match)
    return match


def seed_application(
    session,
    *,
    jd: JDRow,
    resume: ResumeRow,
    owner_id: str = DEV_USER_ID,
    status: str = "todo",
    channel: str | None = "官网",
    notes: str | None = "简历已按 JD 调整",
    match: MatchRow | None = None,
) -> ApplicationRow:
    row = ApplicationRow(
        owner_id=owner_id,
        match_id=match.id if match is not None else None,
        jd_id=jd.id,
        resume_id=resume.id,
        status=status,
        channel=channel,
        applied_at=utcnow() if status in {"applied", "interview", "offer"} else None,
        next_action_at=None,
        notes=notes,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


# ---------------------------------------------------------------------------
# t10：真实模型（deepseek-chat）输出复现 —— 枚举字段的中文值
#   REAL_JD_PAYLOAD_TEXT 是 captain 实测时用的原始 payload（一字未改）；
#   REAL_MODEL_JD_EXTRACTION 是按那次 502 报错复现的最小响应：
#   除枚举字段保留模型原样的中文值外，其余结构与合法抽取结果一致。
#   （没有联网录制，这是"可复现报错"的 fixture，不是抓包原始字节。）
# ---------------------------------------------------------------------------
REAL_JD_PAYLOAD_TEXT = (
    "招聘 AI Agent 开发工程师。要求：熟练掌握 Python，熟悉 LangChain / LangGraph 等 Agent 框架，"
    "有 RAG 检索增强与向量数据库实战经验，3 年以上后端或算法工程经验。"
)

REAL_MODEL_JD_EXTRACTION: dict[str, Any] = {
    "company": "测试公司",
    "title": "AI Agent 开发工程师",
    "location": None,
    "seniority": "不限",  # 模型原样：中文 → unknown
    "employment_type": "全职",  # → full_time
    "years_min": 3,
    "years_max": None,
    "education_min": "本科",  # → bachelor（captain 报 502 的那一项）
    "must_skills": [
        {"name": "Python", "quote": "熟练掌握 Python"},
        {
            "name": "LangGraph",
            "quote": "熟悉 LangChain / LangGraph 等 Agent 框架",
        },
        {"name": "RAG", "quote": "有 RAG 检索增强与向量数据库实战经验"},
    ],
    "nice_skills": [],
    "hard_requirements": [
        {
            "id": "hr_1",
            "text": "3 年以上后端或算法工程经验",
            "kind": "年限",  # → years
            "quote": "3 年以上后端或算法工程经验",
        }
    ],
    "bonus_items": [],
    "keywords": [
        {"term": "Agent", "weight": 3},
        {"term": "RAG", "weight": 2},
        {"term": "LangGraph", "weight": 2},
    ],
    "responsibilities": [
        {
            "text": "Agent 框架",
            "quote": "熟悉 LangChain / LangGraph 等 Agent 框架",
        }
    ],
    "language": "中文",  # → zh
}
