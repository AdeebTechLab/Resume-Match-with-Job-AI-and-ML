import base64
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from resume_match.github import github_username, load_github_profile, example_github_profile
from resume_match.jobs import discover_jobs, rank_jobs, example_jobs
from resume_match.network import WebResponse, FetchError, public_url
from resume_match.profiles import create_profile, match_profile

ROOT = Path(__file__).resolve().parents[1]
JOB = (ROOT / "examples/job_description.txt").read_text()


def mock_github(url):
    if url.endswith("/users/alex"):
        return {"login": "alex", "public_repos": 3}
    if "/repos?type=owner" in url:
        return [
            {"name": "analytics", "description": "Data analysis with Python and SQL", "language": "Python", "topics": ["pandas"], "fork": False},
            {"name": "forked", "description": "Kubernetes", "language": "Go", "fork": True},
            {"name": "archived", "description": "Java", "language": "Java", "archived": True},
        ]
    if url.endswith("/languages"):
        return {"Python": 100, "JavaScript": 30}
    if url.endswith("/readme"):
        return {"encoding": "base64", "content": base64.b64encode(b"NumPy Power BI SQL statistics Git").decode()}
    raise AssertionError(url)


DESC = "Responsibilities include developing Python and SQL applications, data analysis, teamwork, Git and building useful dashboards for business reporting."


class GithubTests(unittest.TestCase):
    def test_username_validation(self):
        self.assertEqual(github_username("https://github.com/OctoCat"), "OctoCat")
        self.assertEqual(github_username("@alex"), "alex")
        for x in ("https://evil.example/alex", "https://github.com/alex/repo", "bad user"):
            with self.assertRaises(ValueError):
                github_username(x)

    def test_public_repository_evidence(self):
        p = load_github_profile("alex", get_json=mock_github)
        self.assertEqual(len(p.repositories), 1)
        self.assertIn("Python", p.detected_skills)
        self.assertIn("NumPy", p.detected_skills)
        self.assertIn("JavaScript", p.detected_skills)
        self.assertNotIn("Kubernetes", p.detected_skills)
        self.assertIn("Power BI", p.evidence_text)

    def test_rate_error(self):
        with self.assertRaisesRegex(ValueError, "rate-limited"):
            load_github_profile("alex", get_json=lambda _: (_ for _ in ()).throw(FetchError("blocked",429)))

    def test_combined_matching(self):
        path = ROOT / "examples/Alex_Morgan.pdf"
        p = create_profile((path.name,path.read_bytes()), example_github_profile())
        overall, breakdown, required = match_profile(p, JOB)
        self.assertEqual(set(breakdown), {"Resume","GitHub"})
        self.assertTrue(0 < overall.score <= 100)
        self.assertIn("Python", overall.matched_skills)
        self.assertIn("Python", required)


class PublicWebTests(unittest.TestCase):
    def test_reject_local(self):
        for url in ("http://localhost/jobs", "http://127.0.0.1", "http://169.254.169.254", "ftp://example.org", "https://user:pass@example.org", "https://example.org:8443"):
            with self.subTest(url=url), self.assertRaises(FetchError):
                public_url(url, resolve=False)

    def test_dns_private(self):
        fake = [(None,None,None,None,("10.1.0.1",443))]
        with patch("resume_match.network.socket.getaddrinfo", return_value=fake):
            with self.assertRaises(FetchError):
                public_url("https://host.example")


class JobDiscoveryTests(unittest.TestCase):
    def test_greenhouse(self):
        def fetch_json(url):
            self.assertIn("boards-api.greenhouse.io",url)
            return {"jobs":[{"id":1,"title":"Data Analyst","location":{"name":"Remote"},
                             "content":DESC,"absolute_url":"https://job-boards.greenhouse.io/acme/jobs/1"},
                            {"id":2,"title":"Backend Engineer","location":{"name":"London"},
                             "content":DESC,"absolute_url":"https://job-boards.greenhouse.io/acme/jobs/2"}]}
        result = discover_jobs("https://job-boards.greenhouse.io/acme",get_json=fetch_json)
        self.assertEqual(len(result.jobs),2)
        self.assertEqual(result.jobs[0].location,"Remote")
        self.assertEqual(len(discover_jobs("https://job-boards.greenhouse.io/acme/jobs/2",get_json=fetch_json).jobs),1)

    def test_lever(self):
        result = discover_jobs("https://jobs.lever.co/acme",get_json=lambda _: [
           {"id":"abc","text":"Data Analyst","categories":{"location":"Lahore"},"descriptionPlain":DESC,
            "lists":[{"text":"Requirements","content":"<li>NumPy</li>"}],
            "hostedUrl":"https://jobs.lever.co/acme/abc"}])
        self.assertEqual(len(result.jobs),1)
        self.assertIn("NumPy",result.jobs[0].description)

    def test_ashby(self):
        result = discover_jobs("https://jobs.ashbyhq.com/acme",get_json=lambda _: {"jobs":[
           {"title":"Data Analyst","location":"Remote","isRemote":True,"descriptionPlain":DESC,
            "jobUrl":"https://jobs.ashbyhq.com/acme/abc"}]})
        self.assertEqual(len(result.jobs),1)
        self.assertEqual(result.jobs[0].title,"Data Analyst")

    def test_structured_and_links(self):
        base = "https://careers.example.org/jobs"
        detail = base + "/2"
        one = {"@context":"https://schema.org","@type":"JobPosting","title":"Data Analyst",
               "description":DESC,"hiringOrganization":{"name":"ExampleCo"},"url":base+"/1"}
        pages = {
            "https://careers.example.org/robots.txt": "User-agent: *\nAllow: /",
            base: f'<html><script type="application/ld+json">{json.dumps(one)}</script><a href="/jobs/2">Backend developer</a></html>',
            detail: '<html><main><h1>Backend developer</h1><p>Responsibilities include building scalable APIs and backend services using Python FastAPI REST APIs PostgreSQL Docker Linux Git and automated tests. Candidates should have experience developing clean maintainable software.</p></main></html>',
        }
        def read(url, **kwargs):
            return WebResponse(url,pages[url],"text/html" if not url.endswith("robots.txt") else "text/plain")
        result = discover_jobs(base,get_web=read)
        self.assertEqual([job.title for job in result.jobs],["Data Analyst","Backend developer"])

    def test_robots_disallow(self):
        with self.assertRaisesRegex(FetchError,"disallows"):
            discover_jobs("https://example.org/jobs",get_web=lambda url, **kwargs: WebResponse(url,
               "User-agent: *\nDisallow: /jobs","text/plain"))

    def test_ranking(self):
        profile = create_profile(None,example_github_profile())
        ranked = rank_jobs(profile.text,example_jobs().jobs)
        self.assertEqual(len(ranked),5)
        self.assertEqual([r.match.score for r in ranked], sorted([r.match.score for r in ranked],reverse=True))
        self.assertTrue(ranked[0].job.title in ("Junior Data Analyst","Machine Learning Intern"))
        self.assertTrue(all(0 <= r.match.score <= 100 for r in ranked))


if __name__ == "__main__":
    unittest.main()
