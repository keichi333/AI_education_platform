"use client";

import { InlineMath } from "../common/MarkdownMath";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type { StepSvgPayload } from "../../types/tutor";
import { sanitizeAndScopeSvg } from "./svgSanitize";

type Props = { payload: StepSvgPayload; messageId: string; blockId: string };

export default function StepSvgViewer({ payload, messageId, blockId }: Props) {
  const [step, setStep] = useState(1);
  const [expanded, setExpanded] = useState(false);
  const picture = useRef<HTMLDivElement>(null);
  const markup = useMemo(() => ({ __html: sanitizeAndScopeSvg(payload.svg, blockId) }), [payload.svg, blockId]);
  const count = payload.steps.length;
  const current = Math.min(step, count);

  useLayoutEffect(() => {
    const el = picture.current;
    function reveal(event: Event) {
      if ((event.target as Element).closest(".st-off")) setExpanded(true);
    }
    el?.addEventListener("branch-return", reveal);
    return () => el?.removeEventListener("branch-return", reveal);
  }, [markup]);

  useLayoutEffect(() => {
    picture.current?.querySelectorAll("[data-step],[data-say]").forEach(node => {
      const range = /^\s*(\d+)\s*(?:-\s*(\d+))?\s*$/.exec(node.getAttribute("data-step") ?? "");
      const say = Number(node.getAttribute("data-say"));
      const outside = range && (current < +range[1] || (range[2] && current > +range[2]));
      node.classList.toggle("st-off", !expanded && (!!outside || current < say));
      node.classList.toggle("st-said", !expanded && say > 0 && current > say);
    });
    // At full column width the space reserved for later steps can fill a laptop screen.
    // Measure only painted steps, keeping the original scale, coordinates and text nodes.
    const host = picture.current;
    const svg = host?.querySelector("svg");
    if (!host || !svg?.getBBox || expanded || !svg.querySelector(".st-off")) return;
    const box = svg.viewBox.baseVal;
    if (!box.height || !svg.getClientRects().length || svg.querySelector('[y$="%"],[height$="%"]')) return;
    const original = box.height;
    host.classList.add("measuring");
    try {
      const bounds = svg.getBBox();
      const bottom = bounds.y + bounds.height - box.y + 24;
      if (bounds.height > 0 && bottom > 0 && bottom < original) box.height = bottom;
    } finally {
      host.classList.remove("measuring");
    }
    return () => { box.height = original; };
  }, [markup, current, expanded]);

  if (!markup.__html || !count) return <p className="visual-note">图解暂时无法显示。</p>;
  function go(next: number) {
    setExpanded(false);
    setStep(next);
  }

  return <section className="visual-card">
    <div className="visual-heading">
      <h3><InlineMath>{payload.title}</InlineMath></h3>
      <div className="step-nav">
        <button className="icon-button" aria-label="上一步" disabled={current === 1}
          onClick={() => go(current - 1)}><ChevronLeft size={17}/></button>
        <span className="font-mono">{current} / {count}</span>
        <button className="icon-button" aria-label="下一步" disabled={current === count}
          onClick={() => go(current + 1)}><ChevronRight size={17}/></button>
        <button className="link" aria-pressed={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? "分步查看" : "全部展开"}
        </button>
      </div>
    </div>
    <div className="step-picture" ref={picture} data-message-id={messageId} data-block-id={blockId}
      role="group" aria-label={payload.alt} dangerouslySetInnerHTML={markup}/>
    <div className="step-caption">
      <div className="step-dots">
        {payload.steps.map(item => <button key={item.step} title={item.say}
          aria-label={`第 ${item.step} 步`} aria-current={!expanded && current === item.step ? "step" : undefined}
          onClick={() => go(item.step)}/>)}
      </div>
      <span aria-live="polite">{expanded ? payload.alt : payload.steps[current - 1].say}</span>
    </div>
  </section>;
}
