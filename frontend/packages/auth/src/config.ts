import type { CookiesOptions, NextAuthOptions } from "next-auth";

import {
  claimsFromAccessToken,
  needsRefresh,
  refreshAccessToken,
  type OidcClient,
  type Role,
  type StoredToken,
} from "./token";

declare module "next-auth" {
  interface Session {
    /** For display only. No token is ever part of the session sent to the browser. */
    username: string;
    roles: Role[];
    error?: "RefreshAccessTokenError";
  }
}

export interface AuthEnv extends OidcClient {
  secret: string;
  /** The console's public address. */
  baseUrl: string;
}

export const SESSION_COOKIE = "console.session-token";
export const SESSION_MAX_AGE = 30 * 60;

function required(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set`);
  return value;
}

/** Read when a request arrives, not at build time: `next build` needs no secret. */
export function authEnv(): AuthEnv {
  const issuer = required("OIDC_ISSUER").replace(/\/$/, "");
  return {
    issuer,
    internalUrl: (process.env.OIDC_INTERNAL_URL || issuer).replace(/\/$/, ""),
    clientId: required("OIDC_CLIENT_ID"),
    secret: required("NEXTAUTH_SECRET"),
    baseUrl: required("NEXTAUTH_URL").replace(/\/$/, ""),
  };
}

export function useSecureCookies(env: AuthEnv): boolean {
  return env.baseUrl.startsWith("https://");
}

function cookies(secure: boolean): Partial<CookiesOptions> {
  const options = { httpOnly: true, sameSite: "lax" as const, path: "/", secure };
  return {
    sessionToken: { name: SESSION_COOKIE, options },
    callbackUrl: { name: "console.callback-url", options },
    csrfToken: { name: "console.csrf-token", options },
    pkceCodeVerifier: { name: "console.pkce", options: { ...options, maxAge: 900 } },
    state: { name: "console.state", options: { ...options, maxAge: 900 } },
    nonce: { name: "console.nonce", options },
  };
}

let cached: NextAuthOptions | undefined;

export function authOptions(): NextAuthOptions {
  if (cached) return cached;
  const env = authEnv();
  const oidc = "/protocol/openid-connect";
  cached = {
    secret: env.secret,
    providers: [
      {
        id: "keycloak",
        name: "Keycloak",
        type: "oauth",
        // Listed one by one instead of through discovery: the browser and this server reach
        // Keycloak at different addresses.
        issuer: env.issuer,
        authorization: { url: `${env.issuer}${oidc}/auth`, params: { scope: "openid profile email" } },
        token: `${env.internalUrl}${oidc}/token`,
        userinfo: `${env.internalUrl}${oidc}/userinfo`,
        jwks_endpoint: `${env.internalUrl}${oidc}/certs`,
        idToken: true,
        checks: ["pkce", "state"],
        // A public client: PKCE proves who asked, there is no secret to keep.
        clientId: env.clientId,
        client: { token_endpoint_auth_method: "none" },
        profile: (profile: { sub: string; name?: string; email?: string }) => ({
          id: profile.sub,
          name: profile.name,
          email: profile.email,
        }),
      },
    ],
    session: { strategy: "jwt", maxAge: SESSION_MAX_AGE },
    cookies: cookies(useSecureCookies(env)),
    useSecureCookies: useSecureCookies(env),
    pages: { signIn: "/login", error: "/login" },
    callbacks: {
      async jwt({ token, account }) {
        if (account?.access_token) {
          const stored: StoredToken = {
            sub: token.sub,
            name: token.name,
            accessToken: account.access_token,
            refreshToken: account.refresh_token,
            idToken: account.id_token,
            expiresAt: account.expires_at,
            ...claimsFromAccessToken(account.access_token),
          };
          return stored;
        }
        // A server component cannot write the cookie back; proxy.ts already refreshed it.
        const stored = token as StoredToken;
        return needsRefresh(stored) ? refreshAccessToken(stored, env) : stored;
      },
      async session({ session, token }) {
        const stored = token as StoredToken;
        return {
          expires: session.expires,
          user: { name: session.user?.name ?? null },
          username: stored.username ?? "",
          roles: stored.roles ?? [],
          ...(stored.error ? { error: stored.error } : {}),
        };
      },
    },
  };
  return cached;
}
