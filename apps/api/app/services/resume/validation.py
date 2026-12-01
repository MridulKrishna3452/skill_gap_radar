"""Upload validation for resumes.

Two layers:
- `check_upload` runs in the API process. It only looks at the size, the file's first bytes
  and the extension: no parsing. A renamed file (an .exe called cv.pdf) fails because its
  bytes are not a PDF or ZIP signature.
- `check_docx_archive` runs in the worker before any XML is read. It bounds the number of ZIP
  entries and the total uncompressed size (zip bombs), requires the members a real Word
  document has, and refuses XML with a DOCTYPE (entity-expansion attacks).
"""

import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePath
from typing import Literal

from app.core.errors import AppError

ResumeKind = Literal["pdf", "docx"]
PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"
EXTENSIONS: dict[str, ResumeKind] = {".pdf": "pdf", ".docx": "docx"}
MAX_ZIP_ENTRIES = 500
DOCX_REQUIRED = ("[Content_Types].xml", "word/document.xml")


class InvalidResumeError(AppError):
    status_code = 422
    code = "invalid_upload"


class ResumeTooLargeError(AppError):
    status_code = 413
    code = "payload_too_large"


@dataclass(frozen=True)
class CheckedUpload:
    kind: ResumeKind
    filename: str


def check_upload(data: bytes, filename: str | None, max_bytes: int) -> CheckedUpload:
    if len(data) > max_bytes:
        raise ResumeTooLargeError(f"File exceeds the {max_bytes // (1024 * 1024)} MB limit")
    if not data:
        raise InvalidResumeError("The file is empty")
    name = PurePath(filename or "resume").name[:255] or "resume"
    ext = PurePath(name).suffix.lower()
    if ext not in EXTENSIONS:
        raise InvalidResumeError("Upload a PDF or DOCX file")
    kind = EXTENSIONS[ext]
    magic = PDF_MAGIC if kind == "pdf" else ZIP_MAGIC
    if not data.startswith(magic):
        raise InvalidResumeError(
            f"The file's contents are not a {kind.upper()} (the extension does not match)"
        )
    return CheckedUpload(kind, name)


def check_docx_archive(data: bytes, max_unzipped: int) -> zipfile.ZipFile:
    """Validate a DOCX archive without decompressing it; return it opened."""
    try:
        archive = zipfile.ZipFile(BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise InvalidResumeError("The DOCX file is damaged") from exc
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise InvalidResumeError("The DOCX file has too many parts")
    if sum(i.file_size for i in infos) > max_unzipped:
        raise InvalidResumeError("The DOCX file expands to more than the allowed size")
    names = {i.filename for i in infos}
    if not all(member in names for member in DOCX_REQUIRED):
        raise InvalidResumeError("The file is not a Word document")
    if any(i.flag_bits & 0x1 for i in infos):
        raise InvalidResumeError("Encrypted DOCX files are not supported")
    return archive


def read_xml_member(archive: zipfile.ZipFile, name: str, max_bytes: int) -> bytes:
    """Read one XML part, refusing DTDs (no entity expansion is ever processed)."""
    info = archive.getinfo(name)
    if info.file_size > max_bytes:
        raise InvalidResumeError("The DOCX file expands to more than the allowed size")
    with archive.open(info) as fh:
        raw = fh.read(max_bytes + 1)
    if len(raw) > max_bytes:  # the declared size lied
        raise InvalidResumeError("The DOCX file expands to more than the allowed size")
    if b"<!DOCTYPE" in raw[:4096].upper() or b"<!ENTITY" in raw.upper():
        raise InvalidResumeError("The DOCX file contains a forbidden XML declaration")
    return raw
