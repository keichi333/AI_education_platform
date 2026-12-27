import { Plus, RotateCcw } from "lucide-react";
import { context, stages } from "../common/learning";
import type { Controller, Studio } from "../../lib/useStudio";
import type { KPStatePublic } from "../../types/tutor";

const markers = {
  mastered: ["●", "已掌握"], in_progress: ["◐", "学习中"],
  recommended_prereq: ["↺", "建议先补前置"], ready: ["○", "待学习"],
  blocked_by_prereq: ["⊘", "需先学习前置"], deferred: ["—", "已暂缓，点击恢复"],
};

export function NodeMark({ state }: { state: KPStatePublic }) {
  const [icon, label] = markers[state.annotation];
  return <span className={`node-mark ${state.annotation}`} role="img"
    title={label} aria-label={label}>{icon}</span>;
}

type Props = { data: Studio; select: Controller["select"]; busy: boolean; home: () => void };

export default function MasteryPathSidebar({ data, select, busy, home }: Props) {
  const { module, point } = context(data);
  const stack = data.session.remediation_stack ?? [];
  const labels = new Map(stack.map(f => [f.origin_kp_id, "待回弹"]));
  const target = stack.at(-1)?.prereq_kp_id;
  if (target) labels.set(target, "补学中");
  const states = new Map(data.kp_states.map(s => [s.kp_id, s]));
  return <>
    <h2>学习路径</h2>
    <h3 className="course-name">{data.course.title}</h3>
    <div className="spread text-sm">总体掌握 <strong className="font-mono">{data.path_progress_pct}%</strong></div>
    <progress max={100} value={data.path_progress_pct} aria-label="总体掌握" />
    {data.course_completed && <p className="mastered text-sm">已完成课程</p>}
    <nav className="path-list" aria-label="知识点">
      {data.mastery_path.modules.map(m => <details key={m.id}
        open={m.id === module?.id || !module || m.knowledge_points.some(k => labels.has(k.id))}>
        <summary><span className="font-mono">{String(m.order).padStart(2,"0")}</span>{m.name}</summary>
        {m.knowledge_points.map(k => {
          const s = states.get(k.id);
          if (!s) return null;
          return <button key={k.id} disabled={busy} aria-current={point?.id === k.id ? "step" : undefined}
            title={s.deferred ? "恢复学习" : stages[s.learning_stage]}
            onClick={() => select(k.id, s.deferred ? "undefer" : "focus")}>
            <NodeMark state={s}/><span className="path-name">{k.name}</span>{s.deferred && <RotateCcw size={13}/>}
            {labels.has(k.id) && <small className="remediation-label">{labels.get(k.id)}</small>}
          </button>;
        })}
      </details>)}
    </nav>
    <button className="link" onClick={home}><Plus size={16}/>导入新教材</button>
  </>;
}
