"""MarkItDown Web UI — Clipboard-first & multi-format Markdown converter."""

from __future__ import annotations

import hashlib
import os

import streamlit as st
from markitdown import MarkItDown
from rapidocr_onnxruntime import RapidOCR

from clipboard_component import clipboard_paste_zone
from converter import (
    ConversionResult,
    IMAGE_EXTENSIONS,
    SUPPORTED_UPLOAD_EXTENSIONS,
    convert_bytes,
    convert_url,
    output_filename_for,
    parse_clipboard_payload,
)

st.set_page_config(
    page_title="MarkItDown Web UI",
    page_icon="📝",
    layout="wide",
)


@st.cache_resource
def load_engines() -> tuple[MarkItDown, RapidOCR]:
    """Load and cache MarkItDown and RapidOCR engine instances."""
    return MarkItDown(), RapidOCR()


@st.cache_data(show_spinner=False, max_entries=32)
def convert_bytes_cached(
    data: bytes,
    filename: str,
    upscale_small: bool,
    layout_aware: bool,
    pdf_ocr_fallback: bool,
) -> ConversionResult:
    """Cache conversions so UI interactions (download, tabs, edits) don't rerun OCR."""
    md, ocr = load_engines()
    return convert_bytes(
        data,
        filename,
        md,
        ocr,
        upscale_small=upscale_small,
        layout_aware=layout_aware,
        pdf_ocr_fallback=pdf_ocr_fallback,
    )


@st.cache_data(show_spinner=False, max_entries=16)
def convert_url_cached(url: str) -> ConversionResult:
    """Cache URL conversions across UI reruns."""
    md, _ = load_engines()
    return convert_url(url, md)


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _render_sidebar() -> tuple[bool, bool, bool]:
    with st.sidebar:
        st.header("Conversion Options")
        upscale_small = st.toggle(
            "Upscale small screenshots (up to 2×)",
            value=True,
            help="Improves OCR accuracy on small UI/code screenshots while capping large photos.",
        )
        layout_aware = st.toggle(
            "Layout-aware OCR line grouping",
            value=True,
            help="Groups text boxes on the same horizontal row and preserves reading order.",
        )
        pdf_ocr_fallback = st.toggle(
            "OCR fallback for scanned PDFs",
            value=True,
            help="Automatically runs RapidOCR on PDF pages when no selectable text is found.",
        )

        st.divider()
        with st.expander("Supported Formats"):
            st.markdown(
                "**Clipboard:** Screenshots (`PNG`/`JPEG`), copied images, HTML snippets, plain text\n\n"
                "**Images (OCR):** `png`, `jpg`, `jpeg`, `webp`, `bmp`, `tiff`\n\n"
                "**Documents & Data:** `pdf`, `docx`, `pptx`, `xlsx`, `xls`, `csv`, `html`, `json`, `xml`, `txt`, `md`, `epub`, `ipynb`, `msg`, `zip`\n\n"
                "**URLs:** Web pages, YouTube links, Wikipedia, RSS feeds"
            )

    return upscale_small, layout_aware, pdf_ocr_fallback


def _sync_active_source() -> None:
    """Track the most recent input (clipboard paste, file upload, or URL)."""
    if "active_source" not in st.session_state:
        st.session_state["active_source"] = None
    if "last_upload_sig" not in st.session_state:
        st.session_state["last_upload_sig"] = None
    if "clipboard_error" not in st.session_state:
        st.session_state["clipboard_error"] = None

    active = st.session_state["active_source"]
    hint = (
        f"Active: {active['name']} — press Ctrl+V (or Cmd+V) anytime to replace with a new screenshot."
        if active and active.get("origin") == "Clipboard"
        else None
    )

    pasted_payload = clipboard_paste_zone(key="clipboard_paste_zone", hint=hint)
    if pasted_payload is not None:
        try:
            data_bytes, filename, _ = parse_clipboard_payload(pasted_payload)
            digest = hashlib.sha256(data_bytes).hexdigest()[:12]
            st.session_state["active_source"] = {
                "kind": "bytes",
                "origin": "Clipboard",
                "name": filename,
                "bytes": data_bytes,
                "id": f"clip-{digest}-{pasted_payload.get('ts', '')}",
            }
            st.session_state["clipboard_error"] = None
        except ValueError as exc:
            st.session_state["clipboard_error"] = str(exc)

    col_upload, col_url = st.columns([3, 2], gap="medium")

    with col_upload:
        uploaded_file = st.file_uploader(
            "Or upload a file",
            type=SUPPORTED_UPLOAD_EXTENSIONS,
            help="Supports images, PDFs, Office docs, HTML, JSON, EPUB, notebooks, ZIPs, and more.",
        )

    with col_url:
        with st.form("url_form", clear_on_submit=False):
            url_value = st.text_input(
                "Or convert a URL",
                placeholder="https://example.com or YouTube link",
            )
            url_submitted = st.form_submit_button("Convert URL", width="stretch")

    if uploaded_file is not None:
        sig = getattr(uploaded_file, "file_id", None) or (
            uploaded_file.name,
            uploaded_file.size,
        )
        if sig != st.session_state["last_upload_sig"]:
            st.session_state["last_upload_sig"] = sig
            data_bytes = uploaded_file.getvalue()
            digest = hashlib.sha256(data_bytes).hexdigest()[:12]
            st.session_state["active_source"] = {
                "kind": "bytes",
                "origin": "File Upload",
                "name": uploaded_file.name,
                "bytes": data_bytes,
                "id": f"file-{digest}",
            }
            st.session_state["clipboard_error"] = None
    else:
        if st.session_state["last_upload_sig"] is not None:
            st.session_state["last_upload_sig"] = None
            if (
                st.session_state["active_source"]
                and st.session_state["active_source"].get("origin") == "File Upload"
            ):
                st.session_state["active_source"] = None

    if url_submitted:
        cleaned_url = url_value.strip()
        if cleaned_url:
            st.session_state["active_source"] = {
                "kind": "url",
                "origin": "URL",
                "name": cleaned_url,
                "url": cleaned_url,
                "id": f"url-{hashlib.sha256(cleaned_url.encode('utf-8')).hexdigest()[:12]}",
            }
            st.session_state["clipboard_error"] = None
        else:
            st.warning("Please enter a URL before clicking Convert URL.")


