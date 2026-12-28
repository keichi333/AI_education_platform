"use client";

import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { StudioShell } from "../components/layout/StudioShell";
import CourseIngestView from "../components/ingest/CourseIngestView";
import ObservabilityModal from "../components/analytics/ObservabilityModal";
import MasteryPathSidebar from "../components/mastery-path/MasteryPathSidebar";
import LearnerStatusPanel from "../components/status/LearnerStatusPanel";
import BranchRailCard, { type Remediation } from "../components/branching/BranchRailCard";
import { remediationTargets } from "../components/common/learning";
import BranchPageView from "../components/branching/BranchPageView";
import SelectionPopover from "../components/branching/SelectionPopover";
import { useBranches } from "../lib/useBranches";
import TeachingStream from "../components/chat/TeachingStream";
import type { IngestResponse } from "../types/tutor";
import { useStudio } from "../lib/useStudio";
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

type Route = { pathId: string; initial?: IngestResponse };

function Workspace({ pathId, initial, home }: Route & { home: () => void }) {
  const controller = useStudio(pathId, initial);
  const { data, busy, error, sync, reviewQueue, reviewError, savingReview, setReviewTarget, setReviewStrategy } = controller;
  const model = useBranches(data?.session.id, controller.mergeBranchState);
  const select: typeof controller.select = (id, action) => {
    if (model.page) model.navigate("main");
    return controller.select(id, action);
  };
  if (!data) return <main className="ingest text-center" role="status">
    {error ? <><p role="alert">{error}</p><button className="link" onClick={sync}>重新同步</button></> : "正在恢复学习记录…"}
    <button className="link mx-4" onClick={home}>返回课程</button>
  </main>;
  const branchBusy = model.creating || model.branches.some(b => model.thread(b.id).busy);
  const remediation: Remediation | undefined = controller.canRemediate && !branchBusy ? {
    targets: remediationTargets(data),
    start(payload) {
      model.navigate("main");
      model.setShowBranches(false);
      void controller.pushRemediation(payload);
    },
  } : undefined;
  return <StudioShell rightCommand={model.drawer} onRightClose={model.closeRail}
    connection={<div className="flex items-center gap-4">
      <ObservabilityModal sessionId={data.session.id} />
      <button className="link" onClick={home}>切换课程</button>
      <div className="hidden sm:block"><Connection /></div>
    </div>}
    path={<MasteryPathSidebar {...{data, select, busy, home, reviewQueue}} />}
    status={<BranchRailCard model={model} remediation={remediation}>
      <LearnerStatusPanel {...{data, select, busy, reviewQueue, reviewError, savingReview, setReviewTarget, setReviewStrategy}} />
    </BranchRailCard>}>
    <SelectionPopover model={model} messages={data.messages} threadId="main">
      <TeachingStream data={data} controller={controller} onOpenBranchFromWidget={anchor => {
        const kp = data.messages.find(m => m.id === anchor.message_id)?.kp_id;
        if (kp) void model.create(anchor, kp);
      }}/>
    </SelectionPopover>
    {model.page && <BranchPageView key={model.page.id} model={model} remediation={remediation}/>}
  </StudioShell>;
}

export default function Page() {
  const [route, setRoute] = useState<Route | null>();
  useEffect(() => {
    function read() {
      const pathId = new URLSearchParams(location.search).get("path");
      setRoute(pathId ? { pathId } : null);
    }
    read();
    window.addEventListener("popstate", read);
    return () => window.removeEventListener("popstate", read);
  }, []);

  function navigate(pathId?: string, initial?: IngestResponse) {
    history.pushState(null, "", pathId ? `?path=${encodeURIComponent(pathId)}` : location.pathname);
    setRoute(pathId ? { pathId, initial } : null);
  }

  if (route === undefined) return null;
  return route ? <Workspace key={route.pathId} {...route} home={() => navigate()} />
    : <CourseIngestView onOpen={navigate} connection={<Connection />} />;
}
