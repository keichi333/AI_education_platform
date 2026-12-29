// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StudioShell from "../layout/StudioShell";
import Page from "../../app/page";

beforeEach(() => {
  vi.stubGlobal("matchMedia", vi.fn(() => new EventTarget()));
});

afterEach(cleanup);

it("shows a failed health check and retries on demand", async () => {
  const health = vi.fn()
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockResolvedValueOnce(Response.json({ status: "ok", model: "test", db_version: 1, llm_configured: false }));
  const fetchMock = vi.fn(async (url: string) => {
    if (url.endsWith("/health")) return health();
    if (url.endsWith("/learner-profile")) return new Response(null, { status: 404 });
    return Response.json([]);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<Page />);
  await screen.findByText("后端未连接");
  fireEvent.click(screen.getByRole("button", { name: "重新连接后端" }));
  await screen.findByText("后端已连接");
  expect(health).toHaveBeenCalledTimes(2);
  expect(fetchMock).toHaveBeenCalledTimes(5);
  expect(fetchMock.mock.calls.filter(([url]) => url.endsWith("/api/v1/health"))).toHaveLength(2);
});

it.each(["学习路径", "学习状态"])("opens and closes the %s dialog", (name) => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  const { container } = render(<StudioShell path="路径" status="状态">教学</StudioShell>);
  const panel = container.querySelector<HTMLDialogElement>(`dialog[aria-label="${name}"]`)!;
  panel.showModal = vi.fn(() => { panel.open = true; });
  panel.close = vi.fn(() => { panel.open = false; });
  fireEvent.click(screen.getByRole("button", { name: `打开${name}` }));
  expect(panel.open).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: `关闭${name}` }));
  expect(panel.open).toBe(false);
});
