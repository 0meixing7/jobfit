/**
 * Mock 数据层 —— 让三条主流程在**没有后端**时也能点通（契约 contract-v1.0.0）。
 *
 * 设计原则：
 * 1. 出参与 `docs/contracts.md` 的响应示例逐字段一致（fixtures 见 `lib/mock/*.js`）；
 * 2. 服务端语义照抄：40–20000 字符校验、`content_hash` 去重、`(jd,resume)` 唯一建卡、
 *    状态机非法流转 `422 INVALID_TRANSITION` + `details.allowed`、`expected_updated_at` 冲突 409；
 * 3. 状态存在内存 + localStorage（刷新不丢），`resetMockData()` 回到 seed。
 *
 * 只有 `lib/api.js` 会 import 这个目录；页面不直接碰 mock。
 */

import {
  allowedTransitions,
  canTransition,
  validateJdInput,
  verdictOf,
} from '../domain.js';
import { DEMO_JD_FAILED, DEMO_JD_EXTRACTED, DEMO_JD_TEXT, DEMO_JD } from './jd.js';
import { RESUME_LIST } from './resumes.js';
import { MATCH_A, MATCH_B, MATCH_C } from './match.js';
import { APPLICATION_MAIN, APPLICATION_LIST } from './applications.js';

export const MOCK_STORAGE_KEY = 'jobfit.mock.v1';

/** 契约 §2 的错误结构（前端统一按 `code / message / details / request_id` 消费） */
export class ApiError extends Error {
  /**
   * @param {string} code
   * @param {string} message
   * @param {any[]} [details]
   * @param {number} [status]
   */
  constructor(code, message, details = [], status = 0) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.details = details;
    this.status = status;
    this.request_id = randomId();
  }
}

const clone = (value) =>
  typeof structuredClone === 'function'
    ? structuredClone(value)
    : JSON.parse(JSON.stringify(value));

function randomId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return '00000000-0000-4000-8000-' + String(Date.now()).padStart(12, '0').slice(-12);
}

/** 契约 §0：`content_hash` 形如 `sha256:<64 hex>`。mock 用同样的形状，值不可与线上比对。 */
async function contentHash(text) {
  const input = String(text || '');
  try {
    if (typeof crypto !== 'undefined' && crypto.subtle && typeof TextEncoder === 'function') {
      const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(input));
      const hex = Array.from(new Uint8Array(digest))
        .map((byte) => byte.toString(16).padStart(2, '0'))
        .join('');
      return 'sha256:' + hex;
    }
  } catch (error) {
    // 非安全上下文（http + 非 localhost）没有 subtle，退回下面的占位实现
  }
  let hash = 0;
  for (let index = 0; index < input.length; index += 1) {
    hash = (hash * 31 + input.charCodeAt(index)) >>> 0;
  }
  return 'sha256:' + hash.toString(16).padStart(8, '0').repeat(8);
}

export function nowIso() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

function seedStore() {
  return {
    version: 1,
    jds: [clone(DEMO_JD)],
    resumes: clone(RESUME_LIST.items),
    matches: [clone(MATCH_A), clone(MATCH_B), clone(MATCH_C)],
    applications: clone(APPLICATION_LIST.items),
  };
}

let store = null;

function loadStore() {
  if (store) return store;
  if (typeof localStorage !== 'undefined') {
    try {
      const raw = localStorage.getItem(MOCK_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && parsed.version === 1 && Array.isArray(parsed.jds)) {
          store = parsed;
          return store;
        }
      }
    } catch (error) {
      // 忽略坏数据，重新 seed
    }
  }
  store = seedStore();
  return store;
}

function persist() {
  if (!store) return;
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(MOCK_STORAGE_KEY, JSON.stringify(store));
  } catch (error) {
    // localStorage 满了就只在内存里跑
  }
}

/** 重置到 fixtures 初值（页面右下角「重置 mock 数据」按钮用） */
export function resetMockData() {
  store = seedStore();
  persist();
  return clone(store);
}

function paginate(items, params = {}) {
  const limit = Number(params.limit) > 0 ? Math.min(Number(params.limit), 100) : 20;
  const offset = Number(params.offset) > 0 ? Number(params.offset) : 0;
  return {
    items: items.slice(offset, offset + limit),
    total: items.length,
    limit,
    offset,
  };
}

function jdNotFound() {
  // 契约 §3.5：越权 / 不存在统一 404，不泄漏存在性
  return new ApiError('NOT_FOUND', 'JD 不存在或无权访问', [], 404);
}

/* ── JD ─────────────────────────────────────────────────────────── */

