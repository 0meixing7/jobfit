"""开发用种子数据：让看板 / 匹配页有真实可点的数据。

用法::

    cd jobfit/backend
    python scripts/seed_demo.py

默认写 ``sqlite+pysqlite:///./jobfit.db``（可用 JOBFIT_DATABASE_URL 覆盖）。
MVP 没有 POST /resumes、POST /applications 端点，所以这里直接用数据层造数据。
"""

from __future__ import annotations

import sys
import uuid
from datetime import timedelta
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import select  # noqa: E402

from jobfit_api.config import DEV_USER_ID, Settings  # noqa: E402
from jobfit_api.db import init_engine  # noqa: E402
from jobfit_api.models import ApplicationRow, JDRow, utcnow  # noqa: E402
from jobfit_api.presenters import iso_z  # noqa: E402
from jobfit_api.services.matching import create_match  # noqa: E402
from tests.data import (  # noqa: E402
    JD_EXTRACTION,
    JD_TEXT,
    OTHER_JD_TEXT,
    seed_jd,
    seed_other_resume,
    seed_strong_resume,
    seed_weak_resume,
)


def main() -> int:
    settings = Settings.from_env()
    engine, session_factory = init_engine(
        settings.database_url, echo=settings.sql_echo
    )
    session = session_factory()
    try:
        existing_jds = session.execute(select(JDRow)).scalars().all()
        scorable = [
            row
            for row in existing_jds
            if row.extract_status == "succeeded" and row.extracted
        ]
        # 关键：判断"能不能打分"，而不是"库空不空"。老库里有 pending JD 时也要补种，
        # 否则 seed 完直接打开前端，POST /matches 会报「JD 尚未成功抽取」。
        if scorable:
            print(
                f"数据库里已有可打分的 JD（共 {len(existing_jds)} 条，"
                f"succeeded {len(scorable)} 条），跳过种子。"
            )
            return 0
        if existing_jds:
            print(
                f"已有 {len(existing_jds)} 条 JD 但都不是 succeeded，"
                "补种一份可打分的演示数据…"
            )

        # 1) 先种 pending 的 JD（状态示例）：先插入 → 在 created_at DESC 列表里排在后面
        other_jd = seed_jd(
            session,
            owner_id=DEV_USER_ID,
            raw_text=OTHER_JD_TEXT,
            extraction=None,
            extract_status="pending",
        )
        # 2) 再种「已抽取完成」的 JD：固定 fixture 直接写 extracted，
        #    extract_status=succeeded，**不调模型、不烧额度**，离线也能演示匹配
        jd = seed_jd(
            session, owner_id=DEV_USER_ID, raw_text=JD_TEXT, extraction=JD_EXTRACTION
        )
        strong = seed_strong_resume(session, owner_id=DEV_USER_ID)
        weak = seed_weak_resume(session, owner_id=DEV_USER_ID)
        other_resume = seed_other_resume(session, owner_id=DEV_USER_ID)

        strong_match, _run, _rerun, _latency = create_match(
            session,
            owner_id=DEV_USER_ID,
            request_id=str(uuid.uuid4()),
            jd=jd,
            resume=strong,
            strict_evidence=True,
        )

        now = utcnow()
        applications = [
            ApplicationRow(
                owner_id=DEV_USER_ID,
                match_id=strong_match.id,
                jd_id=jd.id,
                resume_id=strong.id,
                status="interview",
                channel="官网",
                applied_at=now - timedelta(days=5),
                next_action_at=now + timedelta(days=1),
                notes="一面 12/16 14:00，准备 Agent 评估体系回答",
            ),
            ApplicationRow(
                owner_id=DEV_USER_ID,
                match_id=None,
                jd_id=other_jd.id,
                resume_id=other_resume.id,
                status="todo",
                channel="内推",
                notes="待补简历版本",
            ),
            ApplicationRow(
                owner_id=DEV_USER_ID,
                match_id=None,
                jd_id=jd.id,
                resume_id=weak.id,
                status="applied",
                channel="BOSS",
                applied_at=now - timedelta(days=2),
                next_action_at=now + timedelta(days=3),
                notes="等 HR 回复",
            ),
        ]
        session.add_all(applications)
        session.commit()

        print("种子完成：")
        print(
            f"  jd        {jd.id}  {jd.title}"
            f"（extract_status={jd.extract_status}）← 用它打分"
        )
        print(
            f"  jd        {other_jd.id}  {other_jd.title}"
            f"（extract_status={other_jd.extract_status}）← 状态示例，不可打分"
        )
        print(f"  resume    {strong.id}  {strong.name}（强画像，4 年）")
        print(f"  resume    {weak.id}  {weak.name}（弱画像，1.2 年，is_default）")
        print(
            f"  resume    {other_resume.id}  {other_resume.name}"
            "（extract_status=pending 是**故意留的未抽取样本**，不是抽取失败）"
        )
        print(
            f"  match     {strong_match.id}  total={strong_match.total_score}"
            f" verdict={strong_match.verdict}"
        )
        print(f"  apps      {len(applications)} 条（interview / todo / applied）")
        print(f"  created_at {iso_z(strong_match.created_at)}")
        print()
        print("启动后端： uvicorn jobfit_api.asgi:app --reload --port 8000")
        print("看板列表： curl http://127.0.0.1:8000/api/v1/applications")
        print()
        print("离线直接打分（复制粘贴，不消耗模型额度）：")
        print(
            "  curl -s -X POST http://127.0.0.1:8000/api/v1/matches"
            " -H 'Content-Type: application/json'"
            f" -H 'X-Dev-User: {DEV_USER_ID}'"
            f' -d \'{{"jd_id":"{jd.id}","resume_id":"{strong.id}"}}\''
        )
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
