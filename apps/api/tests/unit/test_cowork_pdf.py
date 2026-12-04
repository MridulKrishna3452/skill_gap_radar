"""PDF export is reflowed, paginated and contains selectable Unicode text."""

import pymupdf
import pytest

from app.services import cowork_pdf


def test_pdf_uses_selectable_text_and_preserves_unicode_and_sections() -> None:
    resume = (
        "José Núñez\n"
        "jose@example.invalid | München\n"
        "SUMMARY\n"
        "Built Python tools - improved résumé processing by 20%.\n"
        "EXPERIENCE\n"
        "- Developed résumé analysis for São Paulo applicants.\n"
        "EDUCATION\n"
        "B.Sc. Computer Science, Université de Montréal"
    )

    result = cowork_pdf.generate_resume_pdf(resume)
    document = pymupdf.open(stream=result.content, filetype="pdf")
    extracted = "\n".join(page.get_text() for page in document).replace("\u00a0", " ")
    embedded_fonts = [font for page in document for font in page.get_fonts(full=True)]

    assert result.page_count == 1
    assert "José Núñez" in extracted
    assert "München" in extracted
    assert "São Paulo" in extracted
    assert "Université de Montréal" in extracted
    assert "EXPERIENCE" in extracted and "EDUCATION" in extracted
    assert embedded_fonts
    assert all(document.extract_font(font[0])[3] for font in embedded_fonts)
    document.close()


def test_pdf_paginates_and_numbers_multiple_pages() -> None:
    resume = "Jordan Example\nEXPERIENCE\n" + "\n".join(
        f"- Delivered data platform milestone {number} with Python and SQL."
        for number in range(220)
    )

    result = cowork_pdf.generate_resume_pdf(resume)
    document = pymupdf.open(stream=result.content, filetype="pdf")
    text = "\n".join(page.get_text() for page in document).replace("\u00a0", " ")

    assert 2 <= result.page_count <= cowork_pdf.MAX_PAGES
    assert f"Page 1 of {result.page_count}" in text
    assert f"Page {result.page_count} of {result.page_count}" in text
    document.close()


def test_pdf_rejects_page_and_character_limit_overflow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cowork_pdf, "MAX_PAGES", 1)
    with pytest.raises(cowork_pdf.PdfExportError, match="page export limit"):
        cowork_pdf.generate_resume_pdf(
            "Jordan Example\nEXPERIENCE\n"
            + "\n".join("- Long work item with detail." for _ in range(120))
        )

    monkeypatch.setattr(cowork_pdf, "MAX_RESUME_CHARS", 3)
    with pytest.raises(cowork_pdf.PdfExportError, match="character export limit"):
        cowork_pdf.generate_resume_pdf("A resume that is too long")
