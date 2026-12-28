"use client";

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { BookOpen, PanelLeft, PanelRight, X } from "lucide-react";

type ShellProps = {
  children: ReactNode;
  path: ReactNode;
  status: ReactNode;
  rightCommand?: { open: boolean };
  connection?: ReactNode;
  onRightClose?: () => void;
};

function Panel({ side, children, command, onClose }: { onClose?: () => void; command?: ShellProps["rightCommand"]; side: "left" | "right"; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const lastCommand = useRef(command);
  useLayoutEffect(() => {
    const el = dialog.current;
    if (!el || !command || command === lastCommand.current) return;
    lastCommand.current = command;
    if (command.open && !el.open) el.showModal?.();
    if (!command.open && el.open) el.close();
  }, [command]);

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
      <dialog ref={dialog} onClose={onClose} className={`drawer ${side}`} aria-label={title}
        onClick={event => {
          if (event.target === event.currentTarget || (event.target as Element).closest("nav button, .status-panel button.link")) dialog.current?.close();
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

function useWide(width: number) {
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const query = matchMedia(`(min-width: ${width}px)`);
    const update = () => setWide(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, [width]);
  return wide;
}

export function StudioShell({ children, path, status, connection, rightCommand, onRightClose }: ShellProps) {
  const showLeft = useWide(960);
  const showRight = useWide(1440);
  return (
    <div className="studio">
      <header className="col-span-full flex items-center gap-3 border-b border-(--border-hairline) px-4 sm:px-7">
        {!showLeft && <Panel side="left">{path}</Panel>}
        <BookOpen size="1.55rem" strokeWidth={1.7} className="hidden text-(--accent-primary) sm:block" />
        <h1 className="text-(--accent-primary)">学习工作台</h1>
        <div className="ml-auto">{connection}</div>
        {!showRight && <Panel side="right" command={rightCommand} onClose={onRightClose}>{status}</Panel>}
      </header>
      <aside aria-label="学习路径" className="rail left">{showLeft && path}</aside>
      <main className="min-w-0 overflow-hidden leading-[1.75]">{children}</main>
      <aside aria-label="学习状态" className="rail right">{showRight && status}</aside>
    </div>
  );
}

export default StudioShell;
