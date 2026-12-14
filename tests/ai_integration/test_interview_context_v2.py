import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

from ai_adapter.interview_context import (
    ActiveQuestion, build_interview_context, deadline_question,
    late_policy_question, resolve_short_answer,
)

from ai_adapter.retrieval import VERSION

START = datetime.fromisoformat("2026-12-21T19:00:00+00:00")
ZONE = timezone(timedelta(hours=5))


def resolve(text, field=None, **extra):
    question = extra.pop("question", ActiveQuestion(field) if field else None)
    return resolve_short_answer(text, template="rental", question=question,
                                speaker="payer", **extra)


class InterviewContextTests(unittest.TestCase):
    def test_six_roles_and_deadline_voice(self):
        for template, payer, payee, action in (
            ("rental", "арендатор", "арендодатель", "подтвердить получение ключей"),
            ("sale", "покупатель", "продавец", "подтвердить получение товара"),
            ("service", "заказчик", "исполнитель", "принять работу"),
        ):
            for role, expected in (("payer", payer), ("payee", payee)):
                with self.subTest(template=template, role=role):
                    context = build_interview_context(
                        template=template, creator_role=role, speaker_role=role,
                        active_question=None,
                    )
                    self.assertEqual(context["speaker_label"], expected)
                    self.assertIn(f"{'вы должны' if role == 'payer' else payer + ' должен'} {action}",
                                  deadline_question(template, role))
                    self.assertEqual(context["counterparty_label"], payee if role == "payer" else payer)

    def test_speaker_can_differ_from_creator(self):
        c = build_interview_context(template="rental", creator_role="payee",
                                    speaker_role="payer", active_question=None)
        self.assertEqual(c["speaker_label"], "арендатор")
        self.assertEqual(c["creator_role"], "payee")
        self.assertNotIn("вы", deadline_question("rental", None))

    def test_number_bound_to_payment_day(self):
        for answer in ("15", "15-го", "15-е"):
            with self.subTest(answer=answer):
                r = resolve(answer, "payment_day", payment_day_range=(1, 31))
                self.assertEqual(r.terms, {"payment_day": 15})
        self.assertFalse(resolve("15").handled)
        self.assertFalse(resolve("15", "deposit_minor").handled)
        self.assertIsNone(resolve("32", "payment_day", payment_day_range=(1, 31)).terms)

    def test_limits_come_from_backend(self):
        self.assertIsNone(resolve("29", "payment_day", payment_day_range=(1, 28)).terms)
        self.assertEqual(resolve("29", "payment_day", payment_day_range=(1, 31)).terms,
                         {"payment_day": 29})

    def test_same_day_then_clock(self):
        day = resolve("Сразу в день начала аренды", "handover_deadline_at",
                      starts_at=START, local_zone=ZONE)
        self.assertIsNone(day.terms)
        self.assertIn("22.12.2026 вы должны подтвердить", day.assistant_message)
        ctx = build_interview_context(template="rental", creator_role="payer",
                                      speaker_role="payer", active_question=day.next_question)
        self.assertEqual(json.loads(json.dumps(ctx))["active_question"]["local_date"], "2026-12-22")
        hour = resolve("до 18:00", question=day.next_question, starts_at=START, local_zone=ZONE)
        self.assertEqual(hour.terms, {"handover_deadline_at": "2026-12-22T13:00:00Z"})
        end = resolve("до конца дня", question=day.next_question, starts_at=START, local_zone=ZONE)
        self.assertEqual(end.terms, {"handover_deadline_at": "2026-12-22T19:00:00Z"})
        self.assertIsNone(resolve("00:00", question=day.next_question, starts_at=START, local_zone=ZONE).terms)

    def test_same_day_without_verified_timezone_or_date(self):
        for inputs in ({}, {"starts_at": START}):
            r = resolve("Сразу в день начала аренды", "handover_deadline_at", **inputs)
            self.assertIsNone(r.terms)
            self.assertIsNotNone(r.assistant_message)

    def test_ambiguous_wall_time_requires_offset(self):
        start = datetime.fromisoformat("2026-11-01T04:00:00+00:00")
        zone = ZoneInfo("America/New_York")
        r = resolve("в день начала аренды", "handover_deadline_at", starts_at=start, local_zone=zone)
        ambiguous = resolve("01:30", question=r.next_question, starts_at=start, local_zone=zone)
        self.assertIsNone(ambiguous.terms)
        self.assertIn("точным смещением", ambiguous.assistant_message)

    def test_menu_presets_and_custom_text(self):
        q, text = late_policy_question({"none": "без пени", "standard": "стандартная пеня"})
        self.assertIn("3 — свои условия", text)
        self.assertEqual(resolve("2", question=q).terms, {"late_policy_preset": "standard"})
        custom = resolve("3", question=q)
        self.assertIsNone(custom.terms)
        self.assertIsNone(custom.next_question.choices)
        self.assertFalse(resolve("0,2% в день с четвёртого дня", question=q).handled)
        self.assertFalse(resolve("2", question=custom.next_question).handled)

    def test_preserve_free_form_and_other_fields(self):
        self.assertFalse(resolve("15 и залог 30 000 рублей", "payment_day", payment_day_range=(1, 31)).handled)
        self.assertFalse(resolve("Сразу в день начала аренды", "ends_at_exclusive",
                                 starts_at=START, local_zone=ZONE).handled)

    def test_corpora_metadata_and_bounds(self):
        root = Path(__file__).resolve().parents[2] / "ai_adapter" / "knowledge"
        ids = set()
        for role in ("interview", "compose", "critique"):
            corpus = json.loads((root / f"{role}.json").read_text())
            self.assertEqual(corpus["role"], role)
            self.assertEqual(corpus["version"], VERSION)
            self.assertCountEqual([c["template"] for c in corpus["chunks"] if c["core"]],
                                  ["*", "sale", "service", "rental"])
            for c in corpus["chunks"]:
                self.assertEqual(set(c), {"id","template","title","source","tags","text","core"})
                self.assertTrue(0 < len(c["text"]) <= 850)
                self.assertNotIn(c["id"], ids)
                ids.add(c["id"])
        self.assertGreaterEqual(len(ids), 22)
