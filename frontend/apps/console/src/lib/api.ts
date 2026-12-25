import { caseApi, type Problem } from "@fincrime/api-client";
import { getAccessToken } from "@fincrime/auth";
import { redirect } from "next/navigation";
import "server-only";

export async function api() {
  const token = await getAccessToken();
  if (!token) redirect("/login");
  const url = process.env.CASE_API_URL;
  if (!url) throw new Error("CASE_API_URL is not set");
  return caseApi(url, token);
}

export type Loaded<T> = { data: T; problem?: undefined } | { data?: undefined; problem: Problem };

/** Turns a call into data or a problem, so one failing part does not take down the page. */
export async function load<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<Loaded<T>> {
  try {
    const { data, error, response } = await call;
    if (response.ok) return { data: data as T };
    return { problem: asProblem(error, response.status) };
  } catch (error) {
    console.error("case API unreachable", error);
    return { problem: { code: "unavailable", detail: "case API unreachable", words: [] } };
  }
}

function asProblem(body: unknown, status: number): Problem {
  if (body && typeof body === "object" && "code" in body) return body as Problem;
  return { code: status === 422 ? "missing_text" : "unavailable", detail: `HTTP ${status}`, words: [] };
}
