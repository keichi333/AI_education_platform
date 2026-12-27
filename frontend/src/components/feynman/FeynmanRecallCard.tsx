import { BookOpen } from "lucide-react";
import type { Controller } from "../../lib/useStudio";
import type { QuizCardPublic } from "../../types/tutor";

export default function FeynmanRecallCard({ quiz, controller }: {
  quiz: QuizCardPublic; controller: Controller;
}) {
  return <section className="recall-card" aria-label="费曼复述">
    <h3>用自己的话讲一遍</h3>
    <p>想象你在给初学者讲解。先说明发生了什么，再讲清为什么。</p>
    {quiz.assistance_used
      ? <small role="status">已查看原讲解，本次复述将记为受助练习</small>
      : <button className="link" disabled={controller.busy} onClick={() => controller.peek(quiz)}>
        <BookOpen size={15}/>{controller.operation === "peek" ? "正在打开原讲解…" : "需要参考？查看原讲解"}
      </button>}
  </section>;
}
