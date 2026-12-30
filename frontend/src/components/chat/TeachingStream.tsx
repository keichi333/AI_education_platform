import { Fragment, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowUp, BookOpen, ChevronsRight, CornerUpLeft, GraduationCap } from "lucide-react";
import FeynmanRecallCard from "../feynman/FeynmanRecallCard";
import FeynmanDiffView from "../feynman/FeynmanDiffView";
import SourceCitationPopover from "../common/SourceCitationPopover";
import FeynmanPersonaCard from "../feynman/FeynmanPersonaCard";
import type { FeynmanPersonaPayload, FeynmanDiffPayload, InteractiveWidgetPayload, PublicDecisionSummary, QuizCardPublic, StepSvgPayload, WidgetAnchor } from "../../types/tutor";
import StepSvgViewer from "../visuals/StepSvgViewer";
import SandboxWidgetViewer from "../visuals/SandboxWidgetViewer";
import type { Controller, Studio } from "../../lib/useStudio";
import { actions, context, difficulty, stages } from "../common/learning";
import MarkdownMath from "../common/MarkdownMath";
import QuizCard from "./QuizCard";

const shortcuts = [
  ["换个例子讲", "EXPLAIN_CONCEPT"], ["我来复述试试", "FEYNMAN_RETELL"], ["出题检验一下", "POP_QUIZ"],
] as const;

function Decision({ value: d }: { value: PublicDecisionSummary }) {
  const source = { llm_planner: "模型规划", guardrail_fastpath: "教学护栏",
    user_intent_fastpath: "学生意图", fallback: "安全降级" };
  return <details className="decision">
    <summary>决策依据</summary>
    <div className="decision-grid">
    <p>决策来源 · {source[d.decision_source]}　引导强度 · {{low:"低",medium:"中",high:"高"}[d.scaffolding_level]}</p>
    <p>目标难度 · {difficulty[d.target_difficulty]}</p>
    <p>可选动作 · {d.allowed_actions.map(a => actions[a]).join("、")}</p>
    <p className="decision-reason">{d.rationale}</p></div>
  </details>;
}

function RemediationTrail({ data, controller }: { data: Studio; controller: Controller }) {
  const stack = data.session.remediation_stack;
  if (!stack?.length) return null;
  const names = new Map(data.mastery_path.modules.flatMap(m => m.knowledge_points).map(k => [k.id, k.name]));
  return <section className="remediation-trail reading-width" aria-label="补学回溯">
    <ol aria-live="polite">
      <li>主线「{names.get(stack[0].origin_kp_id) ?? stack[0].origin_kp_id}」</li>
      {stack.map((frame, index) => <li key={frame.prereq_kp_id} title={frame.trigger_detail}>
        <span aria-hidden="true">›</span>
        {index === stack.length - 1 ? "正在补" : "补学"}「{names.get(frame.prereq_kp_id) ?? frame.prereq_kp_id}」
      </li>)}
    </ol>
    <button className="link" disabled={!controller.canRemediate} onClick={() => controller.popRemediation("cancel")}>
      <CornerUpLeft size={15}/>返回原知识点
    </button>
  </section>;
}

function Composer({ controller }: { controller: Controller }) {
  const [text, setText] = useState("");
  const { busy, send, data } = controller;
  const pending = data?.session.interaction_state.startsWith("awaiting_");
  function submit() {
    if (busy || !text.trim()) return;
    void send({ intent: "message", content: text.trim() });
    setText("");
  }
  return <div className="composer reading-width">
    {!pending && <div className="shortcuts">{shortcuts.map(([content, action_hint]) =>
      <button key={action_hint} disabled={busy} onClick={() => send({intent:"message", content, action_hint})}>
        {content}
      </button>)}</div>}
    <div className="editor">
      <textarea rows={1} aria-label="发消息" placeholder={data?.session.interaction_state === "awaiting_quiz"
        ? "对题意有疑问？在这里提问…" : "写下想法或问题…"}
        value={text} onChange={e => setText(e.target.value)}
        onKeyDown={e => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
            e.preventDefault();
            submit();
          }
        }} />
      <button className="primary" disabled={busy || !text.trim()} aria-label="发送" onClick={submit}>
        <ArrowUp size={18}/>
      </button>
    </div>
  </div>;
}

const loadingLabels = {
  step_svg: "正在绘制分步图解…",
  interactive_widget: "正在构建交互实验…",
  feynman_persona: "正在邀请初学同伴提问…",
  feynman_diff: "正在绘制对照图解…",
};

