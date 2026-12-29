import { useState } from "react";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp } from "lucide-react";
import { ApiError, commitCoursePath } from "../../lib/api";
import type { IngestResponse, LearningModule, PreviewPathPublic } from "../../types/tutor";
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
  const [modules, setModules] = useState(draft.modules);
  const [skipped, setSkipped] = useState<string[]>([]);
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

  function move(index: number, by: number) {
    const next = [...modules];
    const [moving] = next.splice(index, 1);
    next.splice(index + by, 0, moving);
    setModules(reorder(next));
  }

  function remove(id: string) {
    if (points.length <= 1) return;
    const next = modules.map(m => ({
      ...m,
      knowledge_points: m.knowledge_points.filter(k => k.id !== id).map(k => ({
        ...k, prerequisite_ids: k.prerequisite_ids.filter(key => key !== id),
      })),
    }));
    setModules(reorder(next.filter(m => m.knowledge_points.length)));
    setSkipped(skipped.filter(key => key !== id));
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

  return <main className="outline-preview">
    <button className="link" disabled={busy} onClick={onBack}><ArrowLeft/>返回修改教材</button>
    <h2>学习路径预览</h2>
    <fieldset disabled={busy}>
      <label>课程标题<input autoFocus className="field" value={title} onChange={e => setTitle(e.target.value)}/></label>
      <label>学习目标<textarea className="field" rows={2} value={goal} onChange={e => onGoal(e.target.value)}/></label>
      {modules.map((m, index) => <section className="outline-module" key={m.id} aria-label={m.name}>
        <div className="spread">
          <h3>{m.order}. <InlineMath>{m.name}</InlineMath></h3>
          <div className="outline-moves">
            <button className="link" disabled={!index} onClick={() => move(index, -1)}><ArrowUp/>上移</button>
            <button className="link" disabled={index === modules.length - 1} onClick={() => move(index, 1)}><ArrowDown/>下移</button>
          </div>
        </div>
        <p><InlineMath>{m.objective}</InlineMath></p>
        <ul>{m.knowledge_points.map(k => <li key={k.id}>
          <div className="outline-point">
            <span>{types[k.type]}</span>
            <input aria-label="知识点名称" value={k.name} onChange={e => {
              const name = e.target.value;
              setModules(modules.map(item => item.id !== m.id ? item : { ...item,
                knowledge_points: item.knowledge_points.map(p => p.id === k.id ? { ...p, name } : p),
              }));
            }}/>
            {k.prerequisite_ids.length > 0 && <small>先修 · {k.prerequisite_ids.map(id => names.get(id)).join("、")}</small>}
          </div>
          <label><input type="checkbox" checked={skipped.includes(k.id)} onChange={e =>
            setSkipped(e.target.checked ? [...skipped, k.id] : skipped.filter(id => id !== k.id))}/>已掌握，跳过</label>
          <button className="link" disabled={points.length === 1} onClick={() => remove(k.id)}>移除</button>
        </li>)}</ul>
      </section>)}
    </fieldset>
    <footer>
      <div aria-live="polite">
        <p>{summary}</p>
        {(goalChanged || expired) && <p>重新生成将替换当前大纲及修订。</p>}
        {(error || ((goalChanged || expired) && generationError)) && <p role="alert">{error || generationError}</p>}
      </div>
      <button className="primary" disabled={busy || !goal.trim()} onClick={confirm}>
        {generating ? "正在生成…" : saving ? "正在创建课程…" :
          goalChanged || expired ? "重新生成学习路径" : "确认并开始学习"}<ArrowRight/>
      </button>
    </footer>
  </main>;
}
