import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import App from "./App.vue";

afterEach(() => { vi.unstubAllGlobals(); });

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json" } })));
}

describe("App", () => {
  it("shows the backend status", async () => {
    mockFetch(200, { status: "ok" });
    const w = mount(App);
    await flushPromises();
    expect(w.text()).toContain("ok");
    expect(w.find("h1").exists()).toBe(true);
  });

  it("shows an error when the backend fails", async () => {
    mockFetch(500, { code: "error", message: "down" });
    const w = mount(App);
    await flushPromises();
    expect(w.find("[role=alert]").text()).toContain("down");
  });
});
