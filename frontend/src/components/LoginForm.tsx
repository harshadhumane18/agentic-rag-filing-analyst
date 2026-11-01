"use client";

import { useState, type FormEvent } from "react";

import { buttonClass, inputClass, labelClass } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

/** Where to go after signing in: only a path on this site. Browsers read "/\\host" like
 *  "//host", so the path is resolved the way the browser would and must stay on our origin. */
export function nextPath(): string {
  const next = new URLSearchParams(window.location.search).get("next");
  if (!next || !next.startsWith("/") || /\\|%5c/i.test(next)) return "/chat";
  const origin = window.location.origin;
  const url = new URL(next, origin);
  return url.origin === origin ? `${url.pathname}${url.search}${url.hash}` : "/chat";
}

export function LoginForm() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [teams, setTeams] = useState<string[] | null>(null);
  const [team, setTeam] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/auth/login", {
        method: "POST",
        json: { email, password, ...(teams ? { team } : {}) },
      });
      window.location.assign(nextPath());
    } catch (err) {
      if (err instanceof ApiError && err.code === "team_required") {
        const options = (err.extra.teams as string[]) ?? [];
        setTeams(options);
        setTeam(options[0] ?? "");
      } else {
        setError(err instanceof ApiError ? err.message : "Couldn't reach the server. Try again.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-5" aria-describedby={error ? "login-error" : undefined}>
      <div>
        <label htmlFor="email" className={labelClass}>
          Email
        </label>
        <input
          id="email"
          type="email"
          autoComplete="username"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className={`${inputClass} mt-1.5 h-11`}
        />
      </div>
      <div>
        <label htmlFor="password" className={labelClass}>
          Password
        </label>
        <input
          id="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className={`${inputClass} mt-1.5 h-11`}
        />
      </div>
      {teams && (
        <div>
          <label htmlFor="team" className={labelClass}>
            Team
          </label>
          <select
            id="team"
            value={team}
            onChange={(e) => setTeam(e.target.value)}
            className={`${inputClass} mt-1.5 h-11`}
          >
            {teams.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
          <p className="mt-1.5 text-xs text-ink-3">You belong to several teams. Choose one for this session.</p>
        </div>
      )}
      {error && (
        <p id="login-error" role="alert" className="rounded-md border border-strike/30 bg-strike-soft px-3 py-2 text-sm text-strike">
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={busy}
        className={`${buttonClass("primary")} h-11 w-full`}
      >
        {busy ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
