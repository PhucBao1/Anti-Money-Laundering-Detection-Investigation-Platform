"use server";

import type { Problem } from "@fincrime/api-client";
import { redirect } from "next/navigation";

import type { Outcome } from "@/app/actions";
import { api, load } from "@/lib/api";
import { editsFrom } from "@/lib/rules";
import { problemText } from "@/lib/text";

const failed = (problem: Problem): Outcome => ({
  ok: false, code: problem.code,
  message: problem.code === "stale" ? "Bản luật vừa được người khác sửa. Tải lại để xem bản mới." : problemText(problem),
});

export async function draftRules(basedOn: number): Promise<Outcome> {
  const { data, problem } = await load((await api()).POST("/api/v1/rules", { body: { based_on: basedOn } }));
  if (problem) return failed(problem);
  redirect(`/rules/${data.version}`);
}

/** Saving and replaying go together: numbers nobody has replayed are of no use to anyone. */
export async function saveAndSimulate(version: number, revision: number, form: FormData): Promise<Outcome> {
  const client = await api();
  const path = { params: { path: { version } } };
  const current = await load(client.GET("/api/v1/rules/{version}", path));
  if (current.problem) return failed(current.problem);
  const saved = await load(client.POST("/api/v1/rules/{version}:edit", {
    ...path, body: { revision, edits: editsFrom(form, current.data.rules) },
  }));
  if (saved.problem) return failed(saved.problem);
  const replayed = await load(client.POST("/api/v1/rules/{version}:simulate", { ...path, body: { revision: saved.data.revision } }));
  return replayed.problem ? failed(replayed.problem) : { ok: true };
}

const STEPS = {
  submit: "/api/v1/rules/{version}:submit",
  approve: "/api/v1/rules/{version}:approve",
  return: "/api/v1/rules/{version}:return",
  discard: "/api/v1/rules/{version}:discard",
} as const;

export async function takeRulesStep(version: number, step: keyof typeof STEPS, revision: number, form: FormData): Promise<Outcome> {
  const route = STEPS[step];
  if (!route) return { ok: false, message: "Việc này không có." };
  const reason = form.get("reason");
  const body = { revision, ...(reason === null ? {} : { reason: String(reason) }) } as { revision: number; reason: string };
  const { problem } = await load((await api()).POST(route, { params: { path: { version } }, body }));
  return problem ? failed(problem) : { ok: true };
}
