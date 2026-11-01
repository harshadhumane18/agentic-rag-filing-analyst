import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import { ApiError, api, signOutEverywhere, switchTeam } from "@/lib/api";

function respond(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

describe("api", () => {
  it("maps the backend error model to ApiError", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      respond(409, { error: { code: "last_admin", message: "A team needs at least one admin." } }),
    );
    await expect(api("/api/v1/team/members/x", { method: "DELETE" })).rejects.toMatchObject({
      status: 409,
      code: "last_admin",
      message: "A team needs at least one admin.",
    });
  });

  it("sends credentials and parses JSON", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(respond(200, { ok: 1 }));
    await expect(api<{ ok: number }>("/api/v1/auth/me")).resolves.toEqual({ ok: 1 });
    expect(fetchSpy.mock.calls[0][1]).toMatchObject({ credentials: "include" });
  });

  it("redirects to login on 401, keeping where the user was", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(respond(401, { error: { code: "unauthorized", message: "x" } }));
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, pathname: "/notes", search: "", assign });
    await expect(api("/api/v1/notes")).rejects.toBeInstanceOf(ApiError);
    expect(assign).toHaveBeenCalledWith("/login?next=%2Fnotes");
    vi.unstubAllGlobals();
  });
});

describe("switchTeam", () => {
  it("switching team clears the query cache", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    const qc = new QueryClient();
    qc.setQueryData(["conversations"], [{ id: "secret-from-team-a" }]);
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    await switchTeam(qc);
    expect(qc.getQueryData(["conversations"])).toBeUndefined();
    expect(assign).toHaveBeenCalledWith("/login?switch=1");
    vi.unstubAllGlobals();
  });
});

describe("signOutEverywhere", () => {
  it("ends every session, clears the cache and goes to the login page", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    const qc = new QueryClient();
    qc.setQueryData(["conversations"], [{ id: "c" }]);
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    await signOutEverywhere(qc);
    expect(fetchSpy.mock.calls[0][0]).toBe("/api/v1/auth/logout-all");
    expect(fetchSpy.mock.calls[0][1]).toMatchObject({ method: "POST", credentials: "include" });
    expect(qc.getQueryData(["conversations"])).toBeUndefined();
    expect(assign).toHaveBeenCalledWith("/login");
    vi.unstubAllGlobals();
  });
});
