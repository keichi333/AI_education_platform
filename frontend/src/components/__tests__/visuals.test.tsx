// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useStudio } from "../../lib/useStudio";
import { sendWidgetTelemetry } from "../../lib/api";
import type { IngestResponse, InteractiveWidgetPayload, StepSvgPayload } from "../../types/tutor";
import TeachingStream from "../chat/TeachingStream";
import StepSvgViewer from "../visuals/StepSvgViewer";
import SandboxWidgetViewer from "../visuals/SandboxWidgetViewer";
import { sanitizeAndScopeSvg } from "../visuals/svgSanitize";
import { buildFrameContent, FAILURE, RESIZE, standaloneHtml } from "../visuals/sandbox/frameContent";

const create = vi.hoisted(() => vi.fn());
vi.mock("@jetbrains/websandbox", () => ({ default: { create } }));
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

const diagram: StepSvgPayload = {
  title: "分步测试", alt: "图示", steps: [1,2,3].map(step => ({step, say: "步骤" + step})),
  svg: `<svg viewBox="0 0 680 200"><defs><marker id="tip"><path d="M0 0L3 3"/></marker></defs>
    <text data-say="1">标注</text><g data-step="2"><text data-say="3">文字</text></g>
    <path data-step="2-2" marker-end="url(#tip)" d="M1 1L2 2"/></svg>`,
};
const widget: InteractiveWidgetPayload = {
  title: "滑块", summary: "调节参数", css: "output{padding:2px}", initial_height: 200,
  html: '<input type="range"><output></output>', js_functions: "function init(){}", js_init: "init();",
};

