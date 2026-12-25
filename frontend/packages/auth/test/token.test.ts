import { describe, expect, it, vi } from "vitest";

import { chunkCookie, CHUNK_SIZE, isSessionCookie } from "../src/cookie-chunks";
import { claimsFromAccessToken, hasAnyRole, needsRefresh, refreshAccessToken } from "../src/token";

const client = { issuer: "http://public/realms/x", internalUrl: "http://keycloak/realms/x", clientId: "c" };

function jwt(claims: object): string {
  return `h.${Buffer.from(JSON.stringify(claims)).toString("base64url")}.s`;
}

describe("claims", () => {
  it("keeps only the roles this platform knows", () => {
    const token = jwt({ preferred_username: "lan", realm_access: { roles: ["investigator", "offline_access"] } });
    expect(claimsFromAccessToken(token)).toEqual({ roles: ["investigator"], username: "lan" });
  });
  it("gives no role for a token it cannot read", () => {
    expect(claimsFromAccessToken("garbage").roles).toEqual([]);
    expect(hasAnyRole(undefined, ["auditor"])).toBe(false);
  });
});

describe("refresh", () => {
  it("happens before the token expires", () => {
    expect(needsRefresh({ accessToken: "a", expiresAt: 1000 }, 960)).toBe(false);
    expect(needsRefresh({ accessToken: "a", expiresAt: 1000 }, 971)).toBe(true);
  });
  it("asks the internal address, and sends no secret", async () => {
    const answer = { access_token: jwt({}), refresh_token: "r2", expires_in: 300 };
    const fetchImpl = vi.fn(async () => Response.json(answer));
    const fresh = await refreshAccessToken({ refreshToken: "r1", error: undefined }, client, fetchImpl as never);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, { body: URLSearchParams }];
    expect(url).toBe("http://keycloak/realms/x/protocol/openid-connect/token");
    expect(init.body.has("client_secret")).toBe(false);
    expect(fresh.refreshToken).toBe("r2");
  });
  it.each([
    ["Keycloak refuses", async () => new Response("", { status: 400 })],
    ["Keycloak is down", async () => Promise.reject(new Error("down"))],
  ])("marks the session when %s", async (_, impl) => {
    const fresh = await refreshAccessToken({ refreshToken: "r" }, client, impl as never);
    expect(fresh.error).toBe("RefreshAccessTokenError");
  });
});

describe("session cookie", () => {
  it("is split when it is too long for a browser, and put back whole", () => {
    const value = "x".repeat(CHUNK_SIZE * 2 + 1);
    const chunks = chunkCookie("s", value);
    expect(chunks.map((c) => c.name)).toEqual(["s.0", "s.1", "s.2"]);
    expect(chunks.map((c) => c.value).join("")).toBe(value);
    expect(chunks.every((c) => isSessionCookie(c.name, "s"))).toBe(true);
    expect(isSessionCookie("s.x", "s")).toBe(false);
  });
});
