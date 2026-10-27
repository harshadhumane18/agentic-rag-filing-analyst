"use client";

import { useQuery } from "@tanstack/react-query";

import { ApprovalsList } from "@/components/notes/ApprovalsList";
import { NoteUpload } from "@/components/notes/NoteUpload";
import { NotesList } from "@/components/notes/NotesList";
import { api } from "@/lib/api";
import type { Me } from "@/lib/types";

export default function NotesPage() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/auth/me") });
  return (
    <div className="max-w-4xl space-y-6">
      <h1 className="text-lg font-semibold">Team notes</h1>
      <NoteUpload />
      <section aria-labelledby="notes-title" className="space-y-2">
        <h2 id="notes-title" className="font-semibold">Your team&apos;s notes</h2>
        <NotesList />
      </section>
      {me.data?.role === "admin" && <ApprovalsList />}
    </div>
  );
}
