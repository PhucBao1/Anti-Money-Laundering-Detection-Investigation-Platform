/** Reading claims, deciding when to refresh, and the refresh itself. No Next.js, so it is testable. */

export const ROLES = [
  "investigator",
  "controller",
  "legal_representative",
  "fraud_analyst",
  "kyc_analyst",
  "detection_manager",
  "auditor",
] as const;
export type Role = (typeof ROLES)[number];

/** Kept in the encrypted HttpOnly session cookie. It never reaches the browser's JavaScript. */
export interface StoredToken {
  accessToken?: string;
  refreshToken?: string;
  idToken?: string;
  /** Epoch seconds. */
  expiresAt?: number;
  username?: string;
  roles?: Role[];
  error?: "RefreshAccessTokenError";
  [key: string]: unknown;
}

/** Refresh this long before expiry, so a token does not expire on its way to the service. */
export const REFRESH_SKEW_SECONDS = 30;

export function decodeJwtPayload(jwt: string): Record<string, unknown> {
  const part = jwt.split(".")[1];
  if (!part) return {};
  try {
    return JSON.parse(Buffer.from(part, "base64url").toString("utf8")) as Record<string, unknown>;
  } catch {
    return {};
  }
}

/**
 * The signature is not checked here: the token came straight from Keycloak over the server's own
 * connection, and the case API verifies it on every call. These roles only decide what to show.
 */
export function claimsFromAccessToken(accessToken: string): Pick<StoredToken, "roles" | "username"> {
  const claims = decodeJwtPayload(accessToken);
  const granted = (claims.realm_access as { roles?: unknown } | undefined)?.roles;
  return {
    roles: Array.isArray(granted) ? ROLES.filter((role) => granted.includes(role)) : [],
    username: typeof claims.preferred_username === "string" ? claims.preferred_username : undefined,
  };
}

export function needsRefresh(token: StoredToken, nowSeconds = Date.now() / 1000): boolean {
  if (!token.accessToken || !token.expiresAt) return false;
  return token.expiresAt - REFRESH_SKEW_SECONDS <= nowSeconds;
}

export function hasAnyRole(roles: readonly string[] | undefined, wanted: readonly Role[]): boolean {
  return wanted.length === 0 || wanted.some((role) => roles?.includes(role));
}

export interface OidcClient {
  /** The address the browser and the tokens use. */
  issuer: string;
  /** The address this server uses. Differs from `issuer` inside Docker. */
  internalUrl: string;
  clientId: string;
}

type TokenResponse = {
  access_token: string;
  refresh_token?: string;
  id_token?: string;
  expires_in: number;
};

/** On failure the token keeps an `error`, and the next request asks for a new sign-in. */
export async function refreshAccessToken(
  token: StoredToken,
  client: OidcClient,
  fetchImpl: typeof fetch = fetch,
): Promise<StoredToken> {
  const failed: StoredToken = { ...token, error: "RefreshAccessTokenError" };
  if (!token.refreshToken) return failed;
  try {
    const res = await fetchImpl(`${client.internalUrl}/protocol/openid-connect/token`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "refresh_token",
        refresh_token: token.refreshToken,
        client_id: client.clientId,
      }),
      cache: "no-store",
    });
    if (!res.ok) return failed;
    const body = (await res.json()) as TokenResponse;
    return {
      ...token,
      accessToken: body.access_token,
      refreshToken: body.refresh_token ?? token.refreshToken,
      idToken: body.id_token ?? token.idToken,
      expiresAt: Math.floor(Date.now() / 1000) + body.expires_in,
      ...claimsFromAccessToken(body.access_token),
      error: undefined,
    };
  } catch {
    return failed;
  }
}
