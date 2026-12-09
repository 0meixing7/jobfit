/**
 * JobFit 纯逻辑层（无框架 / 无 DOM / 无 fetish 依赖）。
 *
 * 契约来源：`docs/contracts.md` contract-v1.0.0、`docs/rubric.md` rubric-v1.0.0。
 * 刻意写成纯 JavaScript（类型走 JSDoc），好处有两条：
 *   1. Next.js 页面（TSX）与无构建的浏览器冒烟夹具都能直接 import 同一份实现；
 *   2. 可以在没有 Node 的环境里把本文件粘进浏览器 REPL 跑断言。
 * 不得在此文件里出现 React / fetch / window 依赖。
 */

/* ── 评分口径（rubric §1 / §3） ───────────────────────────────────── */

/** @typedef {'skills'|'experience'|'keywords'|'hard_requirements'|'bonus'} Dimension */

/** @type {Record<Dimension, number>} 权重和必须 = 1.00（契约 §5.2） */
export const WEIGHTS = Object.freeze({
  skills: 0.35,
  experience: 0.25,
  keywords: 0.15,
  hard_requirements: 0.2,
  bonus: 0.05,
});

/** 展示顺序与契约 §5.2 的键顺序一致 */
export const DIMENSION_ORDER = Object.freeze([
  'skills',
  'experience',
  'keywords',
  'hard_requirements',
  'bonus',
]);

export const DIMENSION_LABELS = Object.freeze({
  skills: '技能匹配',
  experience: '经验匹配',
  keywords: '关键词覆盖',
  hard_requirements: '硬性要求',
  bonus: '加分项',
});

/** 阈值：>=75 match、>=55 partial、否则 mismatch；硬性 fail 总分封顶 55（rubric §3） */
export const PASS_THRESHOLD = 75;
export const PARTIAL_THRESHOLD = 55;
export const HARD_FAIL_CAP = 55;

export const VERDICT_LABELS = Object.freeze({
  match: '匹配',
  partial: '部分匹配',
  mismatch: '不匹配',
});

/** @param {number} total */
export function verdictOf(total) {
  if (typeof total !== 'number' || Number.isNaN(total)) return 'mismatch';
  if (total >= PASS_THRESHOLD) return 'match';
  if (total >= PARTIAL_THRESHOLD) return 'partial';
  return 'mismatch';
}

/** @param {number} n */
export function round1(n) {
  return Math.round((Number(n) + Number.EPSILON) * 10) / 10;
}

/**
 * 用 subscores 复算总分（契约 §5.1：Σ weight × score，保留 1 位小数）。
 * @param {Record<string, {weight?: number, score?: number}>} subscores
 * @returns {{total: number, verified: boolean}}
 */
export function recomputeTotal(subscores) {
  if (!subscores || typeof subscores !== 'object') return { total: 0, verified: false };
  let sum = 0;
  let weightSum = 0;
  for (const key of DIMENSION_ORDER) {
    const row = subscores[key];
    if (!row) continue;
    const weight = typeof row.weight === 'number' ? row.weight : WEIGHTS[key];
    const score = typeof row.score === 'number' ? row.score : 0;
    sum += weight * score;
    weightSum += weight;
  }
  return { total: round1(sum), verified: Math.abs(weightSum - 1) <= 0.001 };
}

/**
 * 5 个分项排成表格行，附带分项对总分的贡献（weight × score）。
 * @param {Record<string, {weight?: number, score?: number, raw?: object}>} subscores
 */
export function subscoreRows(subscores) {
  const src = subscores && typeof subscores === 'object' ? subscores : {};
  return DIMENSION_ORDER.map((key) => {
    const row = src[key] || {};
    const weight = typeof row.weight === 'number' ? row.weight : WEIGHTS[key];
    const score = typeof row.score === 'number' ? row.score : 0;
    return {
      key,
      label: DIMENSION_LABELS[key],
      weight,
      score,
      contribution: round1(weight * score),
      raw: row.raw && typeof row.raw === 'object' ? row.raw : {},
    };
  });
}

/* ── 证据（契约 §5.3 / §5.4 / §6.2） ──────────────────────────────── */

