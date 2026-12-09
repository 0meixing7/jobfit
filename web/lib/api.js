/**
 * 唯一数据入口。页面只 import `api`，不关心 mock / real。
 *
 * 切换数据源：`NEXT_PUBLIC_API_MODE=mock|real`（默认 mock）。
 * 契约 §0：Base URL 本地 `http://127.0.0.1:8000/api/v1`，错误结构见契约 §2。
 */

import * as mock from './mock/index.js';
import { ApiError } from './mock/index.js';

// 注意：`process.env.NEXT_PUBLIC_*` 必须**字面出现**，Next 才会在构建期内联。
// 外面套 `typeof process !== 'undefined'` 只是让同一份文件在无 process 的环境
// （浏览器冒烟夹具 / 单测）里也能 eval，内联后这层守卫等价于恒真。
const RAW_MODE = (typeof process !== 'undefined' && process.env && process.env.NEXT_PUBLIC_API_MODE) || '';
const RAW_BASE = (typeof process !== 'undefined' && process.env && process.env.NEXT_PUBLIC_API_BASE) || '';
const RAW_DEV_USER = (typeof process !== 'undefined' && process.env && process.env.NEXT_PUBLIC_DEV_USER) || '';

export const API_MODE = RAW_MODE === 'real' ? 'real' : 'mock';
export const isMock = API_MODE === 'mock';
export const API_BASE = RAW_BASE || 'http://127.0.0.1:8000/api/v1';
export const CONTRACT_VERSION = '1.0.0';
export { ApiError };
export { resetMockData, MOCK_STORAGE_KEY } from './mock/index.js';
export { DEMO_JD_TEXT } from './mock/jd.js';

function query(params = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue;
    search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : '';
}

function idempotencyKey() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.floor(Math.random() * 1e6)}`;
}

async function request(path, { method = 'GET', body, headers = {} } = {}) {
  const init = {
    method,
    cache: 'no-store',
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      ...headers,
    },
  };
  // 契约 §0：AUTH_MODE=dev 时后端接受 X-Dev-User 顶替 Bearer token
  if (RAW_DEV_USER) init.headers['X-Dev-User'] = RAW_DEV_USER;
  if (body !== undefined) init.body = JSON.stringify(body);

  let response;
  try {
    response = await fetch(API_BASE + path, init);
  } catch (error) {
    throw new ApiError(
      'NETWORK_ERROR',
      `连不上后端 ${API_BASE}（${error instanceof Error ? error.message : String(error)}）`,
      [],
      0,
    );
  }

  if (response.status === 204) return null;
  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch (error) {
      throw new ApiError('INTERNAL_ERROR', '响应不是合法 JSON', [{ body: text.slice(0, 200) }], response.status);
    }
  }
  if (!response.ok) {
    const error = (payload && payload.error) || {};
    throw new ApiError(
      error.code || 'INTERNAL_ERROR',
      error.message || `请求失败（HTTP ${response.status}）`,
      error.details || [],
      response.status,
    );
  }
  return payload;
}

export const api = {
  mode: API_MODE,
  base: API_BASE,

  /* JD */
  async createJd(payload) {
    if (isMock) return mock.createJd(payload);
    return request('/jds', {
      method: 'POST',
      body: payload,
      headers: { 'Idempotency-Key': idempotencyKey() },
    });
  },
  async listJds(params) {
    if (isMock) return mock.listJds(params);
    return request(`/jds${query(params)}`);
  },
  async getJd(id) {
    if (isMock) return mock.getJd(id);
    return request(`/jds/${id}`);
  },
  async reExtractJd(id) {
    if (isMock) return mock.reExtractJd(id);
    return request(`/jds/${id}/extract`, { method: 'POST' });
  },

  /* 简历 */
  async listResumes(params) {
    if (isMock) return mock.listResumes(params);
    return request(`/resumes${query(params)}`);
  },
  async getResume(id) {
    if (isMock) return mock.getResume(id);
    return request(`/resumes/${id}`);
  },

  /* 匹配 */
  async createMatch(payload) {
    if (isMock) return mock.createMatch(payload);
    return request('/matches', {
      method: 'POST',
      body: payload,
      headers: { 'Idempotency-Key': idempotencyKey() },
    });
  },
  async listMatches(params) {
    if (isMock) return mock.listMatches(params);
    return request(`/matches${query(params)}`);
  },
  async getMatch(id) {
    if (isMock) return mock.getMatch(id);
    return request(`/matches/${id}`);
  },
  async rerunMatch(id) {
    if (isMock) return mock.rerunMatch(id);
    return request(`/matches/${id}/rerun`, {
      method: 'POST',
      body: { rubric_version: 'rubric-v1.1.0', prompt_version: 'match-v1.0.0' },
    });
  },

  /* 投递看板 */
  async listApplications(params) {
    if (isMock) return mock.listApplications(params);
    return request(`/applications${query(params)}`);
  },
  async createApplication(payload) {
    if (isMock) return mock.createApplication(payload);
    return request('/applications', {
      method: 'POST',
      body: payload,
      headers: { 'Idempotency-Key': idempotencyKey() },
    });
  },
  async patchApplication(id, patch) {
    if (isMock) return mock.patchApplication(id, patch);
    return request(`/applications/${id}`, { method: 'PATCH', body: patch });
  },

  /* 开发工具 */
  resetMockData: mock.resetMockData,
};

export default api;
