'use client';

import { API_BASE, CONTRACT_VERSION, isMock } from '@/lib/api';

/**
 * 数据来源横幅。接了真后端（NEXT_PUBLIC_API_MODE=real）时只显示 Base URL；
 * mock 模式下明确写清「数据来自 lib/mock/ 的契约 fixtures」，避免把示例当真实抽取结果。
 */
export default function MockBanner() {
  if (!isMock) {
    return (
      <div className="notice notice--info small" role="status">
        数据源：<code>real</code> · {API_BASE} · 契约 {CONTRACT_VERSION}
      </div>
    );
  }
  return (
    <div className="notice notice--warn small" role="status">
      数据源：<code>mock</code>（<code>NEXT_PUBLIC_API_MODE=mock</code>）。页面上所有 JD / 匹配 /
      投递数据来自 <code>jobfit/web/lib/mock/</code> 的契约 fixtures，<strong>不是真实模型输出</strong>；
      切真后端只需改环境变量，见 <code>jobfit/web/README.md</code>。
    </div>
  );
}
