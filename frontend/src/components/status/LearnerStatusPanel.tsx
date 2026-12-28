import { InlineMath } from "../common/MarkdownMath";
import type { Controller, Studio } from "../../lib/useStudio";
import { context, actions, stages, difficulty } from "../common/learning";
import { levels } from "../ingest/CourseIngestView";
import { NodeMark } from "../mastery-path/MasteryPathSidebar";

type Props = Pick<Controller, "select" | "busy" | "reviewQueue" | "reviewError" | "savingReview" | "setReviewTarget">
  & { data: Studio; children?: React.ReactNode };

const reviewDate = new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "long", day: "numeric" });

export default function LearnerStatusPanel({ data, select, busy, children, reviewQueue, reviewError,
  savingReview, setReviewTarget }: Props) {
  const { point, state } = context(data);
  const retention = state?.retention;
  const target = reviewQueue?.desired_retention ?? retention?.desired_retention;
  const points = data.mastery_path.modules.flatMap(m => m.knowledge_points);
  const decisions = data.messages.flatMap(m => m.decision ? [m.decision] : []).slice(-4).reverse();
  const gaps = state?.active_misconceptions.filter(item => !item.resolved) ?? [];
  return <div className="status-panel">
    <p className="mt-3">{levels[data.session.learner_level]}</p>
    {point && state && <>
      <section>
        <h3>{point.name}</h3>
        <dl>
          <dt>学习阶段</dt><dd>{stages[state.learning_stage]}</dd>
          <dt>量化掌握度</dt><dd className="font-mono">{Number((state.mastery_score * 100).toFixed(2))}%</dd>
          <dt>质性检验</dt><dd>{state.qualitative_verified ? "已通过" : "待验证"}</dd>
          <dt>独立应用成功</dt><dd>{state.independent_application_successes} 次</dd>
        </dl>
        <p><InlineMath>{point.mastery_criteria}</InlineMath></p>
      </section>
    </>}
    {target != null && <section className="review-settings">
      {retention && <dl>
        <dt>记忆保持率</dt><dd className="font-mono">{Math.round(retention.retrievability * 100)}%</dd>
        <dt>下次复习</dt><dd>{retention.is_due ? "现已到期" : retention.next_review_at
          ? <time dateTime={retention.next_review_at}>{reviewDate.format(new Date(retention.next_review_at))}</time>
          : "尚未安排"}</dd>
        <dt>已复习次数</dt><dd>{retention.review_count} 次</dd>
      </dl>}
      <div className="review-target">
        <span>目标保持率</span>
        <div className="segments" role="group" aria-label="目标保持率" aria-busy={savingReview}>
          {[0.85, 0.90, 0.95].map(value => <button key={value} aria-pressed={target === value}
            disabled={savingReview || target === value} onClick={() => setReviewTarget(value)}>
            {Math.round(value * 100)}%
          </button>)}
        </div>
      </div>
      {reviewError && <small role="status">{reviewError}</small>}
    </section>}
    {point && state && <>
      {point.prerequisite_ids.length > 0 && <section><h3>前置知识</h3>
        {point.prerequisite_ids.map(id => {
          const s = data.kp_states.find(k => k.kp_id === id);
          return s && <button className="link" key={id} disabled={busy}
            onClick={() => select(id, s.deferred ? "undefer" : "focus")}>
            <NodeMark state={s}/>{points.find(p => p.id === id)?.name}
          </button>;
        })}
      </section>}
      {gaps.length > 0 && <section><h3>需要留意</h3>
        {gaps.map(g => <p key={g.id} className="gap-note">{g.description}</p>)}
      </section>}
    </>}
    {decisions.length > 0 && <section><h3>最近教学决策</h3>
      <ol>{decisions.map(d => <li key={d.turn_id}>
        {actions[d.action]} <small>{difficulty[d.target_difficulty]}</small>
      </li>)}</ol>
    </section>}
    {children}
  </div>;
}
