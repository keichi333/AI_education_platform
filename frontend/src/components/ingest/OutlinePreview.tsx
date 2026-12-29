import { dagLayout } from "./dagLayout";
import RouteMap from "./RouteMap";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, ChevronDown, Target } from "lucide-react";
import { ApiError, commitCoursePath } from "../../lib/api";
import type { IngestResponse, KnowledgePoint, LearningModule, PreviewPathPublic } from "../../types/tutor";
import { InlineMath } from "../common/MarkdownMath";

const types = { memory: "记忆", concept: "概念", procedure: "步骤", design: "设计" };

type Props = {
  draft: PreviewPathPublic;
  goal: string;
  onGoal: (goal: string) => void;
  onBack: () => void;
  regenerate: () => Promise<void>;
  generating: boolean;
  generationError: string;
  onReady: (data: IngestResponse) => void;
};

function reorder(modules: LearningModule[]) {
  return modules.map((module, index) => ({ ...module, order: index + 1 }));
}

export default function OutlinePreview({ draft, goal, onGoal, onBack, regenerate, generating, generationError, onReady }: Props) {
  const [title, setTitle] = useState(draft.title);
  // Keep the source graph intact. Only project visible points when rendering or committing.
  const [source, setSource] = useState(draft.modules);
  const [history, setHistory] = useState<KnowledgePoint[]>([]);
  const [checked, setChecked] = useState<string[]>([]);
  const [outline, setOutline] = useState(false);
  const [collapsed, setCollapsed] = useState<string[]>([]);
  const [selection, setSelection] = useState("");
  const list = useRef<HTMLDivElement>(null);
  const before = useRef<Map<string, number> | null>(null);
  const [jump, setJump] = useState("");
  const hidden = useMemo(() => new Set(history.map(k => k.id)), [history]);
  const skipped = checked.filter(id => !hidden.has(id));
  const modules = useMemo(() => reorder(source.map(m => ({
    ...m, knowledge_points: m.knowledge_points.filter(k => !hidden.has(k.id)).map(k => ({
      ...k, prerequisite_ids: k.prerequisite_ids.filter(id => !hidden.has(id)),
    })),
  })).filter(m => m.knowledge_points.length)), [source, hidden]);
  const { rows, order } = useMemo(() => dagLayout(modules), [modules]);
  const focus = order.find(k => !skipped.includes(k.id));
  const selected = order.find(k => k.id === selection) ?? focus ?? order[0];
  const last = history.at(-1);
  const [saving, setSaving] = useState(false);
  const [expired, setExpired] = useState(false);
  const [error, setError] = useState("");
  const busy = saving || generating;
  const goalChanged = goal.trim() !== draft.learning_goal.trim();
  const points = modules.flatMap(m => m.knowledge_points);
  const names = new Map(points.map(k => [k.id, k.name.trim()]));
  const original = draft.modules.flatMap(m => m.knowledge_points);
  const removed = original.length - points.length;
  const renamed = original.filter(k => names.has(k.id) && names.get(k.id) !== k.name).length;
  const remaining = draft.modules.filter(m => modules.some(current => current.id === m.id));
  const moved = modules.some((m, i) => m.id !== remaining[i].id);
  const summary = [
    title.trim() !== draft.title && "已修改标题", moved && "已调整模块顺序",
    renamed > 0 && "已改名 " + renamed + " 个知识点",
    removed > 0 && "已移除 " + removed + " 个知识点",
    "已勾选 " + skipped.length + " 个跳过项",
  ].filter(Boolean).join(" · ");

  useLayoutEffect(() => {
    const previous = before.current;
    before.current = null;
    list.current?.querySelectorAll<HTMLElement>(".module").forEach(el => {
      const id = el.dataset.id!;
      if (id === jump) el.scrollIntoView?.({ block: "nearest" });
      const y = previous?.get(id);
      if (y != null && !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
        const offset = y - el.getBoundingClientRect().top;
        if (offset) el.animate?.([{ transform: `translateY(${offset}px)` }, { transform: "none" }],
          { duration: 250, easing: "cubic-bezier(0.22, 1, 0.36, 1)" });
      }
    });
    if (jump) setJump("");
  }, [modules, jump]);

  function move(index: number, by: number) {
    before.current = new Map();
    list.current?.querySelectorAll<HTMLElement>(".module").forEach(el =>
      before.current!.set(el.dataset.id!, el.getBoundingClientRect().top));
    const next = [...source];
    const a = next.findIndex(m => m.id === modules[index].id);
    const b = next.findIndex(m => m.id === modules[index + by].id);
    [next[a], next[b]] = [next[b], next[a]];
    setSource(next);
  }

  function editor(k: KnowledgePoint) {
    return <div className={"topic " + status(k)}>
      <div>
        <div className="line">
          <span className="kind">{types[k.type]}</span>
          <input type="text" aria-label="知识点名称" value={k.name} onChange={e => {
            const name = e.target.value;
            setSource(source.map(m => ({ ...m, knowledge_points: m.knowledge_points.map(item =>
              item.id === k.id ? { ...item, name } : item) })));
          }}/>
        </div>
        {k.prerequisite_ids.length > 0 && <small>先修 · <InlineMath>{k.prerequisite_ids.map(id => names.get(id)).join("、")}</InlineMath></small>}
      </div>
      <label><input type="checkbox" checked={skipped.includes(k.id)} onChange={e => {
        setSelection(k.id);
        setChecked(e.target.checked ? [...checked, k.id] : checked.filter(id => id !== k.id));
      }}/>已掌握，跳过</label>
      <button className="remove" disabled={points.length === 1} onClick={() => setHistory([...history, k])}>移除</button>
    </div>;
  }

  function status(k: KnowledgePoint) {
    return skipped.includes(k.id) ? "done" : k.id === focus?.id ? "current" : "";
  }

  async function confirm() {
    if (busy || !goal.trim()) return;
    setError("");
    // The commit contract binds the goal to the draft; only a new preview can change it.
    if (goalChanged || expired) return regenerate();
    if (!title.trim() || points.some(k => !k.name.trim())) {
      setError("请填写课程标题和每个知识点的名称。");
      return;
    }
    setSaving(true);
    try {
      const data = await commitCoursePath({
        draft_id: draft.draft_id, title: title.trim(), pre_mastered_kp_ids: skipped,
        modules: modules.map(m => ({ ...m, knowledge_points: m.knowledge_points.map(k => ({
          ...k, name: k.name.trim(),
        })) })),
      });
      onReady(data);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        setExpired(true);
        setError("草稿已过期，请重新生成学习路径。");
      } else if (e instanceof ApiError && e.status === 422) {
        setError("大纲校验未通过，请检查模块顺序和先修关系。" + (typeof e.detail === "string" ? e.detail : ""));
      } else {
        setError("未能创建课程，请稍后重试。");
      }
      setSaving(false);
    }
  }

  return <div className="creation">
    <header className="bar">
      <button className="link" disabled={busy} onClick={onBack}><ArrowLeft/>返回修改教材</button>
      <h1>学习路径预览</h1>
    </header>
    <main>
      <fieldset className="body map-layout" disabled={busy}>
        <div ref={list}>
          <div className="route-head">
            <div>
              <input className="docTitle" aria-label="课程标题" value={title} onChange={e => setTitle(e.target.value)}/>
              <div className="subgoal"><Target size="1.1em"/>
                <input aria-label="学习目标" placeholder="学习目标" value={goal} onChange={e => onGoal(e.target.value)}/>
              </div>
            </div>
            <div className="tabs">
              <button aria-pressed={!outline} onClick={() => setOutline(false)}>路线图</button>
              <button aria-pressed={outline} onClick={() => setOutline(true)}>大纲</button>
            </div>
          </div>
          {!outline ? <div className="map-board">
            <RouteMap rows={rows} selected={selected?.id} focus={focus?.id} skipped={skipped} select={setSelection}/>
            {selected && editor(selected)}
          </div> : modules.map((m, index) => {
            const folded = collapsed.includes(m.id);
            return <section className="module" key={m.id} data-id={m.id} aria-label={m.name}>
              <div className="pair">
                <button className="modName" aria-expanded={!folded} onClick={() =>
                  setCollapsed(folded ? collapsed.filter(id => id !== m.id) : [...collapsed, m.id])}>
                  <span className="num">{String(m.order).padStart(2, "0")}</span>
                  <InlineMath>{m.name}</InlineMath><ChevronDown/>
                </button>
                <div className="mini">
                  <button className="minor" disabled={!index} onClick={() => move(index,-1)}><ArrowUp/><span className="sr-only">上移</span></button>
                  <button className="minor" disabled={index === modules.length-1} onClick={() => move(index,1)}><ArrowDown/><span className="sr-only">下移</span></button>
                </div>
              </div>
              <div className="fold" aria-hidden={folded} inert={folded}>
                <div>
                  <p className="objective"><InlineMath>{m.objective}</InlineMath></p>
                  <ul>{m.knowledge_points.map(k => <li key={k.id}>{editor(k)}</li>)}</ul>
                </div>
              </div>
            </section>;
          })}
        </div>
        <aside className="summary paper">
          <div className="pair"><h2>起点预览</h2>
            <strong className="mono">{Math.round(skipped.length * 100 / points.length)}%</strong>
          </div>
          <div className="rail" aria-hidden="true" style={{ columnGap: `min(.2rem, ${25 / order.length}%)` }}>{order.map(k => <i key={k.id} className={status(k)}/>)}</div>
          <p className="muted">已掌握 <span className="mono">{skipped.length} / {points.length}</span></p>
          <div className="focus" aria-live="polite">
            <span className="muted">首学焦点</span>
            <strong><InlineMath>{focus ? focus.name : "全部已掌握"}</InlineMath></strong>
          </div>
          <nav className="road" aria-label="模块导航">{modules.map(m => {
            const count = m.knowledge_points.filter(k => skipped.includes(k.id)).length;
            return <button key={m.id} aria-current={m.knowledge_points.some(k => k.id === focus?.id) ? "step" : undefined}
              onClick={() => {
                setOutline(true);
                setCollapsed(collapsed.filter(id => id !== m.id));
                setJump(m.id);
              }}>
              <i className={count === m.knowledge_points.length ? "dot online" : "dot"}/>
              <InlineMath>{m.name}</InlineMath><span className="mono">{count}/{m.knowledge_points.length}</span>
            </button>;
          })}</nav>
          <div className="note" aria-live="polite">
            {last && <div className="pair">
              <span>已移除 <InlineMath>{last.name}</InlineMath></span>
              <button className="link" onClick={() => {
                setHistory(history.slice(0,-1));
                setSelection(last.id);
              }}>撤销</button>
            </div>}
            <p>{summary}</p>
            {(goalChanged || expired) && <p>重新生成将替换当前大纲及修订。</p>}
            {(error || ((goalChanged || expired) && generationError)) && <p role="alert">{error || generationError}</p>}
          </div>
          <button className="cta" disabled={busy || !goal.trim()} onClick={confirm}>
            {generating ? "正在生成…" : saving ? "正在创建课程…" :
              goalChanged || expired ? "重新生成学习路径" : "确认并开始学习"}<ArrowRight/>
          </button>
        </aside>
      </fieldset>
    </main>
  </div>;
}