export async function listJds(params = {}) {
  const db = loadStore();
  let rows = db.jds.slice();
  if (params.extract_status) {
    rows = rows.filter((row) => row.extract_status === params.extract_status);
  }
  if (params.q) {
    const needle = String(params.q).toLowerCase();
    rows = rows.filter((row) =>
      [row.company, row.title, row.raw_text].some(
        (value) => typeof value === 'string' && value.toLowerCase().includes(needle),
      ),
    );
  }
  const page = paginate(rows, params);
  return {
    items: page.items.map((row) => ({
      id: row.id,
      company: row.company,
      title: row.title,
      location: row.location,
      seniority: row.seniority,
      years_min: row.years_min,
      extract_status: row.extract_status,
      source_platform: row.source_platform,
      created_at: row.created_at,
    })),
    total: page.total,
    limit: page.limit,
    offset: page.offset,
  };
}

export async function getJd(id) {
  const db = loadStore();
  const found = db.jds.find((row) => row.id === id);
  if (!found) throw jdNotFound();
  return clone(found);
}

/**
 * POST /jds。`extract=false` 只存原文；抽取失败时**原文已落库**并抛
 * `EXTRACTION_INVALID_JSON`（契约 §3.3 注）。
 * @param {{raw_text: string, source_url?: string|null, source_platform?: string|null, company?: string|null, title?: string|null, extract?: boolean}} payload
 */
export async function createJd(payload) {
  const db = loadStore();
  const check = validateJdInput(payload || {});
  if (!check.ok) {
    throw new ApiError(check.code, check.message, [{ field: check.field, issue: check.message }], 422);
  }
  const rawText = String(payload.raw_text).trim();
  const hash = await contentHash(rawText);
  const existing = db.jds.find((row) => row.content_hash === hash);
  if (existing) {
    return { ...clone(existing), deduped: true };
  }

  const shouldExtract = payload.extract !== false;
  const now = nowIso();
  const record = {
    id: randomId(),
    owner_id: DEMO_JD.owner_id,
    company: payload.company || null,
    title: payload.title || null,
    location: null,
    seniority: 'unknown',
    employment_type: 'unknown',
    years_min: null,
    years_max: null,
    education_min: 'unknown',
    source_url: payload.source_url || null,
    source_platform: payload.source_platform || null,
    content_hash: hash,
    raw_text: rawText,
    extract_status: shouldExtract ? 'succeeded' : 'pending',
    extract_error: null,
    extract_model: shouldExtract ? 'mock-fixture' : null,
    prompt_version: 'jd-extract-v1.0.0',
    extracted: null,
    created_at: now,
    updated_at: now,
  };

  const isDemoText = rawText.includes('LangGraph') && rawText.includes('RAG');
  if (shouldExtract) {
    if (rawText.includes('[extract-fail]')) {
      // 走失败分支：原文落库 + 422（前端据此展示原文与「重新抽取」）
      record.extract_status = 'failed';
      record.extract_error = 'JD 结构化抽取结果不满足 schema（已重试 1 次）：must_skills[0].quote 不是原文子串';
      db.jds.unshift(record);
      persist();
      throw new ApiError('EXTRACTION_INVALID_JSON', record.extract_error, [
        { field: 'extracted.must_skills[0].quote', issue: 'quote_not_substring', jd_id: record.id },
      ], 422);
    }
    // mock 只有一份抽取 fixture：契约示例原文按 fixture 填公司/岗位；
    // 其它原文不要冒认「美团」，只从用户输入或首行推标题，其余留空（页面会显示「未抽取到」）。
    record.extracted = clone(DEMO_JD_EXTRACTED);
    record.company = payload.company || (isDemoText ? DEMO_JD_EXTRACTED.company : null);
    record.title = payload.title || (isDemoText ? DEMO_JD_EXTRACTED.title : firstLine(rawText, 160));
    record.location = isDemoText ? DEMO_JD_EXTRACTED.location : null;
    record.seniority = isDemoText ? DEMO_JD_EXTRACTED.seniority : 'unknown';
    record.employment_type = isDemoText ? DEMO_JD_EXTRACTED.employment_type : 'unknown';
    record.years_min = isDemoText ? DEMO_JD_EXTRACTED.years_min : null;
    record.years_max = isDemoText ? DEMO_JD_EXTRACTED.years_max : null;
    record.education_min = isDemoText ? DEMO_JD_EXTRACTED.education_min : 'unknown';
  }

  db.jds.unshift(record);
  persist();
  return { ...clone(record), deduped: false };
}

function firstLine(text, maxLength) {
  const line = String(text).split('\n').map((item) => item.trim()).find(Boolean) || '';
  return line.slice(0, maxLength);
}

