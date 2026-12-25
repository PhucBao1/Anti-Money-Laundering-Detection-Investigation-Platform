"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export function NavLink({ href, children }: { href: string; children: string }) {
  const pathname = usePathname();
  const current = href === "/" ? pathname === "/" : pathname.startsWith(href);
  return (
    <Link
      href={href}
      aria-current={current ? "page" : undefined}
      className="mb-0.5 block rounded-md px-2.5 py-2 text-[#b9bdc9] hover:bg-[#242833] hover:text-white aria-[current=page]:bg-[#2a5fc4] aria-[current=page]:font-semibold aria-[current=page]:text-white"
    >
      {children}
    </Link>
  );
}
