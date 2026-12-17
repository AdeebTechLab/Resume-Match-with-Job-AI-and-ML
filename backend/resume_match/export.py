"""Build ranking tables and sanitize text for spreadsheet-compatible CSV."""
import pandas as pd
from .matching import MatchResult


def result_table(results: list[MatchResult], ranks: dict[str, int] | None = None) -> pd.DataFrame:
    columns = ["Rank", "Candidate", "Match Score (%)", "Skill Coverage (%)",
               "Matched Skills", "Missing Skills", "Other Detected Skills"]
    rows = [
        {"Rank": ranks.get(r.candidate, i) if ranks else i,
         "Candidate": r.candidate, "Match Score (%)": r.score,
         "Skill Coverage (%)": round(r.skill_coverage, 2) if r.skill_coverage is not None else None,
         "Matched Skills": ", ".join(r.matched_skills),
         "Missing Skills": ", ".join(r.missing_skills),
         "Other Detected Skills": ", ".join(r.additional_skills)}
        for i, r in enumerate(results, 1)
    ]
    return pd.DataFrame(rows, columns=columns)


def csv_bytes(table: pd.DataFrame) -> bytes:
    # Prevent spreadsheet formula injection from filenames and custom skill labels.
    safe = table.copy()
    for col in safe.select_dtypes(include=["object", "string"]).columns:
        safe[col] = safe[col].map(lambda v: "'" + v if isinstance(v, str) and
                                 v.lstrip().startswith(("=", "+", "-", "@")) else v)
    return safe.to_csv(index=False).encode("utf-8-sig")