/** POST /jds/{id}/extract —— 失败重试入口 */
export async function reExtractJd(id) {
  const db = loadStore();
  const record = db.jds.find((row) => row.id === id);
  if (!record) throw jdNotFound();
  if (record.raw_text.includes('[extract-fail]')) {
    record.extract_error = '仍不满足 schema（mock 固定失败：原文含 [extract-fail] 标记）';
    persist();
    throw new ApiError('EXTRACTION_INVALID_JSON', record.extract_error, [
      { field: 'extracted.must_skills[0].quote', issue: 'quote_not_substring', jd_id: record.id },
    ], 422);
  }
  record.extracted = clone(DEMO_JD_EXTRACTED);
  record.extract_status = 'succeeded';
  record.extract_error = null;
  record.extract_model = 'mock-fixture';
  record.company = record.company || DEMO_JD_EXTRACTED.company;
  record.title = record.title || DEMO_JD_EXTRACTED.title;
  record.updated_at = nowIso();
  persist();
  return clone(record);
}

export { DEMO_JD_TEXT, DEMO_JD_FAILED };

/* ── 简历 ───────────────────────────────────────────────────────── */

export async function listResumes(params = {}) {
  const db = loadStore();
  let rows = db.resumes.slice();
  if (params.is_default === true || params.is_default === 'true') {
    rows = rows.filter((row) => row.is_default);
  }
  const page = paginate(rows, params);
  return { items: clone(page.items), total: page.total, limit: page.limit, offset: page.offset };
}

export async function getResume(id) {
  const db = loadStore();
  const found = db.resumes.find((row) => row.id === id);
  if (!found) throw new ApiError('NOT_FOUND', '简历不存在或无权访问', [], 404);
  return clone(found);
}

/* ── 匹配 ───────────────────────────────────────────────────────── */

function templateFor(resumeId) {
  const db = loadStore();
  const resume = db.resumes.find((row) => row.id === resumeId);
  return resume && resume.is_default === false ? MATCH_B : MATCH_A;
}

/**
 * POST /matches —— 契约 §3.10。同一 (jd, resume) 已存在时仍新建一条，
 * 并在响应里带 `rerun_of`（重跑语义）。
 */
export async function createMatch(payload = {}) {
  const db = loadStore();
  const jd = db.jds.find((row) => row.id === payload.jd_id);
  if (!jd) throw jdNotFound();
  const resume = db.resumes.find((row) => row.id === payload.resume_id);
  if (!resume) throw new ApiError('NOT_FOUND', '简历不存在或无权访问', [], 404);
  if (jd.extract_status !== 'succeeded') {
    throw new ApiError(
      'VALIDATION_ERROR',
      'JD 抽取尚未成功，无法打分（可先点「重新抽取」）',
      [{ field: 'jd_id', issue: 'extract_status=' + jd.extract_status }],
      422,
    );
  }

  const template = templateFor(resume.id);
  const previous = db.matches
    .filter((row) => row.jd_id === jd.id && row.resume_id === resume.id)
    .sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)))[0];

  const created = clone(template);
  created.id = randomId();
  created.jd_id = jd.id;
  created.resume_id = resume.id;
  created.run_id = randomId();
  created.rerun_of = previous ? previous.id : null;
  created.created_at = nowIso();
  db.matches.unshift(created);
  persist();
  return created;
}

export async function listMatches(params = {}) {
  const db = loadStore();
  let rows = db.matches.slice();
  if (params.jd_id) rows = rows.filter((row) => row.jd_id === params.jd_id);
  if (params.resume_id) rows = rows.filter((row) => row.resume_id === params.resume_id);
  rows.sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
  const page = paginate(rows, params);
  return {
    items: page.items.map((row) => ({
      id: row.id,
      jd_id: row.jd_id,
      resume_id: row.resume_id,
      run_id: row.run_id,
      total_score: row.total_score,
      verdict: row.verdict,
      rubric_version: row.rubric_version,
      created_at: row.created_at,
    })),
    total: page.total,
    limit: page.limit,
    offset: page.offset,
  };
}

export async function getMatch(id) {
  const db = loadStore();
  const found = db.matches.find((row) => row.id === id);
  if (!found) throw new ApiError('NOT_FOUND', '匹配结果不存在或无权访问', [], 404);
  return clone(found);
}

/** POST /matches/{id}/rerun —— 同 input_hash，总分轻微波动（稳定性评测语义） */
export async function rerunMatch(id) {
  const db = loadStore();
  const source = db.matches.find((row) => row.id === id);
  if (!source) throw new ApiError('NOT_FOUND', '匹配结果不存在或无权访问', [], 404);
  const drift = [0.3, -0.5, 0.1][db.matches.length % 3];
  const created = clone(source);
  created.id = randomId();
  created.run_id = randomId();
  created.rerun_of = source.id;
  created.total_score = Math.max(0, Math.min(100, Math.round((source.total_score + drift) * 10) / 10));
  created.verdict = verdictOf(created.total_score);
  created.created_at = nowIso();
  db.matches.unshift(created);
  persist();
  return created;
}

