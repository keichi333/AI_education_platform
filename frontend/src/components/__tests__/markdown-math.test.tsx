// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render } from "@testing-library/react";
import MarkdownMath from "../common/MarkdownMath";
import LearnerStatusPanel from "../status/LearnerStatusPanel";
import { fixture } from "./studioFixture";

describe("MarkdownMath", () => {
  afterEach(() => vi.useRealTimers());

  it("renders mastery criteria in place without raw delimiters or nested paragraphs", () => {
    const data = fixture();
    data.mastery_path.modules[0].knowledge_points[0].mastery_criteria = String.raw`辨认 \(x^2\) 与 \[y_1\]`;
    const { container } = render(<LearnerStatusPanel data={data} busy={false} select={vi.fn()}
      savingReview={false} reviewError="" reviewQueue={undefined} setReviewTarget={vi.fn()} setReviewStrategy={vi.fn()}/>);
    expect(container.querySelectorAll("section p .katex")).toHaveLength(2);
    expect(container.querySelector("p p")).toBeNull();
    expect(container.textContent).not.toMatch(/\\[()[\]]/);
  });

  it("preserves code literals alongside bracketed and dollar math", () => {
    const literal = String.raw`\(code\) \[code\]`;
    const content = ["`" + literal + "` 和 $z$ 与 \\(x\\)", "", "~~~tex", literal, "~~~"].join("\n");
    const { container } = render(<MarkdownMath content={content} messageId="m" blockId="b"/>);
    expect(Array.from(container.querySelectorAll("code"), el => el.textContent?.trim())).toEqual([literal, literal]);
    expect(container.querySelectorAll(".katex")).toHaveLength(2);
  });

  it("renders a Markdown table containing inline math", () => {
    const { container } = render(
      <MarkdownMath content={"| 项 | 值 |\n| --- | --- |\n| 测试 | $x$ |"} messageId="m" blockId="b" />,
    );
    expect(container.querySelector("table td .katex")).not.toBeNull();
  });

  it("keeps an unfinished streaming formula as plain text until it closes", () => {
    const { container, rerender } = render(
      <MarkdownMath content="先看 $x^" messageId="message-1" blockId="block-1" isStreaming />,
    );

    expect(container.querySelector(".math-pending")?.textContent).toBe("$x^");
    expect(container.querySelector(".katex-error")).toBeNull();

    rerender(
      <MarkdownMath content="先看 $x^2$" messageId="message-1" blockId="block-1" />,
    );
    expect(container.querySelector(".katex")).not.toBeNull();
    expect(container.querySelector(".math-pending")).toBeNull();
  });

  it("keeps block formulas pending and exposes stable selection anchors", () => {
    const { container } = render(
      <MarkdownMath content={"证明\n\n$$\\frac{a}{"} messageId="message-7" blockId="block-3" isStreaming />,
    );

    expect(container.querySelector('[data-message-id="message-7"][data-block-id="block-3"]')).not.toBeNull();
    expect(container.querySelector(".math-pending")?.textContent).toBe("$$\\frac{a}{");
    expect(container.querySelector(".katex-error")).toBeNull();
  });

  it("flushes the latest token batch even when tokens keep arriving", () => {
    vi.useFakeTimers();
    const { container, rerender } = render(
      <MarkdownMath content="A" messageId="message-1" blockId="block-1" isStreaming />,
    );

    act(() => vi.advanceTimersByTime(20));
    rerender(<MarkdownMath content="AB" messageId="message-1" blockId="block-1" isStreaming />);
    act(() => vi.advanceTimersByTime(20));
    rerender(<MarkdownMath content="ABC" messageId="message-1" blockId="block-1" isStreaming />);
    act(() => vi.advanceTimersByTime(10));

    expect(container.textContent).toBe("ABC");
  });
});
