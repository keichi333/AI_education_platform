import { InlineMath } from "../common/MarkdownMath";
import type { Controller, Studio } from "../../lib/useStudio";
import type { ReviewStrategyPreset } from "../../types/tutor";
import { context, actions, stages, difficulty, errorLabels, signedTheta, percent, thetaPosition } from "../common/learning";
import { levels } from "../ingest/CourseIngestView";
import { NodeMark } from "../mastery-path/MasteryPathSidebar";

type Props = Pick<Controller, "select" | "busy" | "reviewQueue" | "reviewError" | "savingReview" | "setReviewTarget" | "setReviewStrategy">
  & { data: Studio; children?: React.ReactNode };

const reviewDate = new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "long", day: "numeric" });
const fallbackStrategies: Pick<ReviewStrategyPreset, "id" | "name">[] = [
  { id: "daily_long_term", name: "日常长期" }, { id: "exam_sprint", name: "考前冲刺" },
  { id: "science_reasoning", name: "理科推理" }, { id: "memory_intensive", name: "记忆强化" },
];
const targets = [0.85, 0.90, 0.95];

// Normalized retention, not a prediction of elapsed review time.
// On this quadratic Bézier y = 4 + 24(1 - (1-t)²).
function RetentionCurve({ rate }: { rate: number }) {
  const r = Math.max(0, Math.min(rate, 1));
  const t = 1 - Math.sqrt(r);
  return <svg className="retention-curve" viewBox="0 0 100 32" aria-hidden="true">
    <path d="M4 4 Q24 28 96 28" fill="none" stroke="currentColor" strokeWidth="2"/>
    <circle cx={4 + 40*t + 52*t*t} cy={4 + 24*(1-r)} r="4" fill="currentColor"/>
  </svg>;
}

export default function LearnerStatusPanel({ data, select, busy, children, reviewQueue, reviewError,
  savingReview, setReviewTarget, setReviewStrategy }: Props) {
  const { point, state } = context(data);
  const { diagnostics, learner_level } = data.session;
  const declared = diagnostics?.declared_level ?? learner_level;
  const effective = diagnostics?.effective_level ?? data.session.effective_level ?? declared;
  const theta = diagnostics?.ability_theta ?? data.session.ability_theta;
  const strategies = reviewQueue?.available_strategies?.length ? reviewQueue.available_strategies : fallbackStrategies;
  const activeStrategy = reviewQueue?.strategy_id ?? "daily_long_term";
  const retention = state?.retention;
  const target = reviewQueue?.desired_retention ?? retention?.desired_retention;
  const points = data.mastery_path.modules.flatMap(m => m.knowledge_points);
  const decisions = data.messages.flatMap(m => m.decision ? [m.decision] : []).slice(-4).reverse();
  const gaps = state?.active_misconceptions.filter(item => !item.resolved) ?? [];
  return <div className="status-panel">
    <div className="spread">
      <p className="profile-level">{levels[declared]}{effective !== declared && " → " + levels[effective]}</p>
      {theta != null && <dl className="theta"><dt className="sr-only">能力估计 θ</dt><dd className="font-mono">{signedTheta(theta)}</dd></dl>}
    </div>
    {theta != null && <>
      <div className="spectrum" aria-hidden="true">
        <span>基础</span><span>进阶</span><span>精通</span>
        <i style={{ left: thetaPosition(theta) + "%" }}/>
      </div>
      {diagnostics && <dl className="profile-details">
        <dt>脚手架依赖度</dt><dd className="font-mono">{percent(diagnostics.scaffold_dependency)}</dd>
        {diagnostics.dominant_error_type && <>
          <dt>主要错因</dt><dd>{errorLabels[diagnostics.dominant_error_type]}</dd>
        </>}
        {diagnostics.metacognitive_calibration != null && <>
          <dt>元认知校准度</dt><dd className="font-mono">{percent(diagnostics.metacognitive_calibration)}</dd>
        </>}
      </dl>}
    </>}
    {point && state && <>
      <section>
        <h3><InlineMath>{point.name}</InlineMath></h3>
        <dl>
          <dt>学习阶段</dt><dd><span className="stage">{stages[state.learning_stage]}</span></dd>
          <dt>量化掌握度</dt><dd className="font-mono">{Number((state.mastery_score * 100).toFixed(2))}%</dd>
          {state.bkt_p_mastery != null && <>
            <dt>BKT 估计</dt><dd className="font-mono">{percent(state.bkt_p_mastery)}</dd>
          </>}
        </dl>
        <div className="meter"><i style={{ width: state.mastery_score * 100 + "%" }}/></div>
        <dl className="conditions">
          <dt><i data-lit={state.qualitative_verified}/>质性检验</dt><dd>{state.qualitative_verified ? "已通过" : "待验证"}</dd>
          <dt><i data-lit={state.independent_application_successes > 0}/>独立应用成功</dt><dd>{state.independent_application_successes} 次</dd>
        </dl>
        {point.mastery_criteria && <p className="criteria"><InlineMath>{point.mastery_criteria}</InlineMath></p>}
      </section>
    </>}
    {target != null && <section className="review-settings">
      {retention && <dl>
        <dt>记忆保持率</dt><dd className="font-mono retention"><RetentionCurve rate={retention.retrievability}/>{Math.round(retention.retrievability * 100)}%</dd>
        <dt>下次复习</dt><dd>{retention.is_due ? "现已到期" : retention.next_review_at
          ? <time dateTime={retention.next_review_at}>{reviewDate.format(new Date(retention.next_review_at))}</time>
          : "尚未安排"}</dd>
        <dt>已复习次数</dt><dd>{retention.review_count} 次</dd>
      </dl>}
      <div className="spread"><h3>复习策略</h3><small className="font-mono">FSRS-5</small></div>
      <div className="segments review-strategies" role="group" aria-label="复习策略" aria-busy={savingReview}>
        {strategies.map(({ id, name }) => <button key={id} aria-pressed={activeStrategy === id}
          disabled={savingReview || activeStrategy === id} onClick={() => setReviewStrategy(id)}>
          {name}
        </button>)}
      </div>
      <div className="review-target">
        <span>目标保持率{!targets.includes(target) && " " + percent(target)}</span>
        <div className="segments" role="group" aria-label="目标保持率" aria-busy={savingReview}>
          {targets.map(value => <button key={value} aria-pressed={target === value}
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
