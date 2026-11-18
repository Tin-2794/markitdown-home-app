import io
import os
from PIL import Image
import streamlit as st
from markitdown import MarkItDown
from rapidocr_onnxruntime import RapidOCR

st.set_page_config(page_title="MarkItDown Web UI", layout="centered")
st.title("MarkItDown Web Converter")

@st.cache_resource
def load_engines():
    return MarkItDown(), RapidOCR()

md, ocr = load_engines()

uploaded_file = st.file_uploader(
    "Choose a file",
    type=["pdf", "docx", "pptx", "xlsx", "csv", "html", "json", "jpg", "jpeg", "png"]
)

if uploaded_file is not None:
    ext = os.path.splitext(uploaded_file.name)[1].lower()

    with st.spinner("Converting to Markdown..."):
        try:
            if ext in [".jpg", ".jpeg", ".png"]:
                # Upscale 2x so small UI/code fonts are read cleanly
                img = Image.open(io.BytesIO(uploaded_file.getvalue())).convert("RGB")
                img_upscaled = img.resize((img.width * 2, img.height * 2), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                img_upscaled.save(buf, format="PNG")

                ocr_result, _ = ocr(buf.getvalue())
                markdown_text = "\n".join([line[1] for line in ocr_result]) if ocr_result else ""
            else:
                with open(uploaded_file.name, "wb") as f:
                    f.write(uploaded_file.getbuffer())
                try:
                    result = md.convert(uploaded_file.name)
                    markdown_text = result.text_content
                finally:
                    if os.path.exists(uploaded_file.name):
                        os.remove(uploaded_file.name)

            if not markdown_text.strip():
                st.warning("No text could be extracted from this file.")
            else:
                st.success("Conversion Successful!")
                st.download_button(
                    label="📥 Download Markdown File",
                    data=markdown_text,
                    file_name=f"{os.path.splitext(uploaded_file.name)[0]}.md",
                    mime="text/markdown"
                )
                st.subheader("Preview:")
                st.code(markdown_text, language="markdown")

        except Exception as e:
            st.error(f"An error occurred: {e}")
