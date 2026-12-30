import type { QuizCardPublic } from "../types/tutor";

export function quizHints(quiz: QuizCardPublic) {
  const max = quiz.max_hints ?? 3;
  const hints = !quiz.assistance_used ? [] : quiz.hints_given?.length
    ? quiz.hints_given : quiz.hint_text ? [quiz.hint_text] : [];
  return { hints, max, next: Math.min(max, hints.length + 1) };
}
