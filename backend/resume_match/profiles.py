"""Create one consistent evidence document from resume and/or GitHub sources."""
from dataclasses import dataclass
from .github import GithubProfile, load_github_profile
from .parsing import extract_resume_text
from .matching import JobMatcher, MatchResult, tokenize


@dataclass(frozen=True)
class ProfileEvidence:
    label: str
    resume_text: str = ""
    github: GithubProfile | None = None
    warnings: tuple[str, ...] = ()

    web_text: str = ""
    web_label: str = "Public profile"

    @property
    def source_texts(self) -> dict[str, str]:
        sources = {}
        if self.resume_text:
            sources["Resume"] = self.resume_text
        if self.github:
            sources["GitHub"] = self.github.evidence_text
        if self.web_text:
            sources[self.web_label] = self.web_text
        return sources

    @property
    def text(self) -> str:
        return "\n".join(self.source_texts.values())


def create_profile(resume: tuple[str, bytes] | None, github: GithubProfile | None, warnings=()) -> ProfileEvidence:
    text = extract_resume_text(*resume) if resume else ""
    if not text and not github:
        raise ValueError("Upload a resume or provide a GitHub profile.")
    label = resume[0] if resume else f"GitHub: {github.username}"
    if resume and github:
        label += " + GitHub"
    profile = ProfileEvidence(label, text, github, tuple(warnings))
    if not tokenize(profile.text):
        raise ValueError("No meaningful evidence was found in your selected source(s).")
    return profile

def fetch_profile_evidence(resume, github_url=None, *, allow_resume_fallback=False,
                           github_loader=load_github_profile):
    if not github_url:
        return create_profile(resume, None)
    try:
        github = github_loader(github_url)
    except ValueError as exc:
        if not (resume and allow_resume_fallback):
            raise
        return create_profile(resume, None, (
            f"GitHub evidence unavailable: {exc} This result uses the resume ONLY; GitHub was not analyzed.",
        ))
    return create_profile(resume, github)


def match_profile(profile: ProfileEvidence, job: str, custom_skills=""):
    matcher = JobMatcher(job, custom_skills)
    overall = matcher.match(profile.label, profile.text)
    breakdown = {name: matcher.match(name, text) for name, text in profile.source_texts.items()}
    return overall, breakdown, matcher.required_skills


def fetch_professional_profile(resume, url, *, allow_resume_fallback=True):
    from urllib.parse import urlsplit
    from .network import normalize_url, fetch
    from bs4 import BeautifulSoup
    if not url.strip():
        return create_profile(resume, None)
    host = (urlsplit(normalize_url(url)).hostname or "").lower()
    if host in ("github.com", "www.github.com") or ("/" not in url and "." not in url):
        return fetch_profile_evidence(resume, url, allow_resume_fallback=allow_resume_fallback)
    try:
        page = fetch(normalize_url(url), max_bytes=2_000_000)
        if "html" not in page.content_type.lower():
            raise ValueError("The profile must be a readable public HTML page.")
        soup = BeautifulSoup(page.text, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        if any(x in (page.url + " " + title).lower() for x in ("/login", "/signin", "authwall", "sign in", "captcha", "access denied")):
            raise ValueError("Profile requires login or blocks public access.")
        for node in soup.select("script, style, nav, footer, header, form, noscript, aside"):
            node.decompose()
        main = soup.select_one("main") or soup.body or soup
        content = main.get_text(" ", strip=True)[:40000]
        if len(tokenize(content)) < 15:
            raise ValueError("Not enough readable profile evidence; upload a resume instead.")
        label = "LinkedIn" if host == "linkedin.com" or host.endswith(".linkedin.com") else "GitLab" if host == "gitlab.com" else "Public profile"
        resume_text = extract_resume_text(*resume) if resume else ""
        return ProfileEvidence((resume[0] + " + " if resume else "") + label + ": " + host, resume_text, web_text=content, web_label=label)
    except ValueError as exc:
        if resume and allow_resume_fallback:
            return create_profile(resume, None, (f"Public profile unavailable: {exc} Resume ONLY was analyzed.",))
        raise
