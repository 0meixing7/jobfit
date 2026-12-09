'use client';

import type { ReactNode } from 'react';
import type { Verdict } from '@/lib/types';

export function Badge({
  tone = 'neutral',
  children,
}: {
  tone?: 'neutral' | 'ok' | 'warn' | 'danger' | 'info';
  children: ReactNode;
}) {
  return <span className={`badge badge--${tone}`}>{children}</span>;
}

export function ScoreBar({ value, tone }: { value: number; tone?: 'ok' | 'warn' | 'danger' }) {
  const width = Math.max(0, Math.min(100, Number.isFinite(value) ? value : 0));
  return (
    <div className="scorebar" role="img" aria-label={`${width.toFixed(1)} 分（满分 100）`}>
      <div className={`scorebar__fill${tone ? ` scorebar__fill--${tone}` : ''}`} style={{ width: `${width}%` }} />
    </div>
  );
}

/** 阈值口径来自 rubric §3：>=75 match、>=55 partial、否则 mismatch */
export function verdictTone(verdict: Verdict): 'ok' | 'warn' | 'danger' {
  if (verdict === 'match') return 'ok';
  if (verdict === 'partial') return 'warn';
  return 'danger';
}

export interface NoticeError {
  code?: string;
  message?: string;
  details?: unknown[];
  request_id?: string;
}

export function ErrorNotice({
  error,
  title,
  onRetry,
  children,
}: {
  error: NoticeError | null;
  title?: string;
  onRetry?: () => void;
  children?: ReactNode;
}) {
  if (!error) return null;
  return (
    <div className="notice notice--danger stack" role="alert">
      <div className="row row--between">
        <span>
          {title || '请求失败'}
          {error.code ? (
            <>
              {' '}
              · <span className="notice__code">{error.code}</span>
            </>
          ) : null}
        </span>
        {onRetry ? (
          <button type="button" onClick={onRetry}>
            重试
          </button>
        ) : null}
      </div>
      <p className="wrap-anywhere">{error.message || '未知错误'}</p>
      {error.details && error.details.length > 0 ? (
        <details>
          <summary className="small">错误详情（details）</summary>
          <pre className="small mono wrap-anywhere" style={{ margin: '6px 0 0' }}>
            {JSON.stringify(error.details, null, 2)}
          </pre>
        </details>
      ) : null}
      {error.request_id ? <p className="small muted">request_id: {error.request_id}</p> : null}
      {children}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <p style={{ fontWeight: 600, color: 'var(--text)' }}>{title}</p>
      {children ? <div className="small" style={{ marginTop: 6 }}>{children}</div> : null}
    </div>
  );
}

export function SectionCard({
  title,
  extra,
  children,
}: {
  title: ReactNode;
  extra?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card stack">
      <div className="card__head">
        <h2>{title}</h2>
        {extra ? <div className="row">{extra}</div> : null}
      </div>
      {children}
    </section>
  );
}
