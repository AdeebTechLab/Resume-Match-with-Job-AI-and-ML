"""Explainable, deterministic job-specific TF-IDF and cosine similarity."""
from dataclasses import dataclass
import re
import unicodedata

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer, ENGLISH_STOP_WORDS
from sklearn.metrics.pairwise import cosine_similarity

from .skills import extract_skills, skill_catalog

# This is an English-language lexical matcher, not a hiring prediction.
TOKEN = re.compile(r"(?<!\w)\.?[A-Za-z][A-Za-z0-9+#]*(?:[.\-/][A-Za-z0-9+#]+)*")
CONTACT = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b|https?://\S+|www\.\S+", re.I)
PHONE = re.compile(r"(?<!\w)(?:\+?\d[\s().-]*){7,15}(?!\w)")
BOILERPLATE = {"resume", "cv", "candidate", "experience", "required", "requirements",
               "responsibilities", "job", "description", "work", "role", "preferred",
               "skills", "skill", "ability", "strong", "excellent", "including",
               "years", "year", "minimum", "must", "apply", "seeking", "team",
               "company", "position", "phone", "email", "address", "name",
               "personal", "professional", "education", "summary", "objective"}


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("–", "-").replace("—", "-")
    text = CONTACT.sub(" ", text)
    text = PHONE.sub(" ", text)
    # Suppress lines explicitly labelled as contact/demographic details.
    text = re.sub(r"(?im)^\s*(?:name|email|e-mail|phone|mobile|address|dob|date of birth|age|gender|marital status|nationality|religion)\s*:\s*[^\n]*", " ", text)
    return re.sub(r"[^\S\n]+", " ", text).strip()


def tokenize(text: str) -> list[str]:
    words = [word.casefold().strip("-/") for word in TOKEN.findall(text)]
    return [word for word in words if word not in ENGLISH_STOP_WORDS and word not in BOILERPLATE and len(word) >= 2]


@dataclass(frozen=True)
class MatchResult:
    candidate: str
    score: float
    matched_skills: tuple[str, ...]
    missing_skills: tuple[str, ...]
    additional_skills: tuple[str, ...]
    matched_keywords: tuple[str, ...]
    missing_keywords: tuple[str, ...]

    @property
    def skill_coverage(self) -> float | None:
        total = len(self.matched_skills) + len(self.missing_skills)
        return 100 * len(self.matched_skills) / total if total else None


class JobMatcher:
    """Fit on one job only, so candidate scores are stable across batch changes."""

    def __init__(self, job_description: str, custom_skills: str = ""):
        self.job_description = clean_text(job_description)
        if len(tokenize(self.job_description)) < 3:
            raise ValueError("Enter a job description containing at least three meaningful words.")
        self.catalog = skill_catalog(custom_skills)
        # Explicitly entered custom skills are treated as job requirements even
        # when not literally present in the pasted job description.
        required = set(extract_skills(self.job_description, self.catalog))
        for term in re.split(r"[,;\n]", custom_skills):
            if term.strip():
                required.update(extract_skills(term.strip(), self.catalog))
        self.required_skills = tuple(sorted(required, key=str.casefold))

        reference = self.job_description
        if custom_skills.strip():
            reference += "\n" + custom_skills
        # Use job segments as the IDF reference corpus. Candidate resumes never
        # influence the model's vocabulary or document frequencies.
        segments = [part.strip() for part in re.split(r"\n+|(?<=[.!?;])\s+", reference)
                    if tokenize(part)]
        self.vectorizer = TfidfVectorizer(
            tokenizer=tokenize, token_pattern=None, lowercase=False,
            ngram_range=(1, 2), sublinear_tf=True, max_features=5000
        )
        self.vectorizer.fit(segments or [reference])
        self.job_vector = self.vectorizer.transform([reference])
        self.terms = self.vectorizer.get_feature_names_out()
        weights = self.job_vector.toarray()[0]
        self.keyword_indices = sorted(
            (int(i) for i in np.flatnonzero(weights) if " " not in self.terms[i]),
            key=lambda i: (-weights[i], str(self.terms[i])),
        )[:25]

    def match(self, candidate: str, resume_text: str) -> MatchResult:
        clean = clean_text(resume_text)
        if not tokenize(clean):
            raise ValueError("Resume contains no meaningful text after preprocessing.")
        resume_vector = self.vectorizer.transform([clean])
        similarity = float(cosine_similarity(self.job_vector, resume_vector)[0, 0])
        score = round(float(np.clip(similarity, 0.0, 1.0)) * 100, 2)
        observed = set(extract_skills(clean, self.catalog))
        required = set(self.required_skills)
        present = set(resume_vector.indices)
        ordered = lambda values: tuple(sorted(values, key=str.casefold))
        return MatchResult(
            candidate=candidate,
            score=score,
            matched_skills=ordered(observed & required),
            missing_skills=ordered(required - observed),
            additional_skills=ordered(observed - required),
            matched_keywords=tuple(str(self.terms[i]) for i in self.keyword_indices if i in present),
            missing_keywords=tuple(str(self.terms[i]) for i in self.keyword_indices if i not in present),
        )


def rank_candidates(results: list[MatchResult]) -> list[MatchResult]:
    return sorted(results, key=lambda result: (-result.score, result.candidate.casefold()))


def filter_candidates(results: list[MatchResult], min_score: float = 0,
                      skills: tuple[str, ...] = (), search: str = "") -> list[MatchResult]:
    required = set(skills)
    query = search.strip().casefold()
    return [r for r in rank_candidates(results)
            if r.score >= min_score
            and required.issubset(set(r.matched_skills) | set(r.additional_skills))
            and query in r.candidate.casefold()]
