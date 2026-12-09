/**
 * 匹配结果 fixtures —— 逐字取自 `docs/contracts.md` §3.10（POST /matches 的 201）、
 * §3.11（GET /matches 摘要）、§3.13（rerun）。
 *
 * A 是契约示例原样（85.1 / match）。
 * B、C 是为了把「硬性要求封顶 55」「mismatch」「有一条证据未通过原文校验」三个 UI 分支
 * 也覆盖到而补的样例；分项分与 rubric §1 权重自洽（加权和可复算，见 README）。
 */

/** §3.10 原样 */
export const MATCH_A = {
  id: 'c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e5f',
  jd_id: '9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c',
  resume_id: '5d6e7f80-9a1b-4c2d-8e3f-4a5b6c7d8e9f',
  run_id: '1f2e3d4c-5b6a-4978-8a9b-0c1d2e3f4a5b',
  rerun_of: null,
  total_score: 85.1,
  verdict: 'match',
  subscores: {
    skills: {
      weight: 0.35,
      score: 80.8,
      raw: { must_total: 6, must_hit: 5, nice_total: 4, nice_hit: 3 },
    },
    experience: {
      weight: 0.25,
      score: 84.0,
      raw: {
        years_required: 3.0,
        years_actual: 3.5,
        years_factor: 1.0,
        domain_level: 'adjacent',
        domain_factor: 0.6,
      },
    },
    keywords: {
      weight: 0.15,
      score: 88.9,
      raw: {
        weighted_hit: 8.0,
        weighted_total: 9.0,
        matched_terms: ['Agent', 'RAG', 'LangGraph', '向量数据库'],
        missed_terms: ['评估体系'],
      },
    },
    hard_requirements: { weight: 0.2, score: 100.0, raw: { pass: 2, unknown: 0, fail: 0 } },
    bonus: { weight: 0.05, score: 50.0, raw: { hits: 1, total_bonus_items: 2 } },
  },
  gaps: [
    {
      dimension: 'keywords',
      item: '评估体系',
      severity: 'low',
      note: 'JD 要求构建 Agent 评估体系，简历只有 SQL 执行准确率评测脚本',
    },
  ],
  evidence: [
    {
      id: 'ev_01',
      dimension: 'skills',
      claim: 'JD 要求 LangChain/LangGraph，简历有 LangGraph 图编排实做',
      jd_quote: '熟悉 LangChain / LangGraph 等 Agent 框架',
      resume_quote: 'LangGraph 单链路（7 节点 + 1 个条件边回环）',
      jd_span: [141, 174],
      resume_span: [88, 122],
      verified: true,
    },
    {
      id: 'ev_02',
      dimension: 'hard_requirements',
      claim: 'JD 要求 3 年后端/算法经验，简历全职 3.5 年，门槛达标',
      jd_quote: '3 年以上后端或算法工程经验',
      resume_quote: '2022-06 至今 某 SaaS 公司 · AI 应用开发工程师',
      jd_span: [210, 226],
      resume_span: [301, 348],
      verified: true,
    },
    {
      id: 'ev_03',
      dimension: 'experience',
      claim: 'JD 为 Agent 工程岗，简历项目为 Agent 编排，属相邻领域',
      jd_quote: '推动 AI Agent 的工程化落地，设计和实现高效的 Agentic 工作流',
      resume_quote: 'LangGraph 分支图（路由 / 闲聊 / ReAct 工具循环 / 人工审批）',
      jd_span: [60, 92],
      resume_span: [140, 180],
      verified: true,
    },
    {
      id: 'ev_04',
      dimension: 'keywords',
      claim: 'JD 关键词 Agent / RAG / LangGraph / 向量数据库 均在简历技能段命中',
      jd_quote: '有 RAG 检索增强与向量数据库实战经验',
      resume_quote: 'pgvector 检索层：chunk 800 / overlap 120，top-k=8',
      jd_span: [318, 340],
      resume_span: [201, 245],
      verified: true,
    },
    {
      id: 'ev_05',
      dimension: 'bonus',
      claim: 'JD 加分项 2 条命中 1 条（线上稳定性治理），论文/开源未命中',
      jd_quote: '有 LLM 应用线上稳定性治理经验',
      resume_quote: '线上限流 + 重试预算：P95 从 9.8s 降到 3.2s',
      jd_span: [352, 368],
      resume_span: [402, 436],
      verified: true,
    },
  ],
  verification: {
    checked_quotes: 5,
    verified_quotes: 5,
    dropped_unverified: 0,
    evidence_complete: true,
    dimensions_without_evidence: [],
  },
  rubric_version: 'rubric-v1.0.0',
  prompt_version: 'match-v1.0.0',
  model: 'deepseek-chat',
  input_hash: 'sha256:9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d6c5b4a',
  latency_ms: 4120,
  created_at: '2026-12-08T01:35:02Z',
};

