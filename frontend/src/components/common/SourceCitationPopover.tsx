import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { FileText, X } from "lucide-react";
import { getCourseChunks } from "../../lib/api";
import type { CourseChunkPublic } from "../../types/tutor";
import MarkdownMath from "./MarkdownMath";

type Props = { courseId: string; chunkIds: string[]; label?: string };
const cache = new Map<string, Promise<CourseChunkPublic[]>>();

function load(courseId: string, ids: string[]) {
  const key = JSON.stringify([courseId, ids]);
  const hit = cache.get(key);
  if (hit) return hit;
  // Share in-flight requests too. Each endpoint call accepts at most ten unique ids.
  const request = (async () => {
    const chunks: CourseChunkPublic[] = [];
    for (let i = 0; i < ids.length; i += 10) {
      const result = await getCourseChunks(courseId, ids.slice(i, i + 10));
      chunks.push(...result.chunks);
    }
    return chunks;
  })();
  if (cache.size >= 64) cache.delete(cache.keys().next().value!);
  cache.set(key, request);
  request.catch(() => { if (cache.get(key) === request) cache.delete(key); });
  return request;
}

export default function SourceCitationPopover({ courseId, chunkIds, label = "原文" }: Props) {
  const ids = [...new Set(chunkIds)];
  return <Citation key={JSON.stringify([courseId, ids])} courseId={courseId} chunkIds={ids} label={label}/>;
}

function Citation({ courseId, chunkIds: ids, label }: Props) {
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();
  const [open, setOpen] = useState(false);
  const [chunks, setChunks] = useState<CourseChunkPublic[]>();
  const [failed, setFailed] = useState(false);
  const generation = useRef(0);

  function show() {
    const current = ++generation.current;
    setOpen(true);
    setChunks(undefined);
    setFailed(false);
    load(courseId, ids).then(
      result => { if (current === generation.current) setChunks(result); },
      () => { if (current === generation.current) setFailed(true); },
    );
  }

  function close() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  useEffect(() => {
    if (!open) return;
    function outside(event: Event) {
      const node = event.target as Node;
      if (!trigger.current?.contains(node) && !panel.current?.contains(node)) setOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") close();
    }
    window.addEventListener("keydown", escape);
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("click", outside, true);
    document.addEventListener("focusin", outside);
    return () => {
      window.removeEventListener("keydown", escape);
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("click", outside, true);
      document.removeEventListener("focusin", outside);
    };
  }, [open]);

  useLayoutEffect(() => {
    if (!open) return;
    const box = panel.current!;
    const button = trigger.current!;
    function position() {
      const anchor = button.getBoundingClientRect();
      const { width, height } = box.getBoundingClientRect();
      const top = anchor.bottom + 8 + height <= window.innerHeight - 16
        ? anchor.bottom + 8 : anchor.top - height - 8;
      box.style.top = Math.max(16, Math.min(top, window.innerHeight - height - 16)) + "px";
      box.style.left = Math.max(16, Math.min(anchor.left, window.innerWidth - width - 16)) + "px";
    }
    position();
    box.focus({ preventScroll: true });
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(position);
    observer?.observe(box);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
    };
  }, [open]);

  return <>
    <button type="button" ref={trigger} className="citation-trigger" aria-haspopup="dialog"
      aria-expanded={open} aria-controls={open ? id : undefined} onClick={open ? close : show}>
      <FileText aria-hidden="true"/>{label}{ids.length > 1 && " · " + ids.length}
    </button>
    {open && createPortal(<div ref={panel} id={id} className="citation-panel" role="dialog"
      aria-label="教材原文" tabIndex={-1}>
      <header className="spread"><h3>教材原文</h3>
        <button className="icon-button" aria-label="关闭原文" onClick={close}><X/></button>
      </header>
      {failed ? <div role="alert">原文加载失败 <button className="link" onClick={show}>重试</button></div>
        : !chunks ? <p role="status">正在加载原文…</p> : <>
          {chunks.map(chunk => <section key={chunk.chunk_id}>
            <small>{chunk.page_or_section}</small>
            <h4>{chunk.heading}</h4>
            <MarkdownMath content={chunk.text}/>
          </section>)}
          {chunks.length < ids.length && <small>{chunks.length ? "部分原文未找到" : "未找到原文"}</small>}
        </>}
    </div>, document.body)}
  </>;
}
