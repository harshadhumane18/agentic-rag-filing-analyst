"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api";

type AuditEvent = { action: string; actor: string | null; target: string | null; ip: string | null; at: string };

const LABELS: Record<string, string> = {
  "login.success": "Signed in",
  "session.logout_all": "Signed out on all devices",
  "api_key.create": "Created an API key",
  "api_key.revoke": "Revoked an API key",
  "member.invite": "Invited a member",
  "member.uninvite": "Revoked an invitation",
  "member.join": "Joined the team",
  "member.role": "Changed a member's role",
  "member.remove": "Removed a member",
  "note.delete": "Deleted a note",
  "conversation.delete": "Deleted a conversation",
  "approval.approve": "Approved an ingestion",
  "approval.reject": "Rejected an ingestion",
};

/** The team's recent security-relevant events (admins only; the server enforces it). */
export function AuditLog() {
  const events = useQuery({ queryKey: ["audit"], queryFn: () => api<AuditEvent[]>("/api/v1/team/audit") });
  return (
    <section aria-labelledby="audit-title" className="rounded-lg border border-rule bg-sheet text-sm shadow-sheet">
      <h2 id="audit-title" className="border-b border-rule px-5 py-4 text-[15px] font-bold">Activity log</h2>
      {events.data && events.data.length === 0 && <p className="px-5 py-4 text-ink-3">No activity yet.</p>}
      {events.data && events.data.length > 0 && (
        <table className="w-full text-left">
          <thead>
            <tr className="text-xs text-ink-3">
              <th className="px-5 py-2 font-semibold">What</th>
              <th className="py-2 font-semibold">Who</th>
              <th className="px-5 py-2 text-right font-semibold">When</th>
            </tr>
          </thead>
          <tbody>
            {events.data.slice(0, 50).map((e, i) => (
              <tr key={`${e.at}-${i}`} className="border-t border-rule">
                <td className="px-5 py-2 text-ink">{LABELS[e.action] ?? e.action}</td>
                <td className="py-2 text-ink-2">{e.actor ?? "—"}</td>
                <td className="px-5 py-2 text-right tabular-nums text-ink-3">{new Date(e.at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
