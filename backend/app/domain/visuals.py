"""Static checks for generated content. Widgets still require an isolated sandbox."""

from __future__ import annotations

import math
import re
from html import unescape
from html.parser import HTMLParser
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from .step_svg_layout import validate_step_text_layout

if TYPE_CHECKING:
    from .models import InteractiveWidgetPayload, StepSvgPayload

_SVG_NS = "{http://www.w3.org/2000/svg}"
_XLINK = "{http://www.w3.org/1999/xlink}href"
_ELEMENTS = frozenset(
    [
        "svg",
        "g",
        "title",
        "desc",
        "defs",
        "marker",
        "path",
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "text",
        "tspan",
        "textPath",
        "use",
        "symbol",
        "clipPath",
        "mask",
        "pattern",
        "linearGradient",
        "radialGradient",
        "stop",
    ]
)
_FRAGMENT = r"#[\w.:-]+"
_LOCAL_URL = re.compile(r"""url\(\s*(['"]?)#[\w.:-]+\1\s*\)""", re.IGNORECASE)
_CDN = {"cdn.jsdelivr.net", "esm.sh", "cdnjs.cloudflare.com"}


def _parse_svg(svg: str, max_bytes: int = 28_672) -> ET.Element:
    if len(svg.encode()) > max_bytes or re.search(r"<!(?!--)|<\?", svg):
        raise ValueError("SVG 超限或包含声明、实体等非图形内容")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ValueError("SVG 必须是完整合法的 XML") from exc
    if root.tag not in ("svg", _SVG_NS + "svg"):
        raise ValueError("根元素必须为 svg")
    box = [float(s) for s in root.get("viewBox", "").replace(",", " ").split()]
    if len(box) != 4 or not all(map(math.isfinite, box)) or min(box[2:]) <= 0:
        raise ValueError("SVG 必须有有效 viewBox")
    for node in root.iter():
        tag = node.tag.removeprefix(_SVG_NS)
        if tag not in _ELEMENTS or (tag == "svg" and node is not root):
            raise ValueError("仅允许单张静态 SVG 的绘图和文字元素")
        for name, value in node.attrib.items():
            if name.startswith("{") and name != _XLINK:
                raise ValueError("禁止扩展命名空间属性")
            attr = name.rsplit("}", 1)[-1].lower()
            if attr.startswith("on") or attr in {"src", "base", "srcdoc"}:
                raise ValueError("禁止事件和外部资源属性")
            if attr == "href" and not re.fullmatch(_FRAGMENT, value):
                raise ValueError("href 仅允许 #id")
            compact = "".join(_LOCAL_URL.sub("", value).lower().split())
            if any(
                s in compact
                for s in (
                    "url(",
                    "javascript:",
                    "data:",
                    "http:",
                    "https:",
                    "//",
                    "\\",
                    "/*",
                    "@import",
                    "expression(",
                )
            ):
                raise ValueError("禁止脚本和外部引用，仅支持 url(#id)")
    return root


def validate_svg_markup(svg: str, *, max_bytes: int = 28_672) -> None:
    _parse_svg(svg, max_bytes)


def validate_step_svg(payload: StepSvgPayload) -> None:
    count = len(payload.steps)
    if not 2 <= count <= 7 or [s.step for s in payload.steps] != list(
        range(1, count + 1)
    ):
        raise ValueError("需要从 1 连续编号的 2–7 步")
    root = _parse_svg(payload.svg)
    for node in root.iter():
        for attr, pattern in (
            ("data-step", r"[1-7](?:-[1-7])?"),
            ("data-say", r"[1-7]"),
        ):
            value = node.get(attr)
            if value is None:
                continue
            if not re.fullmatch(pattern, value):
                raise ValueError(f"{attr} 格式无效")
            bounds = value.split("-")
            if not int(bounds[0]) <= int(bounds[-1]) <= count:
                raise ValueError(f"{attr} 步号越界或倒置")

    validate_step_text_layout(root, count)


