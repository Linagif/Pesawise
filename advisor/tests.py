import json
from io import BytesIO
from datetime import date, timedelta
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse

from advisor import assistant as assistant_service
from advisor.rules import generate_tips
from core.testing import BaseTestCase


class AdvisorTests(BaseTestCase):
    def texts(self, today=None):
        return " ".join(t["title"] + " " + t["text"] for t in generate_tips(self.user, today or self.today))

    def test_no_data_gives_getting_started_only(self):
        tips = generate_tips(self.user, self.today)
        self.assertEqual(len(tips), 1)
        self.assertIn("first expense", tips[0]["text"])

    def test_prompts_for_budget_when_none(self):
        self.expense(100)
        self.assertIn("no budget", self.texts())

    def test_overspend_and_near_limit_rules(self):
        self.budget(Food=1000, Transport=1000)
        self.expense(850, category="Food"); self.expense(1200, category="Transport")
        t = self.texts()
        self.assertIn("used 85.0% of your Food budget", t)
        self.assertIn("gone over your Transport budget", t)

    def test_no_average_tip_without_enough_history(self):
        base = self.today.replace(day=1)
        if self.today.day < 8:
            self.skipTest("needs a few days earlier in the month")
        self.expense(100, day=base); self.expense(900)
        self.assertNotIn("Higher than usual", self.texts())          # only 1 earlier day -> not enough data

    def test_above_average_tip_with_enough_history(self):
        today = date(self.today.year, self.today.month, 1) + timedelta(days=9)   # the 10th: 9 earlier days available
        if today > self.today:
            self.skipTest("future date")
        for i in range(6):
            self.expense(100, day=today.replace(day=1) + timedelta(days=i))
        self.expense(800, day=today)
        self.assertIn("Higher than usual", self.texts(today))

    def test_unplanned_purchases_rule(self):
        for _ in range(3):
            self.expense(50, planned=False)
        self.assertIn("unplanned purchases", self.texts())

    def test_savings_progress_tip(self):
        self.expense(10)
        g = self.goal(target=1000); self.contribute(g, 300)
        self.assertIn("30.0% of the way", self.texts())

    def test_tips_only_from_own_data_and_page_renders(self):
        self.expense(100, user=self.other); self.budget(user=self.other, Food=10)
        self.assertEqual(len(generate_tips(self.user, self.today)), 1)
        r = self.client.get(reverse("advisor:tips"))
        self.assertContains(r, "not from a professional financial adviser")


class AssistantTests(BaseTestCase):
    def test_assistant_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("advisor:assistant"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_financial_snapshot_contains_only_users_aggregates(self):
        self.income(500, desc="Secret income note")
        self.expense(125, desc="Private purchase")
        self.expense(9000, user=self.other, desc="Other user's purchase")
        goal = self.goal(name="Secret savings goal", target=1000)
        self.contribute(goal, 250)
        self.goal(user=self.other, name="Other user's savings goal", target=500)

        snapshot = assistant_service.financial_snapshot(self.user, self.today)
        serialized = json.dumps(snapshot)

        self.assertEqual(snapshot["income"], "500.00")
        self.assertEqual(snapshot["expenses"], "125.00")
        self.assertEqual(snapshot["savings_goals"][0]["current"], "250.00")
        self.assertEqual(snapshot["savings_goals"][0]["progress"], "25.0")
        self.assertNotIn("Private purchase", serialized)
        self.assertNotIn("Secret income note", serialized)
        self.assertNotIn("Other user's savings goal", serialized)
        self.assertNotIn("Other user's purchase", serialized)
        self.assertNotIn("9000.00", serialized)

    @override_settings(
        FINANCIAL_ASSISTANT_ENDPOINT="https://private.example/v1/chat/completions",
        FINANCIAL_ASSISTANT_MODEL="private-model",
        FINANCIAL_ASSISTANT_API_KEY="test-secret",
        FINANCIAL_ASSISTANT_TIMEOUT=3,
    )
    @patch("advisor.assistant.build_opener")
    def test_explicit_consent_calls_private_endpoint_with_aggregate_only(self, build_opener):
        class FakeResponse(BytesIO):
            status = 200

        opener = build_opener.return_value
        opener.open.return_value = FakeResponse(
            b'{"choices":[{"message":{"content":"Most of your spending is in Food."}}]}')
        self.income(500, desc="Private income description")
        self.expense(125, desc="Private purchase description")
        self.goal(name="Private goal name", target=10000)

        response = self.client.post(reverse("advisor:assistant"), {
            "question": "Where does most of my money go?",
            "consent": "on",
        })

        self.assertContains(response, "Most of your spending is in Food.")
        request = opener.open.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        sent = payload["messages"][1]["content"]
        self.assertIn('"expenses": "125.00"', sent)
        self.assertNotIn("Private income description", sent)
        self.assertNotIn("Private purchase description", sent)
        self.assertNotIn("alice", sent)
        self.assertIn('"savings_goals": [{"current": "0.00", "target": "10000.00"', sent)
        self.assertNotIn("Private goal name", sent)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-secret")

    @override_settings(
        FINANCIAL_ASSISTANT_ENDPOINT="https://private.example/v1/chat/completions",
        FINANCIAL_ASSISTANT_MODEL="private-model",
    )
    @patch("advisor.assistant.build_opener")
    def test_assistant_does_not_send_without_consent(self, build_opener):
        response = self.client.post(reverse("advisor:assistant"), {
            "question": "How can I save more?",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This field is required.")
        build_opener.assert_not_called()

    @override_settings(FINANCIAL_ASSISTANT_ENDPOINT="http://external.example/chat", FINANCIAL_ASSISTANT_MODEL="private-model")
    def test_non_tls_remote_assistant_endpoint_is_rejected(self):
        with self.assertRaises(assistant_service.AssistantError):
            assistant_service.ask_private_endpoint("Question", {})
