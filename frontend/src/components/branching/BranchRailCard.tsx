import { useLayoutEffect, useRef, type ReactNode } from "react";
import { ArrowUp, Check, Expand } from "lucide-react";
import type { BranchPublic, PushRemediationRequest, StepSvgPayload } from "../../types/tutor";
import type { Branches } from "../../lib/useBranches";
import MarkdownMath from "../common/MarkdownMath";
import StepSvgViewer from "../visuals/StepSvgViewer";

const labels = { open: "探索中", resolved_merged: "已回流", closed: "已关闭" };

export type Remediation = {
  targets: Map<string, string>;
  start: (payload: PushRemediationRequest) => void;
};

function GapLink({ branch, remediation }: { branch: BranchPublic; remediation?: Remediation }) {
  const { takeaway } = branch;
  const id = takeaway?.prereq_gap_kp_id;
  if (branch.status === "open" || !id || !remediation?.targets.has(id)) return null;
  return <button className="link remediation-link" onClick={() => remediation.start({
    prereq_kp_id: id, reason: "branch_prereq_gap", trigger_detail: takeaway.one_line_summary,
  })}>去补前置：{remediation.targets.get(id)}</button>;
}

export function BranchConversation({ model, branch, compact, remediation }: {
  model: Branches; branch: BranchPublic; compact: boolean; remediation?: Remediation;
}) {
  const { anchor, id, status, takeaway } = branch;
  const t = model.thread(id);
  const reading = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  useLayoutEffect(() => {
    const el = reading.current!;
    const stop = () => { follow.current = false; };
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => {
      if (follow.current) el.scrollTop = el.scrollHeight;
    });
    observer?.observe(el);
    el.addEventListener("branch-return", stop);
    return () => {
      observer?.disconnect();
      el.removeEventListener("branch-return", stop);
    };
  }, []);
  useLayoutEffect(() => {
    const el = reading.current!;
    if (follow.current) el.scrollTop = el.scrollHeight;
  }, [t.messages, t.pending]);

  const send = () => {
    if (!t.busy && t.draft.trim()) {
      follow.current = true;
      void model.send(branch, compact);
    }
  };
  return <section className={compact ? "branch-card" : "branch-full"} aria-label="旁问对话">
    <header className={compact ? undefined : "reading-width"}>
      <div className="thread-heading">
        <div className="thread-title"><i role="img" className="thread-dot" data-status={status} aria-label={labels[status]}/>
          <strong title={branch.title}>{branch.title}</strong></div>
        <div className="thread-actions">
        {compact && <button className="icon-button" title="展开全页" onClick={() => model.navigate(id)}><Expand size={14}/><span className="sr-only">展开全页</span></button>}
        {status === "open" && <button className="primary resolve-pill" disabled={t.busy || !t.loaded}
          onClick={() => model.resolve(branch)}><Check size={14} aria-hidden="true"/>懂了，回主线</button>}
        </div>
      </div>
      <blockquote>{"text" in anchor ? anchor.text : <>
        {anchor.widget_title}
        <span className="snapshot-pills">{Object.entries(anchor.params_snapshot).map(([key,value]) =>
          <code key={key}>{key} = {String(value)}</code>)}</span>
      </>}</blockquote>
      {takeaway && <aside className="takeaway"><small>结论回流</small><p>{takeaway.one_line_summary}</p>
        <GapLink branch={branch} remediation={remediation}/></aside>}
    </header>
    <div className="branch-reading" ref={reading} onScroll={e => {
      const el = e.currentTarget;
      follow.current = el.scrollHeight - el.clientHeight - el.scrollTop < 16;
    }}>
      <div className={compact ? undefined : "reading-width"}>
        {t.messages.map(m => <article key={m.id} data-message-id={m.id}
          className={m.role === "user" ? "student" : "teacher"}>
          {m.content_md && <MarkdownMath content={m.content_md} messageId={m.id} blockId="body"
            isStreaming={m.status === "streaming"}/>}
          {m.blocks.map(b => b.type === "step_svg" && b.schema_version === 1 &&
            <StepSvgViewer key={b.block_id} messageId={m.id} blockId={b.block_id}
              payload={b.payload as unknown as StepSvgPayload}/>)}
        </article>)}
        {t.pending && <small>正在绘制分步图解…</small>}
        {t.busy && <div className="loading-line" role="progressbar" aria-label="旁问处理中"/>}
      </div>
    </div>
    {t.error && <div role="alert" className={compact ? "notice" : "notice reading-width"}>{t.error}
      {!t.loaded && <button className="link" onClick={() => model.retry(id)}>重新加载</button>}
    </div>}
    {status === "open" && <div className={compact ? undefined : "reading-width"}>
      <div className="editor">
        <textarea aria-label="旁问内容" rows={1} value={t.draft} placeholder="想追问什么？"
          onChange={e => model.edit(id, e.target.value)}
          onKeyDown={e => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
              e.preventDefault();
              send();
            }
          }}/>
        <button className="primary" aria-label="发送旁问" disabled={t.busy || !t.loaded || !t.draft.trim()}
          onClick={send}><ArrowUp size={16}/></button>
      </div>
    </div>}
  </section>;
}

export default function BranchRailCard({ model, children, remediation }: {
  model: Branches; children: ReactNode; remediation?: Remediation;
}) {
  const { showBranches, setShowBranches, branches, card, pageId } = model;
  const openCount = branches.filter(b => b.status === "open").length;
  const top = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (showBranches && card) top.current?.scrollIntoView?.({ block: "start" });
  }, [card, showBranches]);
  return <div ref={top}>
    <div className="branch-tabs">
      <button aria-pressed={!showBranches} onClick={() => { model.closeRail(); setShowBranches(false); }}>学习状态</button>
      <button aria-pressed={showBranches} onClick={() => setShowBranches(true)} aria-label={"旁问分支 (" + branches.length + ")，" + openCount + " 条未结案"}>
        <span className="sr-only">旁问分支 ({branches.length})</span><span aria-hidden="true">旁问分支</span>
        {openCount > 0 && <span className="open-count" aria-hidden="true">{openCount}</span>}</button>
    </div>
    {!showBranches ? children : <>
      {model.error && <p className="notice" role="alert">{model.error}</p>}
      {card && <BranchConversation key={card.id} model={model} branch={card} compact remediation={remediation}/>}
      {!branches.length && !model.error && <p className="text-sm text-(--ink-secondary)">划选讲解中的文字即可旁问。</p>}
      {branches.slice().reverse().map(b => b.id !== card?.id && <div key={b.id}>
        <button className="branch-row" disabled={pageId === b.id} onClick={() => model.openCard(b)}
          onMouseEnter={() => model.setHover(b.id)} onMouseLeave={() => model.setHover(undefined)}
          onFocus={() => model.setFocus(b.id)} onBlur={() => model.setFocus(undefined)}>
          <span className="spread"><i role="img" className="thread-dot" data-status={b.status} aria-label={labels[b.status]}/><span className="truncate">{b.title}</span>
            <small>{model.thread(b.id).loaded ? model.thread(b.id).messages.length : b.message_count} 条消息</small></span>
          {b.takeaway && <small className="truncate" title={b.takeaway.one_line_summary}>{b.takeaway.one_line_summary}</small>}
        </button>
        {pageId !== b.id && <GapLink branch={b} remediation={remediation}/>}
      </div>)}
    </>}
  </div>;
}
