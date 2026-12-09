'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import api from '@/lib/api';
import {
  HARD_FAIL_CAP,
  PASS_THRESHOLD,
  VERDICT_LABELS,
  evidenceAudit,
  formatScore,
  formatTime,
  hasBlockerGap,
  recomputeTotal,
  sortGaps,
  verdictOf,
} from '@/lib/domain.js';
import { SEVERITY_LABEL } from '@/lib/labels';
import type { MatchDetail, Severity } from '@/lib/types';
import SubscoreTable from '@/components/SubscoreTable';
import EvidenceList from '@/components/EvidenceList';
import { Badge, ErrorNotice, SectionCard, ScoreBar, verdictTone } from '@/components/ui';

export default function MatchDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const id = params?.id;

  const [match, setMatch] = useState<MatchDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<any>(null);
  const [rerunning, setRerunning] = useState(false);
  const [rerun, setRerun] = useState<MatchDetail | null>(null);
  const [rerunError, setRerunError] = useState<any>(null);
  const [adding, setAdding] = useState(false);
  const [appError, setAppError] = useState<any>(null);
  const [appCreated, setAppCreated] = useState<any>(null);

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const detail = await api.getMatch(id);
      setMatch(detail);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  const audit = useMemo(
    () => (match ? evidenceAudit(match.evidence, match.verification) : null),
    [match],
  );
  const recomputed = useMemo(() => (match ? recomputeTotal(match.subscores) : null), [match]);
  const gaps = useMemo(() => (match ? sortGaps(match.gaps) : []), [match]);

  if (loading) return <p className="skeleton">加载匹配详情…</p>;

  if (error) {
    return (
      <div className="stack">
        <ErrorNotice error={error} title="加载匹配详情失败" onRetry={load} />
        <p className="small">
          <Link href="/matches">← 回匹配列表</Link>
        </p>
      </div>
    );
  }

  if (!match) return null;

  const verdict = match.verdict || verdictOf(match.total_score);
  const blocked = hasBlockerGap(match.gaps);
  const cappedDelta =
    recomputed && Math.abs(recomputed.total - match.total_score) > 0.05 ? recomputed.total : null;

  const handleRerun = async () => {
    setRerunning(true);
    setRerunError(null);
    try {
      const created = await api.rerunMatch(match.id);
      setRerun(created);
      router.refresh();
    } catch (err) {
      setRerunError(err);
    } finally {
      setRerunning(false);
    }
  };

  const handleAddToBoard = async () => {
    setAdding(true);
    setAppError(null);
    try {
      const created = await api.createApplication({
        match_id: match.id,
        jd_id: match.jd_id,
        resume_id: match.resume_id,
        status: 'todo',
        notes: '从匹配结果页加入',
      });
      setAppCreated(created);
    } catch (err) {
      setAppError(err);
    } finally {
      setAdding(false);
    }
  };

  return (
    <div className="stack">
      <header className="stack">
        <p className="small">
          <Link href="/matches">← 匹配列表</Link>
        </p>
        <div className="row row--between" style={{ alignItems: 'flex-end' }}>
          <div style={{ minWidth: 0 }}>
            <h1>
              总分 <span className="score score--xl">{formatScore(match.total_score)}</span>
              <span className="muted small"> /100</span>
            </h1>
            <div className="row" style={{ marginTop: 6 }}>
              <Badge tone={verdictTone(verdict)}>{VERDICT_LABELS[verdict] || verdict}</Badge>
              {blocked ? <Badge tone="danger">硬性要求未达标 · 封顶 {HARD_FAIL_CAP}</Badge> : null}
              {match.rerun_of ? <Badge tone="info">重跑（rerun_of {match.rerun_of.slice(0, 8)}…）</Badge> : null}
              {audit && !audit.complete ? <Badge tone="warn">证据不完整</Badge> : null}
            </div>
          </div>
          <div className="row">
            <button type="button" onClick={handleRerun} disabled={rerunning}>
              {rerunning ? '重跑中…' : '重新跑一次（稳定性）'}
            </button>
            <button type="button" data-variant="primary" onClick={handleAddToBoard} disabled={adding}>
              {adding ? '加入中…' : '加入投递看板'}
            </button>
          </div>
        </div>
        <ScoreBar value={match.total_score} tone={verdictTone(verdict)} />
        <p className="small muted wrap-anywhere">
          {formatTime(match.created_at)} · model {match.model} · rubric {match.rubric_version} · prompt{' '}
          {match.prompt_version}
          {typeof match.latency_ms === 'number' ? ` · ${match.latency_ms}ms` : ''}
          <br />
          input_hash <code>{match.input_hash.slice(0, 30)}…</code>（同输入重跑必须一致）
        </p>
      </header>

      {appCreated ? (
        <div className="notice notice--info" role="status">
          已加入看板（status=<code>{appCreated.status}</code>）。
          <Link href="/board" style={{ marginLeft: 8 }}>
            打开投递看板 →
          </Link>
        </div>
      ) : null}
      <ErrorNotice error={appError} title="加入看板失败" />
      <ErrorNotice error={rerunError} title="重跑失败" />

      {rerun ? (
        <div className="notice notice--info" role="status">
          重跑完成：{formatScore(rerun.total_score)} 分（原 {formatScore(match.total_score)} 分，差{' '}
          <strong>{(rerun.total_score - match.total_score).toFixed(1)}</strong>）；verdict{' '}
          {rerun.verdict === match.verdict ? '一致' : `变为 ${VERDICT_LABELS[rerun.verdict] || rerun.verdict}`}；input_hash{' '}
          {rerun.input_hash === match.input_hash ? '一致 ✅' : '不一致 ⚠（不算同输入重跑）'}。
          <Link href={`/matches/${rerun.id}`} style={{ marginLeft: 8 }}>
            查看这次结果 →
          </Link>
        </div>
      ) : null}

      <SectionCard
        title="5 个分项分"
        extra={<Badge tone="neutral">Σ 权重 = 1.00</Badge>}
      >
        <SubscoreTable subscores={match.subscores} evidence={match.evidence} />
        {recomputed ? (
          <p className="small muted">
            分项加权合计 {formatScore(recomputed.total)} 分
            {cappedDelta !== null
              ? `，最终总分 ${formatScore(match.total_score)} 分（低于合计 ${
                  blocked ? `—— 硬性要求未通过，按 rubric §3 封顶 ${HARD_FAIL_CAP}` : '—— 请核对 rubric 封顶规则'
                }）`
              : `，与最终总分 ${formatScore(match.total_score)} 一致`}
            {!recomputed.verified ? '；⚠ 权重和不为 1.00' : ''}
          </p>
        ) : null}
        <p className="small muted">
          阈值：≥{PASS_THRESHOLD} 匹配 / ≥55 部分匹配 / &lt;55 不匹配（rubric §3）。
        </p>
      </SectionCard>

      <SectionCard
        title={`缺失项 / 未满足（${gaps.length}）`}
        extra={gaps.some((gap: any) => gap.severity === 'blocker') ? <Badge tone="danger">有 blocker</Badge> : null}
      >
        {gaps.length === 0 ? (
          <p className="muted small">没有缺失项（gaps 为空数组）。</p>
        ) : (
          <ul style={{ paddingLeft: 0, listStyle: 'none' }}>
            {gaps.map((gap: any, index: number) => (
              <li
                key={`${gap.dimension}-${gap.item}-${index}`}
                style={{ marginTop: index === 0 ? 0 : 10, paddingTop: index === 0 ? 0 : 10, borderTop: index === 0 ? 'none' : '1px dashed var(--border)' }}
              >
                <div className="row">
                  <Badge
                    tone={
                      gap.severity === 'blocker'
                        ? 'danger'
                        : gap.severity === 'high'
                          ? 'warn'
                          : 'neutral'
                    }
                  >
                    {SEVERITY_LABEL[gap.severity as Severity] || gap.severity}
                  </Badge>
                  <strong className="wrap-anywhere">{gap.item}</strong>
                  <code className="muted small">{gap.dimension}</code>
                </div>
                <p className="small muted wrap-anywhere" style={{ marginTop: 4 }}>
                  {gap.note}
                </p>
              </li>
            ))}
          </ul>
        )}
      </SectionCard>

      <SectionCard
        title="证据审计"
        extra={audit?.complete ? <Badge tone="ok">证据完整</Badge> : <Badge tone="warn">有缺口</Badge>}
      >
        <div className="grid">
          <p className="small">
            校验 <code>{audit?.checked ?? 0}</code> 条 / 通过{' '}
            <code>{audit?.verified ?? 0}</code> 条 / 丢弃 <code>{audit?.dropped ?? 0}</code> 条
          </p>
          <p className="small">
            未通过原文校验的证据：<code>{audit?.unverifiedCount ?? 0}</code> 条
            {audit && audit.unverifiedCount > 0 ? '（灰显标注）' : ''}
          </p>
        </div>
        {audit && audit.dimensionsWithoutEvidence.length > 0 ? (
          <p className="small muted">
            无证据分项：
            {audit.dimensionsWithoutEvidence.map((dimension: string) => (
              <code key={dimension} style={{ marginRight: 6 }}>
                {dimension}
              </code>
            ))}
          </p>
        ) : null}
        <details>
          <summary>查看全部证据（{match.evidence.length} 条，跨分项）</summary>
          <div style={{ marginTop: 10 }}>
            <EvidenceList evidence={match.evidence} />
          </div>
        </details>
      </SectionCard>
    </div>
  );
}
