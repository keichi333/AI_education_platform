import { CornerUpLeft } from "lucide-react";
import type { Branches } from "../../lib/useBranches";
import { BranchConversation, type Remediation } from "./BranchRailCard";
import SelectionPopover from "./SelectionPopover";

export default function BranchPageView({ model, remediation }: { model: Branches; remediation?: Remediation }) {
  const { page, branches, navigate } = model;
  if (!page) return null;
  const path = [page];
  while (path[0].parent_thread_id !== "main") {
    const parent = branches.find(b => b.id === path[0].parent_thread_id);
    if (!parent || path.includes(parent)) break;
    path.unshift(parent);
  }
  return <SelectionPopover model={model} messages={model.thread(page.id).messages} threadId={page.id}>
    <div className="lesson branch-page">
      <div className="spread branch-header reading-width">
        <nav aria-label="旁问路径">
          <button onClick={() => navigate("main", path[0])}>主线</button>
          {path.map(b => <span key={b.id}>› <button title={b.title} disabled={b === page}
            onClick={() => navigate(b.id, path[path.indexOf(b) + 1])}>{b.title}</button></span>)}
        </nav>
        <button className="link" onClick={() => navigate(page.parent_thread_id, page)}>
          <CornerUpLeft size={14}/>回到原文
        </button>
      </div>
      <BranchConversation model={model} branch={page} compact={false} remediation={remediation}/>
    </div>
  </SelectionPopover>;
}
