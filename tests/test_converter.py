"""Unit and smoke tests for MarkItDown Web converter and Streamlit app."""

from __future__ import annotations

import base64
import io
import os
import unittest
from types import SimpleNamespace

from PIL import Image
from markitdown import MarkItDown

import converter


def _make_png_bytes(width: int = 100, height: int = 50, color: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class FakeOCR:
    """Deterministic RapidOCR stub for unit tests."""

    def __init__(self, result: list | None = None) -> None:
        self.result = result
        self.calls: list[bytes] = []

    def __call__(self, image_bytes: bytes):
        self.calls.append(image_bytes)
        return self.result, None


class TestClipboardParsing(unittest.TestCase):
    def test_parse_clipboard_image_data_url(self) -> None:
        png_bytes = _make_png_bytes(40, 20)
        b64 = base64.b64encode(png_bytes).decode("ascii")
        payload = {
            "kind": "image",
            "mime": "image/png",
            "name": "../../evil-path/screenshot",
            "dataUrl": f"data:image/png;base64,{b64}",
        }

        decoded, filename, kind = converter.parse_clipboard_payload(payload)
        self.assertEqual(kind, "image")
        self.assertEqual(decoded, png_bytes)
        self.assertEqual(filename, "screenshot.png")

    def test_parse_clipboard_html_and_text(self) -> None:
        html_bytes, html_name, html_kind = converter.parse_clipboard_payload(
            {"kind": "html", "text": "<p>Hello <b>World</b></p>"}
        )
        self.assertEqual(html_kind, "html")
        self.assertEqual(html_name, "clipboard-snippet.html")
        self.assertIn(b"Hello", html_bytes)

        txt_bytes, txt_name, txt_kind = converter.parse_clipboard_payload(
            {"kind": "text", "text": "Plain text line"}
        )
        self.assertEqual(txt_kind, "text")
        self.assertEqual(txt_name, "clipboard-text.txt")
        self.assertEqual(txt_bytes, b"Plain text line")

    def test_parse_clipboard_rejects_invalid_payloads(self) -> None:
        with self.assertRaises(ValueError):
            converter.parse_clipboard_payload({"kind": "image", "dataUrl": "not-a-data-url"})
        with self.assertRaises(ValueError):
            converter.parse_clipboard_payload({"kind": "image", "dataUrl": "data:image/png;base64,!!!"})
        with self.assertRaises(ValueError):
            converter.parse_clipboard_payload({"kind": "text", "text": "   "})
        with self.assertRaises(ValueError):
            converter.parse_clipboard_payload({"kind": "unknown"})


class TestImageAndOCRFormatting(unittest.TestCase):
    def test_preprocess_upscales_small_and_caps_large(self) -> None:
        small_bytes = _make_png_bytes(200, 100)
        out_small, orig_small = converter.preprocess_image(small_bytes, upscale_small=True, min_edge=1200, max_edge=3200)
        self.assertEqual(orig_small, (200, 100))
        with Image.open(io.BytesIO(out_small)) as im:
            self.assertEqual(im.size, (400, 200))

        large_bytes = _make_png_bytes(4000, 2000)
        out_large, orig_large = converter.preprocess_image(large_bytes, upscale_small=True, min_edge=1200, max_edge=3200)
        self.assertEqual(orig_large, (4000, 2000))
        with Image.open(io.BytesIO(out_large)) as im:
            self.assertEqual(im.size, (3200, 1600))

    def test_preprocess_respects_exif_orientation(self) -> None:
        img = Image.new("RGB", (60, 30), color=(10, 20, 30))
        exif = img.getexif()
        exif[274] = 6  # Rotate 90 CW / 270 CCW on display
        buf = io.BytesIO()
        img.save(buf, format="JPEG", exif=exif.tobytes())

        _, orig_size = converter.preprocess_image(buf.getvalue(), upscale_small=False)
        self.assertEqual(orig_size, (30, 60))

    def test_format_ocr_lines_groups_rows_and_orders_left_to_right(self) -> None:
        # Row 1: "ColA" (x=10..50, y=10..30) and "ColB" (x=120..160, y=12..32)
        # Row 2: "Second" (x=10..70, y=60..80)
        detections = [
            [[[120, 12], [160, 12], [160, 32], [120, 32]], "ColB", 0.99],
            [[[10, 60], [70, 60], [70, 80], [10, 80]], "Second", 0.99],
            [[[10, 10], [50, 10], [50, 30], [10, 30]], "ColA", 0.99],
        ]
        formatted = converter.format_ocr_lines(detections, layout_aware=True)
        self.assertEqual(formatted, "ColA  ColB\nSecond")

        raw = converter.format_ocr_lines(detections, layout_aware=False)
        self.assertEqual(raw, "ColB\nSecond\nColA")


class TestConversion(unittest.TestCase):
    def test_convert_bytes_uses_memory_stream_without_creating_cwd_files(self) -> None:
        md = MarkItDown()
        ocr = FakeOCR()
        csv_data = b"name,score\nalice,95\nbob,88\n"
        target_name = "__should_not_exist_on_disk__.csv"

        result = converter.convert_bytes(csv_data, f"../{target_name}", md, ocr)
        self.assertFalse(os.path.exists(target_name))
        self.assertIn("alice", result.markdown)
        self.assertIn("95", result.markdown)
        self.assertEqual(result.source_name, target_name)

    def test_convert_bytes_html_and_image(self) -> None:
        md = MarkItDown()
        ocr = FakeOCR([[[[0, 0], [50, 0], [50, 20], [0, 20]], "Hello OCR", 0.98]])

        html_res = converter.convert_bytes(b"<h1>Title</h1><p>Body</p>", "snippet.html", md, ocr)
        self.assertIn("# Title", html_res.markdown)
        self.assertIn("Body", html_res.markdown)

        img_res = converter.convert_bytes(_make_png_bytes(100, 50), "screenshot.png", md, ocr)
        self.assertEqual(img_res.markdown, "Hello OCR")
        self.assertEqual(img_res.method, "RapidOCR")
        self.assertEqual(len(ocr.calls), 1)

    def test_convert_url_validation_and_delegation(self) -> None:
        stub_md = SimpleNamespace(convert=lambda url: SimpleNamespace(text_content=f"# From {url}"))
        res = converter.convert_url("https://example.com/page", stub_md)
        self.assertEqual(res.markdown, "# From https://example.com/page")
        self.assertEqual(res.source_name, "example.com")

        with self.assertRaises(ValueError):
            converter.convert_url("file:///etc/passwd", stub_md)

    def test_output_filename_for(self) -> None:
        self.assertEqual(converter.output_filename_for("dir/screenshot.png"), "screenshot.md")
        self.assertEqual(converter.output_filename_for(""), "converted.md")


class TestStreamlitAppSmoke(unittest.TestCase):
    def test_app_boots_cleanly(self) -> None:
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file("app.py", default_timeout=15)
        at.run()
        self.assertFalse(at.exception, msg=f"App raised unexpected exception: {at.exception}")
        self.assertTrue(any("MarkItDown Web Converter" in t.value for t in at.title))

    def test_app_renders_pasted_clipboard_image_source(self) -> None:
        from PIL import ImageDraw
        from streamlit.testing.v1 import AppTest

        img = Image.new("RGB", (320, 100), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((20, 35), "HELLO 123", fill=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        at = AppTest.from_file("app.py", default_timeout=30)
        at.session_state["active_source"] = {
            "kind": "bytes",
            "origin": "Clipboard",
            "name": "screenshot.png",
            "bytes": buf.getvalue(),
            "id": "clip-smoke-1",
        }
        at.run()
        self.assertFalse(at.exception, msg=f"App raised unexpected exception: {at.exception}")
        self.assertTrue(
            any("Source Preview" in sh.value for sh in at.subheader),
            msg="Expected side-by-side Source Preview subheader for pasted image",
        )


if __name__ == "__main__":
    unittest.main()