/** @param {any} evidence */
export function isUsableEvidence(evidence) {
  return Boolean(
    evidence &&
      typeof evidence.jd_quote === 'string' &&
      evidence.jd_quote.length >= 6 &&
      typeof evidence.resume_quote === 'string' &&
      evidence.resume_quote.length >= 6,
  );
}

/**
 * 按分项过滤证据；`verified === false` 的证据保留但由 UI 灰显（契约 §6.2）。
 * @param {any[]} evidence
 * @param {Dimension|string} dimension
 */
export function evidenceForDimension(evidence, dimension) {
  if (!Array.isArray(evidence)) return [];
  return evidence.filter((item) => item && item.dimension === dimension);
}

/**
 * 证据审计摘要：UI 用它显示“证据齐不齐”。以 verification 为准，
 * 但 evidence 数组里出现 verified=false 时也算不完整（契约 §6.2）。
 * @param {any[]} evidence
 * @param {{evidence_complete?: boolean, dimensions_without_evidence?: string[], checked_quotes?: number, verified_quotes?: number, dropped_unverified?: number}} [verification]
 */
export function evidenceAudit(evidence, verification) {
  const list = Array.isArray(evidence) ? evidence : [];
  const v = verification && typeof verification === 'object' ? verification : {};
  const unverified = list.filter((item) => item && item.verified === false);
  const without = Array.isArray(v.dimensions_without_evidence) ? v.dimensions_without_evidence : [];
  const complete =
    typeof v.evidence_complete === 'boolean'
      ? v.evidence_complete && unverified.length === 0
      : list.length > 0 && unverified.length === 0;
  return {
    complete,
    checked: typeof v.checked_quotes === 'number' ? v.checked_quotes : list.length,
    verified: typeof v.verified_quotes === 'number' ? v.verified_quotes : list.length - unverified.length,
    dropped: typeof v.dropped_unverified === 'number' ? v.dropped_unverified : unverified.length,
    dimensionsWithoutEvidence: without,
    unverifiedCount: unverified.length,
  };
}

/* ── 缺项（契约 §5.5 / §6.3：blocker 置顶） ──────────────────────── */

export const SEVERITY_ORDER = Object.freeze(['blocker', 'high', 'medium', 'low']);
export const SEVERITY_LABELS = Object.freeze({
  blocker: '阻断',
  high: '高',
  medium: '中',
  low: '低',
});

/**
 * 缺项按严重度排序，同严重度保持原始顺序（稳定排序）。
 * @param {any[]} gaps
 */
export function sortGaps(gaps) {
  if (!Array.isArray(gaps)) return [];
  const rank = (g) => {
    const i = SEVERITY_ORDER.indexOf(g && g.severity);
    return i === -1 ? SEVERITY_ORDER.length : i;
  };
  return gaps
    .map((gap, index) => ({ gap, index }))
    .sort((a, b) => rank(a.gap) - rank(b.gap) || a.index - b.index)
    .map((entry) => entry.gap);
}

/** 硬性要求 fail → 总分封顶 55（rubric §3）；UI 用它解释“为什么没到 75” */
export function hasBlockerGap(gaps) {
  return Array.isArray(gaps) && gaps.some((gap) => gap && gap.severity === 'blocker');
}

/* ── 投递看板状态机（契约 §1.5 / §1.7） ──────────────────────────── */

export const STATUS_ORDER = Object.freeze([
  'todo',
  'applied',
  'interview',
  'offer',
  'rejected',
  'ghosted',
]);

export const STATUS_LABELS = Object.freeze({
  todo: '待投',
  applied: '已投',
  interview: '面试',
  offer: 'Offer',
  rejected: '挂',
  ghosted: '失联',
});

/** 契约 §1.7 状态机原样落表；`offer` 是终态（只允许改备注 / 跟进时间）。 */
export const TRANSITIONS = Object.freeze({
  todo: Object.freeze(['applied', 'ghosted', 'rejected']),
  applied: Object.freeze(['interview', 'rejected', 'ghosted', 'todo']),
  interview: Object.freeze(['offer', 'rejected', 'ghosted']),
  offer: Object.freeze([]),
  rejected: Object.freeze(['todo']),
  ghosted: Object.freeze(['applied', 'rejected']),
});

/** @param {string} status */
export function allowedTransitions(status) {
  const list = TRANSITIONS[status];
  return Array.isArray(list) ? list.slice() : [];
}

