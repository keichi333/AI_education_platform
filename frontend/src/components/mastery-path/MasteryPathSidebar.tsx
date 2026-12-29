import { Plus, RotateCcw } from "lucide-react";
import { context, stages } from "../common/learning";
import type { Controller, Studio } from "../../lib/useStudio";
import type { KPStatePublic } from "../../types/tutor";

const markers = {
  mastered: ["✓", "已掌握"], in_progress: ["◐", "学习中"],
  recommended_prereq: ["↺", "建议先补前置"], ready: ["○", "待学习"],
  blocked_by_prereq: ["⊘", "需先学习前置"], deferred: ["—", "已暂缓，点击恢复"],
};

export function NodeMark({ state }: { state: KPStatePublic }) {
  const [icon, label] = markers[state.annotation];
  return <span className={`node-mark ${state.annotation}`} role="img"
    title={label} aria-label={label}>{icon}</span>;
}

type Props = Pick<Controller, "select" | "busy" | "reviewQueue"> & { data: Studio; home: () => void };

export default function MasteryPathSidebar({ data, select, busy, home, reviewQueue }: Props) {
  const { module, point } = context(data);
  const reviewLocked = busy || !!data.active_quiz || data.session.interaction_state.startsWith("awaiting_");
  const stack = data.session.remediation_stack ?? [];
  const labels = new Map(stack.map(f => [f.origin_kp_id, "待回弹"]));
  const target = stack.at(-1)?.prereq_kp_id;
  if (target) labels.set(target, "补学中");
  const states = new Map(data.kp_states.map(s => [s.kp_id, s]));
  return <>
    <h2>学习路径</h2>
    <section className="course-overview">
      <h3 className="course-name">{data.course.title}</h3>
      <div className="spread text-sm">总体掌握 <strong className="font-mono">{data.path_progress_pct}%</strong></div>
      <progress max={100} value={data.path_progress_pct} aria-label="总体掌握" />
      {reviewQueue && reviewQueue.due_count > 0 && <details className="review-queue">
        <summary>到期复习（{reviewQueue.due_count}）</summary>
        <nav aria-label="到期复习">
          {reviewQueue.items.filter(item => item.is_due).map(item => <button key={item.kp_id} disabled={reviewLocked}
            onClick={() => select(item.kp_id, "focus")}>
            <span>{item.kp_name}</span>
            <span className="font-mono" title="记忆保持率">{Math.round(item.retrievability * 100)}%</span>
            <small>{item.reason.replace(/，当前记忆保持率\s*\d+%/, "")}</small>
          </button>)}
        </nav>
      </details>}
      {data.course_completed && <p className="mastered text-sm">已完成课程</p>}
    </section>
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
            {(labels.has(k.id) || s.retention?.is_due) && <span className="path-notes">
              {labels.has(k.id) && <small>{labels.get(k.id)}</small>}
              {s.retention?.is_due && <small>待复习</small>}
            </span>}
          </button>;
        })}
      </details>)}
    </nav>
    <button className="link" onClick={home}><Plus size={16}/>导入新教材</button>
  </>;
}
