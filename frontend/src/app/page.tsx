"use client";

import { useEffect, useState } from "react";
import { ChartNoAxesColumn, ListTree, RefreshCw } from "lucide-react";
import { StudioShell } from "../components/layout/StudioShell";
import { getHealth } from "../lib/api";

function Connection() {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<"checking" | "online" | "offline">("checking");

  useEffect(() => {
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(6000)]);
    getHealth(signal).then(health => {
      if (!controller.signal.aborted) setState(health.status === "ok" ? "online" : "offline");
    }).catch(() => {
      if (!controller.signal.aborted) setState("offline");
    });
    return () => controller.abort();
  }, [attempt]);

  return (
    <div className="flex items-center gap-2 text-xs text-(--ink-secondary)" role="status">
      <span className={`dot ${state}`} />
      {{ checking: "连接中", online: "后端已连接", offline: "后端未连接" }[state]}
      {state === "offline" && (
        <button aria-label="重新连接后端" className="icon-button" onClick={() => {
          setState("checking");
          setAttempt(n => n + 1);
        }}><RefreshCw size={15} /></button>
      )}
    </div>
  );
}

function OpenBook() {
  return (
    <svg viewBox="0 0 300 160" width="268" aria-hidden="true" fill="none"
      stroke="currentColor" className="mx-auto mb-6 max-w-full text-(--accent-primary)">
      <path d="M32 128H268M150 18V151" strokeDasharray="2 5" opacity=".28" />
      <circle cx="150" cy="84" r="66" strokeDasharray="2 4" opacity=".35" />
      <circle cx="203" cy="45" r="4" fill="var(--status-covered)" stroke="none" />
      {["", "translate(300 0) scale(-1 1)"].map(transform => (
        <g key={transform} transform={transform} strokeLinejoin="round">
          <path d="M150 136Q104 117 51 129L63 61Q119 53 150 78Z" fill="currentColor" />
          {[0,1,2,3,4,5].map(i => (
            <path key={i} d={`M150 132Q113 ${107-i*4} ${54+i*5} ${124-i*4}L${66+i*5} ${58-i*4}Q125 ${50-i*4} 150 78Z`}
              fill="var(--bg-canvas)" strokeWidth=".85" />
          ))}
        </g>
      ))}
    </svg>
  );
}

export default function Page() {
  return (
    <StudioShell
      connection={<Connection />}
      path={<>
        <h2><ListTree size={18} />学习路径</h2>
        <p className="rail-note">尚未选择课程</p>
      </>}
      status={<>
        <h2><ChartNoAxesColumn size={18} />学习状态</h2>
        <div className="rail-note">
          <div className="flex justify-between">掌握进度<span className="font-mono">—</span></div>
          <div className="my-4 h-1 rounded-full bg-(--border-hairline)" />
          暂无练习记录
        </div>
      </>}>
      <section className="py-[max(48px,20dvh)] text-center">
        <OpenBook />
        <h2 className="text-2xl text-(--accent-primary)">从一份教材开始</h2>
        <p className="mt-3 text-sm text-(--ink-secondary)">导入教材后，这里将展示与你的学习目标相关的讲解与练习。</p>
      </section>
    </StudioShell>
  );
}
