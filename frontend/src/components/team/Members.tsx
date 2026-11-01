"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { buttonClass, inputClass, labelClass } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

type Member = { user_id: string; email: string; role: "admin" | "analyst"; joined_at: string };
type Invitation = { id: string; email: string; role: "admin" | "analyst"; expires_at: string };

export function Members({ isAdmin, me }: { isAdmin: boolean; me: string }) {
  const qc = useQueryClient();
  const members = useQuery({ queryKey: ["members"], queryFn: () => api<Member[]>("/api/v1/team/members") });
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"analyst" | "admin">("analyst");
  const [error, setError] = useState<string | null>(null);
  const [link, setLink] = useState<string | null>(null);
  const invitations = useQuery({
    queryKey: ["invitations"],
    queryFn: () => api<Invitation[]>("/api/v1/team/invitations"),
    enabled: isAdmin,
  });
  const done = () => qc.invalidateQueries({ queryKey: ["members"] });
  const uninvite = useMutation({
    mutationFn: (id: string) => api(`/api/v1/team/invitations/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["invitations"] }),
    onError: (err: unknown) => setError(err instanceof ApiError ? err.message : "That didn't work."),
  });
  const onError = (err: unknown) => setError(err instanceof ApiError ? err.message : "That didn't work.");
  const change = useMutation({
    mutationFn: ({ id, role: r }: { id: string; role: string }) => api(`/api/v1/team/members/${id}`, { method: "PATCH", json: { role: r } }),
    onSuccess: done,
    onError,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/api/v1/team/members/${id}`, { method: "DELETE" }),
    onSuccess: done,
    onError,
  });

  async function add(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const r = await api<{ invite_url: string }>("/api/v1/team/members", { method: "POST", json: { email, role } });
      setLink(`${window.location.origin}${r.invite_url}`);
      setEmail("");
      await qc.invalidateQueries({ queryKey: ["invitations"] });
    } catch (err) {
      onError(err);
    }
  }

  return (
    <section aria-labelledby="members-title" className="rounded-lg border border-rule bg-sheet text-sm shadow-sheet">
      <h2 id="members-title" className="border-b border-rule px-5 py-4 text-[15px] font-bold">Members</h2>
      <table className="w-full text-left">
        <thead>
          <tr className="text-xs text-ink-3">
            <th className="px-5 py-2 font-semibold">Email</th>
            <th className="py-2 font-semibold">Role</th>
            {isAdmin && <th className="px-5 py-2 font-semibold"><span className="sr-only">Actions</span></th>}
          </tr>
        </thead>
        <tbody>
          {members.data?.map((m) => (
            <tr key={m.user_id} className="border-t border-rule">
              <td className="px-5 py-2.5 font-semibold text-ink">{m.email}{m.user_id === me && <span className="font-normal text-ink-3"> (you)</span>}</td>
              <td className="py-2.5">
                {isAdmin ? (
                  <select aria-label={`Role for ${m.email}`} value={m.role} onChange={(e) => change.mutate({ id: m.user_id, role: e.target.value })} className="h-8 rounded-md border border-rule-strong bg-sheet px-2 text-[13px] hover:border-ink-3">
                    <option value="analyst">analyst</option>
                    <option value="admin">admin</option>
                  </select>
                ) : (
                  m.role
                )}
              </td>
              {isAdmin && (
                <td className="px-5 py-2.5 text-right">
                  <button type="button" onClick={() => confirm(`Remove ${m.email} from the team?`) && remove.mutate(m.user_id)} className="rounded-md px-2 py-1 text-[13px] font-semibold text-strike hover:bg-strike-soft">Remove</button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {isAdmin && (
        <form onSubmit={add} className="flex flex-wrap items-end gap-3 border-t border-rule bg-desk/40 px-5 py-4">
          <div>
            <label htmlFor="member-email" className={labelClass}>Invite by email</label>
            <input id="member-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className={`${inputClass} mt-1.5 w-64`} />
          </div>
          <div>
            <label htmlFor="member-role" className={labelClass}>Role</label>
            <select id="member-role" value={role} onChange={(e) => setRole(e.target.value as "analyst" | "admin")} className={`${inputClass} mt-1.5 w-32`}>
              <option value="analyst">analyst</option>
              <option value="admin">admin</option>
            </select>
          </div>
          <button type="submit" className={buttonClass("primary")}>Invite</button>
        </form>
      )}
      {isAdmin && link && (
        <div className="border-t border-rule bg-note-soft/50 px-5 py-4">
          <label htmlFor="invite-link" className={labelClass}>Invite link</label>
          <div className="mt-1.5 flex gap-2">
            <input id="invite-link" readOnly value={link} onFocus={(e) => e.target.select()} className={`${inputClass} w-full font-mono text-xs`} />
            <button type="button" onClick={() => navigator.clipboard?.writeText(link)} className={buttonClass("secondary")}>Copy</button>
          </div>
          <p className="mt-1.5 text-xs text-ink-3">Send this to them. It works once, expires in 7 days, and is shown only now. They join by confirming with their own password.</p>
        </div>
      )}
      {isAdmin && (invitations.data?.length ?? 0) > 0 && (
        <div className="border-t border-rule px-5 py-3">
          <h3 className="text-xs font-semibold text-ink-3">Pending invitations</h3>
          <ul className="mt-1.5 divide-y divide-rule">
            {invitations.data?.map((i) => (
              <li key={i.id} className="flex items-center justify-between py-2">
                <span>
                  <span className="font-semibold text-ink">{i.email}</span> <span className="text-ink-3">· {i.role}</span>
                </span>
                <button type="button" onClick={() => uninvite.mutate(i.id)} className="rounded-md px-2 py-1 text-[13px] font-semibold text-strike hover:bg-strike-soft">Revoke</button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {error && <p role="alert" className="px-5 pb-4 text-strike">{error}</p>}
    </section>
  );
}
