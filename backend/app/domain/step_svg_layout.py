"""Conservative, font-independent estimates for step_svg. Coordinates are SVG user units."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from xml.etree.ElementTree import Element

_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_TRANSLATE = re.compile(
    rf"translate\(\s*({_NUMBER})(?:(?:\s*,\s*|\s+)({_NUMBER}))?\s*\)"
)
_NON_RENDERED = {
    "defs",
    "marker",
    "symbol",
    "pattern",
    "mask",
    "clipPath",
    "title",
    "desc",
}
# These require font shaping, a CSS cascade or a browser coordinate system.
_COMPLEX = {
    "style",
    "textLength",
    "lengthAdjust",
    "rotate",
    "writing-mode",
    "direction",
    "letter-spacing",
    "word-spacing",
    "alignment-baseline",
    "dominant-baseline",
    "baseline-shift",
    "font-stretch",
}


def _tag(node: Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _length(value: str, em: float) -> float:
    match = re.fullmatch(rf"({_NUMBER})(px|em)?", value.strip())
    if not match:
        raise ValueError  # Percentages, coordinate arrays, CSS expressions: browser only.
    number = float(match[1]) * (em if match[2] == "em" else 1)
    if not math.isfinite(number):
        raise ValueError
    return number


@dataclass(frozen=True)
class _Context:
    first: int
    last: int
    tx: float = 0
    ty: float = 0
    size: float = 14
    anchor: str = "start"

    def child(self, node: Element) -> _Context | None:
        if (
            _COMPLEX.intersection(node.attrib)
            or node.get("display") == "none"
            or node.get("visibility") in ("hidden", "collapse")
            or node.get("opacity", "").strip() in ("0", "0.0", "0%")
        ):
            return None
        first, last = self.first, self.last
        if step := node.get("data-step"):
            start, _, end = step.partition("-")
            first = max(first, int(start))
            if end:
                last = min(last, int(end))
        first = max(first, int(node.get("data-say", first)))
        tx, ty = self.tx, self.ty
        transform = node.get("transform", "").strip()
        while transform:
            match = _TRANSLATE.match(transform)
            if not match:
                return None
            tx += float(match[1])
            ty += float(match[2] or 0)
            transform = transform[match.end() :].lstrip(" ,\t\r\n")
        size = _length(node.get("font-size", str(self.size)), self.size)
        anchor = node.get("text-anchor", self.anchor)
        if size <= 0 or anchor not in ("start", "middle", "end"):
            return None
        return _Context(first, last, tx, ty, size, anchor)


def _advance(ch: str, size: float) -> float:
    if unicodedata.category(ch) in {"Mn", "Me", "Cf"}:
        return 0.0
    narrow_punctuation = unicodedata.category(ch).startswith(
        "P"
    ) and unicodedata.east_asian_width(ch) not in {"W", "F"}
    return (0.56 if ch.isascii() or narrow_punctuation else 0.95) * size


@dataclass(frozen=True)
class _Line:
    owner: Element
    first: int
    last: int
    label: str
    left: float
    top: float
    right: float
    bottom: float

    @property
    def area(self) -> float:
        return (self.right - self.left) * (self.bottom - self.top)

    def describe(self) -> str:
        return (
            f"「{self.label[:40]}」[({self.left:.1f}, {self.top:.1f}), "
            f"({self.right:.1f}, {self.bottom:.1f})]"
        )


def _lines(node: Element, ctx: _Context, step: int | None) -> list[_Line]:
    """Build anchored text chunks; separately placed tspan lines never fill the gap between."""
    first, last = (step, step) if step is not None else (ctx.first, ctx.last)
    lines: list[_Line] = []
    runs: list[tuple[str, float]] = []
    x = _length(node.get("x", "0"), ctx.size) + _length(node.get("dx", "0"), ctx.size)
    y = _length(node.get("y", "0"), ctx.size) + _length(node.get("dy", "0"), ctx.size)
    anchor = ctx.anchor

    def flush() -> None:
        nonlocal x
        # Collapse XML whitespace across fragments, not individually (adjacent
        # spans "one" and "two" must not silently acquire a separating space).
        label: list[str] = []
        width = height = 0.0
        pending_space = 0.0
        for raw, size in runs:
            for ch in raw:
                if ch in " \t\r\n":
                    pending_space = size
                    continue
                if label and pending_space:
                    label.append(" ")
                    width += _advance(" ", pending_space)
                pending_space = 0.0
                label.append(ch)
                width += _advance(ch, size)
                height = max(height, size)
        runs.clear()
        if not width:
            return
        left = x + ctx.tx - width * {"start": 0, "middle": 0.5, "end": 1}[anchor]
        baseline = y + ctx.ty
        lines.append(
            _Line(
                node,
                first,
                last,
                "".join(label),
                left,
                baseline - 0.85 * height,
                left + width,
                baseline + 0.25 * height,
            )
        )
        x = left + width - ctx.tx

    # Iterative traversal includes nested tspan text/tails without recursion depth limits.
    stack: list[tuple[Element | str, _Context]] = [(node, ctx)]
    while stack:
        part, parent = stack.pop()
        if isinstance(part, str):
            runs.append((part, parent.size))
            continue
        current = ctx if part is node else parent.child(part)
        if current is None:
            # A hidden span has no advance. Unknown layout may change the cursor;
            # do not make a confident assertion about this entire text in that case.
            if part.get("display") == "none":
                continue
            return []
        if step is not None and not current.first <= step <= current.last:
            continue
        if part is not node:
            if _tag(part) in {"title", "desc"}:
                continue
            if _tag(part) != "tspan" or "transform" in part.attrib:
                return []
            if any(attr in part.attrib for attr in ("x", "y", "dx", "dy")):
                flush()
                # Relative moves in centered/end-anchored chunks have browser-specific
                # shaping across chunks; prefer no static guess without an explicit x.
                if "x" not in part.attrib and current.anchor != "start":
                    return []
                x = _length(part.get("x", str(x)), current.size) + _length(
                    part.get("dx", "0"), current.size
                )
                y = _length(part.get("y", str(y)), current.size) + _length(
                    part.get("dy", "0"), current.size
                )
                anchor = current.anchor
            elif current.anchor != anchor:
                return []
        for child in reversed(part):
            if child.tail:
                stack.append((child.tail, current))
            stack.append((child, current))
        if part.text:
            stack.append((part.text, current))
    flush()
    return lines


def validate_step_text_layout(root: Element, count: int) -> None:
    """Called only after XML safety, finite viewBox and all step ranges are validated."""
    vx, vy, vw, vh = map(float, root.attrib["viewBox"].replace(",", " ").split())
    labels: list[_Line] = []
    pending = [(root, _Context(1, count))]
    while pending:
        node, parent = pending.pop()
        tag = _tag(node)
        if tag in _NON_RENDERED:
            continue
        try:
            ctx = parent.child(node)
            if ctx is None or ctx.first > ctx.last:
                continue
            if tag == "text":
                # Pay for per-step shaping only if visibility changes inside this label.
                varies = any(
                    "data-step" in n.attrib or "data-say" in n.attrib
                    for n in node.iter()
                    if n is not node
                )
                for step in range(ctx.first, ctx.last + 1) if varies else [None]:
                    labels.extend(_lines(node, ctx, step))
            else:
                pending.extend((child, ctx) for child in reversed(node))
        except ValueError:
            # Unsupported units or CSS positioning: defer this subtree to getBBox.
            continue

    for label in labels:
        if (
            label.left < vx - 12
            or label.right > vx + vw + 12
            or label.top < vy - 12
            or label.bottom > vy + vh + 12
        ):
            raise ValueError(
                f"第 {label.first} 步文字越界：{label.describe()}，"
                f"请移回 viewBox ({vx:g}, {vy:g}, {vw:g}, {vh:g}) 内，或分行。"
            )

    # Sweep by left edge; disjoint columns never enter the pairwise geometry check.
    labels.sort(key=lambda label: label.left)
    for i, a in enumerate(labels):
        for j in range(i + 1, len(labels)):
            b = labels[j]
            if a.right - b.left <= 8:
                break
            step = max(a.first, b.first)
            if a.owner is b.owner or step > min(a.last, b.last):
                continue
            w = min(a.right, b.right) - b.left
            h = min(a.bottom, b.bottom) - max(a.top, b.top)
            if w > 8 and h > 4 and w * h >= 0.25 * min(a.area, b.area):
                raise ValueError(
                    f"第 {step} 步文字重叠：{a.describe()} 与 {b.describe()}。"
                    f"建议将后者右移 Δx≥{math.ceil(a.right - b.left) + 1}，"
                    f"或下移 Δy≥{math.ceil(a.bottom - b.top) + 1}，并留在画布内。"
                )
