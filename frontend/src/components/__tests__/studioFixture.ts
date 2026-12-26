import type { Studio } from "../../lib/useStudio";
import type { KPStatePublic, QuizCardPublic } from "../../types/tutor";

export const quiz: QuizCardPublic = {
  quiz_id: "q", kp_id: "a", message_id: "msg", assessment_kind: "application",
  question_type: "short_answer", prompt_md: "测试题干", options: [], status: "awaiting_input",
  assistance_used: false, hint_text: null, user_answer: null, verdict: null, error_type: null,
  feedback_md: null, explanation: null,
};
export const state: KPStatePublic = {
  kp_id: "a", learning_stage: "covered", annotation: "in_progress", state_version: 1,
  mastery_score: 0, qualitative_verified: false, confidence: "low", independent_attempts: 0,
  independent_successes: 0, independent_application_successes: 0, assisted_attempts: 0,
  consecutive_failures: 0, turns_spent: 1, deferred: false, active_misconceptions: [],
};
const timestamps = { created_at: "", updated_at: "" };
export function fixture(): Studio {
  return {
    course: { ...timestamps, id:"c", title:"测试课程", learning_goal:"目标", source_filename:"f",
      source_format:"text", chunk_count:1, status:"ready", error_message:null },
    mastery_path: { ...timestamps, id:"p", course_id:"c", title:"路径", revision:1, current_kp_id:"a",
      modules:[{id:"m",name:"单元",order:1,objective:"",knowledge_points:["a","b"].map(id => ({
        id, name:"节点"+id, type:"concept", summary:"", mastery_criteria:"", prerequisite_ids:[], source_chunk_ids:["f"],
      }))}] },
    session: { ...timestamps,id:"s",path_id:"p",mode:"study",interaction_state:"awaiting_quiz",
      learner_level:"beginner",active_kp_id:"a" },
    kp_states:[state,{...state,kp_id:"b",annotation:"mastered",learning_stage:"mastered"}],
    path_progress_pct:50, course_completed:false, all_remaining_deferred:false,
    messages:[{id:"msg", turn_id:"turn",thread_id:"main",seq_no:1,role:"assistant",kp_id:"a",
      status:"completed",content_md:"",decision:null,created_at:"",
      blocks:[{block_id:"q", type:"quiz_card",schema_version:1,payload:{...quiz}}]}],
    active_quiz:quiz,
  };
}
