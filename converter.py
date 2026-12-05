"""Conversion and OCR utilities for MarkItDown Web."""

from __future__ import annotations

import base64
import binascii
import io
import os
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import pypdfium2 as pdfium
from PIL import Image, ImageOps
from markitdown import MarkItDown
from rapidocr_onnxruntime import RapidOCR

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif"})

SUPPORTED_UPLOAD_EXTENSIONS = [
    "png",
    "jpg",
    "jpeg",
    "webp",
    "bmp",
    "tiff",
    "pdf",
    "docx",
    "pptx",
    "xlsx",
    "xls",
    "csv",
    "html",
    "htm",
    "json",
    "xml",
    "txt",
    "md",
    "epub",
    "ipynb",
    "msg",
    "zip",
]

MIME_TO_EXTENSION = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
    "text/html": ".html",
    "text/plain": ".txt",
}


@dataclass(frozen=True)
class ConversionResult:
    """Result of converting an uploaded file, pasted item, or URL to Markdown."""

    markdown: str
    source_name: str
    method: str
    elapsed_seconds: float
    details: str = ""


def preprocess_image(
    image_bytes: bytes,
    *,
    upscale_small: bool = True,
    min_edge: int = 1200,
    max_edge: int = 3200,
) -> tuple[bytes, tuple[int, int]]:
    """Normalize EXIF orientation and resize images safely for OCR.

    Small screenshots are upscaled up to 2x (clamped to ``max_edge``) so
    small UI/code fonts remain legible, while oversized camera photos are
    scaled down to avoid excessive memory usage.
    """
    with Image.open(io.BytesIO(image_bytes)) as raw_img:
        img = ImageOps.exif_transpose(raw_img).convert("RGB")
        orig_size = img.size
        width, height = orig_size
        longest = max(width, height)

        if upscale_small and longest < min_edge:
            scale = min(2.0, max_edge / longest)
            new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
            img = img.resize(new_size, Image.Resampling.LANCZOS)
        elif longest > max_edge:
            scale = max_edge / longest
            new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue(), orig_size


def format_ocr_lines(ocr_result: list[Any] | None, *, layout_aware: bool = True) -> str:
    """Format RapidOCR detections into readable text lines.

    When ``layout_aware`` is True, bounding boxes on roughly the same vertical
    baseline are grouped into a single line and ordered left-to-right.
    """
    if not ocr_result:
        return ""

    entries: list[tuple[float, float, float, float, str]] = []
    for item in ocr_result:
        if not item or len(item) < 2:
            continue
        box, text = item[0], str(item[1]).strip()
        if not text:
            continue
        if not layout_aware or not box or len(box) < 4:
            entries.append((0.0, 0.0, 0.0, 0.0, text))
            continue

        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)
        y_center = (y_min + y_max) / 2.0
        height = max(1.0, y_max - y_min)
        entries.append((y_center, x_min, x_max, height, text))

    if not entries:
        return ""

    if not layout_aware:
        return "\n".join(entry[4] for entry in entries)

    # Sort top-to-bottom, then left-to-right before grouping into visual rows.
    entries.sort(key=lambda item: (item[0], item[1]))

    rows: list[list[tuple[float, float, float, float, str]]] = []
    row_centers: list[float] = []
    row_heights: list[float] = []

    for entry in entries:
        y_center, _, _, height, _ = entry
        if rows and abs(y_center - row_centers[-1]) <= max(row_heights[-1], height) * 0.55:
            rows[-1].append(entry)
            count = len(rows[-1])
            row_centers[-1] = ((row_centers[-1] * (count - 1)) + y_center) / count
            row_heights[-1] = max(row_heights[-1], height)
        else:
            rows.append([entry])
            row_centers.append(y_center)
            row_heights.append(height)

    lines: list[str] = []
    for row in rows:
        row.sort(key=lambda item: item[1])
        parts = [row[0][4]]
        prev_x_max = row[0][2]
        for _, x_min, x_max, height, text in row[1:]:
            gap = x_min - prev_x_max
            # Preserve noticeable column gaps with an extra space.
            separator = "  " if gap > height * 1.2 else " "
            parts.append(separator + text)
            prev_x_max = max(prev_x_max, x_max)
        lines.append("".join(parts))

    return "\n".join(lines)


def _run_image_ocr(
    image_bytes: bytes,
    ocr: RapidOCR,
    *,
    upscale_small: bool = True,
    layout_aware: bool = True,
) -> tuple[str, tuple[int, int]]:
    processed_bytes, orig_size = preprocess_image(image_bytes, upscale_small=upscale_small)
    ocr_result, _ = ocr(processed_bytes)
    text = format_ocr_lines(ocr_result, layout_aware=layout_aware)
    return text, orig_size


