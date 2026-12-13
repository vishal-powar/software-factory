import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import App from "./App";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json" } })));
}

describe("App", () => {
  it("shows the backend status", async () => {
    mockFetch(200, { status: "ok" });
    render(<App />);
    expect(await screen.findByText("ok")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 })).toBeTruthy();
  });

  it("shows an error when the backend fails", async () => {
    mockFetch(500, { code: "error", message: "down" });
    render(<App />);
    expect((await screen.findByRole("alert")).textContent).toContain("down");
  });
});
