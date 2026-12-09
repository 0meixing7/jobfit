import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import './globals.css';
import TopNav from '@/components/TopNav';
import MockBanner from '@/components/MockBanner';

export const metadata: Metadata = {
  title: 'JobFit — AI 岗位匹配与投递工作台',
  description: 'JD 导入 → 匹配结果（5 分项 + 原文证据）→ 投递看板。契约 contract-v1.0.0',
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <TopNav />
        <main className="page">
          <MockBanner />
          {children}
        </main>
      </body>
    </html>
  );
}
