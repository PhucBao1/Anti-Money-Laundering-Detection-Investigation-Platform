/** Typed client for the case API. Generated from case-api.json by `pnpm gen:api`. Server only. */
import createClient from "openapi-fetch";

import type { components, paths } from "./generated/case-api";

type Schemas = components["schemas"];
export type AccountGraph = Schemas["AccountGraph"];
export type AccountHistory = Schemas["AccountHistory"];
export type Assistant = Schemas["Assistant"];
export type AssistantFact = Schemas["AssistantFact"];
export type AssistantRun = Schemas["AssistantRun"];
export type AuditEvent = Schemas["AuditEvent"];
export type CaseDetail = Schemas["CaseDetail"];
export type CaseStatus = Schemas["CaseStatus"];
export type CaseSummary = Schemas["CaseSummary"];
export type Evidence = Schemas["Evidence"];
export type Home = Schemas["Home"];
export type InformationRequest = Schemas["InformationRequest"];
export type Party = Schemas["Party"];
export type Problem = Schemas["Problem"];
export type Reason = Schemas["Reason"];
export type Report = Schemas["Report"];
export type ReportDraft = Schemas["ReportDraft"];
export type RoleName = Home["roles"][number];
export type RuleSet = Schemas["RuleSet"];
export type RulesSummary = Schemas["RulesSummary"];
export type RulesVersion = Schemas["RulesVersion"];
export type Simulation = Schemas["Simulation"];
export type Scores = Schemas["Scores"];
export type TextPart = Schemas["TextPart"];
export type TimelineEntry = Schemas["TimelineEntry"];
export type Transfer = Schemas["Transfer"];
export type Bodies = Schemas;

export function caseApi(baseUrl: string, accessToken: string) {
  return createClient<paths>({
    baseUrl,
    headers: { Authorization: `Bearer ${accessToken}` },
    cache: "no-store",
  });
}
