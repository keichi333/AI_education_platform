"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  getPath, getReviewQueue, getSessionMessages, peekQuiz, popRemediation, pushRemediation,
  requestQuizHint, selectKp, submitQuiz, updateReviewSettings,
} from "./api";
import { quizHints } from "./quizHints";
import { streamThread, type PendingBlock } from "./streamThread";
import type {
  ChatMessagePublic, IngestResponse, KPStatePublic, PathSnapshot, QuizCardPublic, QuizSubmission,
  PushRemediationRequest, ReviewQueueResponse, ReviewStrategyId, SelectKpRequest, SelectKpResponse, TeachingAction, TurnRequest,
} from "../types/tutor";

export type Studio = PathSnapshot & { messages: ChatMessagePublic[] };
export type Turn = { intent: "start" | "continue" } |
  { intent: "message"; content: string; action_hint?: TeachingAction };
type Operation = "sync" | "turn" | "select" | "hint" | "peek" | "grade";

// A branch may resolve while a main-thread snapshot is in flight.
function latestStates(previous: Studio | undefined, incoming: KPStatePublic[]) {
  if (!previous) return incoming;
  const saved = new Map(previous.kp_states.map(state => [state.kp_id, state]));
  return incoming.map(state => {
    const existing = saved.get(state.kp_id);
    return existing && existing.state_version > state.state_version ? existing : state;
  });
}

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
  const [pendingBlock, setPendingBlock] = useState<PendingBlock>();
  const [selection, setSelection] = useState<{ id: string | null }>();
  const owner = useRef<AbortController | null>(null);
  const [reviews, setReviews] = useState<{ queue: ReviewQueueResponse; states: KPStatePublic[] }>();
  const states = data?.kp_states;
  const reviewQueue = reviews?.queue;
  const [reviewError, setReviewError] = useState("");
  const [savingReview, setSavingReview] = useState(false);
  const reviewWrite = useRef(false);
  const queueRevision = useRef(0);

  // Snapshots, grading and SSE state_update replace kp_states. Streaming tokens do not.
  useEffect(() => {
    if (!states || reviews?.states === states) return;
    const revision = ++queueRevision.current;
    async function refresh(snapshot: KPStatePublic[]) {
      try {
        const queue = await getReviewQueue(pathId);
        if (revision === queueRevision.current && queue?.path_id === pathId) setReviews({ queue, states: snapshot });
      } catch {
        // Review reminders are optional. Retry on the next state change.
      }
    }
    void refresh(states);
    return () => { queueRevision.current++; };
  }, [pathId, states, reviews]);

  // Both endpoints include future dates. Project only scheduling fields onto the
  // matching snapshot, keeping counters and newer assessment evidence intact.
  const scheduledStates = useMemo(() => {
    if (!reviews || reviews.states !== states) return states;
    const { queue } = reviews;
    const tasks = new Map(queue.items.map(item => [item.kp_id, item]));
    return states.map(k => {
      const task = tasks.get(k.kp_id);
      if (!task || !k.retention) return k;
      return { ...k, retention: { ...k.retention, desired_retention: queue.desired_retention,
        retrievability: task.retrievability, forgetting_risk: task.forgetting_risk,
        next_review_at: task.due_at, is_due: task.is_due } };
    });
  }, [states, reviews]);

  function setReviewTarget(target: number) {
    if (target !== reviewQueue?.desired_retention) return saveReview({ desired_retention: target });
  }

  function setReviewStrategy(strategyId: ReviewStrategyId) {
    if (strategyId !== reviewQueue?.strategy_id) return saveReview({ strategy_id: strategyId });
  }

  async function saveReview(settings: { desired_retention: number } | { strategy_id: ReviewStrategyId }) {
    if (!states || reviewWrite.current) return;
    reviewWrite.current = true;
    setSavingReview(true);
    setReviewError("");
    try {
      const queue = await updateReviewSettings(pathId, settings);
      if (queue.path_id !== pathId) throw new Error("复习队列与当前路径不匹配");
      queueRevision.current++;
      setReviews({ queue, states });
    } catch {
      setReviewError("复习设置未能保存，请稍后重试。");
    } finally {
      reviewWrite.current = false;
      setSavingReview(false);
    }
  }

  async function restore(signal: AbortSignal) {
    const path = await getPath(pathId);
    const snapshot = await getSessionMessages(path.session.id);
    if (!signal.aborted) setData(prev => ({
      ...path, ...snapshot, kp_states: latestStates(prev, snapshot.kp_states),
    }));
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
      await streamThread(request, {
        sessionId: data.session.id, kpId: data.session.active_kp_id, count: data.messages.length, signal,
        pending: setPendingBlock,
        messages: change => setData(prev => prev && ({ ...prev, messages: change(prev.messages) })),
        quiz: active_quiz => setData(prev => prev && ({ ...prev, active_quiz })),
        state: ({ session_interaction_state, active_kp_id, current_kp_id, kp_states, remediation_stack,
          path_progress_pct, course_completed, all_remaining_deferred }) => {
          setData(prev => prev && ({ ...prev, kp_states: latestStates(prev, kp_states), path_progress_pct, course_completed,
            all_remaining_deferred, mastery_path: { ...prev.mastery_path, current_kp_id },
            session: { ...prev.session, active_kp_id, interaction_state: session_interaction_state,
              ...(remediation_stack !== undefined && {
                remediation_stack, mode: remediation_stack.length ? "remediation" : "study",
              }),
            } }));
        },
      });
      if (signal.aborted) return;
      const snapshot = await getSessionMessages(data.session.id);
      if (!signal.aborted) setData(prev => prev && {
        ...prev, ...snapshot, kp_states: latestStates(prev, snapshot.kp_states),
      });
    });
  }

  const sync = () => run("sync", restore);

  useEffect(() => {
    // Defer the first write past React Strict Mode's mount/cleanup probe.
    const timer = setTimeout(() => {
      if (!initial) void sync();
      else if (!initial.course_completed) void send({ intent: "start" });
    }, 0);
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

  function changeSelection(request: () => Promise<SelectKpResponse>) {
    return run("select", async signal => {
      const result = await request();
      if (signal.aborted) return;
      setSelection({ id: result.active_kp_id });
      setData(prev => prev && ({
        ...prev, session: { ...result.session, active_kp_id: result.active_kp_id },
        kp_states: latestStates(prev, result.kp_states),
        all_remaining_deferred: result.all_remaining_deferred, course_completed: result.course_completed,
        path_progress_pct: result.path_progress_pct,
        mastery_path: { ...prev.mastery_path, current_kp_id: result.current_kp_id },
      }));
    });
  }

  function select(kp_id: string, action: SelectKpRequest["action"]) {
    return changeSelection(() => selectKp(pathId, { kp_id, action }));
  }

  const canRemediate = !!data && !operation && !data.active_quiz &&
    ["idle", "completed"].includes(data.session.interaction_state);

  function push(payload: PushRemediationRequest) {
    if (!canRemediate || !data.session.active_kp_id) return;
    return changeSelection(() => pushRemediation(data.session.id, payload));
  }

  function pop(action: "cancel" | "return" = "cancel") {
    if (!canRemediate || !data.session.remediation_stack?.length) return;
    return changeSelection(() => popRemediation(data.session.id, action));
  }

  function peek(quiz: QuizCardPublic) {
    if (quiz.assistance_used || data?.active_quiz?.quiz_id !== quiz.quiz_id ||
        data.session.interaction_state !== "awaiting_retell" || quiz.assessment_kind !== "feynman") return;
    return run("peek", async signal => {
      const result = await peekQuiz(quiz.quiz_id);
      if (result.quiz_id !== quiz.quiz_id || !result.assistance_used) throw new Error("未能确认查看记录");
      if (!signal.aborted) setData(prev => prev?.active_quiz?.quiz_id === quiz.quiz_id
        ? updateQuiz(prev, { ...prev.active_quiz, assistance_used: true }) : prev);
    });
  }

  function hint(quiz: QuizCardPublic) {
    const { hints, max, next } = quizHints(quiz);
    if (quiz.status !== "awaiting_input" || hints.length >= max) return;
    return run("hint", async signal => {
      const { hint_text, hints_given, max_hints } = await requestQuizHint(quiz.quiz_id, next);
      if (!signal.aborted) setData(prev => prev && updateQuiz(prev, {
        ...quiz, hint_text, hints_given, max_hints, assistance_used: true,
      }));
    });
  }

  function grade(id: string, submission: QuizSubmission) {
    return run("grade", async signal => {
      const { quiz, kp_state, ...progress } = await submitQuiz(id, submission);
      if (signal.aborted) return;
      setData(prev => prev && updateQuiz({
        ...prev, ...progress,
        kp_states: prev.kp_states.map(k => k.kp_id === kp_state.kp_id && k.state_version <= kp_state.state_version ? kp_state : k),
      }, quiz));
      await restore(signal);
    });
  }

  function mergeBranchState(state: KPStatePublic) {
    setData(prev => prev && ({
      ...prev,
      kp_states: prev.kp_states.map(current =>
        current.kp_id === state.kp_id && current.state_version <= state.state_version ? state : current),
    }));
  }

  return { data: data && scheduledStates ? { ...data, kp_states: scheduledStates } : data,
    operation, selection, pendingBlock, busy: !!operation || waiting, error, sync, select,
    reviewQueue, reviewError, savingReview, setReviewTarget, setReviewStrategy,
    send, hint, peek, grade, mergeBranchState, canRemediate, pushRemediation: push, popRemediation: pop };
}

export type Controller = ReturnType<typeof useStudio>;
