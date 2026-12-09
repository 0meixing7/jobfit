'use client';

import type { JdRecord } from '@/lib/types';
import { yearsLabel } from '@/lib/domain.js';
import { Badge } from '@/components/ui';

const SENIORITY_LABELS: Record<string, string> = {
  intern: '实习',
  junior: '初级',
  mid: '中级',
  senior: '高级',
  staff: '专家',
  unknown: '未知',
};

const EMPLOYMENT_LABELS: Record<string, string> = {
  full_time: '全职',
  part_time: '兼职',
  intern: '实习',
  contract: '外包/合同',
  unknown: '未知',
};

const EDUCATION_LABELS: Record<string, string> = {
  none: '不限',
  associate: '大专',
  bachelor: '本科',
  master: '硕士',
  phd: '博士',
  unknown: '未知',
};

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <span className="muted small">{label}：</span>
      <span className="small wrap-anywhere">{value}</span>
    </div>
  );
}

/**
 * JD 抽取结果展示（验收点：公司、岗位、硬性要求、加分项、关键词）。
 * 字段口径见契约 §3.3 `extracted`（§4.2 输出 schema）。
 */
export default function JdExtractionView({
  jd,
  onRetryExtract,
  retrying = false,
}: {
  jd: JdRecord;
  onRetryExtract?: () => void;
  retrying?: boolean;
}) {
  const extracted = jd.extracted;

  return (
    <section className="card stack" aria-label="JD 抽取结果">
      <div className="card__head">
        <div style={{ minWidth: 0 }}>
          <h2 className="wrap-anywhere">{jd.title || '（未抽取到岗位名）'}</h2>
          <p className="muted wrap-anywhere">
            {jd.company || '（未抽取到公司）'}
            {jd.location ? ` · ${jd.location}` : ''}
          </p>
        </div>
        <div className="row">
          <Badge tone={jd.extract_status === 'succeeded' ? 'ok' : jd.extract_status === 'failed' ? 'danger' : 'neutral'}>
            抽取 {jd.extract_status}
          </Badge>
          {jd.deduped ? <Badge tone="info">已去重（content_hash 命中）</Badge> : null}
        </div>
      </div>

      {jd.extract_status === 'failed' && jd.extract_error ? (
        <div className="notice notice--danger" role="alert">
          <p className="wrap-anywhere">抽取失败：{jd.extract_error}</p>
          <p className="small muted" style={{ marginTop: 6 }}>
            原文已落库（契约 §3.3 注），可以改完原文后再点「重新抽取」。
          </p>
          {onRetryExtract ? (
            <button
              type="button"
              data-variant="primary"
              onClick={onRetryExtract}
              disabled={retrying}
              style={{ marginTop: 8 }}
            >
              {retrying ? '重新抽取中…' : '重新抽取'}
            </button>
          ) : null}
        </div>
      ) : null}

      {jd.extract_status === 'pending' ? (
        <div className="notice notice--info">
          只存了原文，尚未抽取（<code>extract=false</code>）。
          {onRetryExtract ? (
            <button type="button" onClick={onRetryExtract} disabled={retrying} style={{ marginLeft: 8 }}>
              {retrying ? '抽取中…' : '开始抽取'}
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="grid">
        <Meta label="公司" value={jd.company || '未抽取到'} />
        <Meta label="岗位" value={jd.title || '未抽取到'} />
        <Meta label="地点" value={jd.location || '未抽取到'} />
        <Meta label="职级" value={SENIORITY_LABELS[jd.seniority] || jd.seniority} />
        <Meta label="用工形式" value={EMPLOYMENT_LABELS[jd.employment_type] || jd.employment_type} />
        <Meta label="年限要求" value={yearsLabel(jd)} />
        <Meta label="学历门槛" value={EDUCATION_LABELS[jd.education_min] || jd.education_min} />
        <Meta label="渠道" value={jd.source_platform || '—'} />
      </div>

      {jd.source_url ? (
        <p className="small">
          <span className="muted">来源链接：</span>
          <a className="wrap-anywhere" href={jd.source_url} target="_blank" rel="noreferrer">
            {jd.source_url}
          </a>
        </p>
      ) : null}

      {extracted ? (
        <>
          <div>
            <h3>硬性要求（{extracted.hard_requirements.length}）</h3>
            {extracted.hard_requirements.length === 0 ? (
              <p className="muted small">未抽取到硬性要求</p>
            ) : (
              <ul className="small" style={{ marginTop: 6 }}>
                {extracted.hard_requirements.map((item) => (
                  <li key={item.id} className="wrap-anywhere">
                    {item.text} <code className="muted">[{item.kind}]</code>
                    <blockquote className="quote quote--jd small" style={{ marginTop: 4 }}>
                      {item.quote}
                    </blockquote>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div>
            <h3>加分项（{extracted.bonus_items.length}）</h3>
            {extracted.bonus_items.length === 0 ? (
              <p className="muted small">未抽取到加分项</p>
            ) : (
              <ul className="small" style={{ marginTop: 6 }}>
                {extracted.bonus_items.map((item, index) => (
                  <li key={`${item.text}-${index}`} className="wrap-anywhere">
                    {item.text}
                    <blockquote className="quote quote--jd small" style={{ marginTop: 4 }}>
                      {item.quote}
                    </blockquote>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div>
            <h3>关键词（{extracted.keywords.length}）</h3>
            <div className="row" style={{ marginTop: 6 }}>
              {extracted.keywords.length === 0 ? (
                <p className="muted small">未抽取到关键词</p>
              ) : (
                extracted.keywords.map((keyword) => (
                  <Badge key={keyword.term} tone="info">
                    {keyword.term}
                    <span className="muted">×{keyword.weight}</span>
                  </Badge>
                ))
              )}
            </div>
          </div>

          <details>
            <summary>必备技能 / 加分技能 / 职责（{extracted.must_skills.length} / {extracted.nice_skills.length} / {extracted.responsibilities.length}）</summary>
            <div className="stack" style={{ marginTop: 8 }}>
              <ul className="small">
                {extracted.must_skills.map((skill, index) => (
                  <li key={`${skill.name}-${index}`} className="wrap-anywhere">
                    必备 · {skill.name} <span className="muted">「{skill.quote}」</span>
                  </li>
                ))}
                {extracted.nice_skills.map((skill, index) => (
                  <li key={`nice-${skill.name}-${index}`} className="wrap-anywhere">
                    加分 · {skill.name} <span className="muted">「{skill.quote}」</span>
                  </li>
                ))}
                {extracted.responsibilities.map((item, index) => (
                  <li key={`resp-${index}`} className="wrap-anywhere">
                    职责 · {item.text}
                  </li>
                ))}
              </ul>
            </div>
          </details>
        </>
      ) : null}

      <details>
        <summary>JD 原文（{jd.raw_text.length} 字符，证据引用的唯一来源）</summary>
        <blockquote className="quote small" style={{ marginTop: 8, maxHeight: 320, overflowY: 'auto' }}>
          {jd.raw_text}
        </blockquote>
      </details>

      <p className="small muted">
        抽取模型 {jd.extract_model || '—'} · prompt {jd.prompt_version} · content_hash{' '}
        <code>{jd.content_hash.slice(0, 24)}…</code>
      </p>
    </section>
  );
}
