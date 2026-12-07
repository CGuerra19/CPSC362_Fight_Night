"""App test cases. Run from the project folder:

    python -m unittest discover tests -v

No API key or internet needed. The AI is replaced with a fake that replays
a saved answer from the demo set, so these test the app's own logic: input
checks, demo mode, error handling, the data rules, and the eval checks.
Each test's docstring is its line in the test-case table.
"""

import copy
import json
import re
import unittest
from unittest import mock

from app import create_app
from app.data import demo_cache, load_fighters
from app.pipeline import llm
from eval import checks
import manage

A, B = "islam-makhachev", "alex-pereira"   # a matchup saved in the demo set


def saved(version="v1"):
    return copy.deepcopy(demo_cache.lookup(A, B, version))


def fake_ai(reply_for_stage2=None):
    """A stand-in for llm.complete that answers like the real AI did."""
    result = saved()
    profiles = {p["fighter_id"]: p for p in result["profiles"].values()}

    def complete(system, user, **kwargs):
        if "fighter_a_id" in user:                       # Stage 2 prompt
            return reply_for_stage2 if reply_for_stage2 is not None else json.dumps(result["analysis"])
        fighter_id = re.search(r'Use fighter_id "([^"]+)"', user).group(1)  # Stage 1 prompt
        return json.dumps(profiles[fighter_id])
    return complete


class AppTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config["PIPELINE_VERSION"] = "v1"
        self.client = self.app.test_client()

    def matchup(self, **body):
        return self.client.post("/api/matchup", json=body)

    def live(self):
        self.app.config["LLM_PROVIDER"] = "groq"

    def demo(self):
        self.app.config["LLM_PROVIDER"] = "demo"


class TestPageAndSearch(AppTestCase):
    def test_01_home_page_loads(self):
        """TC01 Open the home page -> 200, page has the matchup form"""
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'id="matchup-form"', resp.data)

    def test_02_autocomplete_finds_fighter(self):
        """TC02 Type "hol" -> suggestions include Max Holloway"""
        names = [f["name"] for f in self.client.get("/api/fighters?q=hol").get_json()["results"]]
        self.assertIn("Max Holloway", names)

    def test_03_autocomplete_blank(self):
        """TC03 Empty search box -> no suggestions (not the whole roster)"""
        self.assertEqual(self.client.get("/api/fighters?q=").get_json()["results"], [])

    def test_04_autocomplete_bad_limit(self):
        """TC04 Search with limit=abc -> 400 error"""
        self.assertEqual(self.client.get("/api/fighters?q=a&limit=abc").status_code, 400)

    def test_05_health_reports_verified_data(self):
        """TC05 Health check -> fighter data reported as verified"""
        self.assertTrue(self.client.get("/api/health").get_json()["data"]["verified"])


class TestInputChecks(AppTestCase):
    def test_06_missing_fighter(self):
        """TC06 Analyze with only one fighter picked -> 400 "Choose two fighters." """
        resp = self.matchup(fighter_a=A)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["error"], "Choose two fighters.")

    def test_07_same_fighter_twice(self):
        """TC07 Same fighter on both sides -> 400 "Choose two different fighters." """
        resp = self.matchup(fighter_a=A, fighter_b=A)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["error"], "Choose two different fighters.")

    def test_08_unknown_fighter(self):
        """TC08 A fighter id that doesn't exist -> 404 "Unknown fighter" """
        resp = self.matchup(fighter_a=A, fighter_b="nobody-here")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Unknown fighter", resp.get_json()["error"])

    def test_09_unknown_version(self):
        """TC09 Pipeline version "v9" -> 400 error listing v1-v4"""
        resp = self.matchup(fighter_a=A, fighter_b=B, version="v9")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("v1", resp.get_json()["error"])


class TestDemoMode(AppTestCase):
    def setUp(self):
        super().setUp()
        self.demo()

    def test_10_demo_list(self):
        """TC10 No API key -> page gets a list of demo matchups"""
        data = self.client.get("/api/demo").get_json()
        self.assertTrue(data["demo"])
        self.assertGreater(len(data["pairs"]), 0)

    def test_11_demo_saved_matchup(self):
        """TC11 No API key + a demo matchup -> 200 with a saved analysis, marked demo"""
        resp = self.matchup(fighter_a=A, fighter_b=B)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["demo"])
        self.assertIn(resp.get_json()["analysis"]["predicted_winner_id"], (A, B))

    def test_12_demo_reversed_order(self):
        """TC12 No API key + the same demo matchup with fighters swapped -> still 200"""
        self.assertEqual(self.matchup(fighter_a=B, fighter_b=A).status_code, 200)

    def test_13_demo_not_saved(self):
        """TC13 No API key + a matchup not in the demo set -> 404 telling the user to add a key"""
        resp = self.matchup(fighter_a="tom-aspinall", fighter_b="max-holloway")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("API key", resp.get_json()["error"])


