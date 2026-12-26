import type { BranchPublic, TextAnchor, WidgetAnchor } from "../types/tutor";

const blockSelector = "[data-message-id][data-block-id]";
const svg = "http://www.w3.org/2000/svg";

export function selectionBlock(node: Node): HTMLElement | null {
  const el = node instanceof Element ? node : node.parentElement;
  return el?.closest<HTMLElement>(blockSelector) ?? null;
}

// Capture and replay share one UTF-16 coordinate space, excluding KaTeX's MathML copy.
function visibleText(block: Element) {
  const walker = block.ownerDocument.createTreeWalker(block, NodeFilter.SHOW_TEXT);
  const nodes: Array<{ node: Text; offset: number }> = [];
  let full = "";
  while (walker.nextNode()) {
    const node = walker.currentNode as Text;
    if (!node.length || node.parentElement?.closest("math,script,style")) continue;
    nodes.push({ node, offset: full.length });
    full += node.data;
  }
  return { full, nodes };
}

export function captureSelectionAnchor(container: Element): TextAnchor | null {
  const selection = container.ownerDocument.getSelection();
  if (!selection || selection.isCollapsed || selection.rangeCount !== 1) return null;
  const range = selection.getRangeAt(0);
  const block = selectionBlock(range.startContainer);
  if (!block || !container.contains(block) || block !== selectionBlock(range.endContainer)) return null;
  const { messageId, blockId } = block.dataset;
  if (!messageId || !blockId) return null;

  const { full, nodes } = visibleText(block);
  const first = nodes.find(({ node }) => range.intersectsNode(node));
  const last = nodes.findLast(({ node }) => range.intersectsNode(node));
  if (!first || !last) return null;
  // Element offsets count children. Only a boundary inside a Text node splits its text.
  const start = first.offset + (first.node === range.startContainer ? range.startOffset : 0);
  const end = last.offset + (last.node === range.endContainer ? range.endOffset : last.node.length);
  const text = full.slice(start, end);
  if (!text.trim()) return null;
  return {
    message_id: messageId, block_id: blockId, start, end, text,
    prefix: Array.from(full.slice(0, start)).slice(-24).join(""),
    suffix: Array.from(full.slice(end)).slice(0, 24).join(""),
  };
}

type Position = { start: number; end: number };

export function locateAnchor(full: string, anchor: TextAnchor): Position | null {
  const { start, end, text, prefix, suffix } = anchor;
  if (!text.trim()) return null;
  if (start >= 0 && end === start + text.length && full.slice(start, end) === text) return { start, end };

  // Count matching characters nearest each edge, then break ties by displacement.
  let best: Position | null = null;
  let score = -1;
  for (let i = full.indexOf(text); i !== -1; i = full.indexOf(text, i + 1)) {
    let left = 0, right = 0;
    while (left < prefix.length && prefix.at(-left - 1) === full[i - left - 1]) left++;
    while (right < suffix.length && suffix[right] === full[i + text.length + right]) right++;
    if (left + right > score || (left + right === score && best && Math.abs(i-start) < Math.abs(best.start-start))) {
      best = { start: i, end: i + text.length };
      score = left + right;
    }
  }
  return best;
}

export function findAnchorBlock(root: Element, anchor: TextAnchor | WidgetAnchor) {
  const match = (el: Element) => el.getAttribute("data-message-id") === anchor.message_id &&
    el.getAttribute("data-block-id") === anchor.block_id;
  return match(root) ? root : Array.from(root.querySelectorAll(blockSelector)).find(match);
}

export function applyBranchHighlights(
  root: Element, branches: BranchPublic[], onSelectBranch: (branch: BranchPublic) => void,
) {
  const undo: Array<() => void> = [];
  for (const branch of branches) {
    const anchor = branch.anchor;
    if (!("text" in anchor)) continue;
    const block = findAnchorBlock(root, anchor);
    if (!block) continue;
    const { full, nodes } = visibleText(block);
    const pos = locateAnchor(full, anchor);
    if (!pos) continue;

    const doc = root.ownerDocument;
    for (const { node, offset } of nodes) {
      if (offset >= pos.end) break;
      const from = Math.max(0, pos.start - offset);
      const to = Math.min(node.length, pos.end - offset);
      if (from >= to || !node.data.slice(from, to).trim()) continue;

      const parent = node.parentElement!;
      const mark = parent.namespaceURI === svg ? doc.createElementNS(svg, "tspan") : doc.createElement("span");
      mark.classList.add("branch-mark");
      mark.dataset.branchId = branch.id;
      mark.setAttribute("role", "button");
      mark.setAttribute("tabindex", "0");
      mark.setAttribute("title", branch.takeaway?.one_line_summary || branch.title);
      mark.textContent = node.data.slice(from, to);
      function activate(event: Event) {
        event.preventDefault();
        event.stopPropagation();
        onSelectBranch(branch);
      }
      mark.addEventListener("click", activate);
      mark.addEventListener("keydown", e => {
        if (e instanceof KeyboardEvent && (e.key === "Enter" || e.key === " ")) activate(e);
      });
      const left = doc.createTextNode(node.data.slice(0, from));
      const right = doc.createTextNode(node.data.slice(to));
      node.replaceWith(left, mark, right);
      // Restore the exact React-owned Text object. Reverse order handles overlapping ranges.
      undo.push(() => {
        if (mark.parentNode === parent) mark.replaceWith(node);
        left.remove();
        right.remove();
      });
    }
  }
  return () => { while (undo.length) undo.pop()!(); };
}
