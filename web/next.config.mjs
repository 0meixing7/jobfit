/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // 契约 §0：Base URL 本地 http://127.0.0.1:8000/api/v1
  // 前端不代理、不改写路径，直接由 lib/api.js 拼 NEXT_PUBLIC_API_BASE。
  eslint: { ignoreDuringBuilds: true },
};

export default nextConfig;