/**
 * @param {string} from
 * @param {string} to
 */
export function canTransition(from, to) {
  if (!from || !to || from === to) return false;
  return allowedTransitions(from).includes(to);
}

/**
 * 看板列。列头计数优先用后端 `counts_by_status`（契约 §6.4），缺失时按本地数组算。
 * @param {any[]} items
 * @param {Record<string, number>} [counts]
 * @param {string[]} [statuses]
 */
export function boardColumns(items, counts, statuses) {
  const list = Array.isArray(items) ? items : [];
  const useStatuses = Array.isArray(statuses) && statuses.length ? statuses : STATUS_ORDER;
  return useStatuses.map((status) => {
    const rows = list.filter((item) => item && item.status === status);
    const fromCounts = counts && typeof counts[status] === 'number' ? counts[status] : null;
    return {
      status,
      label: STATUS_LABELS[status] || status,
      count: fromCounts === null ? rows.length : fromCounts,
      items: rows,
    };
  });
}

/* ── 导入校验（契约 §3.3 / §2 错误码） ──────────────────────────── */

export const JD_MIN_CHARS = 40;
export const JD_MAX_CHARS = 20000;

/**
 * 本地先挡一遍 `POST /jds` 的服务端校验，避免白跑一次请求。
 * @param {{raw_text?: string, source_url?: string|null}} input
 * @returns {{ok: boolean, code?: string, message?: string, field?: string}}
 */
export function validateJdInput(input) {
  const raw = typeof input?.raw_text === 'string' ? input.raw_text : '';
  const text = raw.trim();
  if (!text) {
    return { ok: false, code: 'VALIDATION_ERROR', field: 'raw_text', message: 'JD 原文不能为空' };
  }
  if (text.length < JD_MIN_CHARS) {
    return {
      ok: false,
      code: 'VALIDATION_ERROR',
      field: 'raw_text',
      message: `JD 原文至少 ${JD_MIN_CHARS} 个字符（当前 ${text.length}）`,
    };
  }
  if (raw.length > JD_MAX_CHARS) {
    return {
      ok: false,
      code: 'PAYLOAD_TOO_LARGE',
      field: 'raw_text',
      message: `JD 原文最多 ${JD_MAX_CHARS} 个字符（当前 ${raw.length}），请截断后再提交`,
    };
  }
  const url = typeof input?.source_url === 'string' ? input.source_url.trim() : '';
  if (url && !/^https?:\/\/\S+$/i.test(url)) {
    return {
      ok: false,
      code: 'VALIDATION_ERROR',
      field: 'source_url',
      message: '链接必须以 http:// 或 https:// 开头',
    };
  }
  return { ok: true };
}

/**
 * 从 URL 猜渠道名（只做展示提示，不覆盖用户输入）。
 * @param {string} url
 */
export function guessPlatform(url) {
  const text = typeof url === 'string' ? url : '';
  const known = [
    ['zhaopin.meituan.com', 'meituan'],
    ['liepin.com', 'liepin'],
    ['zhipin.com', 'boss'],
    ['lagou.com', 'lagou'],
    ['linkedin.com', 'linkedin'],
    ['greenhouse.io', 'greenhouse'],
    ['lever.co', 'lever'],
  ];
  for (const [needle, platform] of known) {
    if (text.includes(needle)) return platform;
  }
  return '';
}

/* ── 展示辅助 ──────────────────────────────────────────────────── */

/** @param {number|string|null|undefined} score */
export function formatScore(score) {
  if (typeof score === 'number' && Number.isFinite(score)) {
    return Number.isInteger(score) ? `${score}` : score.toFixed(1);
  }
  return '—';
}

/** @param {string|null|undefined} iso */
export function formatTime(iso) {
  if (!iso || typeof iso !== 'string') return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/**
 * 契约 §0：年份 / 年限的枚举与数值展示。
 * @param {{years_min?: number|null, years_max?: number|null}} jd
 */
export function yearsLabel(jd) {
  const min = typeof jd?.years_min === 'number' ? jd.years_min : null;
  const max = typeof jd?.years_max === 'number' ? jd.years_max : null;
  if (min === null && max === null) return '不限';
  if (min !== null && max === null) return `${min} 年以上`;
  if (min === null && max !== null) return `${max} 年以内`;
  return `${min}–${max} 年`;
}
