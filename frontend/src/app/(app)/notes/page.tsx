"use client";

import { useQuery } from "@tanstack/react-query";

import { ApprovalsList } from "@/components/notes/ApprovalsList";
import { NoteUpload } from "@/components/notes/NoteUpload";
import { NotesList } from "@/components/notes/NotesList";
import { PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import type { Me } from "@/lib/types";

export default function NotesPage() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/auth/me") });
  return (
    <div className="max-w-5xl">
      <PageHead title="Team notes">
        Your team&apos;s private research: theses, models, call notes. The analyst searches them alongside the filings and labels anything it
        cites from them as the team&apos;s view. {me.data && <>Only team {me.data.team.slug} can see these.</>}
      </PageHead>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <section aria-labelledby="notes-title" className="min-w-0">
          <h2 id="notes-title" className="mb-3 text-[15px] font-bold">
            Your team&apos;s notes
          </h2>
          <NotesList />
        </section>
        <div className="space-y-6">
          <NoteUpload />
          {me.data?.role === "admin" && <ApprovalsList />}
        </div>
      </div>
    </div>
  );
}
