"use client";

import { useEffect, useState, type FormEvent } from "react";

import { Wordmark } from "@/components/Wordmark";
import { buttonClass, inputClass, labelClass } from "@/components/ui";

type Invitation = { team: string; email: string; role: "admin" | "analyst" };

async function message(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.json()) as { error?: { message?: string } };
    return body.error?.message ?? fallback;
  } catch {
    return fallback;
  }
}

/** The page behind an invite link: the invitee confirms with their own password, and only
 *  then joins the team. Plain fetch, not api(): a wrong password must not bounce to /login. */
export function AcceptInvite({ token }: { token: string }) {
  const [invite, setInvite] = useState<Invitation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch(`/api/v1/auth/invitations/${encodeURIComponent(token)}`, { credentials: "include" })
      .then(async (res) => (res.ok ? setInvite((await res.json()) as Invitation) : setError(await message(res, "This invitation can't be used."))))
      .catch(() => setError("Couldn't load the invitation."));
  }, [token]);

  async function join(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const res = await fetch("/api/v1/auth/accept-invite", {
      method: "POST",
      credentials: "include",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token, password }),
    });
    setBusy(false);
    if (res.ok) {
      window.location.assign("/chat");
      return;
    }
    setError(await message(res, "That didn't work."));
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-desk px-4">
      <div className="w-full max-w-sm rounded-lg border border-rule bg-sheet p-7 shadow-lift">
        <Wordmark />
        {invite ? (
          <form onSubmit={join} className="mt-6 space-y-4">
            <p className="text-sm text-ink-2">
              You&apos;re invited to join team <strong className="text-ink">{invite.team}</strong> as {invite.role}. Sign in as{" "}
              <strong className="text-ink">{invite.email}</strong> to accept.
            </p>
            <div>
              <label htmlFor="invite-password" className={labelClass}>Password</label>
              <input id="invite-password" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} className={`${inputClass} mt-1.5 w-full`} />
            </div>
            <button type="submit" disabled={busy} className={`${buttonClass("primary")} w-full`}>
              Join {invite.team}
            </button>
          </form>
        ) : (
          !error && <p className="mt-6 text-sm text-ink-3">Loading the invitation…</p>
        )}
        {error && <p role="alert" className="mt-4 text-sm text-strike">{error}</p>}
      </div>
    </main>
  );
}
