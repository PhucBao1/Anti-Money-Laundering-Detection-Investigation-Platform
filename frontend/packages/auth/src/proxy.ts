import { encode, getToken } from "next-auth/jwt";
import { NextResponse, type NextRequest } from "next/server";

import { chunkCookie, isSessionCookie } from "./cookie-chunks";
import { authEnv, SESSION_COOKIE, SESSION_MAX_AGE, useSecureCookies } from "./config";
import { hasAnyRole, needsRefresh, refreshAccessToken, type Role, type StoredToken } from "./token";

export interface AuthProxyOptions {
  /** Anyone signed in may enter when empty. */
  requiredRoles: Role[];
  isPublic: (pathname: string) => boolean;
}

/**
 * Runs before every page: refreshes a token about to expire, writes it back to the cookie, and
 * turns away callers without a session or a fitting role.
 */
export function createAuthProxy({ requiredRoles, isPublic }: AuthProxyOptions) {
  return async function proxy(req: NextRequest): Promise<NextResponse> {
    const env = authEnv();
    const secure = useSecureCookies(env);
    let token = (await getToken({
      req,
      secret: env.secret,
      cookieName: SESSION_COOKIE,
      secureCookie: secure,
    })) as StoredToken | null;

    const refreshed = !!token && !token.error && needsRefresh(token);
    if (token && refreshed) token = await refreshAccessToken(token, env);

    // Noted before the request's cookies change, to know which old pieces to delete.
    const oldNames = req.cookies.getAll().map((c) => c.name).filter((n) => isSessionCookie(n, SESSION_COOKIE));
    const signedIn = !!token?.accessToken && !token.error;
    const chunks =
      signedIn && token && refreshed
        ? chunkCookie(SESSION_COOKIE, await encode({ token, secret: env.secret, maxAge: SESSION_MAX_AGE }))
        : [];

    let res: NextResponse;
    if (!isPublic(req.nextUrl.pathname) && !signedIn) {
      const login = new URL("/login", env.baseUrl);
      login.searchParams.set("callbackUrl", req.nextUrl.pathname + req.nextUrl.search);
      res = NextResponse.redirect(login, 303);
    } else if (!isPublic(req.nextUrl.pathname) && !hasAnyRole(token?.roles, requiredRoles)) {
      // A rewrite: the address stays, and nothing of the page asked for is rendered.
      res = NextResponse.rewrite(new URL("/403", req.url), { status: 403 });
    } else {
      if (chunks.length > 0) {
        // The page behind this proxy reads the request's cookies, so they need the new token too.
        for (const name of oldNames) req.cookies.delete(name);
        for (const chunk of chunks) req.cookies.set(chunk.name, chunk.value);
      }
      res = NextResponse.next({ request: { headers: req.headers } });
    }

    if (refreshed) {
      const options = { httpOnly: true, sameSite: "lax" as const, path: "/", secure };
      const kept = new Set(chunks.map((c) => c.name));
      for (const name of oldNames) {
        if (!kept.has(name)) res.cookies.set(name, "", { ...options, maxAge: 0 });
      }
      for (const { name, value } of chunks) res.cookies.set(name, value, { ...options, maxAge: SESSION_MAX_AGE });
    }
    return res;
  };
}