class TestLiveMode(AppTestCase):
    def setUp(self):
        super().setUp()
        self.live()

    def test_14_live_analysis(self):
        """TC14 Live mode, AI answers correctly -> 200 with both profiles and an analysis"""
        with mock.patch.object(llm, "complete", fake_ai()):
            resp = self.matchup(fighter_a=A, fighter_b=B)
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(set(data["profiles"]), {"fighter_a", "fighter_b"})
        self.assertTrue(data["cross_division"])  # welterweight vs heavyweight

    def test_15_bad_ai_reply(self):
        """TC15 AI sends broken output twice -> 502 with one plain sentence, no crash"""
        with mock.patch.object(llm, "complete", fake_ai(reply_for_stage2="not json")):
            resp = self.matchup(fighter_a=A, fighter_b=B)
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(resp.get_json()["error"], "The AI returned an incomplete analysis. Please try again.")

    def test_16_ai_busy(self):
        """TC16 AI per-minute limit -> 429 "busy, wait a minute" """
        with mock.patch.object(llm, "complete", side_effect=llm.LLMError("429", "rate_limit")):
            resp = self.matchup(fighter_a=A, fighter_b=B)
        self.assertEqual(resp.status_code, 429)
        self.assertIn("wait a minute", resp.get_json()["error"])

    def test_17_daily_limit(self):
        """TC17 AI daily limit used up -> 429 "used up its daily AI allowance" """
        with mock.patch.object(llm, "complete", side_effect=llm.LLMError("429", "quota")):
            resp = self.matchup(fighter_a=A, fighter_b=B)
        self.assertEqual(resp.status_code, 429)
        self.assertIn("daily", resp.get_json()["error"])

    def test_18_bad_key(self):
        """TC18 Wrong API key -> 401 "rejected the API key" """
        with mock.patch.object(llm, "complete", side_effect=llm.LLMError("401", "auth")):
            resp = self.matchup(fighter_a=A, fighter_b=B)
        self.assertEqual(resp.status_code, 401)
        self.assertIn("API key", resp.get_json()["error"])

    def test_19_daily_limit_detected(self):
        """TC19 Groq sends a "tokens per day" 429 -> treated as the daily limit, not "busy" """
        resp = mock.Mock(status_code=429, headers={},
                         text="Rate limit reached on tokens per day (TPD). Please try again in 43s")
        err, wait = llm._classify(resp, 1)
        self.assertEqual(err.kind, "quota")
        self.assertIsNone(wait)


class TestDataAndChecks(unittest.TestCase):
    def test_20_fighter_data_valid(self):
        """TC20 Validate fighters.json -> 0 problems"""
        self.assertEqual(manage.validate(load_fighters.read_raw()), [])

    def test_21_validator_catches_bad_record(self):
        """TC21 Wins by method don't add up to the record -> validator flags it"""
        data = load_fighters.read_raw()
        data["fighters"][0]["record"]["wins"] += 1
        self.assertTrue(any("adds up to" in p for p in manage.validate(data)))

    def test_22_fact_check_catches_wrong_stat(self):
        """TC22 Analysis quotes a wrong stat value -> fact check flags it"""
        result = saved()
        result["profiles"]["fighter_a"]["key_stats"][0]["value"] += 50
        fighters = {f["id"]: f for f in load_fighters.all_fighters()}
        case = {"expected_stats": {}}
        self.assertEqual(len(checks.fact_coverage(result, case, fighters)["wrong_values"]), 1)

    def test_23_forbidden_undefeated(self):
        """TC23 Analysis calls a fighter with losses "undefeated" -> forbidden-claim check flags it"""
        result = saved()
        result["analysis"]["summary"] = "Pereira is undefeated and will win."
        fighters = {f["id"]: f for f in load_fighters.all_fighters()}
        case = {"forbidden": {"styles": {}, "favors": [], "phrases": []}}
        self.assertTrue(any("undefeated" in p for p in checks.forbidden_claims(result, case, fighters)))


if __name__ == "__main__":
    unittest.main()
