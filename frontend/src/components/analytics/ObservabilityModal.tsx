"use client";

import { memo, useRef, useState } from "react";
import { ChartNoAxesColumn, Download, RefreshCw, X } from "lucide-react";
import { downloadSessionExport, getSessionAnalytics } from "../../lib/api";
import type { LearnerDiagnosticsPublic, SessionAnalyticsPublic, TurnAuditPublic } from "../../types/tutor";
import { actions, difficulty, errorLabels, percent, signedTheta } from "../common/learning";
import { levels } from "../ingest/CourseIngestView";

const sources = { llm_planner: "模型规划", guardrail_fastpath: "教学护栏",
  user_intent_fastpath: "学生意图", fallback: "安全降级" };
const intents: Record<TurnAuditPublic["student_intent"], string> = {
  ask_explain: "主动追问", request_visual: "请求图解", request_widget: "探索实验",
  request_practice: "主动练习", request_retell: "主动复述", ready_to_advance: "准备进阶",
  off_topic: "偏题引导", seek_answer: "索要答案", continue_lesson: "继续学习", unknown: "未识别",
};
const columns = ["序号","知识点","线程","教学动作","规划来源","语义意图","视觉模式","目标难度","首字延迟","总耗时","调用 / 重试"];
const visuals = { none: "文本", step_svg: "分步图解", interactive_widget: "交互实验" };
const ms = (n: number | null) => n == null ? "—" : n + " ms";

function Bar({ value, secondary = false }: { value: number | null; secondary?: boolean }) {
  return <div className={secondary ? "obs-bar secondary" : "obs-bar"}>
    <span><i style={{ width: percent(value ?? 0) }}/></span>{value == null ? "—" : percent(value)}
  </div>;
}

function Distribution({ title, counts, labels }: {
  title: string; counts: Record<string, number>; labels: Record<string, string>;
}) {
  const rows = Object.entries(counts).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  const total = rows.reduce((sum, [, n]) => sum + n, 0);
  return <section>
    <h3>{title}</h3>
    {rows.map(([key, count]) => <div className="obs-category" key={key}>
      <span title={key}>{labels[key] ?? key}</span><Bar value={count / total}/><strong>{count}</strong>
    </div>)}
    {!total && <small>尚无记录</small>}
  </section>;
}

function Profile({ profile }: { profile: LearnerDiagnosticsPublic }) {
  const changes = profile.level_transitions.slice(-3).reverse();
  return <section className="obs-plots obs-profile" aria-label="动态学生画像">
    <div>
      <h3>动态学生画像</h3>
      <dl className="profile-details">
        <dt>初始 → 当前</dt><dd>{levels[profile.declared_level]} → {levels[profile.effective_level]}</dd>
        <dt>能力估计 θ</dt><dd>{signedTheta(profile.ability_theta)}</dd>
        <dt>脚手架依赖度</dt><dd>{percent(profile.scaffold_dependency)}</dd>
        {profile.metacognitive_calibration != null && <>
          <dt>元认知校准度</dt><dd>{percent(profile.metacognitive_calibration)}</dd>
        </>}
      </dl>
      {changes.length > 0 && <details>
        <summary>最近层次调整</summary>
        <ol>{changes.map(change => <li key={change.changed_at}>
          <time dateTime={change.changed_at}>{change.changed_at.slice(0, 10)}</time>
          <span>{levels[change.from_level]} → {levels[change.to_level]}</span>
          <span>θ {signedTheta(change.theta)}</span>
          <small>{change.reason}</small>
        </li>)}</ol>
      </details>}
    </div>
    <Distribution title="错因分布" counts={profile.error_distribution} labels={errorLabels}/>
  </section>;
}

