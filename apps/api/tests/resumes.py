"""Generated resume files for tests (test fixtures only; the people are fictional)."""

import io
import zipfile

from tests.pdfs import make_pdf

STUDENT_LINES = [
    "Asha Example",
    "asha@example.test | +91 98765 43210 | github.com/asha-example",
    "SUMMARY",
    "Final-year computer science student who builds data pipelines.",
    "TECHNICAL SKILLS",
    "Python, SQL, PostgreSQL, Apache Spark, Airflow, Docker, Git",
    "EXPERIENCE",
    "- Data engineering intern: built ETL pipelines in Python processing 2M rows a day",
    "- Cut report generation time by 40% by moving queries to PostgreSQL",
    "- Containerised three services with Docker for the analytics team",
    "PROJECTS",
    "- Airflow DAGs scheduling 12 daily jobs for a college placement dashboard",
    "- Spark job that deduplicates 500k records",
    "EDUCATION",
    "B.Tech Computer Science, Example Institute of Technology, 2026, CGPA 8.4",
    "INTERESTS",
    "Chess, cricket",
]
# Filler so the length check passes (250-1000 words).
FILLER = [
    "Worked with classmates on coursework in databases, operating systems, computer networks "
    "and algorithms, writing reports and presenting results to faculty every semester."
] * 18


def _with_filler() -> list[str]:
    """Filler goes into the summary (after line 4), so experience keeps only its bullets."""
    return STUDENT_LINES[:4] + FILLER + STUDENT_LINES[4:]


def student_pdf(extra: list[str] | None = None) -> bytes:
    lines = _with_filler() + (extra or [])
    return make_pdf([(line, 9, line.isupper()) for line in lines])


def docx_bytes(paragraphs: list[str], *, document_xml: bytes | None = None) -> bytes:
    """A minimal valid DOCX (the parts Word requires to open it)."""
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{p}</w:t></w:r></w:p>' for p in paragraphs)
    xml = (
        document_xml
        or (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body}</w:body></w:document>"
        ).encode()
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?><Types '
            'xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def student_docx() -> bytes:
    return docx_bytes(_with_filler())


def zip_bomb_docx(uncompressed_bytes: int) -> bytes:
    """A DOCX whose document.xml expands to `uncompressed_bytes` (compresses to almost
    nothing)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", b"<w:document>" + b" " * uncompressed_bytes)
    return buf.getvalue()


def _rasterise(
    pdf: bytes, dpi: int, blur: int = 0, noise: float = 0.0, seed: int = 7
) -> list[bytes]:
    """Render each page of a PDF to JPEG bytes, optionally degraded (blur, noise)."""
    import cv2
    import numpy as np
    import pymupdf

    pages = []
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
            if blur:
                img = cv2.GaussianBlur(img, (blur * 2 + 1, blur * 2 + 1), 0)
            if noise:
                rng = np.random.default_rng(seed)
                img = np.clip(img + rng.normal(0, noise, img.shape), 0, 255).astype(np.uint8)
            # JPEG, like most real scans (and small enough for the 5 MB upload limit).
            ok, png = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
            assert ok
            pages.append(png.tobytes())
    return pages


def image_pdf(pngs: list[bytes], text_pages: dict[int, bytes] | None = None) -> bytes:
    """A PDF whose pages are images (a scan), optionally with some text-layer pages."""
    import pymupdf

    out = pymupdf.open()
    for i, png in enumerate(pngs):
        if text_pages and i in text_pages:
            with pymupdf.open(stream=text_pages[i], filetype="pdf") as src:
                out.insert_pdf(src, from_page=0, to_page=0)
            continue
        page = out.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=png)
    data: bytes = out.tobytes()
    out.close()
    return data


def scanned_student_pdf(dpi: int = 200, blur: int = 0, noise: float = 0.0) -> bytes:
    """The student resume as an image-only PDF (like a scan), at a given quality."""
    return image_pdf(_rasterise(student_pdf(), dpi, blur, noise))


def vector_text_resume_pdf() -> bytes:
    """Synthetic resume with outlined vector text, no PDF text layer and no images."""
    import pymupdf
    from PIL import Image, ImageDraw, ImageFont

    lines = [
        "SUMMARY",
        "DATA ENGINEER INTERN",
        "TECHNICAL SKILLS",
        "PYTHON SQL POSTGRESQL",
        "APACHE SPARK AIRFLOW DOCKER GIT",
        "EXPERIENCE",
        "BUILT DATA PIPELINES WITH PYTHON",
        "AUTOMATED JOBS USING AIRFLOW",
        "PROJECTS",
        "SPARK AND KAFKA DATA SYSTEMS",
        "KUBERNETES PLATFORM DEVELOPMENT",
        "EDUCATION",
        "COMPUTER SCIENCE GRADUATE",
    ]
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    font = ImageFont.load_default(size=18)
    x_scale, y_scale = 1.0, 2.2
    x0, y0, line_gap = 48.0, 36.0, 46.0
    for line_no, line in enumerate(lines):
        mask = Image.new("L", (1400, 64), 255)
        ImageDraw.Draw(mask).text((0, 0), line, fill=0, font=font)
        bounds = mask.getbbox()
        assert bounds is not None
        mask = mask.crop(bounds)
        pixels = mask.load()
        for row in range(mask.height):
            col = 0
            while col < mask.width:
                if pixels[col, row] > 128:
                    col += 1
                    continue
                start = col
                while col < mask.width and pixels[col, row] <= 128:
                    col += 1
                left = x0 + start * x_scale
                top = y0 + line_no * line_gap + row * y_scale
                page.draw_rect(
                    pymupdf.Rect(left, top, x0 + col * x_scale, top + y_scale),
                    color=None,
                    fill=(0, 0, 0),
                )
    data = doc.tobytes()
    doc.close()
    return data


def dense_vector_art_pdf() -> bytes:
    """Synthetic scatter-plot artwork with many small paths but no text-like baselines."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    for index in range(160):
        x = 40 + (index % 15) * 35
        y = 45 + (index * 83 % 650)
        size = 2.5 + (index % 3) * 0.5
        page.draw_rect(
            pymupdf.Rect(x, y, x + size, y + size),
            color=None,
            fill=(0, 0, 0),
        )
    data = doc.tobytes()
    doc.close()
    return data


def mixed_student_pdf() -> bytes:
    """Page 1 has a text layer, page 2 is an image of the projects/education part."""
    first = make_pdf([(line, 9, line.isupper()) for line in _with_filler()[:24]])
    second = make_pdf([(line, 9, line.isupper()) for line in _with_filler()[24:]])
    return image_pdf([b"", _rasterise(second, 200)[0]], text_pages={0: first})
