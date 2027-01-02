"""The hit-rate gate from shadow to automatic: counts only the records of exactly one rule (its key and the hash of its
version), template and model whose checks passed and which a person handled, and explains every condition it finds
unmet."""

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.gate import (
	DETERMINISTIC,
	MODEL_STEP,
	GateInputError,
	GateParameters,
	GateSubject,
	ShadowRecord,
	add_months,
	hit_rate_gate,
)

RULE = GateSubject("a" * 64, rule_key="bank.fees")
MODEL = GateSubject("a" * 64, "account_choice", 2, "local-model", rule_key="bank.fees")
START = datetime(2027, 1, 8, 9, tzinfo=UTC)


def records(subject, count, *, days=31, disagree=(), checks_failed=(), pending=()):
	"""`count` records spread evenly over `days` days from the start."""
	return [
		ShadowRecord(
			subject,
			START + timedelta(days=days) * index / max(count - 1, 1),
			checks_passed=index not in checks_failed,
			agreed=None if index in pending else index not in disagree,
		)
		for index in range(count)
	]


def codes(verdict):
	return [reason.code for reason in verdict.reasons]


class ParametersTest(TestCase):
	def test_the_defaults(self):
		self.assertEqual(DETERMINISTIC, GateParameters(15, 1, Decimal(1), 0))
		self.assertEqual(MODEL_STEP, GateParameters(50, 1, Decimal("0.98"), 50))

	def test_parameters_are_checked(self):
		for arguments in (
			(0, 1, Decimal(1), 0),
			(-1, 1, Decimal(1), 0),
			(True, 1, Decimal(1), 0),
			(15, -1, Decimal(1), 0),
			(15, 1, Decimal(1), 1.5),
			(15, 1, Decimal(0), 0),
			(15, 1, Decimal("1.01"), 0),
			(15, 1, 0.98, 0),
		):
			with self.subTest(arguments=arguments), self.assertRaises(GateInputError):
				GateParameters(*arguments)


class SubjectTest(TestCase):
	def test_a_subject_is_a_rule_hash_with_all_or_none_of_the_model_step(self):
		self.assertFalse(RULE.has_model_step)
		self.assertTrue(MODEL.has_model_step)
		for arguments in (
			("abc",),
			(None,),
			("a" * 64, "account_choice"),
			("a" * 64, None, 1, "local-model"),
			("a" * 64, "account_choice", 0, "local-model"),
			("a" * 64, "account_choice", True, "local-model"),
			("a" * 64, "account_choice", 1, " "),
			("a" * 64, "Account", 1, "local-model"),
		):
			with self.subTest(arguments=arguments), self.assertRaises(GateInputError):
				GateSubject(*arguments, rule_key="bank.fees")
		for key in ("", "Bank Fees", None, 1):
			with self.subTest(key=key), self.assertRaises(GateInputError):
				GateSubject("a" * 64, rule_key=key)
		with self.assertRaises(TypeError):
			GateSubject("a" * 64)


class MonthsTest(TestCase):
	def test_calendar_months_with_the_last_day_where_a_month_is_shorter(self):
		self.assertEqual(add_months(datetime(2027, 1, 31, tzinfo=UTC), 1), datetime(2027, 2, 28, tzinfo=UTC))
		self.assertEqual(add_months(datetime(2028, 1, 31, tzinfo=UTC), 1), datetime(2028, 2, 29, tzinfo=UTC))
		self.assertEqual(add_months(datetime(2027, 12, 15, tzinfo=UTC), 1), datetime(2028, 1, 15, tzinfo=UTC))
		self.assertEqual(add_months(datetime(2027, 3, 15, tzinfo=UTC), 0), datetime(2027, 3, 15, tzinfo=UTC))
		self.assertEqual(add_months(datetime(2027, 3, 15, tzinfo=UTC), 13), datetime(2028, 4, 15, tzinfo=UTC))


