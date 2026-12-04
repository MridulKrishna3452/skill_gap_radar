"""Create an on-demand, selectable and reflowed PDF from immutable Cowork text."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf

pymupdf_api: Any = pymupdf

MAX_RESUME_CHARS = 60_000
MAX_PAGES = 8
MAX_PDF_BYTES = 8 * 1024 * 1024
PAGE_WIDTH, PAGE_HEIGHT = 595.0, 842.0  # A4, points
LEFT, RIGHT, TOP, FOOTER = 52.0, 52.0, 48.0, 44.0
NAVY = (0.12, 0.19, 0.29)
TEAL = (0.02, 0.43, 0.46)
TEXT = (0.14, 0.17, 0.21)
MUTED = (0.38, 0.42, 0.47)
LIGHT = (0.91, 0.95, 0.95)
SECTION_NAMES = {
    "summary",
    "profile",
    "objective",
    "experience",
    "work experience",
    "professional experience",
    "employment",
    "education",
    "skills",
    "technical skills",
    "projects",
    "certifications",
    "certificates",
    "achievements",
    "awards",
    "publications",
    "languages",
    "interests",
    "volunteering",
    "volunteer experience",
    "coursework",
    "references",
}
MARKER_RE = re.compile(r"^\s*(?:([-*•])|([0-9]+[.)]))\s+(.*)$")


class PdfExportError(ValueError):
    """Safe content or deployment limit for an exportable resume."""


@dataclass(frozen=True)
class GeneratedResumePdf:
    content: bytes
    page_count: int


def _font_paths() -> tuple[Path, Path]:
    candidates = (
        (
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("C:/Windows/Fonts/arialbd.ttf"),
        ),
        (
            Path("C:/Windows/Fonts/segoeui.ttf"),
            Path("C:/Windows/Fonts/segoeuib.ttf"),
        ),
        (
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ),
        (
            Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
            Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"),
        ),
    )
    for regular, bold in candidates:
        if regular.is_file() and bold.is_file():
            return regular, bold
    raise PdfExportError("A Unicode-capable font is not installed on the export service")


def _wrap(text: str, font: Any, size: float, width: float) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    line = ""
    for word in words:
        candidate = f"{line} {word}".strip()
        if font.text_length(candidate, fontsize=size) <= width:
            line = candidate
            continue
        if line:
            lines.append(line)
            line = ""
        if font.text_length(word, fontsize=size) <= width:
            line = word
            continue
        piece = ""
        for character in word:
            if piece and font.text_length(piece + character, fontsize=size) > width:
                lines.append(piece)
                piece = character
            else:
                piece += character
        line = piece
    if line:
        lines.append(line)
    return lines


class _Layout:
    def __init__(self, document: Any, regular_path: Path, bold_path: Path) -> None:
        self.document = document
        self.regular_path = regular_path
        self.bold_path = bold_path
        self.regular = pymupdf_api.Font(fontfile=str(regular_path))
        self.bold = pymupdf_api.Font(fontfile=str(bold_path))
        self.name = "Resume"
        self.page: Any = None
        self.y = TOP
        self.new_page(first=True)

    def new_page(self, *, first: bool = False) -> None:
        if len(self.document) >= MAX_PAGES:
            raise PdfExportError(f"Resume exceeds the {MAX_PAGES}-page export limit")
        self.page = self.document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
        self.page.insert_font(fontname="SGRRegular", fontfile=str(self.regular_path))
        self.page.insert_font(fontname="SGRBold", fontfile=str(self.bold_path))
        page = self.page
        page.draw_rect(pymupdf_api.Rect(0, 0, PAGE_WIDTH, 7), color=TEAL, fill=TEAL)
        if first:
            self.y = TOP + 22
        else:
            page.insert_text(
                (LEFT, TOP + 9),
                self.name,
                fontname="SGRBold",
                fontsize=9,
                color=NAVY,
            )
            self.y = TOP + 25

    def ensure(self, height: float) -> None:
        if self.y + height > PAGE_HEIGHT - FOOTER:
            self.new_page()

    def text_line(
        self,
        text: str,
        *,
        x: float = LEFT,
        width: float = PAGE_WIDTH - LEFT - RIGHT,
        size: float = 9.6,
        color: tuple[float, float, float] = TEXT,
        bold: bool = False,
        leading: float | None = None,
        gap_after: float = 0,
        bullet: bool = False,
    ) -> None:
        font = self.bold if bold else self.regular
        fontname = "SGRBold" if bold else "SGRRegular"
        step = leading or size * 1.42
        text_x = x + 13 if bullet else x
        text_width = width - (13 if bullet else 0)
        lines = _wrap(text, font, size, text_width)
        for index, line in enumerate(lines):
            self.ensure(step)
            if self.page is None:
                raise PdfExportError("Resume PDF page is unavailable")
            baseline = self.y + size
            if bullet and index == 0:
                self.page.draw_circle(
                    (x + 3.2, baseline - size * 0.42),
                    radius=1.65,
                    color=TEAL,
                    fill=TEAL,
                )
            self.page.insert_text(
                (text_x, baseline), line, fontname=fontname, fontsize=size, color=color
            )
            self.y += step
        self.y += gap_after

    def section(self, title: str) -> None:
        self.ensure(29)
        if self.page is None:
            raise PdfExportError("Resume PDF page is unavailable")
        self.y += 7
        rect = pymupdf_api.Rect(LEFT - 6, self.y - 1, PAGE_WIDTH - RIGHT + 6, self.y + 17)
        self.page.draw_rect(rect, color=LIGHT, fill=LIGHT)
        self.page.insert_text(
            (LEFT, self.y + 12),
            title.upper(),
            fontname="SGRBold",
            fontsize=10.2,
            color=NAVY,
        )
        self.y += 24

    def finish(self) -> None:
        total = len(self.document)
        for number, page in enumerate(self.document, start=1):
            page.draw_line(
                (LEFT, PAGE_HEIGHT - 31),
                (PAGE_WIDTH - RIGHT, PAGE_HEIGHT - 31),
                color=(0.82, 0.85, 0.87),
                width=0.55,
            )
            page.insert_text(
                (PAGE_WIDTH - RIGHT - 72, PAGE_HEIGHT - 17),
                f"Page {number} of {total}",
                fontname="SGRRegular",
                fontsize=8,
                color=MUTED,
            )


def generate_resume_pdf(text: str) -> GeneratedResumePdf:
    """Format one immutable version's exact text into a bounded, selectable PDF."""
    if not text.strip():
        raise PdfExportError("This resume version has no text to export")
    if len(text) > MAX_RESUME_CHARS:
        raise PdfExportError(f"Resume text exceeds the {MAX_RESUME_CHARS}-character export limit")
    regular_path, bold_path = _font_paths()
    document = pymupdf_api.open()
    try:
        layout = _Layout(document, regular_path, bold_path)
        lines = [line.strip().replace("\t", "    ") for line in text.splitlines()]
        first = next((index for index, line in enumerate(lines) if line), None)
        if first is None:
            raise PdfExportError("This resume version has no text to export")
        layout.name = lines[first][:100]
        if layout.page is None:
            raise PdfExportError("Resume PDF page is unavailable")
        layout.page.insert_text(
            (LEFT, layout.y + 18),
            layout.name,
            fontname="SGRBold",
            fontsize=20,
            color=NAVY,
        )
        layout.y += 29
        layout.page.draw_line(
            (LEFT, layout.y),
            (LEFT + 46, layout.y),
            color=TEAL,
            width=2.2,
        )
        layout.y += 10

        known_headings = SECTION_NAMES
        for index, line in enumerate(lines):
            if index == first:
                continue
            if not line:
                layout.y += 4
                continue
            heading = line.rstrip(":").strip()
            alpha = [character for character in heading if character.isalpha()]
            is_heading = heading.casefold() in known_headings or (
                len(heading) <= 64 and bool(alpha) and heading == heading.upper()
            )
            if is_heading:
                layout.section(heading)
                continue
            marker = MARKER_RE.match(line)
            bullet = marker is not None and marker.group(1) is not None
            paragraph = marker.group(3) if marker else line
            if marker is not None and marker.group(2) is not None:
                paragraph = f"{marker.group(2)} {marker.group(3)}"
            layout.text_line(paragraph, bullet=bullet, gap_after=2.4)

        layout.finish()
        page_count = len(document)
        content = document.tobytes(garbage=4, deflate=True)
    except PdfExportError:
        raise
    except Exception:
        raise PdfExportError("Resume PDF generation failed") from None
    finally:
        document.close()
    if len(content) > MAX_PDF_BYTES:
        raise PdfExportError(f"Generated PDF exceeds the {MAX_PDF_BYTES}-byte output limit")
    try:
        check = pymupdf_api.open(stream=content, filetype="pdf")
        selectable_text = "\n".join(page.get_text() for page in check)
        valid = len(check) == page_count and bool(selectable_text.strip())
        check.close()
    except Exception:
        raise PdfExportError("Generated PDF validation failed") from None
    if not valid:
        raise PdfExportError("Generated PDF validation failed")
    return GeneratedResumePdf(content=content, page_count=page_count)
