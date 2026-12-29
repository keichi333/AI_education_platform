import type { InteractiveWidgetPayload } from "../../../types/tutor";

const cdns = "https://cdn.jsdelivr.net https://esm.sh https://cdnjs.cloudflare.com";
export const CSP = `default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' ${cdns}; style-src 'unsafe-inline' https://cdn.jsdelivr.net; font-src data: https://cdn.jsdelivr.net; img-src data: blob:; connect-src ${cdns}; base-uri 'none'; form-action 'none';`;
const katex = "https://cdn.jsdelivr.net/npm/katex@0.16.47/dist";
const imports = {
  katex: `${katex}/katex.mjs`,
  ...Object.fromEntries(["three", "gsap", "d3", "chart.js"].flatMap(name =>
    [name, name + "/"].map(key => [key, "https://esm.sh/" + key]))),
};

export const RESIZE = "tutor:resize";
export const FAILURE = "tutor:error";
const theme = `
:root {
  --bg-canvas:#F7F9FC; --bg-surface:#FFFFFF; --bg-subtle:#EAEEF4;
  --accent-primary:#255FDF; --accent-soft:#EDF4FF;
  --ink-primary:#141B29; --ink-secondary:#566275; --ink-muted:#647287;
  --status-mastered:#059669; --status-covered:#D97706; --status-gap:#DC2626;
  --border-hairline:#E3E7EE; --border-strong:#CBD5E1;
  font:clamp(15px, calc(12.5px + 0.54vw), 20px)/1.65 Inter,"PingFang SC","Noto Sans SC","Microsoft YaHei",sans-serif;
  color:var(--ink-primary); background:var(--bg-canvas); font-variant-numeric:tabular-nums;
}
* { box-sizing:border-box }
body { margin:0; padding:16px; overflow-wrap:anywhere; display:flow-root }
svg,canvas { max-width:100%; height:auto }
svg text { font-family:inherit }
input,select,textarea,button {
  font:inherit; accent-color:var(--accent-primary); color:var(--accent-primary);
  background:var(--bg-surface); border:1px solid var(--border-strong);
  border-radius:7px; padding:5px 10px; max-width:100%
}
input[type=range] { width:100%; cursor:pointer; padding:0; min-height:26px; background:transparent }
button { cursor:pointer }
button:hover { background:var(--accent-soft) }
:focus-visible { outline:2px solid var(--accent-primary); outline-offset:2px }
output { color:var(--accent-primary); font-variant-numeric:tabular-nums }
@media (prefers-reduced-motion:reduce) { *,*::after,*::before { transition:none!important; animation:none!important } }
.katex-display { overflow:auto; padding:4px 0 }
`;

// This code executes only in the opaque-origin frame. Local feedback never awaits RPC or a CDN.
const bridge = String.raw`
(() => {
  const fail = () => {
    parent.postMessage({type:"${FAILURE}"}, "*");
    return true;
  };
  window.onerror = fail;
  window.addEventListener("unhandledrejection", fail);

  let loading;
  const formulas = new WeakMap();
  window.renderFormula = (el, tex) => {
    if (!el) return;
    const source = String(tex ?? "").trim().replace(/^\$\$?|\$\$?$/g, "").trim();
    formulas.set(el, source);
    el.textContent = source;
    const draw = lib => {
      if (formulas.get(el) !== source || !lib) return;
      try { lib.render(source, el, {trust:false, throwOnError:true}); }
      catch { el.textContent = source; }
    };
    if (window.katex) return draw(window.katex);
    if (!loading) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = "${katex}/katex.min.css";
      document.head.appendChild(link);
      loading = import("katex").then(m => window.katex = m.default).catch(() => null);
    }
    loading.then(draw).catch(() => {});
  };

  async function rpc(method, value) {
    try {
      const conn = window.Websandbox?.connection;
      if (!conn) return;
      await conn.remoteMethodsWaitPromise;
      await conn.remote[method](value);
    } catch { /* Exported/offline experiments work without the host. */ }
  }
  window.tutorBridge = Object.freeze({
    setSnapshot: params => rpc("setSnapshot", params),
    reportInteraction: payload => rpc("reportInteraction", payload)
  });
  document.addEventListener("DOMContentLoaded", () => {
    const report = () => parent.postMessage({type:"${RESIZE}", height:Math.ceil(document.body.getBoundingClientRect().height)}, "*");
    new ResizeObserver(report).observe(document.body);
    report();
  });
})();
`;

export function buildFrameContent(payload: InteractiveWidgetPayload): string {
  // Keep generated helpers local, even if one is also named renderFormula.
  const code = ["(() => {", payload.js_functions, ";", payload.js_init, "})();"]
    .join("\n").replace(/<\/script/gi, "<\\/script");
  const css = payload.css.replace(/<\/style/gi, "<\\/style");
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${CSP}">
<meta name="referrer" content="no-referrer">
<script type="importmap">${JSON.stringify({ imports })}</script>
<style>${theme}\n${css}</style><script>${bridge}</script></head>
<body>${payload.html}<script>${code}</script></body></html>`;
}

function escapeHtml(text: string) {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;");
}

export function standaloneHtml(title: string, frame: string) {
  // Keep exported code inside the same sandbox boundary, even when opened as a local file.
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${escapeHtml(title)}</title><style>body{margin:0}iframe{display:block;width:100%;height:100vh;border:0}</style>
</head><body><iframe sandbox="allow-scripts" title="${escapeHtml(title)}" srcdoc="${escapeHtml(frame)}"></iframe></body></html>`;
}

export function downloadWidget(title: string, frame: string) {
  const file = new Blob([standaloneHtml(title, frame)], { type: "text/html;charset=utf-8" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = (title.replace(/[^\p{L}\p{N}_-]+/gu, "-").slice(0, 80) || "experiment") + ".html";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
