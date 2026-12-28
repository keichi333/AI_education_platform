import { useCallback, useEffect, useRef, useState } from "react";
import type { BranchPublic, ChatMessagePublic, KPStatePublic, TextAnchor, WidgetAnchor } from "../types/tutor";
import { createBranch, getSessionMessages, listBranches, resolveBranch } from "./api";
import { streamThread, type PendingBlock } from "./streamThread";

type Thread = {
  messages: ChatMessagePublic[];
  draft: string;
  loaded: boolean;
  busy?: boolean;
  pending?: PendingBlock;
  error?: string;
};
const empty: Thread = { messages: [], loaded: false, draft: "" };
const reason = (e: unknown) => e instanceof Error ? e.message : "旁问连接中断";

export function useBranches(sessionId: string | undefined, merge: (state: KPStatePublic) => void) {
  const [branches, setBranches] = useState<BranchPublic[]>([]);
  const [threads, setThreads] = useState<Record<string, Thread>>({});
  const [pageId, setPage] = useState("main");
  const [cardId, setCard] = useState<string>();
  const [hoverId, setHover] = useState<string>();
  const [focusId, setFocus] = useState<string>();
  const [showBranches, setShowBranches] = useState(false);
  const [drawer, setDrawer] = useState<{ open: boolean }>();
  const [returnTo, setReturnTo] = useState<BranchPublic>();
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const locks = useRef(new Map<string, AbortController>());
  const page = branches.find(b => b.id === pageId);
  const card = branches.find(b => b.id === cardId);

  useEffect(() => {
    if (!sessionId) return;
    let active = true;
    const tasks = locks.current;
    listBranches(sessionId).then(items => {
      if (active) setBranches(current => [
        ...items.filter(item => !current.some(b => b.id === item.id)), ...current,
      ]);
    }).catch(e => { if (active) setError(reason(e)); });
    return () => {
      active = false;
      tasks.forEach(c => c.abort());
      tasks.clear();
    };
  }, [sessionId]);

  function patch(id: string, change: Partial<Thread> | ((t: Thread) => Partial<Thread>)) {
    setThreads(all => {
      const t = all[id] ?? empty;
      return { ...all, [id]: { ...t, ...(typeof change === "function" ? change(t) : change) } };
    });
  }

  async function run(id: string, task: (signal: AbortSignal) => Promise<void>) {
    if (locks.current.has(id)) return;
    const owner = new AbortController();
    locks.current.set(id, owner);
    patch(id, { busy: true, error: "" });
    try {
      await task(owner.signal);
    } catch (e) {
      if (!owner.signal.aborted) patch(id, { error: reason(e) });
    } finally {
      if (!owner.signal.aborted) {
        locks.current.delete(id);
        patch(id, { busy: false });
      }
    }
  }

  async function load(id: string, signal: AbortSignal) {
    if (!sessionId) return;
    const { messages } = await getSessionMessages(sessionId, id);
    if (!signal.aborted) patch(id, { loaded: true, messages: messages.filter(m => m.thread_id === id) });
  }

  const retry = (id: string) => run(id, signal => load(id, signal));
  useEffect(() => {
    for (const b of [page, card]) {
      if (b && !threads[b.id]?.loaded && !threads[b.id]?.error) void retry(b.id);
    }
  }, [page, card, sessionId]);

  const openCard = useCallback((b: BranchPublic) => {
    setHover(undefined); setFocus(undefined);
    setCard(b.id);
    setShowBranches(true);
    setDrawer({ open: true });
  }, []);

  async function create(anchor: TextAnchor | WidgetAnchor, kp_id: string) {
    if (!sessionId || locks.current.has("create")) return;
    const owner = new AbortController();
    locks.current.set("create", owner);
    setCreating(true);
    setError("");
    try {
      const common = { parent_thread_id: pageId, kp_id };
      const b = await createBranch(sessionId, "text" in anchor
        ? { ...common, anchor_type: "text", anchor }
        : { ...common, anchor_type: "widget", anchor });
      if (owner.signal.aborted) return;
      setBranches(items => [...items.filter(item => item.id !== b.id), b]);
      if (!b.message_count) patch(b.id, { loaded: true });
      openCard(b);
    } catch (e) {
      if (!owner.signal.aborted) {
        setError(reason(e));
        setShowBranches(true);
        setDrawer({ open: true });
      }
    } finally {
      if (!owner.signal.aborted) {
        locks.current.delete("create");
        setCreating(false);
      }
    }
  }

  function navigate(id: string, target?: BranchPublic) {
    setHover(undefined); setFocus(undefined);
    setPage(id);
    setCard(undefined);
    setDrawer({ open: false });
    setReturnTo(target && { ...target });
  }

  function send(b: BranchPublic, compact: boolean) {
    const t = threads[b.id];
    const content = t?.draft.trim();
    if (!sessionId || !content || !t.loaded || b.status !== "open") return;
    return run(b.id, async signal => {
      patch(b.id, { draft: "" });
      try {
        await streamThread({ intent: "message", content, request_id: crypto.randomUUID(), thread_id: b.id, compact }, {
          sessionId, kpId: b.kp_id, count: t.messages.length, signal,
          messages: change => patch(b.id, prev => ({ messages: change(prev.messages) })),
          pending: pending => patch(b.id, { pending }),
        });
      } catch (e) {
        if (signal.aborted) return;
        patch(b.id, prev => ({ loaded: false, draft: prev.draft || content }));
        await load(b.id, signal);
        throw e;
      }
    });
  }

  function resolve(b: BranchPublic) {
    if (!sessionId || b.status !== "open") return;
    return run(b.id, async signal => {
      const { branch, kp_state } = await resolveBranch(sessionId, b.id, "merge");
      if (signal.aborted) return;
      setBranches(items => items.map(item => item.id === b.id ? branch : item));
      if (kp_state) merge(kp_state);
      navigate(branch.parent_thread_id, branch);
    });
  }

  const closeRail = () => { setCard(undefined); setHover(undefined); setFocus(undefined); };
  return { branches, page, card, closeRail, hoverId, focusId, setHover, setFocus, pageId, showBranches, setShowBranches, drawer, returnTo, error, creating,
    create, openCard, navigate, send, resolve, retry, thread: (id: string) => threads[id] ?? empty,
    edit: (id: string, draft: string) => patch(id, { draft }) };
}

export type Branches = ReturnType<typeof useBranches>;
