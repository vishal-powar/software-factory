import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp } from "./app.js";

afterEach(() => { vi.unstubAllGlobals(); document.body.innerHTML = ""; });

function mockFetch(status, body) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json" } })));
}

describe("app", () => {
  it("shows the backend status", async () => {
    mockFetch(200, { status: "ok" });
    const root = document.createElement("main");
    await renderApp(root);
    expect(root.querySelector("h1")).toBeTruthy();
    expect(root.textContent).toContain("ok");
  });

  it("shows an error when the backend fails", async () => {
    mockFetch(500, { code: "error", message: "down" });
    const root = document.createElement("main");
    await renderApp(root);
    expect(root.querySelector("[role=alert]").textContent).toContain("down");
  });
});