/* ── 投递看板 ──────────────────────────────────────────────────── */

function countsOf(applications) {
  const counts = { todo: 0, applied: 0, interview: 0, offer: 0, rejected: 0, ghosted: 0 };
  for (const row of applications) {
    if (row && Object.prototype.hasOwnProperty.call(counts, row.status)) counts[row.status] += 1;
  }
  return counts;
}

/** POST /applications —— (owner, jd, resume) 唯一，重复 → 409 CONFLICT */
export async function createApplication(payload = {}) {
  const db = loadStore();
  const jd = db.jds.find((row) => row.id === payload.jd_id);
  if (!jd) throw jdNotFound();
  const resume = db.resumes.find((row) => row.id === payload.resume_id);
  if (!resume) throw new ApiError('NOT_FOUND', '简历不存在或无权访问', [], 404);

  const duplicate = db.applications.find(
    (row) => row.jd_id === payload.jd_id && row.resume_id === payload.resume_id,
  );
  if (duplicate) {
    throw new ApiError('CONFLICT', '该 JD + 简历已存在投递记录', [{ application_id: duplicate.id }], 409);
  }

  const matched = payload.match_id
    ? db.matches.find((row) => row.id === payload.match_id)
    : null;
  const now = nowIso();
  const record = {
    ...clone(APPLICATION_MAIN),
    id: randomId(),
    match_id: payload.match_id || null,
    jd_id: payload.jd_id,
    resume_id: payload.resume_id,
    status: payload.status || 'todo',
    channel: payload.channel || null,
    applied_at: null,
    next_action_at: null,
    notes: payload.notes || null,
    jd: { company: jd.company, title: jd.title },
    total_score: matched ? matched.total_score : null,
    created_at: now,
    updated_at: now,
  };
  if (record.status === 'applied') record.applied_at = now;
  db.applications.unshift(record);
  persist();
  return clone(record);
}

export async function listApplications(params = {}) {
  const db = loadStore();
  let rows = db.applications.slice();
  if (params.status) {
    const wanted = String(params.status)
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
    if (wanted.length) rows = rows.filter((row) => wanted.includes(row.status));
  }
  const page = paginate(rows, params);
  return {
    items: clone(page.items),
    total: page.total,
    limit: page.limit,
    offset: page.offset,
    counts_by_status: countsOf(db.applications),
  };
}

/** PATCH /applications/{id} —— 状态机 + 并发保护 + todo→applied 自动写 applied_at */
export async function patchApplication(id, patch = {}) {
  const db = loadStore();
  const record = db.applications.find((row) => row.id === id);
  if (!record) throw new ApiError('NOT_FOUND', '投递记录不存在或无权访问', [], 404);

  const fields = ['status', 'notes', 'channel', 'next_action_at'];
  if (!fields.some((field) => Object.prototype.hasOwnProperty.call(patch, field))) {
    throw new ApiError('VALIDATION_ERROR', '至少传 status / notes / channel / next_action_at 之一', [], 422);
  }
  if (
    patch.expected_updated_at &&
    record.updated_at &&
    patch.expected_updated_at !== record.updated_at
  ) {
    throw new ApiError('CONFLICT', '该投递记录已被修改，请刷新后再试', [
      { field: 'expected_updated_at', expected: patch.expected_updated_at, actual: record.updated_at },
    ], 409);
  }

  if (patch.status && patch.status !== record.status) {
    if (!canTransition(record.status, patch.status)) {
      throw new ApiError(
        'INVALID_TRANSITION',
        `不允许从 ${record.status} 流转到 ${patch.status}`,
        [{ from: record.status, to: patch.status, allowed: allowedTransitions(record.status) }],
        422,
      );
    }
    if (record.status === 'todo' && patch.status === 'applied' && !record.applied_at) {
      record.applied_at = nowIso();
    }
    record.status = patch.status;
  }
  if (Object.prototype.hasOwnProperty.call(patch, 'notes')) {
    const notes = patch.notes === null ? null : String(patch.notes).slice(0, 4000);
    record.notes = notes;
  }
  if (Object.prototype.hasOwnProperty.call(patch, 'channel')) record.channel = patch.channel;
  if (Object.prototype.hasOwnProperty.call(patch, 'next_action_at')) {
    record.next_action_at = patch.next_action_at;
  }
  record.updated_at = nowIso();
  persist();
  return clone(record);
}

/** 调试用：把内存 store 暴露出来（只读快照，不改） */
export function snapshotMockData() {
  return clone(loadStore());
}
