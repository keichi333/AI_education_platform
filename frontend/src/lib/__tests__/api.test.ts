import { beforeEach, expect, expectTypeOf, it, vi } from "vitest";
import type { SelectKpResponse } from "../../types/tutor";
import { ingestCourse, selectKp } from "../api";
import { streamTutorTurn } from "../sse";

const fetchMock = vi.fn<typeof fetch>();
beforeEach(() => {
  fetchMock.mockReset().mockImplementation(async () => Response.json({}));
  vi.stubGlobal("fetch", fetchMock);
});

it("leaves multipart boundaries to fetch and sends text or sample imports as JSON", async () => {
  const form = new FormData();
  form.append("file", new Blob(["text"]), "notes.txt");
  form.append("learning_goal", "goal");
  await ingestCourse(form);
  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toMatch(/\/api\/v1\/courses\/ingest$/);
  expect(init?.body).toBe(form);
  expect(init?.headers).toBeUndefined();

  for (const data of [{ raw_text: "text" }, { sample_id: "sample" }]) {
    const payload = { ...data, learning_goal: "goal", learner_level: "advanced", prior_knowledge: "background" } as const;
    await ingestCourse(payload);
    expect(fetchMock).toHaveBeenLastCalledWith(url, expect.objectContaining({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }));
  }
});

it("preserves the selected path and typed response", async () => {
  const payload = { kp_id: "kp", action: "focus" } as const;
  const result = await selectKp("p/1", payload);
  expectTypeOf(result).toEqualTypeOf<SelectKpResponse>();
  expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/paths/p%2F1/select-kp"),
    expect.objectContaining({ method: "POST", body: JSON.stringify(payload) }));
});

it("rejects non-2xx turn responses before dispatching SSE events", async () => {
  fetchMock.mockResolvedValueOnce(Response.json({ detail: "会话正在生成" }, { status: 409 }));
  const onEvent = vi.fn();
  await expect(streamTutorTurn("s", { request_id: "r", intent: "continue" }, { onEvent }))
    .rejects.toMatchObject({ status: 409, message: "会话正在生成" });
  expect(onEvent).not.toHaveBeenCalled();
});