it("removes active markup, external URLs and fake anchors, scopes local links and colors", () => {
  const raw = `<svg viewBox="0 0 680 80" onload="bad()" xmlns:xlink="http://www.w3.org/1999/xlink">
    <script>bad()</script><foreignObject><div>bad</div></foreignObject><style>bad</style>
    <a href="https://bad"><image/></a><animate attributeName="href"/>
    <g id="tip" data-message-id="fake" onclick="bad()"></g>
    <path stroke="url( 'https://bad' )" fill="#abc" marker-end="url('#tip')"/>
    <path style="fill:url(https://bad)" filter="URL(//bad)" />
    <use href="#tip"/><use xlink:href="#tip"/><use href="https://bad"/><use href="#other"/>
    <text fill="var(--accent-primary)" data-say="1">正文</text></svg>`;
  const result = sanitizeAndScopeSvg(raw, "one");
  expect(result).not.toMatch(/bad|onload|onclick|foreignobject|<script|<style|<image|<animate|<a\b|fake|#other/i);
  expect(result).toContain('id="svg-one-tip"');
  expect(result).toContain("url(#svg-one-tip)");
  expect(result).toContain('href="#svg-one-tip"');
  expect(result).toContain('xlink:href="#svg-one-tip"');
  expect(result).toContain('fill="#abc"');
  expect(result).toContain('fill="var(--accent-primary)"');
  expect(sanitizeAndScopeSvg(raw, "two")).toContain("url(#svg-two-tip)");
});

it("preserves the inline SVG, step ranges, annotations and selected step across a snapshot", () => {
  const view = (payload: StepSvgPayload) => <StepSvgViewer payload={payload} messageId="m" blockId="b"/>;
  const { container, rerender } = render(view(diagram));
  const svg = container.querySelector('[data-message-id="m"][data-block-id="b"] svg')!;
  const hidden = (selector: string) => svg.querySelector(selector)!.classList.contains("st-off");
  expect(hidden('[data-step="2"]')).toBe(true);
  fireEvent.click(screen.getByLabelText("下一步"));
  expect(hidden('[data-step="2-2"]')).toBe(false);
  expect(hidden('[data-say="3"]')).toBe(true);
  expect(svg.querySelector('[data-say="1"]')?.classList.contains("st-said")).toBe(true);
  rerender(view({...diagram, title: String.raw`示意图 \[x^2\]`}));
  expect(container.querySelector("h3 .katex")).toBeTruthy();
  expect(container.querySelector('[data-block-id="b"] svg')).toBe(svg);
  expect(screen.getByText("2 / 3")).toBeTruthy();
  fireEvent.click(screen.getByLabelText("第 3 步"));
  expect(hidden('[data-step="2-2"]')).toBe(true);
  expect(hidden('[data-step="2"]')).toBe(false);
  fireEvent.click(screen.getByText("全部展开"));
  expect(svg.querySelector(".st-off,.st-said")).toBeNull();
  fireEvent.click(screen.getByText("分步查看"));
  expect(hidden('[data-step="2-2"]')).toBe(true);
});

it("installs CSP, import map, academic theme, measurement, error and RPC bridges before widget code", () => {
  const frame = buildFrameContent(widget);
  for (const token of ["default-src 'none'", "img-src data: blob:", "font-src data:", "https://esm.sh",
    'type="importmap"', '"katex"', "#FAF9F6", "#1E3A5F", "ResizeObserver", "window.onerror",
    "unhandledrejection", "window.renderFormula", "window.tutorBridge", "reportInteraction", "setSnapshot"]) {
    expect(frame).toContain(token);
  }
  expect(frame.indexOf("window.tutorBridge")).toBeLessThan(frame.indexOf(widget.js_init));
  const exported = new DOMParser().parseFromString(standaloneHtml('"</title>', frame), "text/html");
  expect(exported.querySelector("script")).toBeNull();
  expect(exported.querySelector("iframe")?.getAttribute("sandbox")).toBe("allow-scripts");
  expect(exported.querySelector("iframe")?.srcdoc).toBe(frame);
});

it("keeps generated renderFormula helpers from replacing the global formula bridge", () => {
  const frame = buildFrameContent({ ...widget,
    js_functions: "function renderFormula() { window.renderFormula(null, 'x'); }",
    js_init: "renderFormula();",
  });
  const doc = new DOMParser().parseFromString(frame, "text/html");
  const script = doc.body.querySelector("script")!.textContent!;
  const bridge = vi.fn();
  // Execute only the static test fixture in an isolated jsdom window.
  const iframe = document.createElement("iframe");
  document.body.appendChild(iframe);
  try {
    const scope = iframe.contentWindow! as Window & typeof globalThis & { renderFormula: typeof bridge };
    scope.renderFormula = bridge;
    scope.eval(script);
    expect(bridge).toHaveBeenCalledWith(null, "x");
    expect(scope.renderFormula).toBe(bridge);
  } finally {
    iframe.remove();
  }
});

it("bounds resize reports by frame source, throttles telemetry, and opens only on explicit user action", async () => {
  const iframe = document.createElement("iframe");
  const destroy = vi.fn();
  create.mockImplementation((_, options) => {
    options.frameContainer.appendChild(iframe);
    return { iframe, promise: Promise.resolve(), destroy };
  });
  const fetch = vi.fn().mockRejectedValue(new Error("offline"));
  vi.stubGlobal("fetch", fetch);
  const open = vi.fn();
  const payload = { ...widget, title: String.raw`滑块 \(x\)`, summary: String.raw`调节 \[y\]` };
  const { container } = render(<SandboxWidgetViewer payload={payload} sessionId="s" kpId="k" blockId="b" messageId="m"
    onOpenBranchFromWidget={open}/>);
  expect(container.querySelector("h3 .katex")).toBeTruthy();
  expect(container.querySelector(".widget-hint .katex")).toBeTruthy();
  expect(container.textContent).not.toMatch(/\\[()[\]]/);
  await waitFor(() => expect(iframe.isConnected).toBe(true));
  const [rpc, options] = create.mock.calls[0];
  expect(options.allowAdditionalAttributes).toBe("");
  expect(options.sandboxAdditionalAttributes).toBe("");
  const host = iframe.parentElement!;
  const post = (type: string, height: number, source = iframe.contentWindow) =>
    fireEvent(window, new MessageEvent("message", {source, data:{type,height}}));
  post(RESIZE, 700, window);
  expect(host.style.height).toBe("200px");
  post(RESIZE, 999);
  expect(host.style.height).toBe("820px");
  post(RESIZE, 1);
  expect(host.style.height).toBe("140px");
  vi.useFakeTimers();
  for (const x of [1,2,3]) rpc.reportInteraction({action:"drag",params_snapshot:{x}});
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(open).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("带参数旁问"));
  expect(open).toHaveBeenCalledWith(expect.objectContaining({params_snapshot:{x:3}, block_id:"b"}));
  vi.advanceTimersByTime(2000);
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toMatchObject({params_snapshot:{x:3}, kp_id:"k"});
  rpc.setSnapshot({x:4});
  fireEvent.click(screen.getByText("带参数旁问"));
  expect(open).toHaveBeenLastCalledWith(expect.objectContaining({params_snapshot:{x:4}}));
  post(FAILURE, 0);
  expect(destroy).toHaveBeenCalledOnce();
  expect(screen.getByText(/实验暂时无法运行/)).toBeTruthy();
});

it("ignores telemetry HTTP errors", async () => {
  const fetch = vi.fn().mockResolvedValue(new Response("", {status:404}));
  vi.stubGlobal("fetch",fetch);
  await expect(sendWidgetTelemetry("s/1", {kp_id:"k",block_id:"b",action:"drag",params_snapshot:{}}))
    .resolves.toBeUndefined();
  expect(fetch.mock.calls[0][0]).toMatch(/sessions\/s%2F1\/widget-telemetry$/);
});

