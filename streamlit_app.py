import os
import re
from io import BytesIO
from functools import lru_cache
from typing import List

import streamlit as st
import pdfplumber

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, PageBreak, Spacer

from docx import Document
from deep_translator import GoogleTranslator


def normalize_whitespace(s: str) -> str:
    s = s.replace("\x00", "")
    s = re.sub(r"(\w)-\s*\n(\w)", r"\1\2", s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def has_letters(s: str) -> bool:
    return re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", s) is not None


def chunk_text(text: str, max_chars: int) -> List[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        cut = text.rfind("\n", start, end)
        if cut == -1:
            cut = text.rfind(". ", start, end)
        if cut == -1 or cut <= start + 200:
            cut = end
        chunks.append(text[start:cut].strip())
        start = cut
    return [c for c in chunks if c]


@st.cache_resource
def get_translator():
    return GoogleTranslator(source="auto", target="es")


@lru_cache(maxsize=20000)
def translate_chunk_cached(ch: str, max_chars: int) -> str:
    ch = ch.strip()
    if not ch:
        return ""
    if not has_letters(ch):
        return ch
    try:
        t = get_translator().translate(ch)
        return t if isinstance(t, str) and t.strip() else ch
    except Exception:
        return ch


def translate_text(text: str, max_chars: int) -> str:
    chunks = chunk_text(text, max_chars=max_chars)
    if not chunks:
        return ""
    return "\n\n".join(translate_chunk_cached(ch, max_chars) for ch in chunks)


def extract_text_pdf_bytes(pdf_bytes: bytes) -> List[str]:
    pages = []
    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            pages.append(normalize_whitespace(page.extract_text() or ""))
    return pages


def write_pdf_bytes(pages_text: List[str]) -> bytes:
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.leading = 14

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=LETTER, title="Traducido al español")
    story = []

    for i, page_text in enumerate(pages_text, start=1):
        story.append(Paragraph(f"<b>Página {i}</b>", styles["Heading3"]))
        story.append(Spacer(1, 8))
        if not page_text.strip():
            page_text = "[Página sin texto detectable]"
        safe = (
            page_text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br/>")
        )
        story.append(Paragraph(safe, body))
        if i != len(pages_text):
            story.append(PageBreak())

    doc.build(story)
    return buf.getvalue()


def traducir_pdf_bytes(pdf_bytes: bytes, max_chars: int) -> bytes:
    pages = extract_text_pdf_bytes(pdf_bytes)
    translated_pages = [
        translate_text(p, max_chars=max_chars) if p.strip() else ""
        for p in pages
    ]
    return write_pdf_bytes(translated_pages)


def traducir_docx_bytes(docx_bytes: bytes, max_chars: int) -> bytes:
    doc = Document(BytesIO(docx_bytes))

    def traducir_parrafo(p):
        txt = normalize_whitespace(p.text)
        if txt:
            p.text = translate_text(txt, max_chars=max_chars)

    for p in doc.paragraphs:
        traducir_parrafo(p)

    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    traducir_parrafo(p)

    for section in doc.sections:
        for p in section.header.paragraphs:
            traducir_parrafo(p)
        for table in section.header.tables:
            for row in table.rows:
                for cell in row.cells:
                    for p in cell.paragraphs:
                        traducir_parrafo(p)

        for p in section.footer.paragraphs:
            traducir_parrafo(p)
        for table in section.footer.tables:
            for row in table.rows:
                for cell in row.cells:
                    for p in cell.paragraphs:
                        traducir_parrafo(p)

    out = BytesIO()
    doc.save(out)
    return out.getvalue()


st.set_page_config(page_title="Traductor PDF/DOCX → Español", layout="centered")
st.title("Traductor de PDF / Word (.docx) a Español")

max_chars = st.slider("Tamaño de bloque (caracteres)", 1000, 8000, 3500, 500)
up = st.file_uploader("Sube un .pdf o .docx", type=["pdf", "docx"])

if up:
    name = up.name
    ext = os.path.splitext(name.lower())[1]
    data = up.read()

    if st.button("Traducir"):
        with st.spinner("Traduciendo..."):
            if ext == ".pdf":
                out_bytes = traducir_pdf_bytes(data, max_chars=max_chars)
                out_name = "traducido_es.pdf"
                mime = "application/pdf"
            elif ext == ".docx":
                out_bytes = traducir_docx_bytes(data, max_chars=max_chars)
                out_name = "traducido_es.docx"
                mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            else:
                st.error("Formato no soportado")
                st.stop()

        st.success("Listo")
        st.download_button("Descargar", data=out_bytes, file_name=out_name, mime=mime)