class DeterministicTest(TestCase):
	def test_fifteen_agreeing_decisions_over_a_month_pass(self):
		verdict = hit_rate_gate(RULE, records(RULE, 15))
		self.assertTrue(verdict.passed)
		self.assertEqual((verdict.counted, verdict.agreed, verdict.ignored), (15, 15, 0))
		self.assertEqual((verdict.first, verdict.last), (START, START + timedelta(days=31)))
		self.assertEqual(verdict.reasons, ())

	def test_fewer_decisions_or_a_shorter_period_fail(self):
		self.assertEqual(codes(hit_rate_gate(RULE, records(RULE, 14))), ["too_few_decisions"])
		self.assertEqual(codes(hit_rate_gate(RULE, records(RULE, 100, days=30))), ["period_too_short"])

	def test_one_disagreement_fails(self):
		verdict = hit_rate_gate(RULE, records(RULE, 100, disagree={3}))
		self.assertEqual(codes(verdict), ["agreement_too_low"])
		self.assertEqual(verdict.reasons[0].detail, "99 of 100 agreed")

	def test_no_decisions_fail_on_every_count(self):
		verdict = hit_rate_gate(RULE, [])
		self.assertFalse(verdict.passed)
		self.assertEqual(codes(verdict), ["too_few_decisions", "period_too_short", "agreement_too_low"])
		self.assertIsNone(verdict.first)

	def test_only_handled_records_with_passed_checks_count(self):
		verdict = hit_rate_gate(RULE, records(RULE, 17, checks_failed={1}, pending={2}))
		self.assertEqual(verdict.counted, 15)
		self.assertTrue(verdict.passed)
		self.assertEqual(hit_rate_gate(RULE, records(RULE, 16, checks_failed={5})).counted, 15)

	def test_two_rules_with_the_same_content_are_counted_separately(self):
		"""Two keys with the same content, such as the same rule in two companies, each need their own evidence."""
		twin = GateSubject("a" * 64, rule_key="bank.fees_south")
		verdict = hit_rate_gate(RULE, records(twin, 30) + records(RULE, 10))
		self.assertEqual((verdict.counted, verdict.ignored), (10, 30))
		self.assertFalse(verdict.passed)
		self.assertTrue(hit_rate_gate(twin, records(twin, 30) + records(RULE, 10)).passed)

	def test_records_of_another_version_are_ignored(self):
		other = GateSubject("b" * 64, rule_key="bank.fees")
		verdict = hit_rate_gate(RULE, records(other, 30) + records(RULE, 10))
		self.assertEqual((verdict.counted, verdict.ignored), (10, 30))
		self.assertFalse(verdict.passed)

	def test_the_parameters_can_be_given(self):
		parameters = GateParameters(
			minimum_decisions=5, minimum_months=0, minimum_agreement=Decimal("0.8"), clean_tail=0
		)
		self.assertTrue(hit_rate_gate(RULE, records(RULE, 5, days=1, disagree={0}), parameters).passed)

	def test_the_order_of_the_records_does_not_matter(self):
		given = records(RULE, 20, disagree={19})
		self.assertEqual(hit_rate_gate(RULE, given), hit_rate_gate(RULE, list(reversed(given))))