const initial: IngestResponse = {
  course:{ id:"c",title:"测试",learning_goal:"目标",source_filename:"t",source_format:"text",chunk_count:1,
    status:"ready",error_message:null,created_at:"",updated_at:"" },
  mastery_path:{id:"p",course_id:"c",title:"路径",modules:[],current_kp_id:null,revision:1,created_at:"",updated_at:""},
  session:{id:"s",path_id:"p",mode:"study",interaction_state:"idle",active_kp_id:null,
    learner_level:"beginner",created_at:"",updated_at:""},
  kp_states:[],path_progress_pct:0,course_completed:false,all_remaining_deferred:false,
};

function Stream() {
  const controller = useStudio("p",initial);
  return <TeachingStream data={controller.data!} controller={controller}/>;
}

it("routes POST SSE block_start and content_block to one anchored diagram without replacing text", async () => {
  let emit!: (event: string, data: object) => void;
  const block = {block_id:"b",type:"step_svg",schema_version:1,payload:diagram};
  vi.stubGlobal("fetch",vi.fn(async (_, init) => {
    const {request_id} = JSON.parse(init.body);
    return new Response(new ReadableStream({
      start(stream) {
        emit = (event, fields) => {
          const data = {turn_id:"t",message_id:"m",...fields};
          stream.enqueue(new TextEncoder().encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`));
        };
        emit("turn_started",{request_id,kp_id:"k"});
        emit("token",{seq:1,delta:"流式正文"});
        emit("block_start",{block_id:"b",block_type:"step_svg"});
      }
    }));
  }));
  const { container } = render(<Stream/>);
  await screen.findByText(/正在绘制分步图解/);
  expect(screen.getByText("流式正文")).toBeTruthy();
  await act(async () => {
    emit("content_block",{turn_id:"other",block:{...block, block_id:"late"}});
    emit("content_block",{block});
    emit("content_block",{block});
  });
  await screen.findByText("分步测试");
  expect(container.querySelectorAll("[data-block-id=b] svg")).toHaveLength(1);
  expect(container.querySelector("[data-block-id=late]")).toBeNull();
  expect(screen.queryByText(/正在绘制分步图解/)).toBeNull();
  expect(screen.getByText("流式正文")).toBeTruthy();
});

it("measures real text boxes in a common coordinate system and only suppresses sufficiently overlapped history", () => {
  const labels = '<g data-say="1"><circle r="1"/><text x="0">历史</text><text x="0">错开</text><text x="100">同屏</text><text x="32">边缘</text></g>' +
    '<text data-say="2" x="0">当前</text><text data-say="3" x="0">将来</text>';
  const scope = SVGElement.prototype;
  const bbox = Object.getOwnPropertyDescriptor(scope, "getBBox");
  const ctm = Object.getOwnPropertyDescriptor(scope, "getScreenCTM");
  let y = 0;
  Object.defineProperty(scope, "getBBox", { configurable:true, value(this:SVGElement) {
    return { x: Number(this.getAttribute("x") ?? 0), y: this.textContent === "当前" ? y : 0, width:40, height:10 };
  } });
  Object.defineProperty(scope, "getScreenCTM", { configurable:true, value(this:SVGElement) {
    return { a:1,b:0,c:0,d:1,e:this.textContent === "错开" ? 100 : this.textContent === "同屏" ? -100 : 0,f:0 };
  } });
  try {
    const {container} = render(<StepSvgViewer payload={{ ...diagram,svg:'<svg viewBox="0 0 200 100">'+labels+'</svg>' }} messageId="m" blockId="bbox"/>);
    const hidden = (name:string) => screen.getByText(name).classList.contains("st-overlap-hidden");
    expect(hidden("历史")).toBe(false);
    fireEvent.click(screen.getByLabelText("下一步"));
    expect(hidden("历史")).toBe(true);
    expect(hidden("当前")).toBe(false);
    expect(hidden("错开")).toBe(false); // identical local box, different viewport position
    expect(hidden("同屏")).toBe(true); // different local box, same viewport position
    expect(hidden("边缘")).toBe(false); // 20% overlap is below the strict 22% cutoff
    expect(container.querySelector("circle")!.closest(".st-overlap-hidden")).toBeNull();
    expect(screen.getByText("步骤2")).toBeTruthy();
    fireEvent.click(screen.getByText("全部展开"));
    expect(container.querySelector(".st-overlap-hidden")).toBeNull();
    y=6; // four-pixel vertical contact is deliberately not enough
    fireEvent.click(screen.getByText("分步查看"));
    expect(hidden("历史")).toBe(false);
  } finally {
    if (bbox) Object.defineProperty(scope,"getBBox",bbox); else Reflect.deleteProperty(scope,"getBBox");
    if (ctm) Object.defineProperty(scope,"getScreenCTM",ctm); else Reflect.deleteProperty(scope,"getScreenCTM");
  }
});
