"""契约字段集合：用于「响应字段与 docs/contracts.md 逐字一致」的断言。"""

from __future__ import annotations

# contract §3.3 POST /jds → 201
JD_KEYS = {
    "id",
    "owner_id",
    "company",
    "title",
    "location",
    "seniority",
    "employment_type",
    "years_min",
    "years_max",
    "education_min",
    "source_url",
    "source_platform",
    "content_hash",
    "raw_text",
    "extract_status",
    "extract_error",
    "extract_model",
    "prompt_version",
    "extracted",
    "created_at",
    "updated_at",
    "deduped",
}

# contract §3.10 POST /matches → 201
MATCH_KEYS = {
    "id",
    "jd_id",
    "resume_id",
    "run_id",
    "rerun_of",
    "total_score",
    "verdict",
    "subscores",
    "gaps",
    "evidence",
    "verification",
    "rubric_version",
    "prompt_version",
    "model",
    "input_hash",
    "latency_ms",
    "created_at",
}

# contract §5.2
SUBSCORE_KEYS = {"skills", "experience", "keywords", "hard_requirements", "bonus"}
SUBSCORE_BLOCK_KEYS = {"weight", "score", "raw"}

# contract §5.3
EVIDENCE_KEYS = {
    "id",
    "dimension",
    "claim",
    "jd_quote",
    "resume_quote",
    "jd_span",
    "resume_span",
    "verified",
}

# contract §5.4
VERIFICATION_KEYS = {
    "checked_quotes",
    "verified_quotes",
    "dropped_unverified",
    "evidence_complete",
    "dimensions_without_evidence",
}

# contract §5.5
GAP_KEYS = {"dimension", "item", "severity", "note"}

# contract §2
ERROR_KEYS = {"code", "message", "details", "request_id"}

# contract §3.15
APPLICATION_ITEM_KEYS = {
    "id",
    "jd_id",
    "resume_id",
    "status",
    "channel",
    "applied_at",
    "next_action_at",
    "notes",
    "jd",
    "total_score",
    "updated_at",
}
APPLICATION_LIST_KEYS = {"items", "total", "limit", "offset", "counts_by_status"}
APPLICATION_STATUS_KEYS = {
    "todo",
    "applied",
    "interview",
    "offer",
    "rejected",
    "ghosted",
}
APPLICATION_JD_KEYS = {"company", "title"}

# contract §3.14 POST /applications → 201（比列表项多 match_id 与 created_at）
APPLICATION_CREATED_KEYS = {
    "id",
    "match_id",
    "jd_id",
    "resume_id",
    "status",
    "channel",
    "applied_at",
    "next_action_at",
    "notes",
    "jd",
    "total_score",
    "created_at",
    "updated_at",
}

# contract §3.5 GET /jds/{id}（§3.3 响应体去掉 deduped）
JD_DETAIL_KEYS = JD_KEYS - {"deduped"}

# contract §3.4 GET /jds 列表项（含 t14 追加的 employment_type / years_max / education_min）
JD_SUMMARY_KEYS = {
    "id",
    "company",
    "title",
    "location",
    "seniority",
    "employment_type",
    "years_min",
    "years_max",
    "education_min",
    "extract_status",
    "source_platform",
    "created_at",
}
JD_LIST_KEYS = {"items", "total", "limit", "offset"}

# contract §3.11 GET /matches 列表项（t14 追加 subscores / rerun_of；仍不带 evidence）
MATCH_SUMMARY_KEYS = {
    "id",
    "jd_id",
    "resume_id",
    "run_id",
    "total_score",
    "verdict",
    "subscores",
    "rubric_version",
    "created_at",
    "rerun_of",
}
MATCH_LIST_KEYS = {"items", "total", "limit", "offset"}

# contract §3.9 GET /resumes → 200 列表项
RESUME_LIST_ITEM_KEYS = {
    "id",
    "name",
    "years_experience",
    "highest_education",
    "extract_status",
    "is_default",
    "skill_count",
    "created_at",
}
RESUME_LIST_KEYS = {"items", "total", "limit", "offset"}

# contract §3.9 GET /resumes/{id} → 200（§3.8 响应体去掉 deduped）
RESUME_DETAIL_KEYS = {
    "id",
    "owner_id",
    "name",
    "years_experience",
    "highest_education",
    "skills",
    "experiences",
    "extract_status",
    "extract_error",
    "is_default",
    "created_at",
    "updated_at",
}
