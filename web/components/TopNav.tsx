'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';

const LINKS = [
  { href: '/', label: '首页' },
  { href: '/import', label: '① 导入 JD' },
  { href: '/matches', label: '② 匹配结果' },
  { href: '/board', label: '③ 投递看板' },
];

export default function TopNav() {
  const pathname = usePathname() || '/';
  const isActive = (href: string) =>
    href === '/' ? pathname === '/' : pathname === href || pathname.startsWith(`${href}/`);

  return (
    <nav className="topnav" aria-label="主导航">
      <div className="topnav__inner">
        <span className="topnav__brand">JobFit</span>
        <div className="topnav__links">
          {LINKS.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className="topnav__link"
              aria-current={isActive(link.href) ? 'page' : undefined}
            >
              {link.label}
            </Link>
          ))}
        </div>
      </div>
    </nav>
  );
}
