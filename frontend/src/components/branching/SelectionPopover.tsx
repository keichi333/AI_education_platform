import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { MessageCirclePlus } from "lucide-react";
import type { ChatMessagePublic, TextAnchor } from "../../types/tutor";
import type { Branches } from "../../lib/useBranches";
import { applyBranchHighlights, captureSelectionAnchor, findAnchorBlock } from "../../lib/textAnchor";

type SelectionInfo = { anchor: TextAnchor; kp: string; top: number; left: number };

export default function SelectionPopover({ model, messages, threadId, children }: {
  model: Branches; messages: ChatMessagePublic[]; threadId: string; children: ReactNode;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [info, setInfo] = useState<SelectionInfo>();
  const { branches, openCard, returnTo, pageId, page } = model;
  const active = pageId === threadId;
  const enabled = active && (!page || page.status === "open");
  // Keep existing marks intact during token updates in later turns.
  const completed = messages.filter(m => m.status === "completed" && m.role === "assistant")
    .map(m => m.id).join("|");

  useEffect(() => {
    setInfo(undefined);
    if (!enabled) return;
    function capture() {
      const anchor = root.current && captureSelectionAnchor(root.current);
      const m = anchor && messages.find(item => item.id === anchor.message_id);
      if (!anchor || !m?.kp_id || m.role !== "assistant" || m.status !== "completed" ||
          (anchor.block_id !== "body" && !m.blocks.some(b => b.block_id === anchor.block_id &&
            (b.type === "step_svg" || b.type === "feynman_diff")))) {
        setInfo(undefined);
        return;
      }
      const rect = document.getSelection()?.getRangeAt(0).getBoundingClientRect?.();
      const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
      setInfo({ anchor, kp: m.kp_id, top: Math.max(6, (rect?.top ?? 50) - 3 * rem),
        left: Math.max(4 * rem, Math.min(innerWidth - 4 * rem, (rect?.left ?? 0) + (rect?.width ?? 0) / 2)) });
    }
    const dismiss = () => setInfo(undefined);
    document.addEventListener("selectionchange", capture);
    document.addEventListener("mouseup", capture);
    document.addEventListener("keyup", capture);
    window.addEventListener("scroll", dismiss, true);
    return () => {
      document.removeEventListener("selectionchange", capture);
      document.removeEventListener("mouseup", capture);
      document.removeEventListener("keyup", capture);
      window.removeEventListener("scroll", dismiss, true);
    };
  }, [enabled, completed, threadId]);

  useLayoutEffect(() => {
    if (!active) return;
    return applyBranchHighlights(root.current!, branches.filter(b => b.parent_thread_id === threadId), openCard);
  }, [branches, threadId, active, completed, openCard]);

  // Toggle classes in place: never rebuild React-owned text nodes just to preview a branch.
  useLayoutEffect(() => {
    if (!active) return;
    const marks = root.current!.querySelectorAll<HTMLElement>(".branch-mark");
    marks.forEach(mark => {
      const id = mark.dataset.branchId;
      mark.classList.toggle("branch-mark-active", !!id && model.showBranches &&
        (id === model.card?.id || id === model.hoverId || id === model.focusId));
    });
  }, [active, model.showBranches, model.card?.id, model.hoverId, model.focusId, branches, completed, threadId, openCard]);

  const flashed = useRef<typeof returnTo>(undefined);
  useLayoutEffect(() => {
    if (!active || !returnTo || returnTo.parent_thread_id !== threadId || flashed.current === returnTo) return;
    const block = findAnchorBlock(root.current!, returnTo.anchor);
    if (!block) return;
    flashed.current = returnTo;
    const marks = Array.from(block.querySelectorAll(".branch-mark")).filter(el =>
      el.getAttribute("data-branch-id") === returnTo.id);
    const target = marks[0] ?? block;
    target.dispatchEvent(new Event("branch-return", { bubbles: true }));
    const targets = marks.length ? marks : [block];
    targets.forEach(el => el.classList.add("branch-flash"));
    target.scrollIntoView?.({ block: "center", inline: "nearest",
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    const clear = () => targets.forEach(el => el.classList.remove("branch-flash"));
    const timer = setTimeout(clear, 1900);
    return () => { clearTimeout(timer); clear(); };
  }, [active, returnTo, threadId, completed]);

  return <div className="h-full" ref={root} hidden={!active}>
    {children}
    {enabled && info && <button className="primary selection-popover"
      style={{ top: info.top, left: info.left }} disabled={model.creating}
      onMouseDown={event => event.preventDefault()}
      onClick={() => {
        document.getSelection()?.removeAllRanges();
        setInfo(undefined);
        void model.create(info.anchor, info.kp);
      }}><MessageCirclePlus size={15}/>发起旁问</button>}
  </div>;
}
