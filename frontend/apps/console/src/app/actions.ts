"use server";

import type { Bodies, Problem } from "@fincrime/api-client";
import { redirect } from "next/navigation";

import { api, load, type Loaded } from "@/lib/api";
import { fromLocalInput } from "@/lib/format";
import { problemText } from "@/lib/text";

export interface Outcome {
  ok: boolean;
  message?: string;
  code?: string;
}

function outcome(result: Loaded<unknown>): Outcome {
  if (!result.problem) return { ok: true };
  const problem: Problem = result.problem;
  return { ok: false, code: problem.code, message: problemText(problem) };
}

/** Takes the most urgent case nobody has and opens it. */
export async function claimNext(): Promise<Outcome> {
  const result = await load((await api()).POST("/api/v1/queues/unassigned:claim-next"));
  if (result.problem) return outcome(result);
  if (!result.data) return { ok: false, message: "Hết vụ việc chưa ai nhận." };
  redirect(`/cases/${result.data.case_id}`);
}

const STEPS = {
  assess: "/api/v1/cases/{case_id}:assess",
  conclude: "/api/v1/cases/{case_id}:conclude",
  submit: "/api/v1/cases/{case_id}:submit",
  approve: "/api/v1/cases/{case_id}:approve",
  return: "/api/v1/cases/{case_id}:return",
  file: "/api/v1/cases/{case_id}:file",
  snooze: "/api/v1/cases/{case_id}:snooze",
  resume: "/api/v1/cases/{case_id}:resume",
  assign: "/api/v1/cases/{case_id}:assign",
} as const;
export type Step = keyof typeof STEPS;

/** Every step takes the version on screen, so a change made meanwhile is never overwritten. */
export async function takeStep(caseId: string, step: Step, version: number, form: FormData): Promise<Outcome> {
  const route = STEPS[step];
  if (!route) return { ok: false, message: "Việc này không có." };
  const text = (name: string) => String(form.get(name) ?? "");
  const bodies: Record<Step, object> = {
    assess: { leaning: text("leaning"), reason: text("reason") },
    conclude: { conclusion: text("conclusion"), reason: text("reason"), crime_signs: form.get("crime_signs") === "on" },
    submit: {},
    approve: {},
    return: { reason: text("reason") },
    file: { confirmation_code: text("confirmation_code") },
    snooze: { until: fromLocalInput(text("until")), reason: text("reason") },
    resume: {},
    assign: { username: text("username") },
  };
  const body = { version, ...bodies[step] } as Bodies["Conclusion"] & Bodies["Filing"] &
    Bodies["Snooze"] & Bodies["Assign"] & Bodies["Assessment"];
  return outcome(await load((await api()).POST(route, { params: { path: { case_id: caseId } }, body })));
}

export async function askBranch(caseId: string, version: number, form: FormData): Promise<Outcome> {
  const body = {
    version,
    recipient: String(form.get("recipient") ?? ""),
    question: String(form.get("question") ?? ""),
    due_at: fromLocalInput(String(form.get("due_at") ?? "")),
  };
  const client = await api();
  return outcome(await load(
    client.POST("/api/v1/cases/{case_id}/information-requests", { params: { path: { case_id: caseId } }, body })));
}

export async function recordAnswer(caseId: string, requestId: string, form: FormData): Promise<Outcome> {
  const client = await api();
  return outcome(await load(client.POST("/api/v1/cases/{case_id}/information-requests/{request_id}:answer", {
    params: { path: { case_id: caseId, request_id: requestId } },
    body: { answer: String(form.get("answer") ?? "") },
  })));
}

const ASSISTANT = {
  brief: "/api/v1/cases/{case_id}/assistant:brief",
  draft: "/api/v1/cases/{case_id}/assistant:draft-report",
} as const;

export async function startAssistant(caseId: string, what: keyof typeof ASSISTANT): Promise<Outcome> {
  const route = ASSISTANT[what];
  if (!route) return { ok: false, message: "Việc này không có." };
  return outcome(await load((await api()).POST(route, { params: { path: { case_id: caseId } } })));
}

export async function askAssistant(caseId: string, form: FormData): Promise<Outcome> {
  const body = { question: String(form.get("question") ?? "").trim() };
  return outcome(await load((await api()).POST("/api/v1/cases/{case_id}/assistant:ask", { params: { path: { case_id: caseId } }, body })));
}

export async function stopAssistant(caseId: string, runId: string): Promise<Outcome> {
  return outcome(await load((await api()).POST("/api/v1/cases/{case_id}/assistant/runs/{run_id}:stop", {
    params: { path: { case_id: caseId, run_id: runId } },
  })));
}

export async function assistantBusy(caseId: string): Promise<boolean> {
  const { data } = await load((await api()).GET("/api/v1/cases/{case_id}/assistant/busy", { params: { path: { case_id: caseId } } }));
  return data ?? false;
}

export async function saveReport(caseId: string, revision: number, form: FormData): Promise<Outcome> {
  const completed = form.get("completed");
  const content = {
    clauses: form.getAll("clauses").map(String),
    crimes: form.getAll("crimes").map(String),
    description: String(form.get("description") ?? ""),
    grounds: String(form.get("grounds") ?? ""),
    completed: completed === null ? null : completed === "yes",
  };
  return outcome(await load((await api()).PUT("/api/v1/cases/{case_id}/report", {
    params: { path: { case_id: caseId } }, body: { revision, content },
  })));
}

/** False when the look could not be recorded, and the number must stay masked. */
export async function revealAccount(node: string, caseId?: string): Promise<boolean> {
  const client = await api();
  const result = await load(client.POST("/api/v1/accounts/{node}:reveal", {
    params: { path: { node }, query: caseId ? { case_id: caseId } : {} },
  }));
  return !result.problem;
}

/** The search box takes a case, a customer or an account. */
export async function find(form: FormData): Promise<void> {
  const text = String(form.get("q") ?? "").trim().replace(/\s+/g, "_");
  if (!/^[\w:-]{1,80}$/.test(text)) redirect("/cases");
  if (text.startsWith("case_")) redirect(`/cases/${text}`);
  if (/^\d+_\w+$/.test(text)) redirect(`/accounts/${text.toUpperCase()}`);
  redirect(`/customers/${encodeURIComponent(text)}`);
}