def _ocr_pdf_pages(
    pdf_bytes: bytes,
    ocr: RapidOCR,
    *,
    upscale_small: bool = True,
    layout_aware: bool = True,
    max_pages: int = 30,
) -> tuple[str, int]:
    """Render PDF pages with pypdfium2 and run OCR on each page."""
    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        total_pages = len(doc)
        pages_to_process = min(total_pages, max_pages)
        page_sections: list[str] = []
        for idx in range(pages_to_process):
            page = doc[idx]
            try:
                bitmap = page.render(scale=2.0)
                pil_img = bitmap.to_pil()
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                page_text, _ = _run_image_ocr(
                    buf.getvalue(),
                    ocr,
                    upscale_small=upscale_small,
                    layout_aware=layout_aware,
                )
                if page_text.strip():
                    page_sections.append(f"## Page {idx + 1}\n\n{page_text.strip()}")
            finally:
                page.close()
    finally:
        doc.close()

    return "\n\n".join(page_sections), pages_to_process


def convert_bytes(
    data: bytes,
    filename: str,
    md: MarkItDown,
    ocr: RapidOCR,
    *,
    upscale_small: bool = True,
    layout_aware: bool = True,
    pdf_ocr_fallback: bool = True,
) -> ConversionResult:
    """Convert raw file bytes in memory without writing temporary files to CWD."""
    start = time.perf_counter()
    safe_name = os.path.basename(filename) or "input"
    ext = os.path.splitext(safe_name)[1].lower()

    if ext in IMAGE_EXTENSIONS:
        markdown, (width, height) = _run_image_ocr(
            data,
            ocr,
            upscale_small=upscale_small,
            layout_aware=layout_aware,
        )
        return ConversionResult(
            markdown=markdown,
            source_name=safe_name,
            method="RapidOCR",
            elapsed_seconds=time.perf_counter() - start,
            details=f"{width}×{height} px",
        )

    stream = io.BytesIO(data)
    result = md.convert_stream(stream, file_extension=ext or None)
    markdown = result.text_content or ""
    method = "MarkItDown"
    details = ext.lstrip(".").upper() or "Stream"

    if ext == ".pdf" and pdf_ocr_fallback and not markdown.strip():
        ocr_markdown, pages = _ocr_pdf_pages(
            data,
            ocr,
            upscale_small=upscale_small,
            layout_aware=layout_aware,
        )
        if ocr_markdown.strip():
            markdown = ocr_markdown
            method = "PDF OCR Fallback"
            details = f"{pages} page(s) OCR'd"

    return ConversionResult(
        markdown=markdown,
        source_name=safe_name,
        method=method,
        elapsed_seconds=time.perf_counter() - start,
        details=details,
    )


def convert_url(url: str, md: MarkItDown) -> ConversionResult:
    """Convert a web, YouTube, Wikipedia, or RSS URL using MarkItDown."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Please enter a valid http:// or https:// URL.")

    start = time.perf_counter()
    result = md.convert(cleaned)
    return ConversionResult(
        markdown=result.text_content or "",
        source_name=parsed.netloc,
        method="MarkItDown URL",
        elapsed_seconds=time.perf_counter() - start,
        details=cleaned,
    )


def parse_clipboard_payload(payload: dict[str, Any]) -> tuple[bytes, str, str]:
    """Decode a clipboard component payload into ``(data_bytes, filename, kind)``.

    Raises ``ValueError`` if the payload is malformed or empty.
    """
    if not isinstance(payload, dict):
        raise ValueError("Invalid clipboard payload.")

    kind = str(payload.get("kind") or "").lower()
    if kind == "image":
        data_url = str(payload.get("dataUrl") or "")
        if "," not in data_url:
            raise ValueError("Clipboard image payload did not contain image data.")
        header, b64_data = data_url.split(",", 1)
        mime = str(payload.get("mime") or "").lower()
        if not mime and header.startswith("data:") and ";" in header:
            mime = header[5:].split(";", 1)[0].lower()
        ext = MIME_TO_EXTENSION.get(mime, ".png")
        raw_name = os.path.basename(str(payload.get("name") or "").strip())
        if not raw_name:
            raw_name = f"screenshot{ext}"
        elif not os.path.splitext(raw_name)[1]:
            raw_name = f"{raw_name}{ext}"
        try:
            image_bytes = base64.b64decode(b64_data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Failed to decode pasted image data.") from exc
        if not image_bytes:
            raise ValueError("Pasted image was empty.")
        return image_bytes, raw_name, "image"

    if kind == "html":
        html_text = str(payload.get("text") or "")
        if not html_text.strip():
            raise ValueError("Clipboard HTML was empty.")
        return html_text.encode("utf-8"), "clipboard-snippet.html", "html"

    if kind == "text":
        plain_text = str(payload.get("text") or "")
        if not plain_text.strip():
            raise ValueError("Clipboard text was empty.")
        return plain_text.encode("utf-8"), "clipboard-text.txt", "text"

    raise ValueError(f"Unsupported clipboard item kind: {kind or 'unknown'}")


def output_filename_for(source_name: str) -> str:
    """Build a clean ``.md`` download filename from a source name."""
    stem = os.path.splitext(os.path.basename(source_name))[0].strip() or "converted"
    return f"{stem}.md"
