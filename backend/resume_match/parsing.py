"""Extract machine-readable text without persisting uploaded documents."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from pypdf import PdfReader

MAX_SIZE = 10 * 1024 * 1024
MAX_PAGES = 100


class ResumeParseError(ValueError):
    """A document cannot be safely processed."""


def extract_resume_text(filename: str, contents: bytes) -> str:
    """Read a PDF or DOCX in memory; raise a helpful error on invalid input."""
    ext = Path(filename).suffix.lower()
    if ext not in {".pdf", ".docx"}:
        raise ResumeParseError("Please upload a PDF or DOCX file.")
    if not contents:
        raise ResumeParseError("The file is empty.")
    if len(contents) > MAX_SIZE:
        raise ResumeParseError("The file exceeds the 10 MB limit.")

    try:
        if ext == ".pdf":
            reader = PdfReader(BytesIO(contents))
            if reader.is_encrypted:
                raise ResumeParseError("Password-protected PDFs are not supported.")
            if len(reader.pages) > MAX_PAGES:
                raise ResumeParseError("PDF exceeds the 100-page limit.")
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        else:
            # A DOCX is a ZIP archive: bound its expanded size before parsing.
            with ZipFile(BytesIO(contents)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
                    raise ResumeParseError("The DOCX expands beyond the 50 MB limit.")
            doc = Document(BytesIO(contents))
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                for row in table.rows:
                    parts.extend(cell.text for cell in row.cells)
            text = "\n".join(parts)
    except ResumeParseError:
        raise
    except Exception as exc:
        raise ResumeParseError("Unable to open this document. Check that it is a valid, unprotected file.") from exc

    text = text.replace("\x00", "").strip()
    if len(text.split()) < 3:
        raise ResumeParseError("No usable text found. Scanned or image-only resumes need OCR before upload.")
    return text
