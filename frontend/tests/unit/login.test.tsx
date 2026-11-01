import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { LoginForm } from "@/components/LoginForm";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("LoginForm", () => {
  it("shows a team picker when the user belongs to several teams, then signs in to the chosen one", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        json(400, { error: { code: "team_required", message: "Choose a team to sign in to.", teams: ["contoso", "northwind"] } }),
      )
      .mockResolvedValueOnce(json(200, { user_id: "u", team: "northwind" }));
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, search: "?next=%2Fnotes", assign });
    const user = userEvent.setup();
    render(<LoginForm />);

    await user.type(screen.getByLabelText(/email/i), "mo@multi.test");
    await user.type(screen.getByLabelText(/password/i), "s3cret-pass");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    const team = await screen.findByLabelText(/team/i);
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["contoso", "northwind"]);
    await user.selectOptions(team, "northwind");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    const second = JSON.parse(String(fetchSpy.mock.calls[1][1]?.body));
    expect(second).toEqual({ email: "mo@multi.test", password: "s3cret-pass", team: "northwind" });
    expect(assign).toHaveBeenCalledWith("/notes");
    vi.unstubAllGlobals();
  });

  it("shows invalid credentials as a readable message", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      json(401, { error: { code: "invalid_credentials", message: "Wrong email or password." } }),
    );
    const user = userEvent.setup();
    render(<LoginForm />);
    await user.type(screen.getByLabelText(/email/i), "a@b.test");
    await user.type(screen.getByLabelText(/password/i), "nope");
    await user.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong email or password.");
  });
});

describe("sign-in redirect", () => {
  it.each(["//evil.example/x", "/\\evil.example/x", "/\\/evil.example", "https://evil.example", "/%5Cevil.example"])(
    "never leaves the site (%s)",
    async (next) => {
      const { nextPath } = await import("@/components/LoginForm");
      vi.stubGlobal("location", { ...window.location, search: `?next=${encodeURIComponent(next)}` });
      expect(nextPath()).toBe("/chat");
      vi.unstubAllGlobals();
    },
  );

  it("keeps an in-app path", async () => {
    const { nextPath } = await import("@/components/LoginForm");
    vi.stubGlobal("location", { ...window.location, search: "?next=%2Fnotes%3Fq%3D1" });
    expect(nextPath()).toBe("/notes?q=1");
    vi.unstubAllGlobals();
  });
});
