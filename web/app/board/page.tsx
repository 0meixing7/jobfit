'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import api from '@/lib/api';
import { boardColumns } from '@/lib/domain.js';
import { STATUS_LABEL } from '@/lib/labels';
import type { ApplicationRecord, ApplicationStatus } from '@/lib/types';
import KanbanBoard from '@/components/KanbanBoard';
import { ErrorNotice, SectionCard } from '@/components/ui';

export default function BoardPage() {
  const [items, setItems] = useState<ApplicationRecord[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<any>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<any>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const page = await api.listApplications({ limit: 100, order: 'next_action_at.asc' });
      setItems(page.items || []);
      setCounts(page.counts_by_status || {});
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const columns = useMemo(() => boardColumns(items, counts), [items, counts]);
  const total = Object.values(counts).reduce((sum, value) => sum + (Number(value) || 0), 0);

  const handleTransition = async (card: ApplicationRecord, to: ApplicationStatus) => {
    setBusyId(card.id);
    setActionError(null);
    try {
      const updated = await api.patchApplication(card.id, {
        status: to,
        expected_updated_at: card.updated_at,
      });
      setItems((rows) =>
        rows.map((row) => (row.id === updated.id ? { ...row, ...updated } : row)),
      );
      // counts 以服务端为准，重新拉一次（契约 §6.4）
      await load();
    } catch (err) {
      setActionError(err);
    } finally {
      setBusyId(null);
    }
  };

  const handleSaveNotes = async (card: ApplicationRecord, notes: string) => {
    setBusyId(card.id);
    setActionError(null);
    try {
      const updated = await api.patchApplication(card.id, {
        notes,
        expected_updated_at: card.updated_at,
      });
      setItems((rows) => rows.map((row) => (row.id === updated.id ? { ...row, ...updated } : row)));
    } catch (err) {
      setActionError(err);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="stack">
      <header className="stack">
        <h1>③ 投递看板</h1>
        <p className="muted small">
          状态机按契约 §1.7：待投 → 已投 → 面试 → Offer；任一阶段可转「挂 / 失联」。列头计数直接用{' '}
          <code>counts_by_status</code>（§6.4）。流转与备注走 <code>PATCH /applications/&#123;id&#125;</code>
          ，带 <code>expected_updated_at</code> 做并发保护。
        </p>
        <div className="row">
          <button type="button" onClick={load} disabled={loading}>
            {loading ? '刷新中…' : '刷新'}
          </button>
          <Link className="small" href="/matches">
            从匹配结果加入看板 →
          </Link>
          <span className="small muted">共 {total} 张卡</span>
        </div>
      </header>

      <ErrorNotice error={error} title="加载看板失败" onRetry={load} />

      <ErrorNotice error={actionError} title="操作失败">
        {actionError && actionError.code === 'INVALID_TRANSITION' ? (
          <p className="small muted">按 <code>details[].allowed</code> 里的允许值重试（契约 §1.7）。</p>
        ) : null}
        {actionError && actionError.code === 'CONFLICT' ? (
          <p className="small muted">这张卡刚被改过（版本号对不上），点「刷新」拿最新版本再改。</p>
        ) : null}
      </ErrorNotice>

      {loading && items.length === 0 ? <p className="skeleton">加载看板…</p> : null}

      <KanbanBoard
        columns={columns}
        busyId={busyId}
        onTransition={handleTransition}
        onSaveNotes={handleSaveNotes}
      />

      <SectionCard title="状态口径">
        <ul className="small muted">
          {/* Object.keys 返回 string[]，索引前收敛成 ApplicationStatus[]，避免 TS7053 */}
          {(Object.keys(STATUS_LABEL) as ApplicationStatus[]).map((status) => (
            <li key={status}>
              <code>{status}</code> · {STATUS_LABEL[status]}
            </li>
          ))}
          <li>列头计数取自 <code>counts_by_status</code>；未取到本地值时才按卡片数回退。</li>
        </ul>
      </SectionCard>
    </div>
  );
}
