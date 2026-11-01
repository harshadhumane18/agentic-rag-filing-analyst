import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { AcceptInvite } from "@/components/team/AcceptInvite";
import { Members } from "@/components/team/Members";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

function wrap(node: ReactNode) {
  return <QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>;
}

describe("invitations", () => {
  it("an admin invites by email and gets a one-time link to send, not a silent add", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/team/members") && init?.method === "POST") {
        return json(201, { status: "invited", email: "bob@x.test", role: "analyst", invite_url: "/invite/tok123" });
      }
      if (url.endsWith("/api/v1/team/invitations")) return json(200, []);
      return json(200, []);
    });
    const user = userEvent.setup();
    render(wrap(<Members isAdmin me="u1" />));
    await user.type(screen.getByLabelText(/invite by email/i), "bob@x.test");
    await user.click(screen.getByRole("button", { name: /invite/i }));
    const link = await screen.findByLabelText(/invite link/i);
    expect((link as HTMLInputElement).value).toMatch(/\/invite\/tok123$/);
    expect(screen.getByText(/works once/i)).toBeInTheDocument();
  });

  it("the invitee sees the team and joins with their own password", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(json(200, { team: "northwind", email: "bob@x.test", role: "analyst" }))
      .mockResolvedValueOnce(json(200, { user_id: "u", team: { id: "t", slug: "northwind" }, role: "analyst" }));
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    const user = userEvent.setup();
    render(wrap(<AcceptInvite token="tok123" />));
    expect(await screen.findByRole("button", { name: /join northwind/i })).toBeInTheDocument();
    await user.type(screen.getByLabelText(/password/i), "s3cret-pass");
    await user.click(screen.getByRole("button", { name: /join/i }));
    expect(fetchSpy.mock.calls[1][0]).toBe("/api/v1/auth/accept-invite");
    expect(JSON.parse(String(fetchSpy.mock.calls[1][1]?.body))).toEqual({ token: "tok123", password: "s3cret-pass" });
    expect(assign).toHaveBeenCalledWith("/chat");
    vi.unstubAllGlobals();
  });
});

describe("audit log", () => {
  it("lists recent team events in plain words", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      json(200, [
        { action: "member.invite", actor: "ada@northwind.test", target: "i1", ip: "1.2.3.4", detail: { role: "analyst" }, at: "2026-11-01T10:00:00Z" },
        { action: "api_key.revoke", actor: "ada@northwind.test", target: "k1", ip: null, detail: {}, at: "2026-11-01T09:00:00Z" },
      ]),
    );
    const { AuditLog } = await import("@/components/team/AuditLog");
    render(wrap(<AuditLog />));
    expect(await screen.findByText("Invited a member")).toBeInTheDocument();
    expect(screen.getByText("Revoked an API key")).toBeInTheDocument();
    expect(screen.getAllByText("ada@northwind.test")).toHaveLength(2);
  });
});
