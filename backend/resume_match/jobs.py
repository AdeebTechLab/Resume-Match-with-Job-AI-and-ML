"""Discover public jobs through known job-board APIs and readable HTML pages."""
from dataclasses import dataclass
from datetime import date
import html
import json
import re
from urllib.parse import urljoin, urlsplit, urlunsplit, quote
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

from .matching import JobMatcher, MatchResult, clean_text, tokenize
from .network import FetchError, WebResponse, fetch, fetch_json, public_url, normalize_url
from .pdf_jobs import parse_pdf_advertisement


@dataclass(frozen=True)
class JobPosting:
    title: str
    company: str
    location: str
    description: str
    url: str
    source: str
    title_only: bool = False
    deadline: date | None = None
    positions: int | None = None
    salary: str = ""
    details_url: str = ""

    @property
    def expired(self):
        return self.deadline is not None and self.deadline < date.today()

    @property
    def status(self):
        if self.expired:
            return "Expired"
        return "Deadline not passed" if self.deadline else "Verify availability"


@dataclass(frozen=True)
class JobDiscovery:
    jobs: tuple[JobPosting, ...]
    source: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class JobMatch:
    job: JobPosting
    match: MatchResult


def plain(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return " ".join(plain(v) for v in value)
    if isinstance(value, dict):
        return " ".join(plain(v) for v in value.values())
    text = html.unescape(str(value))
    soup = BeautifulSoup(text, "html.parser")
    for node in soup(["script", "style", "noscript"]):
        node.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()


def link_url(base: str, value: str) -> str:
    try:
        target = urljoin(base, value)
        p = urlsplit(public_url(target, resolve=False))
        # Remove fragments only; job IDs can be stored in the query.
        return urlunsplit((p.scheme, p.netloc, p.path, p.query, ""))
    except (ValueError, FetchError):
        return ""


def _valid_job(job: JobPosting) -> bool:
    return bool(job.title and (job.title_only or len(job.description.split()) >= 10) and job.url)


def _append_unique(jobs, item):
    if _valid_job(item) and not any((p.url == item.url and p.title.casefold() == item.title.casefold()) or
            ((p.title.casefold(), p.company.casefold(), p.location.casefold(), p.description) ==
             (item.title.casefold(), item.company.casefold(), item.location.casefold(), item.description)) for p in jobs):
        jobs.append(item)


def _schema_objects(node):
    if isinstance(node, dict):
        kinds = node.get("@type", [])
        if isinstance(kinds, str):
            kinds = [kinds]
        if any(str(k).lower().endswith("jobposting") for k in kinds):
            yield node
        for value in node.values():
            if isinstance(value, (dict, list)):
                yield from _schema_objects(value)
    elif isinstance(node, list):
        for item in node:
            yield from _schema_objects(item)


def _schema_location(value):
    if isinstance(value, list):
        return "; ".join(filter(None, (_schema_location(v) for v in value)))
    if not isinstance(value, dict):
        return plain(value)
    address = value.get("address", value)
    if not isinstance(address, dict):
        return plain(address)
    return ", ".join(filter(None, (plain(address.get(k)) for k in
                                  ("addressLocality", "addressRegion", "addressCountry"))))


def structured_jobs(soup: BeautifulSoup, page_url: str) -> list[JobPosting]:
    results = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        try:
            data = json.loads(script.string or script.get_text())
        except (ValueError, TypeError):
            continue
        for item in _schema_objects(data):
            organization = item.get("hiringOrganization", {})
            company = plain(organization.get("name")) if isinstance(organization, dict) else plain(organization)
            loc = _schema_location(item.get("jobLocation"))
            if item.get("jobLocationType") == "TELECOMMUTE":
                loc = "Remote" + (f" · {loc}" if loc else "")
            target = link_url(page_url, str(item.get("url") or page_url))
            description = plain(item.get("description"))
            for key in ("skills", "qualifications", "responsibilities", "experienceRequirements"):
                if item.get(key):
                    description += "\n" + plain(item.get(key))
            _append_unique(results, JobPosting(plain(item.get("title") or item.get("name")), company,
                                                loc, description[:24000], target, "JobPosting structured data"))
    return results


ATS_HOSTS = {"boards.greenhouse.io", "job-boards.greenhouse.io", "jobs.lever.co",
             "jobs.eu.lever.co", "jobs.ashbyhq.com"}


def _board_info(url: str):
    p = urlsplit(url)
    host = p.hostname or ""
    parts = [piece for piece in p.path.split("/") if piece]
    if host not in ATS_HOSTS or not parts or not re.fullmatch(r"[A-Za-z0-9_.-]+", parts[0]):
        return None
    board = parts[0]
    # A link to an individual posting returns just that posting where possible.
    job_id = None
    if host.endswith("greenhouse.io"):
        if len(parts) >= 3 and parts[1] == "jobs":
            job_id = parts[2]
        api = f"https://boards-api.greenhouse.io/v1/boards/{quote(board)}/jobs?content=true"
        return "Greenhouse", board, job_id, api
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        if len(parts) >= 2:
            job_id = parts[1]
        domain = "api.eu.lever.co" if host == "jobs.eu.lever.co" else "api.lever.co"
        return "Lever", board, job_id, f"https://{domain}/v0/postings/{quote(board)}?mode=json"
    if len(parts) >= 2:
        job_id = parts[1]
    return "Ashby", board, job_id, f"https://api.ashbyhq.com/posting-api/job-board/{quote(board)}"


def _board_jobs(url: str, limit: int, get_json):
    info = _board_info(url)
    if not info:
        return None
    provider, board, specific, endpoint = info
    data = get_json(endpoint)
    raw = data if provider == "Lever" else data.get("jobs", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        raise FetchError(f"{provider} returned an unexpected job-board response.")
    result = []
    valid_count = 0
    for item in raw:
        if not isinstance(item, dict):
            continue
        if provider == "Greenhouse":
            target = link_url(url, str(item["absolute_url"])) if item.get("absolute_url") else ""
            title = plain(item.get("title"))
            location = plain((item.get("location") or {}).get("name")) if isinstance(item.get("location"), dict) else plain(item.get("location"))
            desc = plain(item.get("content"))
            item_id = str(item.get("id", ""))
        elif provider == "Lever":
            target = link_url(url, str(item.get("hostedUrl") or item.get("applyUrl"))) if item.get("hostedUrl") or item.get("applyUrl") else ""
            title = plain(item.get("text"))
            location = plain((item.get("categories") or {}).get("location"))
            desc = "\n".join(filter(None, (plain(item.get("descriptionPlain") or item.get("description")),
                         plain(item.get("lists")), plain(item.get("additionalPlain") or item.get("additional")))))
            item_id = str(item.get("id", ""))
        else:
            target = link_url(url, str(item.get("jobUrl") or item.get("applyUrl"))) if item.get("jobUrl") or item.get("applyUrl") else ""
            title = plain(item.get("title"))
            location = plain(item.get("location"))
            if item.get("isRemote") and "remote" not in location.lower():
                location = f"Remote · {location}".strip(" ·")
            desc = plain(item.get("descriptionPlain") or item.get("descriptionHtml") or item.get("description"))
            item_id = urlsplit(target).path.rstrip("/").split("/")[-1]
        if specific and item_id != specific:
            continue
        job = JobPosting(title, board, location, desc[:24000], target, provider + " public API")
        if _valid_job(job):
            valid_count += 1
            if len(result) < limit:
                _append_unique(result, job)
    warnings = []
    if valid_count > limit:
        warnings.append(f"This board has more readable postings; only the first {limit} were screened. Increase the limit or use another board page.")
    if not result:
        warnings.append("No job postings with usable descriptions were returned by this public board.")
    return JobDiscovery(tuple(result), provider + " public API", tuple(warnings))


JOB_PATH = re.compile(r"/(?:job|jobs|career|careers|vacancy|vacancies|position|positions|opening|openings|job-details|job-detail|viewjob|opportunity|opportunities)(?:/|[-_])[^/?#]+", re.I)
JOB_CUES = re.compile(r"\b(qualifications?|responsibilit(?:y|ies)|requirements?|what you.ll do|required skills|about the role|job description|experience|we are looking for)\b", re.I)
GENERIC_ANCHOR = re.compile(r"^(all jobs|view all|careers?|jobs?|explore|search|learn more|read more|see more|apply|apply now|view jobs?|view details|next|previous|home|login|sign in|privacy|terms)$", re.I)


def _same_site(start: str, target: str) -> bool:
    a, b = urlsplit(start).hostname or "", urlsplit(target).hostname or ""
    return a == b or a.endswith("." + b) or b.endswith("." + a) or b in ATS_HOSTS


def job_links(soup: BeautifulSoup, page_url: str) -> list[tuple[str, str]]:
    candidates = []
    seen = {link_url(page_url, page_url)}
    for a in soup.find_all("a", href=True):
        target = link_url(page_url, a["href"])
        if not target or target in seen or not _same_site(page_url, target):
            continue
        path = urlsplit(target).path
        if re.search(r"/(?:login|signup|apply|privacy|terms|search|category|departments?)\b", path, re.I):
            continue
        text = plain(a.get_text(" ", strip=True))
        context = str(a.get("class", "")) + " " + str(a.parent.get("class", "") if a.parent else "")
        ats_post = urlsplit(target).hostname in ATS_HOSTS and len(path.strip("/").split("/")) >= 2
        likely = bool(JOB_PATH.search(path) or ats_post or
                      re.search(r"job[-_ ]?(?:card|title|listing|link)|vacancy|position[-_ ]?title", context, re.I))
        if not likely:
            continue
        if not text or GENERIC_ANCHOR.fullmatch(text):
            # A job detail URL can be followed even when its anchor says "View details."
            if not (JOB_PATH.search(path) or ats_post):
                continue
            text = ""
        if len(text) > 180:
            text = text[:180]
        seen.add(target)
        candidates.append((target, text))
    return candidates



def _inline_cards(soup: BeautifulSoup, page_url: str, limit: int) -> list[JobPosting]:
    """Recognize job cards that already include substantive descriptions."""
    jobs = []
    selector = "article, .job-card, .job-listing, .job-posting, .position-card, [data-job], [data-job-id]"
    for card in soup.select(selector):
        if len(jobs) >= limit:
            break
        title = card.select_one("h2, h3, h4, [itemprop=title], .job-title, .position-title")
        if title is None:
            continue
        label = plain(title.get_text(" ", strip=True))
        description = plain(card.get_text(" ", strip=True))
        if not label or GENERIC_ANCHOR.fullmatch(label) or len(description.split()) < 28 or not JOB_CUES.search(description):
            continue
        a = card.find("a", href=True)
        target = link_url(page_url, a["href"]) if a else page_url
        if not target:
            target = page_url
        company_el = card.select_one(".company, .company-name, [itemprop=hiringOrganization]")
        location_el = card.select_one(".location, .job-location, [itemprop=jobLocation]")
        company = plain(company_el.get_text(" ", strip=True)) if company_el else (urlsplit(page_url).hostname or "")
        location = plain(location_el.get_text(" ", strip=True)) if location_el else ""
        _append_unique(jobs, JobPosting(label, company, location, description[:24000], target, "Readable listing card"))
    return jobs

def _detail_job(soup: BeautifulSoup, url: str, title_hint: str, *, from_listing=False):
    # Detail pages must contain substantive job-specific evidence, not just link labels.
    for node in soup(["script", "style", "nav", "header", "footer", "aside", "noscript"]):
        node.decompose()
    main = soup.select_one("[itemprop=description], .job-description, .jobDescription, .posting-description, #job-description")
    if main is None:
        main = soup.find("main") or soup.find("article") or soup.body
    title = soup.find("h1")
    label = plain(title.get_text(" ", strip=True)) if title else title_hint
    description = plain(main.get_text(" ", strip=True)) if main is not None else ""
    if not label or len(description.split()) < 25 or not JOB_CUES.search(description):
        return None
    if not from_listing and not JOB_PATH.search(urlsplit(url).path):
        return None
    if GENERIC_ANCHOR.fullmatch(label):
        return None
    return JobPosting(label[:200], urlsplit(url).hostname or "", "", description[:24000], url, "Readable job detail")


def _permitted_html_fetcher(get_web):
    """Follow public redirects deliberately, checking each content origin's robots rules.

    A user-supplied Google share URL is resolved as a redirect only; content is
    never extracted from the shortener itself. Destinations still undergo the
    same public URL checks and content permission rules.
    """
    robots_cache = {}

    def policy_check(url):
        p = urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in robots_cache:
            robot = RobotFileParser()
            try:
                payload = get_web(origin + "/robots.txt")
                robot.parse(payload.text.splitlines())
                robots_cache[origin] = robot
            except FetchError as exc:
                if exc.status == 404:
                    robots_cache[origin] = None
                else:
                    raise FetchError("Could not verify public crawl permission for this website. Use its official job board or a direct public PDF.") from exc
        policy = robots_cache[origin]
        if policy is not None and not policy.can_fetch("ResumeMatchAI", url):
            raise FetchError("This website's robots.txt disallows automated reading of the requested page.")

    def read(url):
        visited = set()
        current = url
        for _ in range(6):
            current = public_url(current, resolve=False)
            if current in visited:
                raise FetchError("The link has a redirect loop.")
            visited.add(current)
            parts = urlsplit(current)
            host = parts.hostname or ""
            redirect_only = (host in {"share.google", "g.co", "goo.gl"} or
                             (host in {"google.com", "www.google.com"} and parts.path == "/url"))
            # Once a public ATS destination is resolved, the caller uses its
            # public board API instead of scraping the rendered landing page.
            if _board_info(current) and current != url:
                return WebResponse(current, "", "")
            if not redirect_only:
                policy_check(current)
            response = get_web(current, follow_redirects=False)
            if response.redirect_to:
                current = urljoin(current, response.redirect_to)
                continue
            if response.url != current:
                # Mock/alternate clients returning a resolved response are
                # still checked; native network.fetch does not auto-follow here.
                current = public_url(response.url, resolve=False)
                if _board_info(current):
                    return WebResponse(current, "", "")
                policy_check(current)
            if redirect_only:
                raise FetchError("This share link did not resolve to a direct public page. Copy the final URL from your browser.")
            mime = response.content_type.lower()
            if "pdf" in mime or response.body.startswith(b"%PDF-"):
                return response
            if mime and "html" not in mime:
                raise FetchError("This source did not return readable HTML or a PDF job advertisement.")
            return response
        raise FetchError("This link redirected too many times. Use the final public job-page URL.")
    return read


def _pdf_discovery(response, limit):
    ad = parse_pdf_advertisement(response.body, response.url)
    notes = []
    if ad.deadline:
        if ad.deadline < date.today():
            notes.append(f"EXPIRED: This notice's stated application deadline was {ad.deadline:%d %b %Y}. These roles are archival, not active job recommendations.")
        else:
            notes.append(f"Stated application deadline: {ad.deadline:%d %b %Y}. Verify details on the original notice.")
    result = []
    for vacancy in ad.vacancies:
        limited = not bool(vacancy.description)
        result.append(JobPosting(vacancy.title, ad.company, ad.location,
                                 vacancy.description, response.url,
                                 "PDF vacancy table" if limited else "PDF job description",
                                 title_only=limited, deadline=ad.deadline,
                                 positions=vacancy.positions, salary=vacancy.salary,
                                 details_url=link_url(response.url, ad.details_url) if ad.details_url else ""))
    if any(job.title_only for job in result):
        notes.append("This PDF provides job titles but not full job-specific requirements for some or all roles. Only title relevance is calculated; skill gaps and eligibility cannot be determined from those rows.")
    if len(result) > limit:
        notes.append(f"Found {len(result)} PDF vacancies. Only the first {limit} will be compared; increase the job limit to inspect more.")
    if not result:
        notes.append("No recognizable individual vacancies were extracted from this text PDF. Try its official careers page or paste a job description in Candidate View.")
    return JobDiscovery(tuple(result[:limit]), "Public PDF job advertisement", tuple(notes))


def _read_source(response, limit, get_json):
    # Read recognized ATS redirects using public APIs; PDFs via bounded parser.
    direct = _board_jobs(response.url, limit, get_json)
    if direct is not None:
        return direct
    if "pdf" in response.content_type.lower() or response.body.startswith(b"%PDF-"):
        return _pdf_discovery(response, limit)
    return None


def discover_jobs(url: str, *, limit=20, get_json=fetch_json, get_web=fetch) -> JobDiscovery:
    """Read up to limit postings; no login/captcha/JavaScript execution or crawling pagination."""
    url = public_url(normalize_url(url), resolve=False)
    limit = max(1, min(60, int(limit)))
    direct = _board_jobs(url, limit, get_json)
    if direct is not None:
        return direct
    read = _permitted_html_fetcher(get_web)
    response = read(url)
    redirected_source = _read_source(response, limit, get_json)
    if redirected_source is not None:
        return redirected_source
    soup = BeautifulSoup(response.text, "html.parser")
    jobs = structured_jobs(soup, response.url)[:limit]
    for item in _inline_cards(soup, response.url, limit):
        if len(jobs) < limit:
            _append_unique(jobs, item)
    warnings = []
    links = job_links(soup, response.url)
    # Some company career pages link directly to an ATS board (not individual jobs).
    for a in soup.find_all("a", href=True):
        target = link_url(response.url, a["href"])
        if len(jobs) >= limit:
            break
        if not target:
            continue
        info = _board_info(target)
        if info and info[2] is None:
            try:
                board = _board_jobs(target, limit - len(jobs), get_json)
                if board:
                    for item in board.jobs:
                        _append_unique(jobs, item)
                    warnings.extend(board.warnings)
            except FetchError as exc:
                warnings.append(f"Linked job board unavailable: {exc}")
            break
    # Structured detail-page data is preferred. If necessary, follow only a bounded
    # number of job links on the same site or known public ATS hosts.
    for target, hint in links[:min(limit, 15)]:
        if len(jobs) >= limit:
            break
        if any(job.url == target for job in jobs):
            continue
        try:
            direct = _board_jobs(target, 1, get_json)
            if direct is not None:
                for item in direct.jobs:
                    _append_unique(jobs, item)
                continue
            detail_response = read(target)
            redirected = _read_source(detail_response, limit - len(jobs), get_json)
            if redirected is not None:
                for item in redirected.jobs:
                    _append_unique(jobs, item)
                warnings.extend(redirected.warnings)
                continue
            detail_soup = BeautifulSoup(detail_response.text, "html.parser")
            items = structured_jobs(detail_soup, detail_response.url)
            if not items:
                job = _detail_job(detail_soup, detail_response.url, hint, from_listing=True)
                items = [job] if job else []
            for item in items:
                if len(jobs) < limit:
                    _append_unique(jobs, item)
        except FetchError as exc:
            warnings.append(f"Skipped a detail page: {exc}")
    if not jobs:
        # A single publicly accessible detailed posting is acceptable.
        item = _detail_job(soup, response.url, "")
        if item:
            _append_unique(jobs, item)
    if len(links) > min(limit, 15):
        warnings.append("Only the first available job-detail links (maximum 15) were inspected on this HTML page.")
    if not jobs:
        warnings.append("No complete job descriptions could be extracted. The page may require JavaScript, sign-in, or block automated access. Try a Greenhouse, Lever, Ashby, or public careers page.")
    return JobDiscovery(tuple(jobs[:limit]), "Public HTML / structured data", tuple(dict.fromkeys(warnings)))


def _title_relevance(job, profile_text):
    """Limited title overlap, explicitly not a full description score."""
    def expand(text):
        text = re.sub(r"\bAI\s*[/&-]\s*ML\b", "artificial intelligence machine learning", text, flags=re.I)
        text = re.sub(r"\bAI\b", "artificial intelligence", text, flags=re.I)
        text = re.sub(r"\bML\b", "machine learning", text, flags=re.I)
        return text
    generic = {"chief","executive","officer","assistant","deputy","junior","senior","expert","supervisor","technician"}
    terms = set(tokenize(expand(job.title)))
    specific = terms - generic or terms
    profile_terms = set(tokenize(expand(clean_text(profile_text))))
    observed = specific & profile_terms
    score = round(100 * len(observed) / len(specific), 2) if specific else 0.0
    return MatchResult(job.title, score, (), (), (), tuple(sorted(observed)), tuple(sorted(specific-observed)))


def rank_jobs(profile_text: str, postings: tuple[JobPosting, ...] | list[JobPosting]) -> list[JobMatch]:
    results = []
    for job in postings:
        try:
            if job.title_only:
                result = _title_relevance(job, profile_text)
            else:
                matcher = JobMatcher(job.title + "\n" + job.description)
                result = matcher.match(job.title, profile_text)
            results.append(JobMatch(job, result))
        except ValueError:
            continue
    # Full evidence and non-expired listings take priority; title overlap is
    # not treated as an equally calibrated full-description score.
    return sorted(results, key=lambda item: (item.job.expired, item.job.title_only, -item.match.score, item.job.title.casefold()))


def example_jobs() -> JobDiscovery:
    """Synthetic listings for offline demonstration, no live job claim."""
    rows = (
        ("Junior Data Analyst", "Northstar Analytics", "Remote", "Python SQL Pandas NumPy Excel Power BI and data visualization. Data analysis, statistical analysis, A/B testing, Git, communication and teamwork. Create interactive dashboards and perform business reporting."),
        ("Machine Learning Intern", "Orion Labs", "Lahore", "Python, machine learning, Scikit-learn, NumPy, Pandas, statistics and Git. Build predictive models, evaluate performance and collaborate on data experiments."),
        ("Backend Developer", "Bridgewood Digital", "Remote", "Python FastAPI, REST APIs, PostgreSQL, Docker, Git, Linux and software testing. Develop reliable backend services and API documentation."),
        ("Frontend Developer", "Vista Studio", "Islamabad", "React, JavaScript, TypeScript, HTML, CSS, Figma, UI/UX design and Git. Build responsive web applications and integrate REST APIs."),
        ("Digital Marketing Coordinator", "Fieldstone Media", "Karachi", "Digital marketing, SEO, Google Analytics, customer service, communication, content writing and social media marketing. Measure campaigns and report performance."),
    )
    return JobDiscovery(tuple(JobPosting(t,c,l,d,"","Fictional sample") for t,c,l,d in rows), "Offline sample board",
                        ("These five listings are fictional and are not live vacancies.",))
