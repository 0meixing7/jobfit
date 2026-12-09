'use client';

import { useState } from 'react';
import type { EvidenceItem, Subscores } from '@/lib/types';
import { subscoreRows } from '@/lib/domain.js';
import EvidenceList from '@/components/EvidenceList';
import { Badge, ScoreBar } from '@/components/ui';

function toneFor(score: number): 'ok' | 'warn' | 'danger' {
  if (score >= 75) return 'ok';
  if (score >= 55) return 'warn';
  return 'danger';
}

function formatRawValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (Array.isArray(value)) return value.length ? value.join(' / ') : '（空）';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

/**
 * 5 个分项分（契约 §5.2），点「展开证据」后按 `dimension` 过滤出原文引用（§5.3 / §6.2）。
 * `raw` 里的中间量原样展示，方便人工核对分数是怎么来的。
 */
export default function SubscoreTable({
  subscores,
  evidence,
}: {
  subscores: Subscores;
  evidence: EvidenceItem[];
}) {
  const [active, setActive] = useState<string | null>(null);
  const rows = subscoreRows(subscores);
  const list = Array.isArray(evidence) ? evidence : [];

  return (
    <div className="subscores">
      {rows.map((row: any) => {
        const open = active === row.key;
        const items = list.filter((item) => item.dimension === row.key);
        return (
          <div key={row.key} className="subscore" data-active={open}>
            <div className="subscore__head">
              <div style={{ minWidth: 0 }}>
                <div className="row">
                  <strong>{row.label}</strong>
                  <code className="muted small">{row.key}</code>
                  {items.length === 0 ? <Badge tone="warn">无证据</Badge> : null}
                </div>
                <div className="subscore__meta">
                  <span>权重 {row.weight.toFixed(2)}</span>
                  <span>贡献 {row.contribution.toFixed(1)}</span>
                  <span>证据 {items.length} 条</span>
                </div>
              </div>
              <div className="score score--xl" style={{ fontSize: 22 }}>
                {typeof row.score === 'number' ? row.score.toFixed(1) : '—'}
                <span className="muted small"> /100</span>
              </div>
            </div>

            <div style={{ marginTop: 8 }}>
              <ScoreBar value={row.score} tone={toneFor(row.score)} />
            </div>

            {Object.keys(row.raw).length > 0 ? (
              <div className="rawlist">
                {Object.entries(row.raw).map(([key, value]) => (
                  <code key={key} title={key}>
                    {key}: {formatRawValue(value)}
                  </code>
                ))}
              </div>
            ) : null}

            <button
              type="button"
              aria-expanded={open}
              onClick={() => setActive(open ? null : row.key)}
              style={{ marginTop: 8 }}
            >
              {open ? '收起证据' : `展开证据（${items.length}）`}
            </button>

            {open ? (
              <div style={{ marginTop: 10 }}>
                <EvidenceList
                  evidence={list}
                  dimension={row.key}
                  emptyHint={`「${row.label}」没有证据 —— 契约 §5.3 要求每个分项至少 1 条原文引用`}
                />
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
