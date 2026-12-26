"use client";

import { useEffect, useRef, useState } from "react";
import { getPath, getSessionMessages, requestQuizHint, selectKp, submitQuiz } from "./api";
import { streamTutorTurn } from "./sse";
import type {
  ChatMessagePublic, IngestResponse, PathSnapshot, QuizCardPublic, QuizSubmission,
  SelectKpRequest, SSEEvent, TeachingAction, TurnRequest,
} from "../types/tutor";

export type Studio = PathSnapshot & { messages: ChatMessagePublic[] };
export type Turn = { intent: "start" | "continue" } |
  { intent: "message"; content: string; action_hint?: TeachingAction };
type Operation = "sync" | "turn" | "select" | "hint" | "grade";

function updateQuiz(state: Studio, quiz: QuizCardPublic): Studio {
  return {
    ...state,
    active_quiz: quiz.status === "graded" ? null : quiz,
    messages: state.messages.map(message => ({
      ...message,
      blocks: message.blocks.map(block =>
        block.type === "quiz_card" && block.payload.quiz_id === quiz.quiz_id
          ? { ...block, payload: { ...quiz } } : block),
    })),
  };
}

// A single writer per mounted path. Invalidate callbacks before reading a recovery snapshot.
export function useStudio(pathId: string, initial?: IngestResponse) {
  const [data, setData] = useState<Studio | undefined>(() =>
    initial && { ...initial, messages: [], active_quiz: null });
  const [operation, setOperation] = useState<Operation | null>(null);
  const [error, setError] = useState("");
  const [pendingBlock, setPendingBlock] = useState<Extract<SSEEvent, { event: "block_start" }>["data"]>();
  const [selection, setSelection] = useState<{ id: string | null }>();
  const owner = useRef<AbortController | null>(null);

  async function restore(signal: AbortSignal) {
    const path = await getPath(pathId);
    const snapshot = await getSessionMessages(path.session.id);
    if (!signal.aborted) setData({ ...path, ...snapshot });
  }

  async function run(kind: Operation, task: (signal: AbortSignal) => Promise<void>) {
    if (owner.current) return;
    const controller = new AbortController();
    owner.current = controller;
    const { signal } = controller;
    setOperation(kind);
    setError("");
    try {
      await task(signal);
    } catch (e) {
      if (signal.aborted) return;
      setError(e instanceof Error ? e.message : "连接中断");
      if (kind !== "sync") {
        try { await restore(signal); }
        catch { if (!signal.aborted) setError("未能恢复会话，请检查连接后重新同步。"); }
      }
    } finally {
      if (owner.current === controller) {
        owner.current = null;
        setOperation(null);
      }
    }
  }

  function send(input: Turn) {
    if (!data) return;
    const request: TurnRequest = { ...input, request_id: crypto.randomUUID() };
    return run("turn", async signal => {
      let turnId: string | undefined;
      let messageId: string | undefined;
      let done = false;
      let seq = -1;
      let accepting = true;
      const draft = (patch: Partial<ChatMessagePublic>): ChatMessagePublic => ({
        id: request.request_id, role: "user", status: "completed", thread_id: "main",
        turn_id: null, seq_no: data.messages.length + 1, kp_id: data.session.active_kp_id,
        created_at: new Date().toISOString(), blocks: [], content_md: "", decision: null, ...patch,
      });
      const append = (message: ChatMessagePublic) =>
        setData(prev => prev && { ...prev, messages: [...prev.messages, message] });
      if (request.intent === "message") append(draft({ content_md: request.content }));

      let buffered = "";
      let timer: ReturnType<typeof setTimeout> | undefined;
      function flush() {
        clearTimeout(timer);
        timer = undefined;
        if (!buffered || signal.aborted) return;
        const delta = buffered;
        buffered = "";
        setData(prev => prev && ({
          ...prev,
          messages: prev.messages.map(m => m.id === messageId
            ? { ...m, content_md: m.content_md + delta } : m),
        }));
      }

      function onEvent(event: SSEEvent) {
        if (!accepting || done || signal.aborted) return;
        if (event.event === "turn_started") {
          if (turnId || event.data.request_id !== request.request_id) return;
          turnId = event.data.turn_id;
          messageId = event.data.message_id;
          append(draft({ id: messageId, role: "assistant", status: "streaming",
            kp_id: event.data.kp_id, turn_id: turnId }));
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
        if (event.event === "error") throw new Error(event.data.message);
        if (event.event === "block_start") {
          setPendingBlock(event.data);
          return;
        }
        if (event.event === "content_block") {
          const { block } = event.data;
          setPendingBlock(prev => prev?.block_id === block.block_id ? undefined : prev);
          setData(prev => prev && ({
            ...prev,
            messages: prev.messages.map(m =>
              m.id !== messageId || m.blocks.some(b => b.block_id === block.block_id)
                ? m : { ...m, blocks: [...m.blocks, block] }),
          }));
          return;
        }
        if (event.event === "state_update") {
          const { session_interaction_state, active_kp_id, current_kp_id, kp_states,
            path_progress_pct, course_completed, all_remaining_deferred } = event.data;
          setData(prev => prev && ({ ...prev, kp_states, path_progress_pct, course_completed,
            all_remaining_deferred, mastery_path: { ...prev.mastery_path, current_kp_id },
            session: { ...prev.session, active_kp_id, interaction_state: session_interaction_state } }));
          return;
        }
        if (event.event === "done") {
          done = true;
          setPendingBlock(undefined);
        }
        setData(prev => prev && ({
          ...prev,
          active_quiz: event.event === "quiz_card" ? event.data.quiz : prev.active_quiz,
          messages: prev.messages.map((m): ChatMessagePublic => {
            if (m.id !== messageId) return m;
            switch (event.event) {
              case "planning": return { ...m, decision: event.data.decision };
              case "quiz_card": return { ...m, blocks: [...m.blocks, { block_id: event.data.quiz.quiz_id,
                type: "quiz_card", schema_version: 1, payload: { ...event.data.quiz } }] };
              case "done": return { ...m, decision: event.data.decision, status: "completed" };
            }
          }),
        }));
      }

      try {
        await streamTutorTurn(data.session.id, request, { signal, onEvent });
      } finally {
        accepting = false;
        if (!signal.aborted) setPendingBlock(undefined);
        flush();
      }
      if (signal.aborted) return;
      if (!done) throw new Error("教学连接中断，已尝试恢复记录。");
      const snapshot = await getSessionMessages(data.session.id);
      if (!signal.aborted) setData(prev => prev && { ...prev, ...snapshot });
    });
  }

  const sync = () => run("sync", restore);

  useEffect(() => {
    // Defer the first write past React Strict Mode's mount/cleanup probe.
    const timer = setTimeout(() => { if (initial) void send({ intent: "start" }); else void sync(); }, 0);
    return () => {
      clearTimeout(timer);
      owner.current?.abort();
      owner.current = null;
    };
    // The route remounts this hook for every path.
  }, []);

  const waiting = data?.session.interaction_state === "generating" || data?.session.interaction_state === "grading";
  useEffect(() => {
    if (!waiting || operation || error) return;
    const timer = setTimeout(sync, 2000);
    return () => clearTimeout(timer);
  }, [waiting, operation, error, data]);

  function select(kp_id: string, action: SelectKpRequest["action"]) {
    return run("select", async signal => {
      const result = await selectKp(pathId, { kp_id, action });
      if (signal.aborted) return;
      setSelection({ id: result.active_kp_id });
      setData(prev => prev && ({
        ...prev, session: result.session, kp_states: result.kp_states,
        all_remaining_deferred: result.all_remaining_deferred, course_completed: result.course_completed,
        path_progress_pct: result.path_progress_pct,
        mastery_path: { ...prev.mastery_path, current_kp_id: result.current_kp_id },
      }));
    });
  }

  function hint(quiz: QuizCardPublic) {
    return run("hint", async signal => {
      const result = await requestQuizHint(quiz.quiz_id);
      if (!signal.aborted) setData(prev => prev && updateQuiz(prev, { ...quiz, ...result }));
    });
  }

  function grade(id: string, submission: QuizSubmission) {
    return run("grade", async signal => {
      const { quiz, kp_state, ...progress } = await submitQuiz(id, submission);
      if (signal.aborted) return;
      setData(prev => prev && updateQuiz({
        ...prev, ...progress,
        kp_states: prev.kp_states.map(k => k.kp_id === kp_state.kp_id ? kp_state : k),
      }, quiz));
      await restore(signal);
    });
  }

  return { data, operation, selection, pendingBlock, busy: !!operation || waiting, error, sync, select, send, hint, grade };
}

export type Controller = ReturnType<typeof useStudio>;
