"use client";

import { InlineMath } from "../common/MarkdownMath";
import { useEffect, useMemo, useRef, useState } from "react";
import { Download, MessageCircleQuestion } from "lucide-react";
import type Websandbox from "@jetbrains/websandbox";
import { sendWidgetTelemetry } from "../../lib/api";
import type { InteractiveWidgetPayload, WidgetAnchor, WidgetTelemetry } from "../../types/tutor";
import { buildFrameContent, downloadWidget, FAILURE, RESIZE } from "./sandbox/frameContent";

type Props = {
  payload: InteractiveWidgetPayload;
  sessionId: string;
  kpId: string | null;
  messageId: string;
  blockId: string;
  threadId?: string;
  onOpenBranchFromWidget?: (anchor: WidgetAnchor) => void;
};

type Snapshot = WidgetAnchor["params_snapshot"];

function readSnapshot(value: unknown): Snapshot | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const entries = Object.entries(value);
  if (entries.length > 64 || entries.some(([key, v]) =>
    !key.trim() || key.length > 80 ||
    !(typeof v === "boolean" || Number.isFinite(v) || (typeof v === "string" && v.length <= 512))
  )) return null;
  const params = Object.fromEntries(entries);
  return new TextEncoder().encode(JSON.stringify(params)).length <= 8192 ? params : null;
}

function clamp(height: number) {
  return Math.min(820, Math.max(140, Math.ceil(height)));
}

export default function SandboxWidgetViewer({
  payload, sessionId, kpId, messageId, blockId, threadId = "main", onOpenBranchFromWidget,
}: Props) {
  const container = useRef<HTMLDivElement>(null);
  const snapshot = useRef<Snapshot>({});
  const summary = useRef<string | undefined>(undefined);
  const [failed, setFailed] = useState(false);
  const [height, setHeight] = useState(clamp(payload.initial_height));
  // Depend on the document string, not payload identity: /messages refreshes must preserve controls.
  const frame = useMemo(() => buildFrameContent(payload), [payload]);
  const { title, initial_height } = payload;

  useEffect(() => {
    const host = container.current!;
    let sandbox: Websandbox | undefined;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let pending: WidgetTelemetry | undefined;
    let lastSent = -Infinity;
    snapshot.current = {};
    summary.current = undefined;
    setFailed(false);
    setHeight(clamp(initial_height));

    function transmit() {
      timer = undefined;
      if (!pending || disposed) return;
      lastSent = Date.now();
      void sendWidgetTelemetry(sessionId, pending);
      pending = undefined;
    }

    function setSnapshot(value: unknown) {
      const params = readSnapshot(value);
      if (!params || disposed) return;
      snapshot.current = params;
      summary.current = undefined;
    }

    function reportInteraction(value: unknown) {
      if (disposed || !value || typeof value !== "object") return;
      const report = value as Record<string, unknown>;
      const params = readSnapshot(report.params_snapshot);
      if (!params) return;
      snapshot.current = params;
      summary.current = typeof report.summary === "string" ? report.summary.slice(0, 500) : undefined;
      if (!kpId || typeof report.action !== "string" || !report.action.trim() || report.action.length > 80) return;
      pending = {
        kp_id: kpId, block_id: blockId, thread_id: threadId, action: report.action,
        params_snapshot: params, summary: summary.current,
      };
      const wait = 2000 - (Date.now() - lastSent);
      if (timer === undefined) {
        if (wait <= 0) transmit();
        else timer = setTimeout(transmit, wait);
      }
    }

    function dispose() {
      if (disposed) return;
      disposed = true;
      clearTimeout(timer);
      clearTimeout(timeout);
      window.removeEventListener("message", receive);
      sandbox?.destroy();
      host.replaceChildren();
    }
    function fail() {
      if (disposed) return;
      dispose();
      setFailed(true);
    }
    function receive(event: MessageEvent) {
      if (!event.source || event.source !== sandbox?.iframe.contentWindow) return;
      if (event.data?.type === FAILURE) fail();
      if (event.data?.type === RESIZE && Number.isFinite(event.data.height)) {
        setHeight(clamp(event.data.height));
      }
    }

    const timeout = setTimeout(fail, 12000);
    window.addEventListener("message", receive);
    import("@jetbrains/websandbox").then(async ({ default: Websandbox }) => {
      if (disposed) return;
      sandbox = Websandbox.create({ reportInteraction, setSnapshot }, {
        frameContainer: host, frameContent: frame, allowAdditionalAttributes: "", sandboxAdditionalAttributes: "",
      });
      sandbox.iframe.title = title;
      await sandbox.promise;
      clearTimeout(timeout);
    }).catch(fail);
    return dispose;
  }, [frame, title, initial_height, sessionId, kpId, threadId, blockId, messageId]);

  function openBranchFromWidget() {
    onOpenBranchFromWidget?.({
      message_id: messageId, block_id: blockId, widget_title: title,
      params_snapshot: { ...snapshot.current }, summary: summary.current ?? payload.summary,
    });
  }

  return <section className="visual-card" data-message-id={messageId} data-block-id={blockId}>
    <div className="visual-heading">
      <h3><InlineMath>{title}</InlineMath></h3>
      <div className="step-nav">
        {onOpenBranchFromWidget && !failed &&
          <button className="link" onClick={openBranchFromWidget}><MessageCircleQuestion size={16}/>带参数旁问</button>}
        <button className="icon-button" title="导出独立 HTML" aria-label="导出独立 HTML"
          onClick={() => downloadWidget(title, frame)}><Download size={17}/></button>
      </div>
    </div>
    <p className="widget-hint"><InlineMath>{payload.summary}</InlineMath></p>
    <div ref={container} className="widget-host" hidden={failed} style={{height}}/>
    {failed && <p className="visual-note" role="status">实验暂时无法运行，可继续阅读讲解。</p>}
  </section>;
}