class ModelStepTest(TestCase):
	def test_fifty_decisions_over_a_month_with_98_percent_and_a_clean_tail_pass(self):
		self.assertTrue(hit_rate_gate(MODEL, records(MODEL, 100, disagree={0, 1})).passed)

	def test_the_model_defaults_apply_to_a_model_step(self):
		self.assertEqual(codes(hit_rate_gate(MODEL, records(MODEL, 49))), ["too_few_decisions"])
		self.assertEqual(codes(hit_rate_gate(MODEL, records(MODEL, 60, days=29))), ["period_too_short"])

	def test_below_98_percent_fails(self):
		self.assertEqual(
			codes(hit_rate_gate(MODEL, records(MODEL, 100, disagree={0, 1, 2}))), ["agreement_too_low"]
		)

	def test_a_wrong_answer_among_the_last_fifty_fails(self):
		verdict = hit_rate_gate(MODEL, records(MODEL, 100, disagree={50}))
		self.assertEqual(codes(verdict), ["disagreement_in_last_decisions"])
		self.assertTrue(hit_rate_gate(MODEL, records(MODEL, 100, disagree={49})).passed)

	def test_a_change_of_template_version_or_model_starts_from_zero(self):
		for changed in (
			GateSubject("a" * 64, "account_choice", 3, "local-model", rule_key="bank.fees"),
			GateSubject("a" * 64, "account_choice", 2, "other-model", rule_key="bank.fees"),
			GateSubject("a" * 64, "other_template", 2, "local-model", rule_key="bank.fees"),
			GateSubject("c" * 64, "account_choice", 2, "local-model", rule_key="bank.fees"),
			RULE,
		):
			with self.subTest(changed=changed):
				verdict = hit_rate_gate(changed, records(MODEL, 100))
				self.assertEqual((verdict.counted, verdict.ignored), (0, 100))


class FollowUpTest(TestCase):
	"""The version of the follow-up of a template is part of the subject; a record whose follow-up was not asked counts
	for every version of it."""

	NEW = GateSubject("a" * 64, "account_choice", 2, "local-model", rule_key="bank.fees", follow_up_version=2)

	def test_evidence_of_another_version_of_the_follow_up_does_not_count(self):
		old = GateSubject(
			"a" * 64, "account_choice", 2, "local-model", rule_key="bank.fees", follow_up_version=1
		)
		verdict = hit_rate_gate(self.NEW, records(old, 100))
		self.assertEqual((verdict.counted, verdict.ignored), (0, 100))
		self.assertTrue(hit_rate_gate(self.NEW, records(self.NEW, 100)).passed)

	def test_a_record_whose_follow_up_was_not_asked_counts_for_every_version(self):
		verdict = hit_rate_gate(self.NEW, records(MODEL, 100))
		self.assertEqual((verdict.counted, verdict.ignored, verdict.passed), (100, 0, True))

	def test_decisions_with_a_line_in_doubt_are_no_evidence_so_sure_ones_alone_must_meet_the_gate(self):
		doubtful = set(range(1, 60, 2))
		mixed = records(self.NEW, 61, checks_failed=doubtful)
		verdict = hit_rate_gate(self.NEW, mixed)
		self.assertEqual((len(doubtful), verdict.counted, codes(verdict)), (30, 31, ["too_few_decisions"]))

	def test_the_version_of_a_follow_up_is_a_number_of_a_model_step(self):
		for value in (0, True, "2", 1.0):
			with self.subTest(value=value), self.assertRaises(GateInputError):
				GateSubject("a" * 64, "account_choice", 2, "m", rule_key="bank.fees", follow_up_version=value)
		with self.assertRaises(GateInputError):
			GateSubject("a" * 64, rule_key="bank.fees", follow_up_version=2)


class InputTest(TestCase):
	def test_malformed_input_is_refused(self):
		naive = ShadowRecord(RULE, datetime(2027, 1, 8), checks_passed=True, agreed=True)
		wrong = (
			[naive],
			["record"],
			[ShadowRecord("subject", START, True, True)],
			[ShadowRecord(RULE, "2027-01-08", True, True)],
			[ShadowRecord(RULE, START, 1, True)],
			[ShadowRecord(RULE, START, True, "yes")],
		)
		for given in wrong:
			with self.subTest(given=given), self.assertRaises(GateInputError):
				hit_rate_gate(RULE, given)
		with self.assertRaises(GateInputError):
			hit_rate_gate("a" * 64, [])
		with self.assertRaises(GateInputError):
			hit_rate_gate(RULE, [], {"minimum_decisions": 1})

	def test_times_in_different_zones_are_compared_as_moments(self):
		berlin = timezone(timedelta(hours=1))
		given = [ShadowRecord(RULE, START.astimezone(berlin), True, True), *records(RULE, 15)[1:]]
		self.assertTrue(hit_rate_gate(RULE, given).passed)
