'use client';

import { useCallback, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import api, { ApiError, DEMO_JD_TEXT } from '@/lib/api';
import {
  JD_MAX_CHARS,
  JD_MIN_CHARS,
  guessPlatform,
  validateJdInput,
} from '@/lib/domain.js';
import type { JdRecord, ResumeRecord } from '@/lib/types';
import JdExtractionView from '@/components/JdExtractionView';
import { Badge, ErrorNotice, SectionCard } from '@/components/ui';

type Mode = 'text' | 'url';

/** 从 ApiError.details[].jd_id 取回「原文已落库但抽取失败」的那条 JD（契约 §3.3 注） */
function jdIdFromError(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  const details = Array.isArray(error.details) ? error.details : [];
  for (const detail of details) {
    if (detail && typeof detail === 'object' && typeof (detail as any).jd_id === 'string') {
      return (detail as any).jd_id;
    }
  }
  return null;
}

export default function ImportPage() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>('text');
  const [rawText, setRawText] = useState('');
  const [sourceUrl, setSourceUrl] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [matching, setMatching] = useState(false);
  const [error, setError] = useState<any>(null);
  const [matchError, setMatchError] = useState<any>(null);
  const [jd, setJd] = useState<JdRecord | null>(null);
  const [resumes, setResumes] = useState<ResumeRecord[]>([]);
  const [resumeId, setResumeId] = useState('');
  const [resumeError, setResumeError] = useState<any>(null);

  useEffect(() => {
    let alive = true;
    api
      .listResumes({ limit: 20 })
      .then((page) => {
        if (!alive) return;
        setResumes(page.items || []);
        const preferred = (page.items || []).find((item) => item.is_default) || (page.items || [])[0];
        if (preferred) setResumeId(preferred.id);
      })
      .catch((err) => {
        if (alive) setResumeError(err);
      });
    return () => {
      alive = false;
    };
  }, []);

  const loadJd = useCallback(async (id: string) => {
    try {
      const record = await api.getJd(id);
      setJd(record);
    } catch (err) {
      setError(err);
    }
  }, []);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setMatchError(null);

    const local = validateJdInput({ raw_text: rawText, source_url: mode === 'url' ? sourceUrl : '' });
    if (!local.ok) {
      setError({ code: local.code, message: local.message });
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const created = await api.createJd({
        raw_text: rawText,
        source_url: mode === 'url' ? sourceUrl.trim() || null : null,
        source_platform: mode === 'url' ? guessPlatform(sourceUrl) || null : null,
        extract: true,
      });
      setJd(created);
    } catch (err) {
      setError(err);
      const failedId = jdIdFromError(err);
      if (failedId) await loadJd(failedId);
    } finally {
      setSubmitting(false);
    }
  };

  const handleRetryExtract = async () => {
    if (!jd) return;
    setRetrying(true);
    setError(null);
    try {
      const updated = await api.reExtractJd(jd.id);
      setJd(updated);
    } catch (err) {
      setError(err);
    } finally {
      setRetrying(false);
    }
  };

  const handleMatch = async () => {
    if (!jd || !resumeId) return;
    setMatching(true);
    setMatchError(null);
    try {
      const created = await api.createMatch({
        jd_id: jd.id,
        resume_id: resumeId,
        strict_evidence: true,
        rubric_version: 'rubric-v1.0.0',
      });
      router.push(`/matches/${created.id}`);
    } catch (err) {
      setMatchError(err);
    } finally {
      setMatching(false);
    }
  };

  const charCount = rawText.length;
  const countTone = charCount === 0 ? 'muted' : charCount < JD_MIN_CHARS || charCount > JD_MAX_CHARS ? 'danger' : 'muted';

  return (
    <div className="stack">
      <header className="stack">
        <h1>① 导入 JD</h1>
        <p className="muted small">
          两种入口：粘贴原文，或贴链接（契约 <code>POST /jds</code> 的必填字段是{' '}
          <code>raw_text</code>，链接只作为 <code>source_url</code> 与渠道来源，抓取正文不在
          contract-v1.0.0 范围内）。
        </p>
      </header>

      <SectionCard
        title="JD 来源"
        extra={<Badge tone="info">{mode === 'text' ? '粘贴文本' : '贴链接'}</Badge>}
      >
        <div className="row" role="tablist" aria-label="导入方式">
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'text'}
            data-variant={mode === 'text' ? 'primary' : undefined}
            onClick={() => setMode('text')}
          >
            粘贴文本
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'url'}
            data-variant={mode === 'url' ? 'primary' : undefined}
            onClick={() => setMode('url')}
          >
            贴链接
          </button>
        </div>

        <form className="stack" onSubmit={handleSubmit}>
          {mode === 'url' ? (
            <div>
              <label htmlFor="source-url">JD 链接（http/https）</label>
              <input
                id="source-url"
                type="url"
                inputMode="url"
                placeholder="https://zhaopin.meituan.com/web/position/detail?jobUnionId=..."
                value={sourceUrl}
                onChange={(event) => setSourceUrl(event.target.value)}
              />
              <p className="small muted" style={{ marginTop: 4 }}>
                识别到的渠道：<code>{guessPlatform(sourceUrl) || '未识别'}</code>
                （写入 <code>source_platform</code>；可在 mock 数据里改成 BOSS / 内推等）
              </p>
            </div>
          ) : null}

          <div>
            <label htmlFor="raw-text">
              JD 原文（{JD_MIN_CHARS}–{JD_MAX_CHARS} 字符，证据引用的唯一来源）
            </label>
            <textarea
              id="raw-text"
              value={rawText}
              spellCheck={false}
              onChange={(event) => setRawText(event.target.value)}
              placeholder={'把 JD 全文粘进来，例如：\nAI Agent 研发工程师\n美团 · 北京\n岗位职责…'}
            />
            <p className={`small ${countTone === 'danger' ? '' : 'muted'}`} style={{ marginTop: 4 }}>
              当前 {charCount} 字符
              {charCount > 0 && charCount < JD_MIN_CHARS ? `，还差 ${JD_MIN_CHARS - charCount} 个` : ''}
              {charCount > JD_MAX_CHARS ? `，超出 ${charCount - JD_MAX_CHARS} 个（会返回 413 PAYLOAD_TOO_LARGE）` : ''}
            </p>
          </div>

          <div className="row">
            <button type="submit" data-variant="primary" disabled={submitting}>
              {submitting ? '抽取中…' : '提交并抽取'}
            </button>
            <button type="button" onClick={() => setRawText(DEMO_JD_TEXT)}>
              填入契约示例 JD
            </button>
            <button
              type="button"
              onClick={() => {
                setRawText('');
                setSourceUrl('');
                setJd(null);
                setError(null);
                setMatchError(null);
              }}
            >
              清空
            </button>
            <span className="small muted">
              提示：原文里含 <code>[extract-fail]</code> 可复现「抽取失败 + 原文已落库 + 重新抽取」分支（mock 专用）。
            </span>
          </div>
        </form>

        <ErrorNotice error={error} title="导入失败" />
      </SectionCard>

      {jd ? (
        <>
          <JdExtractionView jd={jd} onRetryExtract={handleRetryExtract} retrying={retrying} />

          <SectionCard title="② 用这份 JD 打分" extra={<Badge tone="info">POST /matches</Badge>}>
            {resumeError ? <ErrorNotice error={resumeError} title="简历列表加载失败" /> : null}
            {resumes.length === 0 && !resumeError ? (
              <p className="muted small">加载简历中…</p>
            ) : (
              <div className="stack">
                <div>
                  <label htmlFor="resume">简历</label>
                  <select
                    id="resume"
                    value={resumeId}
                    onChange={(event) => setResumeId(event.target.value)}
                  >
                    {resumes.map((resume) => (
                      <option key={resume.id} value={resume.id}>
                        {resume.name}
                        {resume.is_default ? '（默认）' : ''} · {resume.years_experience ?? '?'} 年
                      </option>
                    ))}
                  </select>
                </div>
                <div className="row">
                  <button
                    type="button"
                    data-variant="primary"
                    onClick={handleMatch}
                    disabled={matching || !resumeId || jd.extract_status !== 'succeeded'}
                  >
                    {matching ? '打分中…' : '开始匹配 →'}
                  </button>
                  {jd.extract_status !== 'succeeded' ? (
                    <span className="small muted">抽取未成功，不能打分（先点「重新抽取」）。</span>
                  ) : null}
                  <Link className="small" href="/matches">
                    看历史匹配
                  </Link>
                </div>
                <ErrorNotice error={matchError} title="打分失败" />
              </div>
            )}
          </SectionCard>
        </>
      ) : null}
    </div>
  );
}
