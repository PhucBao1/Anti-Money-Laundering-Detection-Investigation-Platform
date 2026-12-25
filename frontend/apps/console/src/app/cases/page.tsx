import { getSession } from "@fincrime/auth";
import type { Metadata } from "next";

import { QueuePage } from "@/components/queue-page";
import { TABS } from "@/lib/text";

export const metadata: Metadata = { title: "Vụ rửa tiền" };

export default async function CasesPage({ searchParams }: { searchParams: Promise<{ queue?: string; limit?: string }> }) {
  const { queue, limit } = await searchParams;
  const roles = (await getSession())?.roles ?? [];
  const tabs = [...new Set(roles.flatMap((role) => TABS[role] ?? []))];
  return <QueuePage title="Vụ rửa tiền" path="/cases" tabs={tabs} chosen={queue} limit={limit} canClaim={roles.includes("investigator")} />;
}