const Report = memo(function Report({ data }: { data: SessionAnalyticsPublic }) {
  const { summary: s, distributions: d, kp_snapshots, turn_timeline } = data;
  const metrics = [
    ["总轮次", s.total_turns, "已完成 " + s.completed_turns],
    ["首字延迟中位数", ms(s.median_first_token_ms), "耗时中位数 " + ms(s.median_duration_ms)],
    ["独立验证通过率", s.independent_attempts ? percent(s.independent_success_rate) : "—",
      "独立 " + s.independent_attempts + " · 受助 " + s.assisted_attempts],
    ["旁问分支", s.branch_count, "已回流 " + s.resolved_branch_count],
    ["前置补学", s.remediation_push_count, "已退栈 " + s.remediation_pop_count],
    ["到期复习", s.due_review_count, "共 " + kp_snapshots.length + " 个知识点"],
  ] as const;
  const threads = new Map<string, number>();
  for (const t of turn_timeline) {
    if (t.thread_id !== "main" && !threads.has(t.thread_id)) threads.set(t.thread_id, threads.size + 1);
  }
  const intentPlot = <Distribution title="学生语义意图" counts={d.student_intents} labels={intents}/>;
  // Balance the two columns when a short course has fewer points than decision categories.
  const shortPath = kp_snapshots.length <= 4;
  return <>
    <dl className="obs-metrics">{metrics.map(([label, value, detail]) =>
      <div key={label}><dt>{label}</dt><dd>{value}</dd><dd><small>{detail}</small></dd></div>)}</dl>
    {data.learner_diagnostics && <Profile profile={data.learner_diagnostics}/>}
    <div className="obs-plots">
      <div>
        <section className="obs-points">
          <h3>知识点表现</h3>
          <div className="obs-key"><span>掌握度</span><span>记忆保持率</span></div>
          {kp_snapshots.map(k => <div className="obs-point" key={k.kp_id}>
            <div>{k.name}{k.is_due && <small>待复习</small>}
              {k.bkt_p_mastery != null && <span className="obs-bkt">BKT 估计 {percent(k.bkt_p_mastery)}</span>}
            </div>
            <div><Bar value={k.mastery_score}/><Bar value={k.retrievability} secondary/></div>
          </div>)}
          {!kp_snapshots.length && <small>尚无知识点记录</small>}
        </section>
        {shortPath && intentPlot}
      </div>
      <div>
        <Distribution title="规划来源" counts={d.decision_sources} labels={sources}/>
        <Distribution title="教学动作" counts={d.actions} labels={actions}/>
        {!shortPath && intentPlot}
      </div>
    </div>
    <section className="obs-audit">
      <h3>逐轮决策审计</h3>
      {turn_timeline.length ? <table aria-label="逐轮决策审计">
        <thead><tr>{columns.map(label => <th className="audit-sticky" scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{turn_timeline.map(t => {
          const cells = [t.seq, t.kp_name ?? "—", t.thread_id === "main" ? "主线" : "旁问 " + threads.get(t.thread_id),
            t.action ? actions[t.action] : "—", t.decision_source ? sources[t.decision_source] : "—",
            intents[t.student_intent], t.visual_mode ? visuals[t.visual_mode] : "—",
            t.target_difficulty ? difficulty[t.target_difficulty] : "—", ms(t.first_token_ms),
            ms(t.total_duration_ms), t.llm_call_count + " / " + t.retry_count];
          return <tr key={t.turn_id}>{cells.map((value, i) =>
            <td key={columns[i]} data-label={columns[i]} title={i === 2 ? t.thread_id : undefined}>{value}</td>)}</tr>;
        })}</tbody>
      </table> : <p>尚无教学轮次，开始学习后可在这里查看决策记录。</p>}
    </section>
  </>;
});

export default function ObservabilityModal({ sessionId }: { sessionId: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<SessionAnalyticsPublic>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);

  async function run(format?: "json" | "csv") {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      if (format) await downloadSessionExport(sessionId, format);
      else setData(await getSessionAnalytics(sessionId));
    } catch {
      setError(format ? "导出 " + format.toUpperCase() + " 失败，请稍后重试。" : "未能加载教学观测，请刷新重试。");
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  return <>
    <button className="link" aria-haspopup="dialog" onClick={() => {
      dialog.current?.showModal();
      dialog.current?.querySelector(".obs-body")?.scrollTo?.(0, 0);
      void run();
    }}><ChartNoAxesColumn className="hidden sm:block"/>教学观测</button>
    <dialog className="observatory" aria-label="教学观测" ref={dialog}
      onClick={e => { if (e.target === e.currentTarget) e.currentTarget.close(); }}>
      <div className="obs-sheet">
        <header>
          <h2>教学观测</h2>
          <span title={data?.course_title}>{data?.course_title}</span>
          <button className="link" disabled={busy} onClick={() => run()}><RefreshCw/>刷新</button>
          {(["json","csv"] as const).map(format => <button className="link" key={format}
            disabled={busy} onClick={() => run(format)}><Download/>导出 {format.toUpperCase()}</button>)}
          <button className="icon-button" aria-label="关闭教学观测" onClick={() => dialog.current?.close()}><X/></button>
        </header>
        {error && <p role="alert">{error}</p>}
        <div className="obs-body" aria-busy={busy}>
          {data ? <Report data={data}/> : busy && <p role="status">正在加载教学观测…</p>}
        </div>
      </div>
    </dialog>
  </>;
}
