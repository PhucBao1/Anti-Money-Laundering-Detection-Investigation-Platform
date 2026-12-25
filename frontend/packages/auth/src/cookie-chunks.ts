/** Splits a long session cookie the way next-auth 4's SessionStore does, so it can read it back. */
export const CHUNK_SIZE = 4096 - 163;

export function chunkCookie(name: string, value: string): Array<{ name: string; value: string }> {
  if (value.length <= CHUNK_SIZE) return [{ name, value }];
  const chunks: Array<{ name: string; value: string }> = [];
  for (let i = 0; i * CHUNK_SIZE < value.length; i++) {
    chunks.push({ name: `${name}.${i}`, value: value.slice(i * CHUNK_SIZE, (i + 1) * CHUNK_SIZE) });
  }
  return chunks;
}

/** The whole cookie or any piece of it. */
export function isSessionCookie(cookieName: string, sessionName: string): boolean {
  if (cookieName === sessionName) return true;
  return cookieName.startsWith(`${sessionName}.`) && /^\d+$/.test(cookieName.slice(sessionName.length + 1));
}
