"use client";

import { memo, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkMath from "remark-math";
import remarkGfm from "remark-gfm";
import rehypeKatex from "rehype-katex";

export interface MarkdownMathProps {
  content: string;
  messageId: string;
  blockId: string;
  isStreaming?: boolean;
  className?: string;
}

const remarkPlugins = [remarkMath, remarkGfm];
const rehypePlugins = [rehypeKatex];

const RenderedMarkdown = memo(function RenderedMarkdown({ markdown }: { markdown: string }) {
  return (
    <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={rehypePlugins}>
      {markdown}
    </ReactMarkdown>
  );
});

/** Return the opening position of a math expression still awaiting its delimiter. */
function unfinishedMathStart(source: string): number | null {
  let math: { start: number; delimiter: "$" | "$$" } | null = null;
  let codeTicks = 0;
  let fenced = false;

  for (let index = 0; index < source.length; ) {
    const char = source[index];
    const lineStart = index === 0 || source[index - 1] === "\n";

    if (lineStart && !math && source.startsWith("```", index)) {
      fenced = !fenced;
      index += 3;
      continue;
    }
    if (fenced) {
      index += 1;
      continue;
    }

    if (char === "`" && !math) {
      let run = 1;
      while (source[index + run] === "`") run += 1;
      if (codeTicks === 0) codeTicks = run;
      else if (codeTicks === run) codeTicks = 0;
      index += run;
      continue;
    }
    if (codeTicks > 0) {
      index += 1;
      continue;
    }

    if (char === "\\" && source[index + 1] === "$") {
      index += 2;
      continue;
    }
    if (char !== "$") {
      index += 1;
      continue;
    }

    const delimiter = source[index + 1] === "$" ? "$$" : "$";
    if (!math) math = { start: index, delimiter };
    else if (math.delimiter === delimiter) math = null;
    index += delimiter.length;
  }

  return math?.start ?? null;
}

function MarkdownMathView({
  content,
  messageId,
  blockId,
  isStreaming = false,
  className,
}: MarkdownMathProps) {
  const [bufferedContent, setBufferedContent] = useState(content);
  const latestContent = useRef(content);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    latestContent.current = content;
    if (!isStreaming) {
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = null;
      return;
    }
    if (timer.current === null) {
      timer.current = window.setTimeout(() => {
        timer.current = null;
        setBufferedContent(latestContent.current);
      }, 50);
    }
  }, [content, isStreaming]);

  useEffect(() => () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
  }, []);

  const visibleContent = isStreaming ? bufferedContent : content;
  const unfinishedStart = isStreaming ? unfinishedMathStart(visibleContent) : null;
  const markdown = unfinishedStart === null ? visibleContent : visibleContent.slice(0, unfinishedStart);
  const pendingMath = unfinishedStart === null ? "" : visibleContent.slice(unfinishedStart);

  return (
    <div className={["markdown-math", className].filter(Boolean).join(" ")} data-message-id={messageId} data-block-id={blockId}>
      <RenderedMarkdown markdown={markdown} />
      {pendingMath && <span className="math-pending whitespace-pre-wrap">{pendingMath}</span>}
    </div>
  );
}

export const MarkdownMath = memo(MarkdownMathView);
export default MarkdownMath;
