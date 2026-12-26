// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Page from "../../app/page";
import * as api from "../../lib/api";
import { streamTutorTurn } from "../../lib/sse";
import type { Studio } from "../../lib/useStudio";
import type { KPStatePublic, QuizCardPublic, QuizResult } from "../../types/tutor";

vi.mock("../../lib/api");
vi.mock("../../lib/sse");
const quiz: QuizCardPublic = {
  quiz_id: "q", kp_id: "a", message_id: "msg", assessment_kind: "application",
  question_type: "short_answer", prompt_md: "测试题干", options: [], status: "awaiting_input",
  assistance_used: false, hint_text: null, user_answer: null, verdict: null, error_type: null,
  feedback_md: null, explanation: null,
};
const state: KPStatePublic = {
  kp_id: "a", learning_stage: "covered", annotation: "in_progress", state_version: 1,
  mastery_score: 0, qualitative_verified: false, confidence: "low", independent_attempts: 0,
  independent_successes: 0, independent_application_successes: 0, assisted_attempts: 0,
  consecutive_failures: 0, turns_spent: 1, deferred: false, active_misconceptions: [],
};
const timestamps = { created_at: "", updated_at: "" };
function fixture(): Studio {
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

let data: Studio;
beforeEach(() => {
  vi.resetAllMocks();
  vi.stubGlobal("matchMedia", vi.fn(() => Object.assign(new EventTarget(), {matches:true})));
  history.replaceState(null,"","/?path=p");
  data = fixture();
  vi.mocked(api.getHealth).mockResolvedValue({status:"ok",model:"test",db_version:1,llm_configured:true});
  vi.mocked(api.getPath).mockResolvedValue(data);
  vi.mocked(api.getSessionMessages).mockResolvedValue(data);
});
afterEach(() => { cleanup(); history.replaceState(null,"","/"); });

it("restores the unfinished card once and distinguishes coverage from mastery", async () => {
  const {container} = render(<Page/>);
  await screen.findByText("测试题干");
  expect(api.getSessionMessages).toHaveBeenCalledWith("s");
  expect(container.querySelectorAll('[data-message-id="msg"][data-block-id="q"]')).toHaveLength(1);
  expect(await screen.findByRole("img",{name:"学习中"})).toBeTruthy();
  expect(screen.getByRole("img",{name:"已掌握"})).toBeTruthy();
  expect(screen.getAllByText("已学覆盖")).toHaveLength(2);
  expect(streamTutorTurn).not.toHaveBeenCalled();
});

it("requests a server hint, locks a double submission, then continues without a user bubble", async () => {
  vi.mocked(api.requestQuizHint).mockResolvedValue({quiz_id:"q", assistance_used:true,hint_text:"服务端提示"});
  let finish!: (result: QuizResult) => void;
  vi.mocked(api.submitQuiz).mockReturnValue(new Promise(resolve => {finish = resolve;}));
  const {container} = render(<Page/>);
  fireEvent.click(await screen.findByText("需要提示"));
  await screen.findByText("服务端提示");
  expect(screen.getByText(/本次记为受助练习/)).toBeTruthy();
  expect(api.requestQuizHint).toHaveBeenCalledWith("q");
  fireEvent.change(screen.getByLabelText("你的答案"),{target:{value:"回答"}});
  const button = screen.getByText("提交作答");
  fireEvent.click(button);
  fireEvent.click(button);
  expect(api.submitQuiz).toHaveBeenCalledTimes(1);
  expect(api.submitQuiz).toHaveBeenCalledWith("q",{answer:"回答",request_id:expect.any(String)});
  const graded: QuizCardPublic = {...quiz,status:"graded",verdict:"correct",feedback_md:"返回反馈",
    explanation:"返回解析", assistance_used:true,user_answer:"回答"};
  data.active_quiz = null;
  data.messages[0].blocks[0].payload = {...graded};
  data.session.interaction_state = "idle";
  data.kp_states[0] = {...state,learning_stage:"practiced_assisted"};
  finish({quiz:graded,kp_state:data.kp_states[0],path_progress_pct:50,course_completed:false,all_remaining_deferred:false});
  await screen.findByText("返回解析");
  expect(screen.getByText("返回反馈")).toBeTruthy();
  fireEvent.click(screen.getByText("继续下一步教学"));
  await waitFor(() => expect(streamTutorTurn).toHaveBeenCalledWith("s",expect.objectContaining({intent:"continue"}),expect.anything()));
  expect(container.querySelector("article.student")).toBeNull();
});

it.each([true,false])("keeps deferred and completed outcomes distinct (completed %s)", async completed => {
  data.course_completed = completed;
  data.all_remaining_deferred = !completed;
  data.active_quiz = null;
  data.messages = [];
  render(<Page/>);
  await screen.findByText(completed ? "课程已完成" : /均已暂缓/);
  expect(screen.queryByText(completed ? /均已暂缓/ : "课程已完成")).toBeNull();
});

it("starts a sample with the selected profile, ignores late turns, and resyncs on EOF", async () => {
  history.replaceState(null,"","/");
  vi.mocked(api.listCourses).mockResolvedValue([]);
  vi.mocked(api.getSamples).mockResolvedValue([{sample_id:"sample",title:"示例一",description:"",
    filename:"a.md",recommended_goal:"目标"}]);
  vi.mocked(api.ingestCourse).mockResolvedValue(data);
  let end!: () => void;
  vi.mocked(streamTutorTurn).mockImplementation(async (_,request,{onEvent}) => {
    await onEvent({event:"turn_started",data:{turn_id:"t",message_id:"m",request_id:request.request_id,kp_id:"a"}});
    for (const [turn_id,delta] of [["old","迟到正文"],["t","当前正文"]]) {
      await onEvent({event:"token",data:{turn_id,message_id:"m",seq:1,delta}});
    }
    await new Promise<void>(resolve => {end=resolve;});
  });
  const {container} = render(<Page/>);
  fireEvent.click(await screen.findByText("基础扎实"));
  fireEvent.change(screen.getByLabelText("前置背景"),{target:{value:"背景"}});
  fireEvent.click(await screen.findByText("示例一"));
  await screen.findByText("当前正文");
  expect(api.ingestCourse).toHaveBeenCalledWith(expect.objectContaining({
    learner_level:"advanced",prior_knowledge:"背景",sample_id:"sample",learning_goal:"目标",
  }));
  expect(streamTutorTurn).toHaveBeenCalledWith("s",expect.objectContaining({intent:"start"}),expect.anything());
  expect(screen.queryByText("迟到正文")).toBeNull();
  expect(container.querySelector("article.student")).toBeNull();
  end();
  await screen.findByText("重新同步");
  await screen.findByText("测试题干");
  expect(api.getSessionMessages).toHaveBeenCalledWith("s");
});

it("retains pasted material, level and goal when the backend rejects an import", async () => {
  history.replaceState(null, "", "/");
  vi.mocked(api.listCourses).mockResolvedValue([]);
  vi.mocked(api.getSamples).mockResolvedValue([]);
  vi.mocked(api.ingestCourse).mockRejectedValue(new Error("拆解未通过校验"));
  render(<Page/>);
  fireEvent.click(await screen.findByText("粘贴文本"));
  const source = screen.getByLabelText<HTMLTextAreaElement>("教材原文");
  const goal = screen.getByLabelText<HTMLInputElement>("学习目标");
  fireEvent.change(source, {target:{value:"原文"}});
  fireEvent.change(goal, {target:{value:"目标"}});
  fireEvent.click(screen.getByText("有一定基础"));
  fireEvent.click(screen.getByText("生成学习路径"));
  await screen.findByText("拆解未通过校验");
  expect(source.value).toBe("原文");
  expect(goal.value).toBe("目标");
  expect(api.ingestCourse).toHaveBeenCalledWith(expect.objectContaining({
    raw_text:"原文",learning_goal:"目标",learner_level:"intermediate",
  }));
});

it("defers and restores a node using only the server selection", async () => {
  data.active_quiz = null;
  data.messages = [];
  data.session.interaction_state = "idle";
  vi.mocked(api.selectKp).mockImplementation(async (_, {action}) => {
    const deferred = action === "defer";
    const id = deferred ? null : "a";
    return {
      path_id:"p", current_kp_id:id, active_kp_id:id, path_progress_pct:50,
      all_remaining_deferred:deferred, course_completed:false, session:{...data.session,active_kp_id:id},
      kp_states:[{...state,deferred,annotation:deferred ? "deferred" : "in_progress"},data.kp_states[1]],
    };
  });
  render(<Page/>);
  fireEvent.click(await screen.findByText("暂缓跳过"));
  await screen.findByText(/均已暂缓/);
  fireEvent.click(screen.getByText("节点a"));
  await screen.findByText("暂缓跳过");
  expect(api.selectKp).toHaveBeenLastCalledWith("p",{kp_id:"a",action:"undefer"});
  expect(screen.queryByText(/均已暂缓/)).toBeNull();
});