/** B：硬性要求 fail → 加权和 60.0 被 rubric §3 封顶到 55.0（verdict=partial） */
export const MATCH_B = {
  id: 'b2c3d4e5-f6a7-4b8c-9d0e-1f2a3b4c5d6e',
  jd_id: '9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c',
  resume_id: '6e7f8091-a2b3-4c4d-9e4f-5b6c7d8e9f01',
  run_id: '2b3c4d5e-6f70-4182-93a4-b5c6d7e8f901',
  rerun_of: null,
  total_score: 55.0,
  verdict: 'partial',
  subscores: {
    skills: { weight: 0.35, score: 88.0, raw: { must_total: 6, must_hit: 5, nice_total: 4, nice_hit: 4 } },
    experience: {
      weight: 0.25,
      score: 60.0,
      raw: { years_required: 3.0, years_actual: 2.7, years_factor: 0.9, domain_level: 'adjacent', domain_factor: 0.6 },
    },
    keywords: {
      weight: 0.15,
      score: 77.8,
      raw: { weighted_hit: 7.0, weighted_total: 9.0, matched_terms: ['Agent', 'RAG', 'LangGraph'], missed_terms: ['评估体系', '向量数据库'] },
    },
    hard_requirements: { weight: 0.2, score: 0.0, raw: { pass: 1, unknown: 0, fail: 1 } },
    bonus: { weight: 0.05, score: 50.0, raw: { hits: 1, total_bonus_items: 2 } },
  },
  gaps: [
    {
      dimension: 'hard_requirements',
      item: '3 年以上后端或算法工程经验',
      severity: 'blocker',
      note: '简历全职 2.7 年（r2），未达 3 年门槛 → rubric §3 封顶 55.0',
    },
    {
      dimension: 'skills',
      item: '向量数据库',
      severity: 'medium',
      note: 'JD 要求向量数据库实战；简历只写 pgvector 单表索引，未见调优',
    },
    {
      dimension: 'keywords',
      item: '评估体系',
      severity: 'low',
      note: 'JD 要求 Agent 评估体系，简历未提及',
    },
  ],
  evidence: [
    {
      id: 'ev_b1',
      dimension: 'hard_requirements',
      claim: 'JD 硬门槛 3 年，简历总年限 2.7 年，判定 fail',
      jd_quote: '3 年以上后端或算法工程经验',
      resume_quote: '2023-04 至今 某电商公司 · 后端工程师（Python/Go）',
      jd_span: [210, 226],
      resume_span: [60, 110],
      verified: true,
    },
    {
      id: 'ev_b2',
      dimension: 'skills',
      claim: '简历技能段与 JD 必需要求高度重合（技能分 88.0）',
      jd_quote: '熟练掌握 Python，熟悉 LangChain / LangGraph 等 Agent 框架',
      resume_quote: 'Python 为主语言，自建 LangGraph 工具调用脚手架',
      jd_span: [141, 174],
      resume_span: [120, 164],
      verified: true,
    },
    {
      id: 'ev_b3',
      dimension: 'experience',
      claim: '简历年限不足但领域相邻，经验分按年限因子 0.9 × 领域因子 0.6 计',
      jd_quote: '推动 AI Agent 的工程化落地，设计和实现高效的 Agentic 工作流',
      resume_quote: '负责订单服务的幂等与重试，未涉及 Agent 编排',
      jd_span: [60, 92],
      resume_span: [240, 272],
      // 单条未通过逐字校验的证据（strict_evidence=false 时才会入库），用于验证灰显
      verified: false,
    },
  ],
  verification: {
    checked_quotes: 3,
    verified_quotes: 2,
    dropped_unverified: 0,
    evidence_complete: false,
    dimensions_without_evidence: ['keywords', 'bonus'],
  },
  rubric_version: 'rubric-v1.0.0',
  prompt_version: 'match-v1.0.0',
  model: 'deepseek-chat',
  input_hash: 'sha256:4a5b6c7d8e9f0a1b2c3d4e5f60718293a4b5c6d7e8f90123a4b5c6d7e8f90123',
  latency_ms: 3880,
  created_at: '2026-12-08T01:41:55Z',
};

