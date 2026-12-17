"""Regression tests for share links, public PDF vacancy tables, and GitHub outage fallback."""
from datetime import date
from pathlib import Path
import unittest

from resume_match.jobs import discover_jobs, rank_jobs
from resume_match.network import FetchError, WebResponse
from resume_match.pdf_jobs import parse_advertisement_text, parse_pdf_advertisement
from resume_match.profiles import fetch_profile_evidence

ROOT = Path(__file__).resolve().parents[1]
PDF = (ROOT / "tests/fixtures/vacancy_notice.pdf").read_bytes()
SHARE = "https://share.google/sample"
FINAL = "https://example.org/jobs/notice.pdf"


class PdfRedirectTests(unittest.TestCase):
    def test_actual_pdf_bytes_and_wrapped_rows(self):
        result = parse_pdf_advertisement(PDF, FINAL)
        self.assertEqual(len(result.vacancies), 4)
        self.assertEqual(result.company, "Example Public Authority")
        self.assertEqual(result.location, "Lahore")
        self.assertEqual(result.vacancies[1].positions, 1)
        self.assertEqual(result.vacancies[2].title, "Network & Maintenance Engineer")
        self.assertEqual(result.vacancies[2].salary, "100,000")
        self.assertEqual(result.deadline, date(2020, 3, 12))
        self.assertTrue(all(not row.description for row in result.vacancies))

    def test_google_share_to_pdf_and_title_only_match(self):
        calls=[]
        def get(url, **kwargs):
            calls.append(url)
            if url == SHARE:
                self.assertIs(kwargs.get("follow_redirects"),False)
                return WebResponse(SHARE,"","text/html",redirect_to=FINAL)
            if url == "https://example.org/robots.txt":
                return WebResponse(url,"User-agent: *\nAllow: /","text/plain")
            if url == FINAL:
                return WebResponse(FINAL,"","application/pdf",PDF)
            raise AssertionError(url)
        discovery=discover_jobs(SHARE,get_web=get,limit=40)
        self.assertEqual(calls,[SHARE,"https://example.org/robots.txt",FINAL])
        self.assertEqual(len(discovery.jobs),4)
        self.assertTrue(all(job.expired and job.title_only for job in discovery.jobs))
        self.assertTrue(any("EXPIRED" in warning for warning in discovery.warnings))
        ranked=rank_jobs("Python software engineer artificial intelligence machine learning",discovery.jobs)
        self.assertEqual(len(ranked),4)
        self.assertIn("AI/ML",ranked[0].job.title)
        self.assertIsNone(ranked[0].match.skill_coverage)
        self.assertEqual(ranked[0].match.missing_skills,())

    def test_public_redirect_to_ats_dispatch(self):
        start="https://example.org/careers"
        board="https://jobs.lever.co/sample"
        def web(url, **kwargs):
            if url.endswith("/robots.txt"):
                return WebResponse(url,"User-agent: *\nAllow: /","text/plain")
            self.assertEqual(url,start)
            return WebResponse(url,"","text/html",redirect_to=board)
        def api(url):
            self.assertIn("api.lever.co",url)
            return [{"id":"a","text":"Python Developer","descriptionPlain":"Build and deploy robust APIs using Python SQL Docker and software engineering best practices.",
                     "hostedUrl":board+"/a"}]
        result=discover_jobs(start,get_web=web,get_json=api)
        self.assertEqual(result.jobs[0].title,"Python Developer")

    def test_redirect_rechecks_destination_robots(self):
        def get(url, **kwargs):
            if url == SHARE:
                return WebResponse(url,"","text/html",redirect_to=FINAL)
            if url.endswith("/robots.txt"):
                return WebResponse(url,"User-agent: *\nDisallow: /jobs","text/plain")
            raise AssertionError("Disallowed PDF must not be fetched")
        with self.assertRaisesRegex(FetchError,"disallows"):
            discover_jobs(SHARE,get_web=get)

    def test_redirect_private_is_rejected(self):
        def get(url, **kwargs):
            self.assertEqual(url,SHARE)
            return WebResponse(url,"","text/html",redirect_to="http://127.0.0.1/jobs")
        with self.assertRaises(FetchError):
            discover_jobs(SHARE,get_web=get)

    def test_detailed_pdf_sections(self):
        text=("Job Title: Backend Engineer\n"
              "Responsibilities: Design and implement APIs using Python, SQL and Docker. "
              "The job requires software testing, communication, teamwork, development "
              "and deployment of scalable applications. Experience with Git is beneficial.\n"
              "Closing date: 31 December 2030")
        ad=parse_advertisement_text(text,FINAL)
        self.assertEqual(len(ad.vacancies),1)
        self.assertTrue(ad.vacancies[0].description)
        self.assertEqual(ad.deadline,date(2030,12,31))


class GithubFallbackTests(unittest.TestCase):
    def test_resume_fallback_is_explicit(self):
        path=ROOT/"examples/Alex_Morgan.pdf"
        def unavailable(url):
            raise ValueError("GitHub API DNS error")
        evidence=fetch_profile_evidence((path.name,path.read_bytes()),"alex",
                                        allow_resume_fallback=True,github_loader=unavailable)
        self.assertIsNone(evidence.github)
        self.assertTrue(evidence.resume_text)
        self.assertIn("resume ONLY",evidence.warnings[0])
        self.assertEqual(set(evidence.source_texts),{"Resume"})
        with self.assertRaises(ValueError):
            fetch_profile_evidence((path.name,path.read_bytes()),"alex",
                                   allow_resume_fallback=False,github_loader=unavailable)


if __name__ == "__main__":
    unittest.main()
