"""JobFit 后端（W2 / t2）。

契约源: jobfit/docs/contracts.md (contract-v1.0.0) + jobfit/docs/rubric.md (rubric-v1.0.0)
MVP 端点（仅 4 个，见 captain 2026-12-08 范围约束）:
  POST /api/v1/jds
  POST /api/v1/matches
  GET  /api/v1/applications
  PATCH /api/v1/applications/{application_id}
"""

from jobfit_api.config import APP_VERSION, CONTRACT_VERSION

__all__ = ["APP_VERSION", "CONTRACT_VERSION"]
