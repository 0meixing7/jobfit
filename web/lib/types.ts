/**
 * 契约 contract-v1.0.0 的 TS 类型。字段与 `docs/contracts.md` §1 / §3 / §5 一一对应；
 * 改动契约时同步改这里（README 有「切真后端要改哪几个文件」）。
 */

export type Verdict = 'match' | 'partial' | 'mismatch';
export type Dimension = 'skills' | 'experience' | 'keywords' | 'hard_requirements' | 'bonus';
export type Severity = 'blocker' | 'high' | 'medium' | 'low';
export type ApplicationStatus = 'todo' | 'applied' | 'interview' | 'offer' | 'rejected' | 'ghosted';
export type ExtractStatus = 'pending' | 'succeeded' | 'failed';

export interface Paged<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

/** §5.2 */
export interface Subscore {
  weight: number;
  score: number;
  raw: Record<string, unknown>;
}

export interface Subscores {
  skills: Subscore;
  experience: Subscore;
  keywords: Subscore;
  hard_requirements: Subscore;
  bonus: Subscore;
  /**
   * 显式字符串索引签名（值类型与 5 个具名键一致）。
   *
   * 为什么必须写：`lib/domain.js` 的 `recomputeTotal / subscoreRows` 在 JSDoc 里把入参声明成
   * `Record<string, {weight?: number, score?: number}>`。TS 只给**对象字面量类型**隐式索引签名，
   * `interface` 不会获得，所以把 `Subscores` 直接传进去会报 TS2345（Subscores 缺少索引签名）。
   * 加上这条索引签名后：① 可直接传给那两个函数；② 允许用 `DIMENSION_ORDER` 里的 string 遍历；
   * ③ 仍然强制 5 个具名键存在（缺一个就在别处报错），不会退化成 `any`。
   */
  [dimension: string]: Subscore;
}

/** §5.3 */
export interface EvidenceItem {
  id: string;
  dimension: Dimension;
  claim: string;
  jd_quote: string;
  resume_quote: string;
  jd_span: [number, number];
  resume_span: [number, number];
  verified: boolean;
}

/** §5.4 */
export interface Verification {
  checked_quotes: number;
  verified_quotes: number;
  dropped_unverified: number;
  evidence_complete: boolean;
  dimensions_without_evidence: string[];
}

/** §5.5 */
export interface Gap {
  dimension: string;
  item: string;
  severity: Severity;
  note: string;
}

/** §3.10 完整匹配对象 */
export interface MatchDetail {
  id: string;
  jd_id: string;
  resume_id: string;
  run_id: string;
  rerun_of: string | null;
  total_score: number;
  verdict: Verdict;
  subscores: Subscores;
  gaps: Gap[];
  evidence: EvidenceItem[];
  verification: Verification;
  rubric_version: string;
  prompt_version: string;
  model: string;
  input_hash: string;
  latency_ms?: number;
  created_at: string;
}

/** §3.11 摘要 */
export interface MatchSummary {
  id: string;
  jd_id: string;
  resume_id: string;
  run_id: string;
  total_score: number;
  verdict: Verdict;
  rubric_version: string;
  created_at: string;
}

/** §4 JD 抽取结果 */
export interface JdExtracted {
  company: string | null;
  title: string;
  location: string | null;
  seniority: string;
  employment_type: string;
  years_min: number | null;
  years_max: number | null;
  education_min: string;
  must_skills: { name: string; quote: string }[];
  nice_skills: { name: string; quote: string }[];
  hard_requirements: { id: string; text: string; kind: string; quote: string }[];
  bonus_items: { text: string; quote: string }[];
  keywords: { term: string; weight: number }[];
  responsibilities: { text: string; quote: string }[];
  language: string;
}

/** §3.3 JD 完整对象 */
export interface JdRecord {
  id: string;
  owner_id: string;
  company: string | null;
  title: string | null;
  location: string | null;
  seniority: string;
  employment_type: string;
  years_min: number | null;
  years_max: number | null;
  education_min: string;
  source_url: string | null;
  source_platform: string | null;
  content_hash: string;
  raw_text: string;
  extract_status: ExtractStatus;
  extract_error: string | null;
  extract_model: string | null;
  prompt_version: string;
  extracted: JdExtracted | null;
  created_at: string;
  updated_at: string;
  deduped?: boolean;
}

/** §3.4 列表项 */
export interface JdListItem {
  id: string;
  company: string | null;
  title: string | null;
  location: string | null;
  seniority: string;
  years_min: number | null;
  extract_status: ExtractStatus;
  source_platform: string | null;
  created_at: string;
}

/** §3.9 */
export interface ResumeRecord {
  id: string;
  name: string;
  years_experience: number | null;
  highest_education: string;
  extract_status: ExtractStatus;
  is_default: boolean;
  skill_count: number;
  created_at: string;
}

/** §3.14 / §3.15 / §3.16 */
export interface ApplicationRecord {
  id: string;
  match_id: string | null;
  jd_id: string;
  resume_id: string;
  status: ApplicationStatus;
  channel: string | null;
  applied_at: string | null;
  next_action_at: string | null;
  notes: string | null;
  jd?: { company: string | null; title: string | null } | null;
  total_score?: number | null;
  created_at?: string;
  updated_at: string;
}

export interface ApplicationListResponse extends Paged<ApplicationRecord> {
  counts_by_status: Record<ApplicationStatus, number>;
}

/** §2 错误结构 */
export interface ApiErrorShape {
  code: string;
  message: string;
  details?: unknown[];
  request_id?: string;
}
