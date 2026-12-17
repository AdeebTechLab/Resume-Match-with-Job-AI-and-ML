"""Run with python -m unittest discover -s tests -v."""
import unittest
from pathlib import Path
from io import BytesIO

from docx import Document

from resume_match.export import csv_bytes, result_table
from resume_match.matching import JobMatcher, clean_text, filter_candidates, rank_candidates
from resume_match.parsing import ResumeParseError, extract_resume_text
from resume_match.skills import extract_skills, skill_catalog

ROOT = Path(__file__).resolve().parents[1]
JOB = (ROOT / "examples/job_description.txt").read_text()


class ParsingTests(unittest.TestCase):
    def test_pdf_and_docx(self):
        for name in ("Alex_Morgan.pdf", "Jordan_Lee.docx"):
            path = ROOT / "examples" / name
            self.assertIn("Python", extract_resume_text(name, path.read_bytes()))

    def test_docx_table(self):
        document = Document()
        table = document.add_table(rows=1, cols=1)
        table.cell(0, 0).text = "Python SQL Data analysis"
        buffer = BytesIO()
        document.save(buffer)
        self.assertIn("Python SQL", extract_resume_text("resume.docx", buffer.getvalue()))

    def test_invalid_inputs(self):
        for name, content in [("a.txt", b"Python"), ("a.pdf", b""),
                              ("a.pdf", b"fake pdf"), ("a.docx", b"bad zip")]:
            with self.subTest(name=name):
                with self.assertRaises(ResumeParseError):
                    extract_resume_text(name, content)

    def test_empty_docx(self):
        buffer = BytesIO()
        Document().save(buffer)
        with self.assertRaisesRegex(ResumeParseError, "No usable text"):
            extract_resume_text("empty.docx", buffer.getvalue())


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.matcher = JobMatcher(JOB)

    def test_identity_and_no_overlap(self):
        self.assertAlmostEqual(self.matcher.match("same", JOB).score, 100)
        self.assertEqual(self.matcher.match("other", "Dentistry maritime choreography").score, 0)
        self.assertTrue(0 <= self.matcher.match("resume", "Python SQL Statistics").score <= 100)

    def test_catalog_and_aliases(self):
        catalog = skill_catalog()
        self.assertIn("Scikit-learn", extract_skills("sklearn and natural language processing", catalog))
        self.assertIn("NLP", extract_skills("natural language processing", catalog))
        self.assertNotIn("Java", extract_skills("JavaScript", catalog))
        self.assertIn("C++", extract_skills("C++, SQL", catalog))
        self.assertNotIn("SQL", extract_skills("NoSQL", catalog))

    def test_custom_requirement(self):
        matcher = JobMatcher("Python statistical analysis reporting", "Protein purification, Tableau")
        result = matcher.match("candidate", "Statistical analysis and protein purification")
        self.assertIn("Protein purification", result.matched_skills)
        self.assertIn("Tableau", result.missing_skills)

    def test_known_skills(self):
        r = self.matcher.match("candidate", "Python and SQL. Power BI dashboards.")
        self.assertIn("Python", r.matched_skills)
        self.assertIn("SQL", r.matched_skills)
        self.assertIn("NumPy", r.missing_skills)
        self.assertNotIn("Python", r.missing_skills)

    def test_invalid_job(self):
        with self.assertRaises(ValueError):
            JobMatcher("the and of")

    def test_contact_preprocessing(self):
        text = clean_text("Name: Example Person\nAge: 32\nPython skills\nexample@test.com\n+12345678901")
        self.assertNotIn("Example Person", text)
        self.assertNotIn("example@", text)
        self.assertNotIn("12345678901", text)
        self.assertIn("Python", text)

    def test_rank_and_filter(self):
        results = []
        for path in sorted((ROOT / "examples").iterdir()):
            if path.suffix in {".pdf", ".docx"}:
                results.append(self.matcher.match(path.name, extract_resume_text(path.name, path.read_bytes())))
        ranked = rank_candidates(results)
        self.assertEqual([r.candidate for r in ranked],
                         ["Alex_Morgan.pdf", "Jordan_Lee.docx", "Taylor_Khan.pdf"])
        self.assertEqual(len(filter_candidates(results, min_score=50)), 1)
        self.assertEqual(len(filter_candidates(results, skills=("Python", "SQL"))), 2)
        self.assertEqual(len(filter_candidates(results, search="jordan")), 1)
        self.assertEqual(self.matcher.match("new name", JOB).score, self.matcher.match("another", JOB).score)

    def test_batch_stability_and_export(self):
        text = "Python pandas and SQL for data analysis and reporting."
        first = self.matcher.match("=HYPERLINK('bad')", text)
        self.matcher.match("other", "Excel marketing")
        again = self.matcher.match("=HYPERLINK('bad')", text)
        self.assertEqual(first.score, again.score)
        table = result_table([first])
        output = csv_bytes(table).decode("utf-8-sig")
        self.assertIn("Match Score (%)", output)
        self.assertIn("'=HYPERLINK", output)
        self.assertTrue(len(result_table([]).columns) > 0)


if __name__ == "__main__":
    unittest.main()