/** C：大幅不匹配（42.5 / mismatch），覆盖「分项都低但硬性要求通过」的分支 */
export const MATCH_C = {
  id: 'c3d4e5f6-a7b8-4c9d-8e0f-2a3b4c5d6e7f',
  jd_id: '9f1c4a7e-2b3d-4c55-8a90-1d2e3f4a5b6c',
  resume_id: '6e7f8091-a2b3-4c4d-9e4f-5b6c7d8e9f01',
  run_id: '3c4d5e6f-7081-4293-a4b5-c6d7e8f90123',
  rerun_of: null,
  total_score: 42.5,
  verdict: 'mismatch',
  subscores: {
    skills: { weight: 0.35, score: 40.0, raw: { must_total: 6, must_hit: 2, nice_total: 4, nice_hit: 1 } },
    experience: {
      weight: 0.25,
      score: 30.0,
      raw: { years_required: 3.0, years_actual: 2.7, years_factor: 0.9, domain_level: 'unrelated', domain_factor: 0.4 },
    },
    keywords: {
      weight: 0.15,
      score: 33.3,
      raw: { weighted_hit: 3.0, weighted_total: 9.0, matched_terms: ['Agent'], missed_terms: ['RAG', 'LangGraph', '评估体系', '向量数据库'] },
    },
    hard_requirements: { weight: 0.2, score: 80.0, raw: { pass: 1, unknown: 1, fail: 0 } },
    bonus: { weight: 0.05, score: 0.0, raw: { hits: 0, total_bonus_items: 2 } },
  },
  gaps: [
    {
      dimension: 'skills',
      item: 'LangChain/LangGraph',
      severity: 'high',
      note: 'JD 必需框架，简历无任何 LangChain/LangGraph 记录',
    },
    {
      dimension: 'experience',
      item: 'Agentic 工作流落地',
      severity: 'high',
      note: '简历岗位为传统后端，与 Agent 工程属不相关领域',
    },
    {
      dimension: 'keywords',
      item: 'RAG / 向量数据库',
      severity: 'medium',
      note: '两个高权重关键词均未命中',
    },
    {
      dimension: 'bonus',
      item: '论文或开源项目',
      severity: 'low',
      note: '加分项 2 条均未命中，加分分项 0.0',
    },
  ],
  evidence: [
    {
      id: 'ev_c1',
      dimension: 'skills',
      claim: '必需要求 6 条仅命中 2 条（Python / 后端基础），框架类全缺',
      jd_quote: '熟悉 LangChain / LangGraph 等 Agent 框架',
      resume_quote: '技术栈：Django / MySQL / Redis / Celery',
      jd_span: [141, 174],
      resume_span: [24, 60],
      verified: true,
    },
    {
      id: 'ev_c2',
      dimension: 'hard_requirements',
      claim: '硬性要求 1 通过 1 未知，未触发封顶',
      jd_quote: '3 年以上后端或算法工程经验',
      resume_quote: '总工作年限 2.7 年（2023-04 至今）',
      jd_span: [210, 226],
      resume_span: [0, 28],
      verified: true,
    },
    {
      id: 'ev_c3',
      dimension: 'keywords',
      claim: '仅 Agent 命中，加权命中率 3/9',
      jd_quote: '构建和探索面向 Agent 的评估体系与方法',
      resume_quote: 'Agent 相关：无',
      jd_span: [96, 118],
      resume_span: [300, 312],
      verified: true,
    },
  ],
  verification: {
    checked_quotes: 3,
    verified_quotes: 3,
    dropped_unverified: 0,
    evidence_complete: true,
    dimensions_without_evidence: ['bonus'],
  },
  rubric_version: 'rubric-v1.0.0',
  prompt_version: 'match-v1.0.0',
  model: 'deepseek-chat',
  input_hash: 'sha256:5b6c7d8e9f0a1b2c3d4e5f60718293a4b5c6d7e8f90123a4b5c6d7e8f9012345',
  latency_ms: 3560,
  created_at: '2026-12-08T01:47:30Z',
};

/** §3.11 摘要（不带 evidence） */
export const MATCH_LIST = {
  items: [MATCH_A, MATCH_B, MATCH_C].map((match) => ({
    id: match.id,
    jd_id: match.jd_id,
    resume_id: match.resume_id,
    run_id: match.run_id,
    total_score: match.total_score,
    verdict: match.verdict,
    rubric_version: match.rubric_version,
    created_at: match.created_at,
  })),
  total: 3,
  limit: 10,
  offset: 0,
};

/** §3.13 rerun 响应（只列关键字段） */
export const RERUN_A = {
  id: 'd2e3f4a5-b6c7-4d8e-9f01-1b2c3d4e5f60',
  jd_id: MATCH_A.jd_id,
  resume_id: MATCH_A.resume_id,
  run_id: '2a3b4c5d-6e7f-4081-92a3-b4c5d6e7f809',
  rerun_of: MATCH_A.id,
  total_score: 84.8,
  verdict: 'match',
  input_hash: MATCH_A.input_hash,
  created_at: '2026-12-08T02:02:31Z',
};
