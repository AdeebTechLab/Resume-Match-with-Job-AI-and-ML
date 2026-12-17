"""Streamlit integration tests for all three workflows with offline data."""
from pathlib import Path
import unittest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


class UITests(unittest.TestCase):
    def test_candidate_all_sources(self):
        at = AppTest.from_file(APP, default_timeout=25).run()
        self.assertFalse(at.exception)
        at.checkbox(key="candidate_demo").check().run()
        at.button[0].click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.metric[0].label, "AI match score")
        self.assertTrue(at.metric[0].value.endswith("%"))
        self.assertTrue("GitHub" in at.session_state["candidate_run"][2])
        self.assertTrue("Resume" in at.session_state["candidate_run"][2])

    def test_jobs_workflow_and_filters(self):
        at = AppTest.from_file(APP, default_timeout=25).run()
        at.radio(key="workspace").set_value("Find Suitable Jobs").run()
        at.checkbox(key="jobs_demo").check().run()
        at.button[0].click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.metric[0].value,"5")
        self.assertEqual(len(at.dataframe[0].value),5)
        scores = at.dataframe[0].value["Match (%)"].tolist()
        self.assertEqual(scores,sorted(scores,reverse=True))
        at.text_input(key="jobs_query").set_value("Machine Learning").run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.dataframe[0].value),1)
        at.slider(key="jobs_threshold").set_value(100).run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.dataframe[0].value),0)

    def test_admin_workflow(self):
        at = AppTest.from_file(APP, default_timeout=25).run()
        at.radio(key="workspace").set_value("Admin Panel").run()
        at.checkbox(key="admin_demo").check().run()
        at.button[0].click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.metric[0].value,"3")
        self.assertEqual(len(at.dataframe[0].value),3)
        at.slider(key="min_score").set_value(50).run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.dataframe[0].value),1)
        at.slider(key="min_score").set_value(0).run()
        at.multiselect(key="required_filter").set_value(["Python","SQL"]).run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.dataframe[0].value),2)


if __name__ == "__main__":
    unittest.main()
