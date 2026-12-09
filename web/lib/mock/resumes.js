/**
 * 简历 fixtures —— 逐字取自 `docs/contracts.md` §3.9（GET /resumes）。
 */

export const RESUME_PRIMARY = {
  id: '5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f',
  name: '李工-AI Agent 工程师（3.5 年）',
  years_experience: 3.5,
  highest_education: 'bachelor',
  extract_status: 'succeeded',
  is_default: true,
  skill_count: 12,
  created_at: '2026-12-08T01:31:40Z',
};

export const RESUME_SECONDARY = {
  id: '6e7f8091-a2b3-4c4d-9e4f-5b6c7d8e9f01',
  name: '李工-后端工程师（2.7 年，纯后端）',
  years_experience: 2.7,
  highest_education: 'bachelor',
  extract_status: 'succeeded',
  is_default: false,
  skill_count: 9,
  created_at: '2026-12-08T01:33:02Z',
};

/** §3.9 列表响应 */
export const RESUME_LIST = {
  items: [RESUME_PRIMARY, RESUME_SECONDARY],
  total: 2,
  limit: 20,
  offset: 0,
};
