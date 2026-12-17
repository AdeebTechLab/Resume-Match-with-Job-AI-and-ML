"""Public GitHub portfolio evidence using the GitHub REST API."""
from dataclasses import dataclass
import base64
import re
from urllib.parse import urlsplit, quote

from .network import FetchError, fetch_json
from .skills import extract_skills, skill_catalog


@dataclass(frozen=True)
class Repository:
    name: str
    url: str
    description: str
    languages: tuple[str, ...]
    topics: tuple[str, ...]
    readme: str = ""


@dataclass(frozen=True)
class GithubProfile:
    username: str
    url: str
    repositories: tuple[Repository, ...]
    total_public_repos: int
    notes: tuple[str, ...] = ()

    @property
    def evidence_text(self) -> str:
        # Only technical portfolio evidence; popularity and personal demographics
        # are intentionally not used as matching factors.
        return "\n".join(
            "\n".join((r.name.replace("-", " ").replace("_", " "), r.description,
                       ", ".join(r.languages), ", ".join(r.topics), r.readme))
            for r in self.repositories
        )

    @property
    def detected_skills(self) -> tuple[str, ...]:
        return tuple(extract_skills(self.evidence_text, skill_catalog()))


def github_username(value: str) -> str:
    value = value.strip().rstrip("/")
    if value.startswith("@"):
        value = value[1:]
    if "://" in value or "/" in value or value.lower().startswith("github.com"):
        if "://" not in value:
            value = "https://" + value
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or parsed.hostname not in ("github.com", "www.github.com"):
            raise ValueError("Enter a GitHub username or a github.com profile URL.")
        if parsed.username or parsed.password or parsed.port:
            raise ValueError("Enter the standard GitHub profile URL.")
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 1:
            raise ValueError("Use the account profile URL, e.g. https://github.com/octocat, not a repository URL.")
        value = parts[0]
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", value) or "--" in value:
        raise ValueError("Enter a valid GitHub username (1–39 characters).")
    return value


def load_github_profile(value: str, *, max_repos: int = 8, get_json=fetch_json) -> GithubProfile:
    username = github_username(value)
    root = "https://api.github.com/users/" + quote(username)
    try:
        user = get_json(root)
        repos = get_json(root + "/repos?type=owner&sort=updated&per_page=50")
    except FetchError as exc:
        if exc.kind == "dns":
            raise ValueError("GitHub API host api.github.com could not be resolved. Check your DNS/internet connection (Windows: nslookup api.github.com).") from exc
        if exc.status in (403, 429):
            raise ValueError("GitHub public API denied or rate-limited the request. Try again later.") from exc
        raise ValueError(f"GitHub: {exc}") from exc
    if not isinstance(user, dict) or not isinstance(repos, list):
        raise ValueError("GitHub returned an unexpected response.")
    # Owned, non-fork, non-archived public repositories; no private data.
    selected = [r for r in repos if isinstance(r, dict) and not r.get("fork")
                and not r.get("private") and not r.get("archived") and r.get("name")][:max_repos]
    if not selected:
        raise ValueError("No active, owned public repositories are available for technical analysis.")
    evidence, notes = [], []
    for i, raw in enumerate(selected):
        name = str(raw["name"])
        repo_root = f"https://api.github.com/repos/{quote(username)}/{quote(name)}"
        languages = {str(raw["language"])} if raw.get("language") else set()
        readme = ""
        # Bound calls so anonymous public API usage remains reasonable.
        if i < 6:
            try:
                language_data = get_json(repo_root + "/languages")
                if isinstance(language_data, dict):
                    languages.update(str(key) for key in language_data.keys())
            except (ValueError, FetchError):
                notes.append(f"Extra language metadata unavailable for {name}.")
        if i < 4:
            try:
                doc = get_json(repo_root + "/readme")
                if isinstance(doc, dict) and doc.get("encoding") == "base64":
                    readme = base64.b64decode(str(doc.get("content", "")), validate=False).decode("utf-8", errors="replace")[:5000]
            except (ValueError, FetchError):
                notes.append(f"README unavailable for {name}; other repository evidence was retained.")
        topics = raw.get("topics") or []
        evidence.append(Repository(
            name, f"https://github.com/{username}/{quote(name)}",
            str(raw.get("description") or "")[:1500], tuple(sorted(languages)),
            tuple(str(t) for t in topics) if isinstance(topics, list) else (), readme
        ))
    profile = GithubProfile(str(user.get("login") or username), f"https://github.com/{username}",
                            tuple(evidence), int(user.get("public_repos") or len(repos)), tuple(notes))
    if not profile.evidence_text.strip():
        raise ValueError("This account has no usable public technical evidence.")
    return profile


def example_github_profile() -> GithubProfile:
    """Fictional sample, not fetched from or attributed to a real GitHub account."""
    return GithubProfile("alex-portfolio (sample)", "", (
        Repository("data-dashboard", "", "Business reporting and interactive data visualization",
                   ("Python", "SQL"), ("pandas", "numpy", "power-bi"),
                   "Data analysis, data cleaning and reporting using Python, Pandas, NumPy, SQL, Excel and Power BI. Statistical analysis and A/B testing."),
        Repository("ml-classification", "", "Machine learning pipeline for customer data",
                   ("Python",), ("scikit-learn", "machine-learning"),
                   "Model evaluation with Scikit-learn, statistics, Git and Matplotlib."),
        Repository("analytics-api", "", "REST API for data analysis",
                   ("Python", "JavaScript"), ("fastapi", "sql"),
                   "FastAPI, SQL, Git and API documentation.")
    ), 3, ("Fictional offline demonstration portfolio.",))
