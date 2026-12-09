/**
 * JD 相关 fixtures —— 逐字取自 `docs/contracts.md` §3.3（POST /jds 的 201 响应）
 * 与 §3.4（GET /jds 列表）。只改 mock 展示用的字段，不改字段名/类型。
 */

/** §3.3 请求体里的 raw_text（契约原文示例，演示用压缩文本） */
export const DEMO_JD_TEXT = [
  'AI Agent 研发工程师',
  '美团 · 北京',
  '岗位职责',
  '1. 负责 AI Agent 应用的创新架构设计与核心模块研发，构建和优化 Agentic 交互逻辑与智能决策引擎。',
  '2. 推动 AI Agent 的工程化落地，设计和实现高效的 Agentic 工作流。',
  '3. 构建和探索面向 Agent 的评估体系与方法。',
  '岗位基本要求',
  '1. 3 年以上后端或算法工程经验。',
  '2. 熟练掌握 Python，熟悉 LangChain / LangGraph 等 Agent 框架。',
  '3. 有 RAG 检索增强与向量数据库实战经验。',
  '加分项',
  '1. 有 LLM 应用线上稳定性治理经验。',
  '2. 有论文或开源项目。',
].join('\n');

/** §3.3 `extracted`（§4.3 模型输出的入库形态） */
export const DEMO_JD_EXTRACTED = {
  company: '美团',
  title: 'AI Agent 研发工程师',
  location: '北京',
  seniority: 'senior',
  employment_type: 'full_time',
  years_min: 3,
  years_max: null,
  education_min: 'bachelor',
  must_skills: [
    { name: 'Python', quote: '熟练掌握 Python' },
    { name: 'LangChain/LangGraph', quote: '熟悉 LangChain / LangGraph 等 Agent 框架' },
    { name: 'RAG', quote: '有 RAG 检索增强与向量数据库实战经验' },
  ],
  nice_skills: [{ name: 'LLM 稳定性治理', quote: '有 LLM 应用线上稳定性治理经验' }],
  hard_requirements: [
    { id: 'hr_1', text: '3 年以上后端或算法工程经验', kind: 'years', quote: '3 年以上后端或算法工程经验' },
    { id: 'hr_2', text: '熟悉 Agent 框架', kind: 'other', quote: '熟悉 LangChain / LangGraph 等 Agent 框架' },
  ],
  bonus_items: [{ text: '有论文或开源项目', quote: '有论文或开源项目' }],
  keywords: [
    { term: 'Agent', weight: 3 },
    { term: 'RAG', weight: 2 },
    { term: 'LangGraph', weight: 2 },
    { term: '评估体系', weight: 1 },
    { term: '向量数据库', weight: 1 },
  ],
  responsibilities: [
    { text: 'Agentic 交互逻辑与智能决策引擎', quote: '构建和优化 Agentic 交互逻辑与智能决策引擎' },
  ],
  language: 'zh',
};

/** §3.3 的 201 响应体（去掉 `deduped`，它是 POST 专有字段） */
export const DEMO_JD = {
  id: '9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c',
  owner_id: '1b7d2c3e-4f50-4a61-8b72-9c8d0e1f2a3b',
  company: '美团',
  title: 'AI Agent 研发工程师',
  location: '北京',
  seniority: 'senior',
  employment_type: 'full_time',
  years_min: 3.0,
  years_max: null,
  education_min: 'bachelor',
  source_url: 'https://zhaopin.meituan.com/web/position/detail?jobUnionId=3424160265',
  source_platform: 'meituan',
  content_hash: 'sha256:3b1f9c0d2e7a45f6b8c9d0e1f2a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5',
  raw_text: DEMO_JD_TEXT,
  extract_status: 'succeeded',
  extract_error: null,
  extract_model: 'deepseek-chat',
  prompt_version: 'jd-extract-v1.0.0',
  extracted: DEMO_JD_EXTRACTED,
  created_at: '2026-12-08T01:20:11Z',
  updated_at: '2026-12-08T01:20:14Z',
};

/** §3.4 列表项的字段子集 */
export const DEMO_JD_LIST_ITEM = {
  id: '9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c',
  company: '美团',
  title: 'AI Agent 研发工程师',
  location: '北京',
  seniority: 'senior',
  years_min: 3.0,
  extract_status: 'succeeded',
  source_platform: 'meituan',
  created_at: '2026-12-08T01:20:11Z',
};

/** 抽取失败态（§3.3 注：原文已落库，extract_status=failed） */
export const DEMO_JD_FAILED = {
  ...DEMO_JD,
  id: 'a7b8c9d0-e1f2-4a3b-8c4d-5e6f7a8b9c0d',
  extract_status: 'failed',
  extract_error: 'JD 结构化抽取结果不满足 schema（已重试 1 次）：must_skills[0].quote 不是原文子串',
  extracted: null,
};
