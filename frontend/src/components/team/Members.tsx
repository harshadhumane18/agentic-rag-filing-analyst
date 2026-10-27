"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, api } from "@/lib/api";

type Member = { user_id: string; email: string; role: "admin" | "analyst"; joined_at: string };

export function Members({ isAdmin, me }: { isAdmin: boolean; me: string }) {
  const qc = useQueryClient();
  const members = useQuery({ queryKey: ["members"], queryFn: () => api<Member[]>("/api/v1/team/members") });
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"analyst" | "admin">("analyst");
  const [error, setError] = useState<string | null>(null);
  const done = () => qc.invalidateQueries({ queryKey: ["members"] });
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
      await api("/api/v1/team/members", { method: "POST", json: { email, role } });
      setEmail("");
      await done();
    } catch (err) {
      onError(err);
    }
  }

  return (
    <section aria-labelledby="members-title" className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 text-sm">
      <h2 id="members-title" className="font-semibold">Members</h2>
      <table className="w-full text-left">
        <thead>
          <tr className="text-slate-500">
            <th className="py-1 font-medium">Email</th>
            <th className="py-1 font-medium">Role</th>
            {isAdmin && <th className="py-1 font-medium"><span className="sr-only">Actions</span></th>}
          </tr>
        </thead>
        <tbody>
          {members.data?.map((m) => (
            <tr key={m.user_id} className="border-t border-slate-100">
              <td className="py-1.5">{m.email}{m.user_id === me && <span className="text-slate-500"> (you)</span>}</td>
              <td className="py-1.5">
                {isAdmin ? (
                  <select aria-label={`Role for ${m.email}`} value={m.role} onChange={(e) => change.mutate({ id: m.user_id, role: e.target.value })} className="rounded border border-slate-300 px-1 py-0.5">
                    <option value="analyst">analyst</option>
                    <option value="admin">admin</option>
                  </select>
                ) : (
                  m.role
                )}
              </td>
              {isAdmin && (
                <td className="py-1.5 text-right">
                  <button type="button" onClick={() => confirm(`Remove ${m.email} from the team?`) && remove.mutate(m.user_id)} className="text-xs text-red-700">Remove</button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {isAdmin && (
        <form onSubmit={add} className="flex flex-wrap items-end gap-2">
          <div>
            <label htmlFor="member-email" className="block font-medium">Add by email</label>
            <input id="member-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="mt-1 rounded border border-slate-300 px-2 py-1" />
          </div>
          <div>
            <label htmlFor="member-role" className="block font-medium">Role</label>
            <select id="member-role" value={role} onChange={(e) => setRole(e.target.value as "analyst" | "admin")} className="mt-1 rounded border border-slate-300 px-2 py-1">
              <option value="analyst">analyst</option>
              <option value="admin">admin</option>
            </select>
          </div>
          <button type="submit" className="rounded-md bg-slate-900 px-3 py-1.5 text-white">Add member</button>
        </form>
      )}
      {error && <p role="alert" className="text-red-700">{error}</p>}
    </section>
  );
}
