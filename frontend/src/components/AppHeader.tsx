"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, BookmarkCheck, ClipboardCheck, FileText, LogOut, MessagesSquare, Users, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { Wordmark } from "@/components/Wordmark";
import { ConversationList } from "@/components/chat/ConversationList";
import { api, signOutEverywhere, switchTeam } from "@/lib/api";
import type { Me } from "@/lib/types";

type Notification = { id: string; kind: string; text: string; at: string; link: string };

const NAV: { href: string; label: string; icon: LucideIcon; admin?: boolean }[] = [
  { href: "/chat", label: "Chat", icon: MessagesSquare },
  { href: "/notes", label: "Notes", icon: FileText },
  { href: "/memory", label: "Memory", icon: BookmarkCheck },
  { href: "/team", label: "Team", icon: Users },
  { href: "/review", label: "Review", icon: ClipboardCheck, admin: true },
];

/** The rail: navigation, and the team you are working as, always in view (isolation is visible). */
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
  const onChat = pathname.startsWith("/chat");
  const activeId = pathname.split("/")[2] ?? null;

  return (
    <header className="sticky top-0 z-30 flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-rule bg-desk-2/95 px-4 py-2.5 backdrop-blur lg:h-screen lg:flex-col lg:flex-nowrap lg:items-stretch lg:gap-0 lg:border-b-0 lg:border-r lg:px-3 lg:py-5">
      <Link href="/chat" className="rounded px-2 text-ink lg:mb-7">
        <Wordmark />
      </Link>

      <nav aria-label="Main" className="order-3 -mx-1 flex w-full gap-1 overflow-x-auto lg:order-none lg:mx-0 lg:w-auto lg:flex-col lg:overflow-visible">
        {NAV.filter((n) => !n.admin || me.data?.role === "admin").map((n) => {
          const active = pathname.startsWith(n.href);
          const Icon = n.icon;
          return (
            <Link
              key={n.href}
              href={n.href}
              aria-current={active ? "page" : undefined}
              className={`flex shrink-0 items-center gap-2.5 rounded-md px-2.5 py-2 text-sm font-semibold transition-colors duration-150 ${
                active ? "bg-sheet text-ink shadow-sheet" : "text-ink-2 hover:bg-sheet/60 hover:text-ink"
              }`}
            >
              <Icon size={17} strokeWidth={active ? 2.2 : 1.8} aria-hidden="true" className={active ? "text-ink" : "text-ink-3"} />
              {n.label}
            </Link>
          );
        })}
      </nav>

      {onChat && (
        <div className="mt-6 hidden min-h-0 flex-1 overflow-y-auto border-t border-rule pt-5 lg:block">
          <ConversationList activeId={activeId} />
        </div>
      )}

      <div className="ml-auto flex items-center gap-2 lg:mt-auto lg:ml-0 lg:flex-col lg:items-stretch lg:gap-3 lg:pt-4">
        <details className="relative">
          <summary
            className="flex cursor-pointer list-none items-center gap-2 rounded-md px-2.5 py-2 text-sm font-semibold text-ink-2 hover:bg-sheet/60 hover:text-ink [&::-webkit-details-marker]:hidden"
            aria-label={`Notifications: ${count}`}
          >
            <Bell size={17} strokeWidth={1.8} aria-hidden="true" className="text-ink-3" />
            <span className="hidden lg:inline">Notifications</span>
            {count > 0 && <span className="ml-auto rounded-full bg-ink px-1.5 text-[11px] font-bold leading-5 text-white">{count}</span>}
          </summary>
          <ul className="fixed right-4 top-14 z-40 w-[min(22rem,calc(100vw-2rem))] rounded-lg border border-rule bg-sheet p-1.5 text-sm shadow-lift lg:left-[15.5rem] lg:right-auto lg:top-auto lg:bottom-24">
            {count === 0 && <li className="p-3 text-ink-3">Nothing new.</li>}
            {notes.data?.map((n) => (
              <li key={n.id}>
                <Link href={n.link} className="block rounded-md p-2.5 hover:bg-desk">
                  {n.text}
                  <span className="mt-0.5 block text-xs text-ink-3">{new Date(n.at).toLocaleString()}</span>
                </Link>
              </li>
            ))}
          </ul>
        </details>

        {me.data && (
          <span className="text-xs font-bold text-ink sm:hidden" title="Working as team">
            {me.data.team.slug}
          </span>
        )}
        {me.data && (
          <div className="hidden rounded-lg border border-rule bg-sheet p-3 shadow-sheet sm:block lg:block">
            <p className="text-[11px] font-semibold text-ink-3">Working as team</p>
            <p className="truncate text-base font-bold tracking-[-0.01em] text-ink">{me.data.team.slug}</p>
            <p className="mt-1.5 truncate text-xs text-ink-2" title={me.data.email}>
              {me.data.email}
            </p>
            <p className="text-xs text-ink-3">{me.data.role}</p>
          </div>
        )}
        <button
          type="button"
          onClick={() => switchTeam(qc)}
          className="flex items-center gap-2 rounded-md px-2.5 py-2 text-sm font-semibold text-ink-2 hover:bg-sheet/60 hover:text-ink"
        >
          <LogOut size={17} strokeWidth={1.8} aria-hidden="true" className="text-ink-3" />
          Switch team / sign out
        </button>
        <button
          type="button"
          onClick={() => signOutEverywhere(qc)}
          className="rounded-md px-2.5 py-1 text-left text-xs font-semibold text-ink-3 hover:bg-sheet/60 hover:text-ink"
        >
          Sign out on all devices
        </button>
      </div>
    </header>
  );
}
