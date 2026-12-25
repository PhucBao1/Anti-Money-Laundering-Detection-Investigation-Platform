import NextAuth, { getServerSession, type Session } from "next-auth";
import { getToken } from "next-auth/jwt";
import { cookies, headers } from "next/headers";
import { connection, NextResponse, type NextRequest } from "next/server";

import { authEnv, authOptions, SESSION_COOKIE, useSecureCookies } from "./config";
import { needsRefresh, refreshAccessToken, type StoredToken } from "./token";

export async function getSession(): Promise<Session | null> {
  // Pages that depend on who is signed in are never prerendered.
  await connection();
  return getServerSession(authOptions());
}

async function readStoredToken(): Promise<StoredToken | null> {
  await connection();
  const env = authEnv();
  const req = {
    cookies: Object.fromEntries((await cookies()).getAll().map((c) => [c.name, c.value])),
    headers: Object.fromEntries((await headers()).entries()),
  };
  // getToken only reads cookies and headers, though its type asks for a whole request.
  return (await getToken({
    req: req as unknown as NextRequest,
    secret: env.secret,
    cookieName: SESSION_COOKIE,
    secureCookie: useSecureCookies(env),
  })) as StoredToken | null;
}

/** The token for calling a service on the user's behalf. Null when they must sign in again. */
export async function getAccessToken(): Promise<string | null> {
  const token = await readStoredToken();
  if (!token?.accessToken || token.error) return null;
  const fresh = needsRefresh(token) ? await refreshAccessToken(token, authEnv()) : token;
  return fresh.error ? null : (fresh.accessToken ?? null);
}

/** Protects a route handler that changes something against requests from other sites. */
export function isSameOrigin(req: Request): boolean {
  const origin = req.headers.get("origin");
  return origin !== null && origin === new URL(authEnv().baseUrl).origin;
}

/** Ends the Keycloak session too. Otherwise the next sign-in would go through without a password. */
export async function handleLogout(req: NextRequest): Promise<Response> {
  if (!isSameOrigin(req)) return NextResponse.json({ code: "wrong_origin" }, { status: 403 });
  const env = authEnv();
  const token = await readStoredToken();
  const url = new URL(`${env.issuer}/protocol/openid-connect/logout`);
  url.searchParams.set("client_id", env.clientId);
  url.searchParams.set("post_logout_redirect_uri", `${env.baseUrl}/`);
  if (token?.idToken) url.searchParams.set("id_token_hint", token.idToken);
  const res = NextResponse.redirect(url, 303);
  for (const { name } of req.cookies.getAll()) {
    if (name.startsWith("console.")) res.cookies.set(name, "", { path: "/", maxAge: 0 });
  }
  return res;
}

type AuthContext = { params: Promise<{ nextauth: string[] }> };

/** For /api/auth/[...nextauth]. */
export async function handleAuth(req: NextRequest, context: AuthContext): Promise<Response> {
  return NextAuth(req, context, authOptions());
}
