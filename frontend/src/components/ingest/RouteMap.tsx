import { useId, useLayoutEffect, useRef, useState } from "react";
import { Check } from "lucide-react";
import type { KnowledgePoint } from "../../types/tutor";
import { InlineMath } from "../common/MarkdownMath";

type Edge = { from: string; to: string; d: string };
const colors = ["var(--border-strong)", "var(--accent-primary)", "var(--status-mastered)"];

export default function RouteMap({ rows, selected, focus, skipped, select }: {
  rows: KnowledgePoint[][];
  selected: string;
  focus?: string;
  skipped: string[];
  select: (id: string) => void;
}) {
  const board = useRef<HTMLDivElement>(null);
  const prefix = useId();
  const [edges, setEdges] = useState<Edge[]>([]);
  useLayoutEffect(() => {
    const root = board.current!;
    const buttons = Array.from(root.querySelectorAll("button"));
    function measure() {
      const bounds = root.getBoundingClientRect();
      const boxes = new Map(buttons.map(button => {
        const rect = button.getBoundingClientRect();
        return [button.dataset.id, { x: rect.left - bounds.left + rect.width / 2,
          top: rect.top - bounds.top, bottom: rect.bottom - bounds.top }];
      }));
      const paths: Edge[] = [];
      const lanes = [0, 0];
      rows.forEach((row, index) => row.forEach(point => {
        const to = point.id;
        const target = boxes.get(to)!;
        for (const from of point.prerequisite_ids) {
          const source = boxes.get(from);
          if (!source) continue;
          const { x, bottom: y } = source;
          const { x: end, top } = target;
          const mid = (top + y) / 2;
          // Route long edges outside intermediate rows instead of through nodes.
          const direct = rows[index-1]?.some(p => p.id === from);
          const right = x + end > bounds.width;
          const inset = direct ? 0 : 5 + lanes[Number(right)]++ % 4 * 4;
          const side = right ? bounds.width - inset : inset;
          const d = direct
            ? `M${x} ${y} C${x} ${mid} ${end} ${mid} ${end} ${top-3}`
            : `M${x} ${y} C${x} ${y+18} ${side} ${y+8} ${side} ${y+24}
               V${top-24} C${side} ${top-8} ${end} ${top-18} ${end} ${top-3}`;
          paths.push({ from, to, d });
        }
      }));
      setEdges(paths);
    }
    measure();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", measure);
      return () => window.removeEventListener("resize", measure);
    }
    const observer = new ResizeObserver(measure);
    observer.observe(root);
    buttons.forEach(button => observer.observe(button));
    return () => observer.disconnect();
  }, [rows]);
  return <div className="map-scroll">
    <div className="network" data-dense={rows.length >= 6} ref={board}>
      <svg aria-hidden="true" width="100%" height="100%">
        <defs>{colors.map((color, i) => <marker key={color} id={prefix+i} markerWidth="6" markerHeight="6"
          refX="5" refY="3" orient="auto"><path d="M0 0L6 3L0 6Z" fill={color}/></marker>)}</defs>
        {edges.map(({ from, to, d }, i) => {
          const color = skipped.includes(from) ? 2 : selected === from || selected === to ? 1 : 0;
          return <path key={i} d={d} stroke={colors[color]} strokeWidth="1.5" fill="none" markerEnd={`url(#${prefix+color})`}/>;
        })}
      </svg>
      {rows.map((row,i) => <div className="map-row" key={i}>
        {row.map(k => <button key={k.id} data-id={k.id} title={k.name}
          aria-current={focus === k.id ? "step" : undefined}
          aria-description={skipped.includes(k.id) ? "已掌握" : focus === k.id ? "首学焦点" : "待学习"}
          aria-pressed={selected === k.id}
          className={"vertex " + (skipped.includes(k.id) ? "done" : focus === k.id ? "now" : "")}
          onClick={() => select(k.id)}>
          {skipped.includes(k.id) && <Check/>}<span><InlineMath>{k.name}</InlineMath></span>
        </button>)}
      </div>)}
    </div>
  </div>;
}
