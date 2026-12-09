import type {
  ApiErrorShape,
  ApplicationListResponse,
  ApplicationRecord,
  ApplicationStatus,
  JdListItem,
  JdRecord,
  MatchDetail,
  MatchSummary,
  Paged,
  ResumeRecord,
} from './types';

export declare const API_MODE: 'mock' | 'real';
export declare const isMock: boolean;
export declare const API_BASE: string;
export declare const CONTRACT_VERSION: string;
export declare const MOCK_STORAGE_KEY: string;
export declare const DEMO_JD_TEXT: string;

export declare class ApiError extends Error {
  code: string;
  details: unknown[];
  status: number;
  request_id: string;
}

export declare function resetMockData(): unknown;

export interface JdCreatePayload {
  raw_text: string;
  source_url?: string | null;
  source_platform?: string | null;
  company?: string | null;
  title?: string | null;
  extract?: boolean;
}

export interface MatchCreatePayload {
  jd_id: string;
  resume_id: string;
  strict_evidence?: boolean;
  rubric_version?: string;
}

export interface ApplicationCreatePayload {
  match_id?: string | null;
  jd_id: string;
  resume_id: string;
  status?: ApplicationStatus;
  channel?: string | null;
  notes?: string | null;
}

export interface ApplicationPatchPayload {
  status?: ApplicationStatus;
  notes?: string | null;
  channel?: string | null;
  next_action_at?: string | null;
  expected_updated_at?: string;
}

export declare const api: {
  mode: 'mock' | 'real';
  base: string;
  createJd(payload: JdCreatePayload): Promise<JdRecord>;
  listJds(params?: Record<string, unknown>): Promise<Paged<JdListItem>>;
  getJd(id: string): Promise<JdRecord>;
  reExtractJd(id: string): Promise<JdRecord>;
  listResumes(params?: Record<string, unknown>): Promise<Paged<ResumeRecord>>;
  getResume(id: string): Promise<ResumeRecord>;
  createMatch(payload: MatchCreatePayload): Promise<MatchDetail>;
  listMatches(params?: Record<string, unknown>): Promise<Paged<MatchSummary>>;
  getMatch(id: string): Promise<MatchDetail>;
  rerunMatch(id: string): Promise<MatchDetail>;
  listApplications(params?: Record<string, unknown>): Promise<ApplicationListResponse>;
  createApplication(payload: ApplicationCreatePayload): Promise<ApplicationRecord>;
  patchApplication(id: string, patch: ApplicationPatchPayload): Promise<ApplicationRecord>;
  resetMockData(): unknown;
};

export type { ApiErrorShape };

export default api;
