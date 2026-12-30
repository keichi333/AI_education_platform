import type { ChatMessagePublic, QuizCardPublic, SSEEvent, TurnRequest } from "../types/tutor";
import { streamTutorTurn } from "./sse";

type EventData<K extends SSEEvent["event"]> = Extract<SSEEvent, { event: K }>["data"];
export type PendingBlock = EventData<"block_start">;
type Handlers = {
  sessionId: string;
  kpId: string | null;
  count: number;
  signal: AbortSignal;
  messages: (change: (items: ChatMessagePublic[]) => ChatMessagePublic[]) => void;
  pending: (block?: PendingBlock) => void;
  state?: (data: EventData<"state_update">) => void;
  quiz?: (data: QuizCardPublic) => void;
};

// A stream only writes through the handlers supplied by its owning thread.
export async function streamThread(request: TurnRequest, target: Handlers) {
  const { signal, messages, pending } = target;
  const thread = request.thread_id ?? "main";
  let turnId: string | undefined;
  let messageId: string | undefined;
  let done = false;
  let seq = -1;
  let accepting = true;
  let buffered = "";
  let timer: ReturnType<typeof setTimeout> | undefined;
  const draft: ChatMessagePublic = {
    id: request.request_id, role: "user", status: "completed", thread_id: thread,
    turn_id: null, seq_no: target.count + 1, kp_id: target.kpId,
    created_at: new Date().toISOString(), blocks: [], content_md: "", decision: null,
  };
  if (request.intent === "message") {
    messages(items => [...items, { ...draft, content_md: request.content }]);
  }

  function update(change: (message: ChatMessagePublic) => ChatMessagePublic) {
    messages(items => items.map(m => m.id === messageId && m.thread_id === thread ? change(m) : m));
  }

  function flush() {
    clearTimeout(timer);
    timer = undefined;
    if (!buffered || signal.aborted) return;
    const delta = buffered;
    buffered = "";
    update(m => ({ ...m, content_md: m.content_md + delta }));
  }

  function onEvent(event: SSEEvent) {
    if (!accepting || done || signal.aborted) return;
    if (event.event === "turn_started") {
      if (turnId || event.data.request_id !== request.request_id) return;
      turnId = event.data.turn_id;
      messageId = event.data.message_id;
      const reply: ChatMessagePublic = {
        ...draft, id: messageId, role: "assistant", status: "streaming", kp_id: event.data.kp_id,
        turn_id: turnId, seq_no: draft.seq_no + Number(request.intent === "message"),
      };
      messages(items => [...items, reply]);
      return;
    }
    if (!turnId || event.data.turn_id !== turnId) return;
    if ("message_id" in event.data && event.data.message_id !== messageId) return;
    if (event.event === "token") {
      if (event.data.seq <= seq) return;
      seq = event.data.seq;
      buffered += event.data.delta;
      timer ??= setTimeout(flush, 50);
      return;
    }
    flush();
    switch (event.event) {
      case "error": throw new Error(event.data.message);
      case "state_update": return target.state?.(event.data);
      case "planning": return update(m => ({ ...m, decision: event.data.decision }));
      case "block_start": return pending(event.data);
      case "content_block": {
        const { block } = event.data;
        pending();
        return update(m => m.blocks.some(b => b.block_id === block.block_id)
          ? m : { ...m, blocks: [...m.blocks, block] });
      }
      case "quiz_card": {
        if (!target.quiz) return;
        const { quiz } = event.data;
        target.quiz(quiz);
        return update(m => ({ ...m, blocks: [...m.blocks, {
          block_id: quiz.quiz_id, type: "quiz_card", schema_version: 1, payload: { ...quiz },
        }] }));
      }
      case "done":
        done = true;
        pending();
        return update(m => ({ ...m, decision: event.data.decision, status: "completed",
          source_chunk_ids: event.data.source_chunk_ids ?? m.source_chunk_ids }));
    }
  }
  try {
    await streamTutorTurn(target.sessionId, request, { signal, onEvent });
  } finally {
    accepting = false;
    if (!signal.aborted) pending();
    flush();
  }
  if (!signal.aborted && !done) throw new Error("教学连接中断，已尝试恢复记录。");
}
