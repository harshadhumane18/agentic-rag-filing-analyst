"use client";

import { useQuery } from "@tanstack/react-query";

import { ApiKeys } from "@/components/team/ApiKeys";
import { AuditLog } from "@/components/team/AuditLog";
import { FeedbackQueue } from "@/components/team/FeedbackQueue";
import { Members } from "@/components/team/Members";
import { PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import type { Me } from "@/lib/types";

export default function TeamPage() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/auth/me") });
  if (!me.data) return null;
  const isAdmin = me.data.role === "admin";
  return (
    <div className="max-w-4xl">
      <PageHead title={`Team ${me.data.team.slug}`}>
        Everyone here shares the team&apos;s notes and ingestion approvals. Conversations and memories stay private to each person.
      </PageHead>
      <div className="space-y-6">
        <Members isAdmin={isAdmin} me={me.data.user_id} />
        {isAdmin && <ApiKeys />}
        {isAdmin && <FeedbackQueue />}
        {isAdmin && <AuditLog />}
      </div>
    </div>
  );
}
