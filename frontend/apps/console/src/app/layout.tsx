import { getSession, type Role } from "@fincrime/auth";
import { buttonClass, fieldClass } from "@fincrime/ui";
import type { Metadata } from "next";
import { cookies } from "next/headers";
import type { ReactNode } from "react";

import { find } from "@/app/actions";
import { NavLink } from "@/components/nav-link";
import { Shortcuts } from "@/components/shortcuts";
import { ThemeButton } from "@/components/theme-button";
import { ROLE } from "@/lib/text";

import "./globals.css";

export const metadata: Metadata = { title: { default: "FinCrime Console", template: "%s · FinCrime Console" } };

const MENU: Array<{ href: string; label: string; roles?: Role[] }> = [
  { href: "/", label: "Trang chủ" },
  { href: "/cases", label: "Vụ rửa tiền" },
  { href: "/approvals", label: "Phê duyệt", roles: ["controller", "legal_representative"] },
  { href: "/rules", label: "Luật phát hiện", roles: ["detection_manager", "auditor"] },
];

export default async function RootLayout({ children }: { children: ReactNode }) {
  const session = await getSession();
  const signedIn = !!session && !session.error;
  const chosen = (await cookies()).get("theme")?.value;
  const theme = chosen === "light" || chosen === "dark" ? chosen : undefined;
  return (
    <html lang="vi" data-theme={theme} suppressHydrationWarning>
      <body className="min-h-screen">
        <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:bg-card focus:p-2">Tới nội dung chính</a>
        <p className="bg-[#ffd84a] py-0.5 text-center text-xs font-semibold text-[#2b2200]">Dữ liệu mô phỏng, không phải khách hàng thật</p>
        {signedIn ? (
          <div className="grid min-h-[calc(100vh-23px)] grid-cols-1 lg:grid-cols-[208px_minmax(0,1fr)]">
            <nav aria-label="Menu chính" className="bg-[#14161c] px-2.5 py-3">
              <p className="px-2.5 pt-1 pb-4 text-[15px] font-bold text-white">FinCrime Console</p>
              {MENU.filter((item) => !item.roles || item.roles.some((role) => session.roles.includes(role))).map((item) => (
                <NavLink key={item.href} href={item.href}>{item.label}</NavLink>
              ))}
            </nav>
            <div className="min-w-0">
              <header className="flex flex-wrap items-center gap-2 border-b border-line bg-card px-5 py-2">
                <form action={find} role="search" className="max-w-[420px] flex-1">
                  <input name="q" type="search" className={fieldClass} aria-label="Tìm vụ việc, khách hoặc tài khoản" placeholder="Mã vụ việc, mã khách hoặc số tài khoản" />
                </form>
                <div className="ml-auto flex items-center gap-2 text-[13px]">
                  <span className="text-right leading-tight">
                    <b className="block font-semibold">{session.username}</b>
                    <span className="text-xs text-muted">{session.roles.map((role) => ROLE[role]).join(", ")}</span>
                  </span>
                  <Shortcuts />
                  <ThemeButton />
                  <form action="/api/logout" method="post"><button className={buttonClass.secondary}>Đăng xuất</button></form>
                </div>
              </header>
              <main id="main" tabIndex={-1} className="px-5 py-4 outline-none">{children}</main>
            </div>
          </div>
        ) : (
          <main id="main">{children}</main>
        )}
      </body>
    </html>
  );
}