def _render_result(
    active: dict,
    result: ConversionResult,
) -> None:
    markdown_text = result.markdown
    source_ext = os.path.splitext(active["name"])[1].lower()
    is_image = active["kind"] == "bytes" and source_ext in IMAGE_EXTENSIONS

    header_col, clear_col = st.columns([6, 1])
    with header_col:
        size_part = f" · {_format_size(len(active['bytes']))}" if active["kind"] == "bytes" else ""
        details_part = f" · {result.details}" if result.details else ""
        st.caption(
            f"**Source:** {active['origin']} (`{active['name']}`{size_part}) · "
            f"**Engine:** {result.method}{details_part} · "
            f"**Time:** {result.elapsed_seconds:.2f}s"
        )
    with clear_col:
        if st.button("🗑️ Clear", width="stretch"):
            st.session_state["active_source"] = None
            st.rerun()

    if not markdown_text.strip():
        if is_image:
            preview_col, msg_col = st.columns([2, 3], gap="large")
            with preview_col:
                st.image(active["bytes"], caption=active["name"], width="stretch")
            with msg_col:
                st.warning("No text could be extracted from this image.")
        else:
            st.warning("No text could be extracted from this input.")
        return

    def _render_markdown_panel() -> None:
        lines = len(markdown_text.splitlines())
        words = len(markdown_text.split())
        chars = len(markdown_text)

        dl_col, stats_col = st.columns([2, 4])
        with dl_col:
            st.download_button(
                label="📥 Download Markdown",
                data=markdown_text,
                file_name=output_filename_for(result.source_name),
                mime="text/markdown",
                width="stretch",
                type="primary",
                on_click="ignore",
            )
        with stats_col:
            st.markdown(
                f"<div style='padding-top:0.45rem;opacity:0.8;font-size:0.9rem;'>"
                f"{lines} lines · {words} words · {chars} chars"
                f"</div>",
                unsafe_allow_html=True,
            )

        tab_raw, tab_rendered, tab_edit = st.tabs(["Raw Markdown", "Rendered Preview", "Edit & Download"])
        with tab_raw:
            st.code(markdown_text, language="markdown")
        with tab_rendered:
            st.markdown(markdown_text)
        with tab_edit:
            edited = st.text_area(
                "Edit Markdown before downloading",
                value=markdown_text,
                height=360,
                key=f"editor_{active['id']}",
            )
            st.download_button(
                label="📥 Download Edited Markdown",
                data=edited,
                file_name=output_filename_for(result.source_name),
                mime="text/markdown",
                on_click="ignore",
            )

    if is_image:
        preview_col, output_col = st.columns([2, 3], gap="large")
        with preview_col:
            st.subheader("Source Preview")
            st.image(active["bytes"], caption=active["name"], width="stretch")
        with output_col:
            st.subheader("Extracted Markdown")
            _render_markdown_panel()
    else:
        st.subheader("Converted Markdown")
        _render_markdown_panel()


def main() -> None:
    st.title("MarkItDown Web Converter")
    st.caption(
        "Screenshot & paste directly with Ctrl+V / Cmd+V, drop an image, upload documents, or convert a URL."
    )

    upscale_small, layout_aware, pdf_ocr_fallback = _render_sidebar()
    _sync_active_source()

    if st.session_state.get("clipboard_error"):
        st.error(st.session_state["clipboard_error"])

    active = st.session_state.get("active_source")
    if not active:
        return

    st.divider()
    with st.spinner("Converting to Markdown..."):
        try:
            if active["kind"] == "bytes":
                result = convert_bytes_cached(
                    active["bytes"],
                    active["name"],
                    upscale_small,
                    layout_aware,
                    pdf_ocr_fallback,
                )
            else:
                result = convert_url_cached(active["url"])
        except Exception as exc:
            st.error(f"Conversion failed: {exc}")
            return

    _render_result(active, result)


if __name__ == "__main__":
    main()
