'use client';

import { useState } from 'react';
import Link from 'next/link';
import type { ApplicationRecord, ApplicationStatus } from '@/lib/types';
import { allowedTransitions, formatScore, formatTime } from '@/lib/domain.js';
import { STATUS_LABEL } from '@/lib/labels';
import { Badge } from '@/components/ui';

export interface BoardColumn {
  status: string;
  label: string;
  count: number;
  items: ApplicationRecord[];
}

function statusTone(status: string): 'neutral' | 'ok' | 'warn' | 'danger' | 'info' {
  if (status === 'todo') return 'neutral';
  if (status === 'applied') return 'info';
  if (status === 'interview') return 'warn';
  if (status === 'offer') return 'ok';
  return 'danger';
}

function JobCard({
  card,
  busy,
  onTransition,
  onSaveNotes,
}: {
  card: ApplicationRecord;
  busy: boolean;
  onTransition: (card: ApplicationRecord, to: ApplicationStatus) => void;
  onSaveNotes: (card: ApplicationRecord, notes: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(card.notes || '');
  const transitions = allowedTransitions(card.status);

  return (
    <article className="jobcard">
      <p className="jobcard__title">
        {card.jd?.company || '—'} · {card.jd?.title || '—'}
      </p>
      <div className="row" style={{ gap: 6 }}>
        {typeof card.total_score === 'number' ? (
          <Badge tone={card.total_score >= 75 ? 'ok' : card.total_score >= 55 ? 'warn' : 'danger'}>
            匹配 {formatScore(card.total_score)}
          </Badge>
        ) : (
          <Badge tone="neutral">无匹配分</Badge>
        )}
        <Badge tone="neutral">{card.channel || '未填渠道'}</Badge>
      </div>

      <p className="small muted" style={{ marginTop: 6 }}>
        投递 {formatTime(card.applied_at)} · 跟进 {formatTime(card.next_action_at)}
      </p>

      {card.notes && !editing ? <p className="jobcard__notes">{card.notes}</p> : null}

      {editing ? (
        <div style={{ marginTop: 8 }}>
          <label htmlFor={`notes-${card.id}`}>备注（≤4000 字符）</label>
          <textarea
            id={`notes-${card.id}`}
            value={draft}
            maxLength={4000}
            onChange={(event) => setDraft(event.target.value)}
            style={{ minHeight: 90 }}
          />
          <div className="jobcard__actions">
            <button
              type="button"
              data-variant="primary"
              disabled={busy}
              onClick={() => {
                onSaveNotes(card, draft);
                setEditing(false);
              }}
            >
              保存备注
            </button>
            <button
              type="button"
              onClick={() => {
                setDraft(card.notes || '');
                setEditing(false);
              }}
            >
              取消
            </button>
          </div>
        </div>
      ) : (
        <div className="jobcard__actions">
          <select
            aria-label={`把「${card.jd?.title || '该岗位'}」流转到`}
            value=""
            disabled={busy || transitions.length === 0}
            onChange={(event) => {
              const next = event.target.value;
              if (next) onTransition(card, next as ApplicationStatus);
              event.target.value = '';
            }}
          >
            <option value="" disabled>
              {transitions.length === 0 ? '终态，不能再流转' : '流转到…'}
            </option>
            {transitions.map((status: string) => (
              <option key={status} value={status}>
                → {STATUS_LABEL[status as ApplicationStatus] || status}
              </option>
            ))}
          </select>
          <button type="button" onClick={() => setEditing(true)} disabled={busy}>
            改备注
          </button>
        </div>
      )}

      {card.match_id ? (
        <p className="small" style={{ marginTop: 6 }}>
          <Link href={`/matches/${card.match_id}`}>查看匹配证据 →</Link>
        </p>
      ) : null}
    </article>
  );
}

/**
 * 投递看板（契约 §3.15 / §3.16）。
 * 列头计数直接用后端 `counts_by_status`（§6.4），不前端二次聚合；
 * 可选流转项来自状态机 §1.7，非法流转由后端 `422 INVALID_TRANSITION` 兜底。
 */
export default function KanbanBoard({
  columns,
  busyId,
  onTransition,
  onSaveNotes,
}: {
  columns: BoardColumn[];
  busyId: string | null;
  onTransition: (card: ApplicationRecord, to: ApplicationStatus) => void;
  onSaveNotes: (card: ApplicationRecord, notes: string) => void;
}) {
  return (
    <div className="board">
      {columns.map((column) => (
        <section className="column" key={column.status} aria-label={`${column.label}（${column.count}）`}>
          <div className="column__head">
            <span className="row" style={{ gap: 6 }}>
              {column.label}
              <Badge tone={statusTone(column.status)}>{column.count}</Badge>
            </span>
            <code className="muted small">{column.status}</code>
          </div>
          <div className="column__body">
            {column.items.length === 0 ? (
              <p className="small muted" style={{ padding: '6px 2px' }}>
                暂无
              </p>
            ) : (
              column.items.map((card) => (
                <JobCard
                  key={card.id}
                  card={card}
                  busy={busyId === card.id}
                  onTransition={onTransition}
                  onSaveNotes={onSaveNotes}
                />
              ))
            )}
          </div>
        </section>
      ))}
    </div>
  );
}
