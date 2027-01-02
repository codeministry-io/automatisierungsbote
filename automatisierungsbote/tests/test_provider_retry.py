"""A model provider that cannot be reached: which failures pass by themselves, which attempt a case is at, when it is
due again, and the reason a decision names while it waits and once the attempts are spent."""

from datetime import datetime, timedelta
from unittest import TestCase

from automatisierungsbote.core import provider_retry as retry
from automatisierungsbote.core.results import Reason

AT = datetime(2026, 12, 1, 10, 0)


class TransientTest(TestCase):
	def test_a_provider_that_cannot_be_reached_or_did_not_answer_in_time_is_a_failure_that_may_pass(self):
		for code in ("model_provider_unavailable", "model_timeout"):
			with self.subTest(code=code):
				found = retry.transient((Reason("facts_unknown", "x"), Reason(code, "text")))
				self.assertEqual(found, Reason(code, "text"))

	def test_a_refusal_an_invalid_answer_and_anything_else_do_not_pass_by_themselves(self):
		for code in (
			"model_provider_error",
			"model_answer_invalid",
			"model_not_permitted",
			"readings_disagree",
		):
			with self.subTest(code=code):
				self.assertIsNone(retry.transient((Reason(code),)))
		self.assertIsNone(retry.transient(()))


class AttemptTest(TestCase):
	def test_the_attempt_counts_the_earlier_decisions_that_waited_for_the_provider_one_after_the_other(self):
		self.assertEqual(retry.attempt_of([]), 1)
		self.assertEqual(retry.attempt_of([[retry.WAITING], [retry.WAITING]]), 3)
		self.assertEqual(retry.attempt_of([[retry.WAITING], ["mode_proposal"], [retry.WAITING]]), 2)
		self.assertEqual(retry.attempt_of([[retry.EXHAUSTED], [retry.WAITING]]), 1)

	def test_the_waits_grow_and_the_attempts_end_within_the_day(self):
		self.assertEqual(retry.ATTEMPTS, len(retry.BACKOFF_MINUTES) + 1)
		self.assertEqual(list(retry.BACKOFF_MINUTES), sorted(retry.BACKOFF_MINUTES))
		self.assertLess(sum(retry.BACKOFF_MINUTES), 24 * 60)
		self.assertEqual(retry.due(1, AT), AT + timedelta(minutes=15))
		self.assertEqual(retry.due(retry.ATTEMPTS - 1, AT), AT + timedelta(minutes=retry.BACKOFF_MINUTES[-1]))
		self.assertIsNone(retry.due(retry.ATTEMPTS, AT))
		self.assertIsNone(retry.due(0, AT))


class VerdictTest(TestCase):
	def test_a_case_waits_for_the_provider_with_its_attempt_and_when_it_is_tried_again(self):
		reasons = (Reason("model_provider_unavailable", "text"),)
		self.assertEqual(
			retry.verdict(reasons, 1, AT), Reason(retry.WAITING, "attempt 1 of 6, next at 2026-12-01 10:15")
		)
		self.assertEqual(
			retry.verdict(reasons, 5, AT), Reason(retry.WAITING, "attempt 5 of 6, next at 2026-12-01 14:00")
		)

	def test_after_the_last_attempt_the_case_is_held_for_a_person(self):
		reasons = (Reason("model_timeout", "pages"),)
		self.assertEqual(
			retry.verdict(reasons, 6, AT),
			Reason(retry.EXHAUSTED, "6 attempts, the last at 2026-12-01 10:00 (model_timeout)"),
		)
		self.assertEqual(retry.verdict(reasons, 9, AT).code, retry.EXHAUSTED)

	def test_a_case_without_such_a_failure_waits_for_nothing(self):
		self.assertIsNone(retry.verdict((Reason("model_provider_error"),), 1, AT))


class ProviderFailureTest(TestCase):
	"""The failure of a provider that the health of the engine names: that of a model step, or that of an optional
	question whose answer was not needed, which the decision names inside its reason."""

	def test_a_failure_of_a_provider_is_named_whether_or_not_the_question_was_needed(self):
		for reasons, expected in (
			((Reason("model_provider_error", "text"),), Reason("model_provider_error", "text")),
			(
				(Reason("model_optional_failed", "model_provider_unavailable: pages"),),
				Reason("model_provider_unavailable", "pages"),
			),
			((Reason("model_optional_failed", "model_timeout"),), Reason("model_timeout", "")),
			((Reason("model_optional_failed", "readings_disagree: text vs pages"),), None),
			((Reason("facts_unknown", "x"),), None),
		):
			with self.subTest(reasons=reasons):
				self.assertEqual(retry.provider_failure(reasons), expected)
		self.assertEqual(retry.PROVIDER_FAILURES, frozenset({*retry.TRANSIENT, "model_provider_error"}))
		self.assertEqual(retry.OPTIONAL_FAILED, "model_optional_failed")
