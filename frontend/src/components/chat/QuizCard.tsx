import { useRef, useState } from "react";
import { ArrowRight, CheckCircle2, CircleDot, CircleX, Lightbulb } from "lucide-react";
import type { CriterionResult, QuizCardPublic, QuizSubmission } from "../../types/tutor";
import { quizHints } from "../../lib/quizHints";
import type { Controller } from "../../lib/useStudio";
import MarkdownMath, { InlineMath } from "../common/MarkdownMath";

type Props = {
  quiz: QuizCardPublic;
  messageId: string;
  blockId: string;
  controller: Controller;
  canContinue: boolean;
};

const verdicts = { correct: "回答正确", partial: "部分正确", incorrect: "再想一想", ungraded: "未评分" };

const criterionStates = {
  met: { icon: CheckCircle2, label: "已达标" },
  partial: { icon: CircleDot, label: "部分达标" },
  missed: { icon: CircleX, label: "待补全" },
};

function RubricChecklist({ results }: { results: CriterionResult[] }) {
  const met = results.filter(item => item.status === "met").length;
  return <section className="rubric-checklist" aria-label="得分要点核对">
    <div className="spread">
      <h4>得分要点</h4>
      <span>已达标 {met} / {results.length}</span>
    </div>
    <ul>{results.map((item, index) => {
      const { icon: Icon, label } = criterionStates[item.status];
      return <li key={item.id} style={{ animationDelay: index * 45 + "ms" }} data-status={item.status}>
        <span className="rubric-status"><Icon aria-hidden="true"/>{label}</span>
        <div className="rubric-detail">
          <InlineMath>{item.description}</InlineMath>
          {item.note.trim() && <p className="rubric-note"><InlineMath>{item.note}</InlineMath></p>}
        </div>
      </li>;
    })}</ul>
  </section>;
}

export default function QuizCard({ quiz, messageId, blockId, controller, canContinue }: Props) {
  const [answer, setAnswer] = useState("");
  const pending = useRef<QuizSubmission | null>(null);
  const { grade, hint, busy, operation, send } = controller;
  const { hints, max, next } = quizHints(quiz);
  const exhausted = hints.length >= max;
  const graded = quiz.status === "graded";
  const awaiting = quiz.status === "awaiting_input";
  const math = (content: string, suffix: string) => <MarkdownMath content={content}
    messageId={messageId} blockId={`${blockId}:${suffix}`} />;

  function submit() {
    if (!answer.trim() || busy || !awaiting) return;
    if (pending.current?.answer !== answer.trim()) {
      pending.current = { request_id: crypto.randomUUID(), answer: answer.trim() };
    }
    void grade(quiz.quiz_id, pending.current);
  }

  return <section className="quiz" data-message-id={messageId} data-block-id={blockId}>
    <h3>随堂练习</h3>
    {math(quiz.prompt_md, "prompt")}
    {quiz.options.length > 0 ? <fieldset disabled={!awaiting || busy}>
      {quiz.options.map(o => <label key={o.key}>
        <input type="radio" name={quiz.quiz_id} checked={(graded ? quiz.user_answer : answer) === o.key}
          onChange={() => setAnswer(o.key)} /><strong>{o.key}</strong>{math(o.text, o.key)}
      </label>)}
    </fieldset> : awaiting ? <textarea className="field" aria-label="你的答案" placeholder="写下你的答案…"
      value={answer} onChange={e => setAnswer(e.target.value)} disabled={busy} /> :
      quiz.user_answer && <p className="student">{quiz.user_answer}</p>}
    {quiz.assistance_used && <div className="hint">
      <small>已使用提示，本次记为受助练习</small>
      <ol aria-live="polite">{hints.map((hintText, i) => <li key={i}>
        <strong><span className="font-mono">{String(i+1).padStart(2, "0")}</span> {["轻点拨", "核心线索", "分步拆解"][i]}</strong>
        {math(hintText, i === 0 ? "hint" : "hint-" + (i+1))}
      </li>)}</ol>
    </div>}
    {awaiting && <div className="spread">
      <button className="link" disabled={busy || operation === "hint" || exhausted} onClick={() => hint(quiz)}>
        <Lightbulb size={16}/>{operation === "hint" ? "获取提示中…" :
          `${exhausted ? "已展示全部提示" : hints.length ? "更进一步提示" : "需要提示"} (${next}/${max})`}
      </button>
      <button className="primary" disabled={busy || !answer.trim()} onClick={submit}>
        {operation === "grade" ? "判题中…" : "提交作答"}
      </button>
    </div>}
    {quiz.status === "grading" && <p>判题中…</p>}
    {quiz.status === "abandoned" && <p>已跳过</p>}
    {graded && <div className="feedback">
      {quiz.verdict && <h4 className={quiz.verdict}>{verdicts[quiz.verdict]}</h4>}
      {quiz.feedback_md && math(quiz.feedback_md, "feedback")}
      {quiz.criteria_results && quiz.criteria_results.length > 0 && <RubricChecklist results={quiz.criteria_results}/>}
      {quiz.explanation && <><h4>解析</h4>{math(quiz.explanation, "explanation")}</>}
      {canContinue && <button className="link" disabled={busy} onClick={() => send({ intent: "continue" })}>
        继续下一步教学 <ArrowRight size={16}/>
      </button>}
    </div>}
  </section>;
}
