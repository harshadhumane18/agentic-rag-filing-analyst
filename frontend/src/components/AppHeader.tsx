"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { api, switchTeam } from "@/lib/api";
import type { Me } from "@/lib/types";

type Notification = { id: string; kind: string; text: string; at: string; link: string };

const NAV = [
  { href: "/chat", label: "Chat" },
  { href: "/notes", label: "Notes" },
  { href: "/team", label: "Team" },
  { href: "/review", label: "Review", admin: true },
  { href: "/memory", label: "Memory" },
];

export function AppHeader() {
  const pathname = usePathname();
  const qc = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/auth/me") });
  const notes = useQuery({
    queryKey: ["notifications"],
    queryFn: () => api<Notification[]>("/api/v1/notifications"),
    refetchInterval: 20_000,
  });
  const count = notes.data?.length ?? 0;

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
        <Link href="/chat" className="font-semibold">
          Filing Analyst
        </Link>
        <nav aria-label="Main" className="flex gap-1 text-sm">
          {NAV.filter((n) => !n.admin || me.data?.role === "admin").map((n) => (
            <Link
              key={n.href}
              href={n.href}
              aria-current={pathname.startsWith(n.href) ? "page" : undefined}
              className={`rounded-md px-3 py-1.5 ${
                pathname.startsWith(n.href) ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-3 text-sm">
          <details className="relative">
            <summary className="cursor-pointer list-none rounded-md px-2 py-1 hover:bg-slate-100" aria-label={`Notifications: ${count}`}>
              🔔{count > 0 && <span className="ml-1 rounded-full bg-blue-600 px-1.5 text-xs text-white">{count}</span>}
            </summary>
            <ul className="absolute right-0 z-20 mt-2 w-80 rounded-md border border-slate-200 bg-white p-2 shadow-lg">
              {count === 0 && <li className="p-2 text-slate-500">Nothing new.</li>}
              {notes.data?.map((n) => (
                <li key={n.id}>
                  <Link href={n.link} className="block rounded p-2 hover:bg-slate-50">
                    {n.text}
                    <span className="block text-xs text-slate-500">{new Date(n.at).toLocaleString()}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </details>
          {me.data && (
            <span className="text-slate-600">
              {me.data.email} · <strong>{me.data.team.slug}</strong> ({me.data.role})
            </span>
          )}
          <button onClick={() => switchTeam(qc)} className="rounded-md px-2 py-1 text-slate-700 hover:bg-slate-100">
            Switch team / sign out
          </button>
        </div>
      </div>
    </header>
  );
}
