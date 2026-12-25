"""Extract textbook text and stable, document-local source references."""

import re
from dataclasses import dataclass
from threading import Lock

from app.domain.models import TextChunk

_PDF_LOCK = Lock()
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+)$", re.MULTILINE)
_MATH = re.compile(
    r"\$\$.*?\$\$|\\\[.*?\\\]|\\\(.*?\\\)|(?<!\\)\$[^\n$]+(?<!\\)\$", re.DOTALL
)


class DocumentParseError(ValueError):
    pass


@dataclass
class Document:
    raw_text: str
    chunks: list[TextChunk]


def _pdf_pages(data: bytes) -> list[str]:
    if b"%PDF-" not in data[:1024]:
        raise DocumentParseError("PDF 文件损坏或格式不正确。")
    # PyMuPDF uses process-wide state. Serialize access across worker threads.
    with _PDF_LOCK:
        import pymupdf
        import pymupdf4llm

        try:
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass:
                    raise DocumentParseError("PDF 已加密，请先解密。")
                if not any(page.get_text().strip() for page in doc):
                    raise DocumentParseError(
                        "PDF 缺少可读取的文本层，请先对扫描件进行 OCR。"
                    )
                pages = pymupdf4llm.to_markdown(
                    doc, page_chunks=True, use_ocr=False, show_progress=False
                )
                return [page["text"].strip() for page in pages]
        except DocumentParseError:
            raise
        except Exception as exc:
            raise DocumentParseError("无法解析 PDF，请检查文件是否损坏。") from exc


def _sections(text: str):
    levels = {}
    start = 0
    for match in _HEADING.finditer(text):
        if text[start : match.start()].strip():
            yield " / ".join(levels.values()), text[start : match.start()].strip()
        depth = len(match[1])
        levels = {k: v for k, v in levels.items() if k < depth}
        levels[depth] = match[2].strip()
        start = match.start()
    if text[start:].strip():
        yield " / ".join(levels.values()), text[start:].strip()


def _split(text: str):
    """Prefer paragraph and sentence boundaries, leaving display math intact."""
    start = 0
    spans = iter(_MATH.finditer(text))
    formula = next(spans, None)
    while len(text) - start > 1200:
        end = min(start + 1200, len(text) - 600)
        for sep in ("\n", "。", "！", "？", " "):
            pos = text.rfind(sep, start + 599, end)
            if pos != -1:
                end = pos + 1
                break
        while formula and formula.end() <= end:
            formula = next(spans, None)
        if formula and formula.start() < end:
            end = formula.start() if formula.start() > start else formula.end()
        yield text[start:end]
        start = end
    if start < len(text):
        yield text[start:]


def parse_document(data: bytes, source_format: str) -> Document:
    if source_format == "pdf":
        pages = _pdf_pages(data)
        text = "\n\n".join(pages)
    else:
        try:
            text = data.decode("utf-8-sig").replace("\r\n", "\n").strip()
        except UnicodeDecodeError as exc:
            raise DocumentParseError("教材编码无法识别，请使用 UTF-8 文本。") from exc
        pages = [text]
    if not text.strip():
        raise DocumentParseError("教材为空，请提供可读取的文本。")
    if re.search(r"[\x00-\x08\x0b\x0e-\x1f\ufffd]", text):
        raise DocumentParseError("教材包含乱码或无法识别的字符，请检查文件。")

    chunks = []
    for number, page in enumerate(pages, 1):
        for heading, section in _sections(page):
            location = (
                f"第 {number} 页" if source_format == "pdf" else heading or "正文"
            )
            for part in _split(section):
                if part.strip():
                    chunks.append(
                        TextChunk(
                            chunk_id=f"chunk_{len(chunks) + 1:04d}",
                            page_or_section=location,
                            heading=heading,
                            text=part.strip(),
                        )
                    )
    return Document(text, chunks)
