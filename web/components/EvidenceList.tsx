'use client';

import type { Dimension, EvidenceItem } from '@/lib/types';
import { DIMENSION_LABEL } from '@/lib/labels';
import { Badge } from '@/components/ui';

/**
 * 原文证据列表（契约 §5.3 / §6.2）。
 * - `jd_quote` / `resume_quote` 两栏并排；窄屏（≤560px）自动竖排。
 * - `verified === false` 的证据灰显并标注「未通过原文校验」。
 */
export default function EvidenceList({
  evidence,
  dimension,
  emptyHint = '该分项没有证据',
}: {
  evidence: EvidenceItem[];
  dimension?: Dimension | string;
  emptyHint?: string;
}) {
  const rows = dimension ? evidence.filter((item) => item.dimension === dimension) : evidence;

  if (rows.length === 0) {
    return <p className="muted small">{emptyHint}</p>;
  }

  return (
    <div>
      {rows.map((item) => (
        <article key={item.id} className="evidence-item">
          <p className="evidence-item__claim small">
            {item.claim || '（缺少 claim）'}{' '}
            <Badge tone="neutral">{DIMENSION_LABEL[item.dimension] || item.dimension}</Badge>{' '}
            {item.verified === false ? <Badge tone="warn">未通过原文校验</Badge> : null}
          </p>
          <div className="evidence">
            <div>
              <p className="evidence__label">JD 原文</p>
              <blockquote className={`quote quote--jd${item.verified === false ? ' quote--unverified' : ''}`}>
                {item.jd_quote}
              </blockquote>
              <p className="small muted mono" style={{ marginTop: 4 }}>
                span [{item.jd_span?.[0] ?? '?'}, {item.jd_span?.[1] ?? '?'})
              </p>
            </div>
            <div>
              <p className="evidence__label">简历原文</p>
              <blockquote className={`quote quote--resume${item.verified === false ? ' quote--unverified' : ''}`}>
                {item.resume_quote}
              </blockquote>
              <p className="small muted mono" style={{ marginTop: 4 }}>
                span [{item.resume_span?.[0] ?? '?'}, {item.resume_span?.[1] ?? '?'})
              </p>
            </div>
          </div>
        </article>
      ))}
    </div>
  );
}
