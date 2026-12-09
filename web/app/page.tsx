'use client';

import Link from 'next/link';
import { resetMockData, isMock, CONTRACT_VERSION } from '@/lib/api';

function ResetMockButton() {
  if (!isMock) return null;
  return (
    <button
      type="button"
      onClick={() => {
        resetMockData();
        window.location.reload();
      }}
    >
      重置 mock 数据
    </button>
  );
}

const FLOWS = [
  {
    step: '①',
    title: '导入 JD',
    href: '/import',
    body: '粘贴原文或贴链接 → POST /jds → 展示抽取结果：公司、岗位、硬性要求、加分项、关键词。抽取失败时保留原文并给「重新抽取」。',
  },
  {
    step: '②',
    title: '匹配结果',
    href: '/matches',
    body: '5 个分项分 + 总分 + verdict；每个分项可展开看证据（JD 原文 + 简历原文逐字引用），缺失项按 severity 单独列出，blocker 置顶。',
  },
  {
    step: '③',
    title: '投递看板',
    href: '/board',
    body: '待投 / 已投 / 面试 / 挂（含 Offer、失联）分列；按契约 §1.7 状态机流转，非法流转由后端 422 拦；每张卡可改备注。',
  },
];

export default function HomePage() {
  return (
    <div className="stack">
      <header className="card stack">
        <h1>JobFit — AI 岗位匹配与投递工作台</h1>
        <p className="muted">
          三条主流程：导入 JD → 匹配结果（分数必须有原文证据）→ 投递看板。契约{' '}
          <code>contract-v{CONTRACT_VERSION}</code>，评分口径 <code>rubric-v1.1.0</code>。
        </p>
        <div className="row">
          <Link href="/import">
            <button type="button" data-variant="primary">
              从导入 JD 开始 →
            </button>
          </Link>
          <Link href="/board">直接看投递看板</Link>
          <ResetMockButton />
        </div>
      </header>

      <div className="grid">
        {FLOWS.map((flow) => (
          <section className="card stack" key={flow.href}>
            <h2>
              {flow.step} {flow.title}
            </h2>
            <p className="small muted">{flow.body}</p>
            <p className="small">
              <Link href={flow.href}>进入 →</Link>
            </p>
          </section>
        ))}
      </div>

      <section className="card stack">
        <h2>这一版的数据从哪来</h2>
        <ul className="small muted">
          <li>
            <code>NEXT_PUBLIC_API_MODE=mock</code>（默认）：全部数据来自{' '}
            <code>jobfit/web/lib/mock/</code> 的契约 fixtures，字段与 <code>docs/contracts.md</code>{' '}
            §3 的响应示例逐字一致；写入（导入 JD / 打分 / 流转）落在浏览器 localStorage。
          </li>
          <li>
            <code>NEXT_PUBLIC_API_MODE=real</code>：直接打 <code>NEXT_PUBLIC_API_BASE</code>{' '}
            的 FastAPI，页面代码一行不改。
          </li>
          <li>mock 下不会调用任何模型，页面上展示的分数与原文引用都是示例数据。</li>
        </ul>
      </section>
    </div>
  );
}
