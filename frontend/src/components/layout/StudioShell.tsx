"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { BookOpen, PanelLeft, PanelRight, X } from "lucide-react";

type ShellProps = {
  children: ReactNode;
  path: ReactNode;
  status: ReactNode;
  connection?: ReactNode;
};

function Panel({ side, children }: { side: "left" | "right"; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const left = side === "left";
  const title = left ? "学习路径" : "学习状态";
  const Icon = left ? PanelLeft : PanelRight;

  useEffect(() => {
    const breakpoint = matchMedia(left ? "(min-width: 960px)" : "(min-width: 1440px)");
    const close = () => dialog.current?.close();
    breakpoint.addEventListener("change", close);
    return () => breakpoint.removeEventListener("change", close);
  }, [left]);

  return (
    <>
      <button type="button" className={`icon-button trigger-${side}`} aria-label={`打开${title}`}
        aria-haspopup="dialog" onClick={() => dialog.current?.showModal()}>
        <Icon size={19} />
      </button>
      <dialog ref={dialog} className={`drawer ${side}`} aria-label={title}
        onClick={event => {
          if (event.target === event.currentTarget) dialog.current?.close();
        }}>
        <div className="min-h-full p-6">
          <button className="icon-button float-right -mt-2" aria-label={`关闭${title}`}
            onClick={() => dialog.current?.close()}>
            <X size={18} />
          </button>
          {children}
        </div>
      </dialog>
    </>
  );
}

export function StudioShell({ children, path, status, connection }: ShellProps) {
  return (
    <div className="studio">
      <header className="col-span-full flex items-center gap-3 border-b border-(--border-hairline) px-4 sm:px-7">
        <Panel side="left">{path}</Panel>
        <BookOpen size={25} strokeWidth={1.7} className="hidden text-(--accent-primary) sm:block" />
        <h1 className="text-base text-(--accent-primary)">学习工作台</h1>
        <div className="ml-auto">{connection}</div>
        <Panel side="right">{status}</Panel>
      </header>
      <aside aria-label="学习路径" className="rail left">{path}</aside>
      <main className="min-w-0 overflow-y-auto px-5 sm:px-10">
        <div className="mx-auto max-w-[740px] leading-[1.75]">{children}</div>
      </main>
      <aside aria-label="学习状态" className="rail right">{status}</aside>
    </div>
  );
}

export default StudioShell;
