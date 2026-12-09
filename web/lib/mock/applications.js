/**
 * 投递看板 fixtures —— 逐字取自 `docs/contracts.md` §3.14（POST /applications 的 201）
 * 与 §3.15（GET /applications）。状态取值来自 §1.5 的 CHECK 枚举。
 */

/** §3.14 的 201 响应体 */
export const APPLICATION_MAIN = {
  id: 'e5f6a7b8-c9d0-4e1f-8a2b-3c4d5e6f7a8b',
  match_id: 'c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f',
  jd_id: '9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c',
  resume_id: '5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f',
  status: 'todo',
  channel: '官网',
  applied_at: null,
  next_action_at: null,
  notes: '简历已按 JD 调整',
  jd: { company: '美团', title: 'AI Agent 研发工程师' },
  total_score: 85.1,
  created_at: '2026-12-08T01:36:10Z',
  updated_at: '2026-12-08T01:36:10Z',
};

/** §3.15 列表项（status=applied 的那张卡） */
export const APPLICATION_APPLIED = {
  ...APPLICATION_MAIN,
  id: 'f6a7b8c9-d0e1-4f2a-9b3c-4d5e6f7a8b9c',
  match_id: 'c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f',
  status: 'applied',
  channel: '官网',
  applied_at: '2026-12-08T02:10:00Z',
  next_action_at: '2026-12-15T02:00:00Z',
  notes: '已投，等 HR',
  updated_at: '2026-12-08T02:10:03Z',
};

/** 看板初值：覆盖 待投 / 已投 / 面试 / 挂（rejected）四个验收要求的状态 */
export const APPLICATION_LIST = {
  items: [
    {
      ...APPLICATION_MAIN,
      id: 'e5f6a7b8-c9d0-4e1f-8a2b-3c4d5e6f7a8b',
      status: 'todo',
      channel: '官网',
      notes: '简历已按 JD 调整，投前再核一遍 Agent 评估体系那块',
      updated_at: '2026-12-08T01:36:10Z',
    },
    {
      ...APPLICATION_APPLIED,
      id: 'f6a7b8c9-d0e1-4f2a-9b3c-4d5e6f7a8b9c',
      status: 'applied',
      channel: 'BOSS',
      notes: '已投，等 HR 回复；两周没消息就转失联',
    },
    {
      ...APPLICATION_MAIN,
      id: 'a1b2c3d4-e5f6-4708-9123-4a5b6c7d8e9f',
      match_id: 'b2c3d4e5-f6a7-4b8c-9d0e-1f2a3b4c5d6e',
      resume_id: '6e7f8091-a2b3-4c4d-9e4f-5b6c7d8e9f01',
      jd: { company: '字节跳动', title: 'AI 应用后端工程师（Agent 方向）' },
      total_score: 55.0,
      status: 'interview',
      channel: '内推',
      applied_at: '2026-12-01T03:00:00Z',
      next_action_at: '2026-12-16T06:00:00Z',
      notes: '一面 12/16 14:00，准备 Agent 评测体系回答（硬性年限是短板，主动说明等价经验）',
      updated_at: '2026-12-08T02:20:00Z',
    },
    {
      ...APPLICATION_MAIN,
      id: 'b2c3d4e5-f6a7-4b81-9234-5b6c7d8e9f01',
      match_id: 'c3d4e5f6-a7b8-4c9d-8e0f-2a3b4c5d6e7f',
      resume_id: '6e7f8091-a2b3-4c4d-9e4f-5b6c7d8e9f01',
      jd: { company: '某大模型创业公司', title: 'LLM 平台工程师' },
      total_score: 42.5,
      status: 'rejected',
      channel: 'LinkedIn',
      applied_at: '2026-11-28T09:00:00Z',
      next_action_at: null,
      notes: '二面挂，反馈「缺少 RAG 线上链路经验」',
      updated_at: '2026-12-06T11:05:00Z',
    },
  ],
  total: 4,
  limit: 20,
  offset: 0,
  counts_by_status: { todo: 1, applied: 1, interview: 1, offer: 0, rejected: 1, ghosted: 0 },
};
