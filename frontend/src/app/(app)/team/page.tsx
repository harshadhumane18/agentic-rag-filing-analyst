"use client";

import { useQuery } from "@tanstack/react-query";

import { ApiKeys } from "@/components/team/ApiKeys";
import { Members } from "@/components/team/Members";
import { api } from "@/lib/api";
import type { Me } from "@/lib/types";

export default function TeamPage() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/auth/me") });
  if (!me.data) return null;
  const isAdmin = me.data.role === "admin";
  return (
    <div className="max-w-3xl space-y-6">
      <h1 className="text-lg font-semibold">Team {me.data.team.slug}</h1>
      <Members isAdmin={isAdmin} me={me.data.user_id} />
      {isAdmin && <ApiKeys />}
    </div>
  );
}
