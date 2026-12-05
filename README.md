# MarkItDown Web Converter

A Streamlit web interface for converting screenshots, clipboard content, documents, and URLs to Markdown using [MarkItDown](https://github.com/microsoft/markitdown) and [RapidOCR](https://github.com/RapidAI/RapidOCR).

## Features

- **Clipboard-first workflow:** Take a screenshot and press `Ctrl+V` / `Cmd+V` anywhere on the page (or click **Paste from Clipboard** / drag-and-drop an image onto the paste zone) without saving a file first. Also supports pasted HTML snippets and plain text.
- **Multi-format file uploads:** Supports `png`, `jpg`, `jpeg`, `webp`, `bmp`, `tiff`, `pdf`, `docx`, `pptx`, `xlsx`, `xls`, `csv`, `html`, `json`, `xml`, `txt`, `md`, `epub`, `ipynb`, `msg`, and `zip`.
- **Smart OCR & scanned PDF fallback:** Automatically normalizes EXIF orientation, upscales small screenshots (up to 2×, capped for large images), preserves row/column reading order, and falls back to page-by-page OCR on scanned PDFs with no selectable text.
- **URL conversion:** Convert web pages, YouTube links, Wikipedia articles, and RSS feeds directly to Markdown.
- **Rich preview & editing:** View side-by-side image previews, switch between **Raw Markdown**, **Rendered Preview**, and **Edit & Download** tabs, with cached results so UI actions don't rerun conversion.

## Getting Started

Run the app with `uv`:

```bash
uv run streamlit run app.py
```

Run the test suite:

```bash
uv run python -m unittest discover -s tests -v
```
