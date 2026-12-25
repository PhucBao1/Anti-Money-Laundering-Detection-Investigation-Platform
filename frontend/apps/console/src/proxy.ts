import { createAuthProxy } from "@fincrime/auth/proxy";

// Mirrors AML_READERS in case_manager/auth.py, which is what actually decides.
export const proxy = createAuthProxy({
  requiredRoles: ["investigator", "controller", "legal_representative", "detection_manager", "auditor"],
  isPublic: (pathname) => ["/login", "/403", "/api/logout", "/api/health"].includes(pathname),
});

export const config = { matcher: ["/((?!_next/static|_next/image|favicon.ico|icon.svg|api/auth).*)"] };
