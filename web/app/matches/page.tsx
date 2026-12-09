'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import api from '@/lib/api';
import { formatScore, formatTime, VERDICT_LABELS, verdictOf } from '@/lib/domain.js';
import type { MatchSummary } from '@/lib/types';
import { Badge, EmptyState, ErrorNotice, SectionCard, ScoreBar, verdictTone } from '@/components/ui';

export default function MatchesPage() {
  const [items, setItems] = useState<MatchSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<any>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const page = await api.listMatches({ limit: 20, order: 'created_at.desc' });
      setItems(page.items || []);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="stack">
      <header className="stack">
        <h1>② 匹配结果</h1>
        <p className="muted small">
          列表来自 <code>GET /matches</code>（摘要不带 evidence）；点进详情再取{' '}
          <code>GET /matches/&#123;id&#125;</code> 的完整证据（契约 §3.11 / §3.12）。
        </p>
        <div className="row">
          <button type="button" onClick={load} disabled={loading}>
            {loading ? '刷新中…' : '刷新'}
          </button>
          <Link className="small" href="/import">
            导入新的 JD →
          </Link>
        </div>
      </header>

      <ErrorNotice error={error} title="加载匹配列表失败" onRetry={load} />

      {loading && items.length === 0 ? <p className="skeleton">加载中…</p> : null}

      {!loading && !error && items.length === 0 ? (
        <EmptyState title="还没有匹配记录">
          去 <Link href="/import">导入 JD</Link> 并点「开始匹配」。
        </EmptyState>
      ) : null}

      <div className="grid">
        {items.map((item) => {
          const verdict = item.verdict || verdictOf(item.total_score);
          return (
            <SectionCard
              key={item.id}
              title={
                <Link href={`/matches/${item.id}`}>
                  匹配 {formatScore(item.total_score)} 分
                </Link>
              }
              extra={<Badge tone={verdictTone(verdict)}>{VERDICT_LABELS[verdict] || verdict}</Badge>}
            >
              <ScoreBar value={item.total_score} tone={verdictTone(verdict)} />
              <p className="small muted wrap-anywhere">
                jd <code>{item.jd_id.slice(0, 8)}…</code> · resume{' '}
                <code>{item.resume_id.slice(0, 8)}…</code>
              </p>
              <p className="small muted">
                {formatTime(item.created_at)} · {item.rubric_version}
              </p>
              <p className="small">
                <Link href={`/matches/${item.id}`}>展开 5 个分项与证据 →</Link>
              </p>
            </SectionCard>
          );
        })}
      </div>
    </div>
  );
}
