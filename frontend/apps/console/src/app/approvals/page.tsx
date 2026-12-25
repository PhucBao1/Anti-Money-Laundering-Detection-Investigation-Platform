import { getSession } from "@fincrime/auth";
import type { Metadata } from "next";

import { QueuePage } from "@/components/queue-page";

export const metadata: Metadata = { title: "Phê duyệt" };

export default async function ApprovalsPage({ searchParams }: { searchParams: Promise<{ queue?: string; limit?: string }> }) {
  const { queue, limit } = await searchParams;
  const roles = (await getSession())?.roles ?? [];
  const tabs = [
    ...(roles.includes("controller") ? ["control"] : []),
    ...(roles.includes("legal_representative") ? ["signature", "filing"] : []),
  ];
  return <QueuePage title="Phê duyệt" path="/approvals" tabs={tabs.length ? tabs : ["control", "signature"]} chosen={queue} limit={limit} />;
}