def _trusted_src(src: str) -> bool:
    url = urlsplit(src)
    return url.scheme == "https" and url.netloc.lower() in _CDN and "\\" not in src


class _WidgetHTML(HTMLParser):
    def handle_starttag(self, tag, attrs):
        if tag in {
            "iframe",
            "object",
            "embed",
            "base",
            "meta",
            "link",
            "foreignobject",
        }:
            raise ValueError("禁止嵌入外部页面或修改沙盒环境")
        for name, value in attrs:
            if name.startswith("on") or name in {
                "srcdoc",
                "xlink:href",
                "formaction",
                "action",
            }:
                raise ValueError("请在 js_init 中绑定事件，不使用内联事件或跳转")
            if name in {"href", "src"}:
                if tag == "script" and name == "src" and value and _trusted_src(value):
                    continue
                if tag == "script" or not value or not re.fullmatch(_FRAGMENT, value):
                    raise ValueError("禁止非白名单外部资源")
        if tag == "script" and not dict(attrs).get("src"):
            raise ValueError("请将脚本放入 js_functions 和 js_init")


# Only an async function body may contain await in a classic script. Ignore
# braces in comments and quoted strings when tracking nested function scopes.
_JS_TOKEN = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|"""
    r"\x60(?:\\.|[^\x60\\])*\x60|\basync\s+(?:function\b[^{}]*?|\([^{}]*?\)\s*=>\s*|\w+\s*=>\s*)\{|[{}]|\bawait\b",
    re.DOTALL,
)


def _check_script(js: str) -> None:
    scopes = []
    for token in _JS_TOKEN.finditer(js):
        part = token.group()
        if part == "{" or part.startswith("async"):
            scopes.append(part.startswith("async"))
        elif part == "}" and scopes:
            scopes.pop()
        elif part == "await" and not any(scopes):
            raise ValueError("经典脚本禁止顶层 await")
    code = re.sub(r"/\*.*?\*/", "", js, flags=re.DOTALL)
    if re.search(r"\bimport\b(?!\s*\()", code):
        raise ValueError("经典脚本禁止静态 import")
    for match in re.finditer(r"\bimport\s*\(", code):
        url = re.match(r"""\s*(['"])([^'"]+)\1\s*\)""", code[match.end() :])
        if not url or not _trusted_src(url[2]):
            raise ValueError("动态加载只允许白名单 CDN 的固定地址")


def validate_widget_payload(payload: InteractiveWidgetPayload) -> None:
    if not payload.html.strip() or not 180 <= payload.initial_height <= 760:
        raise ValueError("实验需要非空 HTML 与 180–760 的初始高度")
    if len(payload.model_dump_json().encode()) > 36 * 1024:
        raise ValueError("实验载荷超过 36KB")
    html = _WidgetHTML()
    try:
        html.feed(payload.html)
        html.close()
    except AssertionError as exc:
        raise ValueError("实验 HTML 声明无效") from exc
    for field in ("html", "css", "js_functions", "js_init"):
        code = re.sub(
            r"/\*.*?\*/", "", unescape(getattr(payload, field)), flags=re.DOTALL
        )
        if field == "html":
            code = re.sub(r"</?script\b[^>]*>", "", code, flags=re.IGNORECASE)
        if re.search(
            r"""(?ix)
            \b(?:fetch|XMLHttpRequest|WebSocket|localStorage|sessionStorage|indexedDB|sendBeacon|eval|(?-i:Function))\b
            | \b(?:document|window|globalThis|self)\s*(?:\??\.\s*)?(?:\[\s*['"\x60])?(?:cookie|parent|top)\b
            | \bcreateElement\s*\(\s*['"\x60]script\b
            | javascript\s*:|data\s*:\s*text/html|@import\b|\\(?:u|x)[0-9a-f{]
            | </?(?:script|style)\b
            """,
            code,
        ):
            raise ValueError("实验包含禁止的网络、存储、跨窗口访问或脚本注入")
    for js in (payload.js_functions, payload.js_init):
        _check_script(js)