export default function TeachingStream({ data, controller, onOpenBranchFromWidget }: {
  data: Studio;
  controller: Controller;
  onOpenBranchFromWidget?: (anchor: WidgetAnchor) => void;
}) {
  const { pendingBlock } = controller;
  const { send, select, busy, error, operation, sync, selection } = controller;
  const { module, point, state } = context(data);
  const { messages, active_quiz, course_completed, all_remaining_deferred } = data;
  const stream = useRef<HTMLDivElement>(null);
  const paper = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const previousTop = useRef(0);
  const last = messages.at(-1);
  const recall = data.session.interaction_state === "awaiting_retell" && active_quiz?.assessment_kind === "feynman"
    ? active_quiz : null;
  const promptIndex = recall ? messages.findIndex(m => m.id === recall.message_id) : -1;
  const waiting = data.session.interaction_state.startsWith("awaiting_") && !!active_quiz;
  const waitingAt = waiting ? messages.findIndex(m => m.id === active_quiz.message_id) : -1;
  const masked = (index: number) => !!recall && !recall.assistance_used && index >= 0 &&
    messages[index].role === "assistant" && messages[index].kp_id === recall.kp_id &&
    (promptIndex < 0 || index < promptIndex);
  const cards = messages.flatMap(m => m.blocks.filter(b => b.type === "quiz_card"));
  const standalone = active_quiz && data.session.interaction_state === "awaiting_quiz" &&
    !cards.some(b => b.payload.quiz_id === active_quiz.quiz_id);
  const canContinue = !course_completed && !all_remaining_deferred && !active_quiz &&
    data.session.interaction_state === "idle";
  const latestQuiz = cards.at(-1);
  const continueInCard = latestQuiz?.payload.status === "graded" &&
    latestQuiz.payload.kp_id === point?.id && last?.blocks.includes(latestQuiz);

  useLayoutEffect(() => {
    const el = stream.current!;
    el.scrollTop = el.scrollHeight;
    previousTop.current = el.scrollTop;
    let frame = 0;
    const follow = () => {
      frame = 0;
      if (!following.current) return;
      const distance = el.scrollHeight - el.clientHeight - el.scrollTop;
      if (distance <= 1) return;
      if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
        el.scrollTop = el.scrollHeight;
      } else {
        el.scrollTop += Math.ceil(distance * .32);
        frame = requestAnimationFrame(follow);
      }
    };
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => { if (!frame) follow(); });
    observer.observe(paper.current!);
    observer.observe(el);
    return () => { observer.disconnect(); cancelAnimationFrame(frame); };
  }, []);

  useLayoutEffect(() => {
    const el = stream.current!;
    const stop = () => { following.current = false; };
    el.addEventListener("branch-return", stop);
    return () => el.removeEventListener("branch-return", stop);
  }, []);

  useEffect(() => {
    if (["turn", "grade", "hint"].includes(operation ?? "") && stream.current) {
      following.current = true;
      stream.current.scrollTop = stream.current.scrollHeight;
    }
  }, [operation]);

  const wasMasked = useRef<string | null>(null);
  useLayoutEffect(() => {
    if (recall?.assistance_used && wasMasked.current === recall.quiz_id) {
      const source = Array.from(stream.current!.querySelectorAll<HTMLElement>("article"))
        .slice(0, promptIndex < 0 ? messages.length : promptIndex)
        .findLast(el => el.dataset.kp === recall.kp_id && el.classList.contains("teacher"));
      if (source) {
        following.current = false;
        source.scrollIntoView?.({ block: "start" });
      }
    }
    wasMasked.current = recall && !recall.assistance_used ? recall.quiz_id : null;
  }, [recall, promptIndex, messages.length]);

  useLayoutEffect(() => {
    if (!selection) return;
    const el = stream.current!;
    const target = Array.from(el.querySelectorAll<HTMLElement>("article[data-kp]"))
      .findLast(node => node.dataset.kp === selection.id);
    following.current = !target;
    el.scrollTop = target ? target.offsetTop : el.scrollHeight;
    previousTop.current = el.scrollTop;
  }, [selection]);

  return <div className="lesson">
    {point && state && <div className="context reading-width">
      <div className="min-w-0"><small>{module?.name}</small><h2>{point.name}</h2></div>
      <span>{stages[state.learning_stage]}</span>
      {!!point.source_chunk_ids?.length && !(recall && !recall.assistance_used) &&
        data.session.interaction_state !== "awaiting_quiz" &&
        <SourceCitationPopover courseId={data.course.id} chunkIds={point.source_chunk_ids} label="教材原文"/>}
      {!course_completed && !state.deferred && state.annotation !== "mastered" &&
        <button className="link" disabled={busy || !!active_quiz} onClick={() => select(point.id,"defer")}>
          暂缓跳过 <ChevronsRight size={15}/>
        </button>}
    </div>}
    <RemediationTrail data={data} controller={controller}/>
    <div ref={stream} className="reading" onScroll={e => {
      const el = e.currentTarget;
      if (el.scrollTop < previousTop.current) following.current = false;
      if (el.scrollHeight - el.scrollTop - el.clientHeight < 4) following.current = true;
      previousTop.current = el.scrollTop;
    }}>
      <div className="reading-width" ref={paper}>
        {messages.map((m, index) => {
          const teacher = m.role === "assistant";
          const action = m.decision?.action;
          const clarification = teacher && ((waitingAt >= 0 && index > waitingAt && m.kp_id === active_quiz?.kp_id) ||
            /插播|澄清|题意答疑/.test(m.decision?.rationale ?? ""));
          const label = clarification ? "插播澄清" : action ?
            (action === "POP_QUIZ" ? "随堂检验" : action === "REMEDIATE_PREREQ" ? "前置补学" : actions[action])
            : "导师回应";
          return <Fragment key={m.id}>
          {recall && masked(index) && !masked(index - 1) && <div className="recall-placeholder" role="status">
            <BookOpen aria-hidden="true" size={17}/>
            <span>费曼回忆模式 · 已暂时收起本知识点先前讲解，请先尝试用自己的话复述</span>
            <button disabled={busy} onClick={() => controller.peek(recall)}>查看原讲解（计为受助）</button>
          </div>}
          <article hidden={masked(index)} data-kp={m.kp_id} data-message-id={m.id}
            data-action={teacher ? action : undefined} data-clarification={clarification || undefined}
            className={m.role === "user" ? "student" : teacher ? "teacher" : "system-note"}>
          {teacher && <header className="turn-header">
            <div className="turn-role"><span className="mentor-icon" aria-label="AI 导师"><GraduationCap size={16}/></span>
            <span className="action-pill">{label}</span></div>
            {m.status === "completed" && !masked(index) && !!m.source_chunk_ids?.length &&
              (action === "EXPLAIN_CONCEPT" || action === "REMEDIATE_PREREQ") &&
              !m.blocks.some(b => b.type === "quiz_card" || b.type === "feynman_persona") &&
              <SourceCitationPopover courseId={data.course.id} chunkIds={m.source_chunk_ids}/>}
            {m.decision && <Decision value={m.decision}/>}
          </header>}
          {m.content_md && <MarkdownMath content={m.content_md} isStreaming={m.status === "streaming"}
            messageId={m.id} blockId="body" />}
          {m.blocks.map(b => {
            if (b.schema_version !== 1) return null;
            if (b.type === "feynman_persona") {
              return <FeynmanPersonaCard key={b.block_id} messageId={m.id} blockId={b.block_id}
                payload={b.payload as unknown as FeynmanPersonaPayload}/>;
            }
            if (b.type === "feynman_diff") {
              return <FeynmanDiffView key={b.block_id} messageId={m.id} blockId={b.block_id}
                payload={b.payload as unknown as FeynmanDiffPayload}/>;
            }
            if (b.type === "step_svg") {
              return <StepSvgViewer key={b.block_id} messageId={m.id} blockId={b.block_id}
                payload={b.payload as unknown as StepSvgPayload}/>;
            }
            if (b.type === "interactive_widget") {
              return <SandboxWidgetViewer key={b.block_id} messageId={m.id} blockId={b.block_id}
                payload={b.payload as unknown as InteractiveWidgetPayload}
                kpId={m.kp_id} sessionId={data.session.id} threadId={m.thread_id}
                onOpenBranchFromWidget={m.role === "assistant" && m.status === "completed" && m.kp_id
                  ? onOpenBranchFromWidget : undefined}/>;
            }
            if (b.type !== "quiz_card") return null;
            if (b.payload.assessment_kind === "feynman") return null;
            const quiz = active_quiz && b.payload.quiz_id === active_quiz.quiz_id
              ? active_quiz : b.payload as unknown as QuizCardPublic;
            return <QuizCard key={b.block_id} quiz={quiz} blockId={b.block_id} messageId={m.id}
              controller={controller} canContinue={!!(canContinue && continueInCard && b === latestQuiz)}/>;
          })}
          {pendingBlock?.message_id === m.id && pendingBlock.turn_id === m.turn_id &&
            <div className="visual-note" role="status">
              {loadingLabels[pendingBlock.block_type]}<div className="loading-line"/>
            </div>}
          {["aborted","failed"].includes(m.status) && <small>本轮未完成</small>}
        </article></Fragment>;
        })}
        {recall && <FeynmanRecallCard quiz={recall} controller={controller}/>}
        {standalone && <QuizCard key={active_quiz.quiz_id} quiz={active_quiz} blockId={active_quiz.quiz_id}
          messageId={active_quiz.message_id ?? active_quiz.quiz_id} controller={controller} canContinue={false}/>}
        {busy && !pendingBlock && !error && operation !== "select" && <div className="loading-line" role="progressbar" aria-label="处理中" />}
        {course_completed ? <section className="outcome">
          <h2>课程已完成</h2><p>已掌握全部 {data.kp_states.length} 个知识点。选择路径中的任一节点即可回顾。</p>
        </section> : all_remaining_deferred ? <section className="outcome">
          当前剩余知识点均已暂缓，点击左侧任一暂缓节点即可恢复学习。
        </section> : canContinue && !continueInCard && !busy &&
          <button className="link" onClick={() => send({intent: messages.length ? "continue" : "start"})}>
            {messages.length ? "继续下一步教学" : "开始学习"}
          </button>}
      </div>
    </div>
    {error && <div className="spread notice reading-width" role="alert">{error}
      <button className="link" disabled={!!operation} onClick={sync}>重新同步</button>
    </div>}
    {active_quiz && active_quiz.kp_id !== point?.id ?
      <button className="link reading-width my-4" disabled={busy} onClick={() => select(active_quiz.kp_id, "focus")}>
        返回未完成的互动
      </button> : !all_remaining_deferred && <Composer controller={controller}/>}
  </div>;
}
