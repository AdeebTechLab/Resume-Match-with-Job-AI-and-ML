"""Conservative extraction from machine-readable public vacancy advertisements."""
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
import re
from urllib.parse import urlsplit

from pypdf import PdfReader

from .network import FetchError


@dataclass(frozen=True)
class PdfVacancy:
    title: str
    description: str = ""
    positions: int | None = None
    salary: str = ""


@dataclass(frozen=True)
class PdfAdvertisement:
    vacancies: tuple[PdfVacancy, ...]
    company: str = ""
    location: str = ""
    deadline: date | None = None
    details_url: str = ""


ROW = re.compile(r"(?m)^\s*(\d{1,3})(?:[.)]\s*|\s{2,})([^\n]*)")
TABLE_HEADER = re.compile(r"(?im)^.*(?:names? of (?:the )?posts?|vacant posts?|vacancies|job title\s+.*(?:posts?|salary)|designation\s+.*(?:posts?|salary)).*$")
STOP = re.compile(r"(?im)^\s*(?:general (?:information|instructions)|instructions(?:\s+for\s+applicants)?|how to apply|terms\s*(?:and|&)\s*conditions|application (?:procedure|process)|important notes?|note\s*:|eligibility criteria for all posts).*$")
TRAILING_PAY = re.compile(r"\s+(\d{1,4})\s+(?:Rs\.?\s*|PKR\s*)?((?:\d{1,3}(?:,\d{3})+|\d{4,9})(?:\.\d{1,2})?)(?:\s*(?:/-|PKR|Rs\.?))?\s*$", re.I)
HEADING = re.compile(r"(?im)^\s*(?:job title|position|name of post|post title)\s*[:\-]\s*([^\n]{2,180})\s*$")
JOB_CUES = re.compile(r"\b(?:requirements?|qualifications?|responsibilities|experience|education|skills|duties)\b", re.I)


def parse_deadline(text: str) -> date | None:
    """Only use dates explicitly associated with a closing/deadline phrase."""
    marker = re.compile(r"(?i)\b(?:last date(?:\s+for\s+(?:submission|applying|applications?))?|closing date|application deadline|deadline|apply\s+(?:online\s+)?(?:by|before|until|till)|till|until)\b")
    numeric = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")
    iso = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
    month = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s,.-]+([A-Za-z]{3,9})[\s,.-]+(\d{4})\b")
    for hit in marker.finditer(text):
        nearby = text[hit.end():hit.end()+120]
        # Do not accidentally pick a later unrelated date across unrelated lines.
        for regex, order in ((iso, "ymd"), (numeric, "dmy"), (month, "month")):
            found = regex.search(nearby)
            if not found:
                continue
            try:
                a,b,c = found.groups()
                if order == "ymd":
                    return date(int(a),int(b),int(c))
                if order == "dmy":
                    return date(int(c),int(b),int(a))
                return datetime.strptime(f"{a} {b} {c}", "%d %B %Y").date() if len(b)>3 else datetime.strptime(f"{a} {b} {c}", "%d %b %Y").date()
            except ValueError:
                continue
    return None


def _company_and_location(text: str, url: str) -> tuple[str,str]:
    intro = re.search(r"(?im)^\s*([^\n]{3,180}?)\s+invites?\s+applications?\b", text[:3000])
    if intro:
        label = intro.group(1).strip()
        if "," in label:
            org, place = label.rsplit(",", 1)
            return org.strip(), place.strip()
        return label, ""
    return urlsplit(url).hostname or "", ""


def _details_link(text: str) -> str:
    for found in re.finditer(r"https?://[^\s<>]+", text):
        url = found.group().rstrip(".,;)")
        if re.search(r"/(?:career|careers|jobs?|vacancies)(?:/|\?|$)", url, re.I):
            return url
    return ""


def _clean_lines(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\r", "\n")
    # Preserve line boundaries, including wrapped title, count and pay cells.
    text = re.sub(r"(?im)\bpage\s+\d+\s+(?:of|/)\s*\d+\b", "", text)
    return text


def parse_advertisement_text(text: str, source_url: str) -> PdfAdvertisement:
    text = _clean_lines(text)
    company, location = _company_and_location(text, source_url)
    deadline, details = parse_deadline(text), _details_link(text)
    jobs = []
    # Explicitly labelled detailed postings may contain actual requirements.
    headings = list(HEADING.finditer(text))
    for i, head in enumerate(headings):
        end = headings[i+1].start() if i+1 < len(headings) else len(text)
        body = text[head.end():end]
        stop = STOP.search(body)
        if stop:
            body = body[:stop.start()]
        body = re.sub(r"\s+", " ", body).strip()
        title = head.group(1).strip()
        substantive = len(body.split()) >= 25 and JOB_CUES.search(body)
        if title and substantive:
            jobs.append(PdfVacancy(title, body[:24000]))
    if jobs:
        return PdfAdvertisement(tuple(jobs), company, location, deadline, details)
    # Numbered vacancy table; do not treat administrative instruction lists as jobs.
    header = TABLE_HEADER.search(text)
    if header:
        block = text[header.end():]
        stop = STOP.search(block)
        if stop:
            block = block[:stop.start()]
        rows = list(ROW.finditer(block))
        for i, row in enumerate(rows):
            serial = int(row.group(1))
            if i == 0 and serial != 1:
                continue
            end = rows[i+1].start() if i+1 < len(rows) else len(block)
            value = " ".join((row.group(2)+" "+block[row.end():end]).split())
            if len(value) > 220:
                continue
            pay = TRAILING_PAY.search(value)
            title = value[:pay.start()].strip(" -:") if pay else value.strip(" -:")
            # If a salary-free table ends in count, strip it only where
            # the header explicitly indicates a number-of-posts column.
            count = int(pay.group(1)) if pay else None
            if not pay and re.search(r"\b(?:no\.?\s*of|number of)\s*posts?\b", block[:220], re.I):
                count_match = re.search(r"\s+(\d{1,3})$", title)
                if count_match:
                    count = int(count_match.group(1))
                    title = title[:count_match.start()].strip()
            if title and re.search(r"[A-Za-z]", title) and 2 <= len(title) <= 150 and not re.search(r"\b(?:apply|application deadline|terms and conditions)\b",title,re.I):
                jobs.append(PdfVacancy(title, "", count, pay.group(2) if pay else ""))
    return PdfAdvertisement(tuple(jobs), company, location, deadline, details)


def parse_pdf_advertisement(data: bytes, source_url: str) -> PdfAdvertisement:
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or len(reader.pages) > 100:
            raise FetchError("This PDF is encrypted or exceeds the 100-page limit.")
        content = "\n".join(page.extract_text() or "" for page in reader.pages)
        if len(content.strip()) < 40:
            raise FetchError("This job advertisement is a scanned/image-only PDF. Use a text-based PDF or the official careers page.")
        parsed = parse_advertisement_text(content, source_url)
        # A table PDF may be stored in logical reading order or spatial
        # column order. Try layout-preserving extraction when available and
        # keep the stronger, independently parsed vacancy roster.
        try:
            layout = "\n".join(page.extract_text(extraction_mode="layout") or "" for page in reader.pages)
            alternate = parse_advertisement_text(layout, source_url)
            def quality(ad):
                return (len(ad.vacancies), sum(bool(v.description) for v in ad.vacancies),
                        sum(v.positions is not None for v in ad.vacancies))
            if quality(alternate) > quality(parsed):
                parsed = alternate
        except Exception:
            pass
        return parsed
    except FetchError:
        raise
    except Exception as exc:
        raise FetchError("Unable to read this public job advertisement PDF.") from exc
