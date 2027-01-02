"""The figures of the reports from plain records of the decision log and the rules: the automatic postings by month
and their list, the shadow comparison with the hit-rate gate, the history of a rule version and the rule register."""

import json
from datetime import date, datetime
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.gate import GateVerdict
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.results import Reason
from automatisierungsbote.messages import GATE_REASONS, REPORT_GATE_COUNTS, REPORT_GATE_PASSED
from automatisierungsbote.records.reports import (
	ALL_COLUMNS,
	NO_SINGLE_RULE,
	SHADOW_COLUMNS,
	TEXTS,
	TOTAL,
	Event,
	columns,
	disagreements,
	execution,
	gate_texts,
	history,
	last_mode_change,
	month_ends,
	month_range,
	monthly,
	postings,
	register,
	shadow,
)
from automatisierungsbote.tests.test_presentation import (
	FACTS,
	FORMATTER,
	REGISTRY,
	fee_preview,
	note_pack,
	stored,
)

NOVEMBER = date(2026, 11, 3)
DECEMBER = date(2026, 12, 9)
MOMENT = datetime(2026, 12, 9, 10, 30)


def decision(name="dec-1", day=NOVEMBER, *, facts=FACTS, **fields) -> dict:
	"""A decision of the bank fee rule `bank.fees` v2 about a withdrawal of 7.50 EUR, changed by `fields`."""
	values, _checks = stored(fee_preview(), facts=facts)
	return values | {"name": name, "document_date": day, "creation": MOMENT} | fields


def executed(name="dec-1", day=NOVEMBER, **fields) -> dict:
	return decision(
		name, day, executed=1, result_type="Journal Entry", result_document=f"JV-{name}", **fields
	)


def translate(text: str) -> str:
	return f"<{text}>"


def counts(row: dict) -> tuple:
	return tuple(row[key] for key in ("decisions", "automatic", "confirmed", "changed", "rejected", "undone"))


class RangeTest(TestCase):
	def test_without_a_range_the_previous_and_the_current_month(self):
		self.assertEqual(month_range(None, None, date(2026, 1, 15)), (date(2025, 12, 1), date(2026, 1, 31)))

	def test_a_range_is_widened_to_whole_months(self):
		self.assertEqual(
			month_range(date(2026, 2, 10), date(2026, 2, 11), date(2026, 6, 1)),
			(date(2026, 2, 1), date(2026, 2, 28)),
		)

	def test_the_month_ends_of_a_range(self):
		self.assertEqual(
			month_ends(date(2026, 11, 15), date(2027, 1, 31)),
			(date(2026, 11, 30), date(2026, 12, 31), date(2027, 1, 31)),
		)
		self.assertEqual(month_ends(date(2026, 3, 1), date(2026, 2, 1)), ())


class ColumnsTest(TestCase):
	def test_the_labels_in_the_language_of_the_user(self):
		(first, *_rest) = columns(ALL_COLUMNS[0], translate)
		self.assertEqual(first, {"fieldname": "month", "label": "<Month>", "fieldtype": "Data", "width": 90})
		self.assertEqual(ALL_COLUMNS[0][0]["label"], "Month")

	def test_an_amount_is_formatted_in_its_own_currency_and_every_label_is_listed(self):
		for spec in ALL_COLUMNS:
			names = {column["fieldname"] for column in spec}
			for column in spec:
				with self.subTest(column=column["fieldname"]):
					self.assertIn(column["label"], TEXTS)
					if column["fieldtype"] == "Currency":
						self.assertIn(column["options"], names)
					if column["fieldtype"] == "Dynamic Link":
						self.assertIn(column["options"], names)


class MonthlyTest(TestCase):
	def test_counts_per_month_rule_and_currency_and_a_total_per_currency(self):
		rows = monthly(
			[
				decision("dec-1"),
				executed("dec-2"),
				executed("dec-3", review="Confirmed"),
				executed("dec-4", review="Changed", undone_at=MOMENT),
				decision("dec-5", review="Rejected"),
				executed("dec-6", DECEMBER, facts=FACTS | {"amount": Decimal("2.25")}),
			],
			REGISTRY,
			translate,
		)
		self.assertEqual(
			[
				(row["month"], row["rule_key"], row["rule_version"], row["rule"], row["currency"])
				for row in rows
			],
			[
				("2026-11", "bank.fees", 2, "bank.fees-2", "EUR"),
				("2026-12", "bank.fees", 2, "bank.fees-2", "EUR"),
				("", f"<{TOTAL}>", None, None, "EUR"),
			],
		)
		self.assertEqual(
			[counts(row) for row in rows], [(5, 1, 1, 1, 1, 1), (1, 1, 0, 0, 0, 0), (6, 2, 1, 1, 1, 1)]
		)
		self.assertEqual(
			[row["executed_amount"] for row in rows], [Decimal("22.50"), Decimal("2.25"), Decimal("24.75")]
		)
		self.assertEqual([(row["model_answers"], row["model_agreed"]) for row in rows], [(None, None)] * 3)

	def test_a_document_the_sweep_evaluated_again_counts_its_posting_once(self):
		"""The waiting proposal and the generation the sweep posted are two decisions about one document; only the
		second is executed, so the month counts one posting and its amount once."""
		waiting = decision("dec-1", subject="row-1", generation=1)
		posted = executed("dec-2", subject="row-1", generation=2)
		row, total = monthly([waiting, posted], REGISTRY, translate)
		self.assertEqual(counts(row), (2, 1, 0, 0, 0, 0))
		self.assertEqual(
			(row["executed_amount"], total["executed_amount"]), (Decimal("7.50"), Decimal("7.50"))
		)
		self.assertEqual(
			[item["decision"] for item in postings([waiting, posted], {}, REGISTRY, translate)], ["dec-2"]
		)

	def test_nothing_is_added_across_currencies(self):
		rows = monthly(
			[executed("dec-1"), executed("dec-2", facts=FACTS | {"currency": "USD"})], REGISTRY, translate
		)
		self.assertEqual(
			[(row["rule_key"], row["currency"], row["executed_amount"]) for row in rows],
			[
				("bank.fees", "EUR", Decimal("7.50")),
				("bank.fees", "USD", Decimal("7.50")),
				(f"<{TOTAL}>", "EUR", Decimal("7.50")),
				(f"<{TOTAL}>", "USD", Decimal("7.50")),
			],
		)

	def test_a_decision_on_no_single_rule_and_a_document_without_an_amount(self):
		rows = monthly(
			[
				decision("dec-1", rule_key=None, rule_version=None, rule=None),
				decision("dec-2", facts={}),
				executed("dec-3", facts={}),
			],
			REGISTRY,
			translate,
		)
		self.assertEqual(
			[(row["rule_key"], row["rule_version"], row["currency"], row["executed_amount"]) for row in rows],
			[
				("bank.fees", 2, "", None),
				(f"<{NO_SINGLE_RULE}>", None, "EUR", None),
				(f"<{TOTAL}>", None, "", None),
				(f"<{TOTAL}>", None, "EUR", None),
			],
		)

	def test_the_answers_of_a_model_step_and_how_many_agreed_in_shadow(self):
		step = {"prompt_template": "bank.row_kind", "template_version": 1}
		rows = monthly(
			[
				decision("dec-1", **step, model_answer="Valid", mode="Shadow", shadow_agreement="Agreed"),
				decision("dec-2", **step, model_answer="Valid", mode="Shadow", shadow_agreement="Disagreed"),
				decision("dec-3", **step, model_answer="No Answer", mode="Shadow"),
				decision("dec-4", rule_key="bank.other", rule="bank.other-2"),
			],
			REGISTRY,
			translate,
		)
		self.assertEqual(
			[(row["rule_key"], row["model_answers"], row["model_agreed"]) for row in rows],
			[("bank.fees", 2, 1), ("bank.other", None, None), (f"<{TOTAL}>", 2, 1)],
		)

	def test_a_document_without_a_date_and_nothing_to_show(self):
		(row, _total) = monthly([decision(day=None)], REGISTRY, translate)
		self.assertEqual(row["month"], "")
		self.assertEqual(monthly([], REGISTRY, translate), [])


class PostingsTest(TestCase):
	def test_every_executed_decision_with_its_voucher_rule_and_how_it_was_executed(self):
		vouchers = {
			("Journal Entry", "JV-dec-1"): {
				"posting_date": date(2026, 11, 2),
				"owner": "acting@example.com",
				"creation": MOMENT,
			}
		}
		rows = postings(
			[
				decision("dec-0"),
				executed("dec-1"),
				executed(
					"dec-2",
					review="Confirmed",
					reviewed_by="manager@example.com",
					reviewed_at=datetime(2026, 11, 4, 9),
					undone_at=datetime(2026, 11, 5, 9),
					undone_by="manager@example.com",
					undo_reason="Wrong account",
				),
			],
			vouchers,
			REGISTRY,
			translate,
		)
		self.assertEqual(
			rows[0],
			{
				"posting_date": date(2026, 11, 2),
				"voucher_type": "Journal Entry",
				"voucher": "JV-dec-1",
				"subject_type": "Bank Transaction",
				"subject": "row-1",
				"amount": Decimal("-7.50"),
				"currency": "EUR",
				"rule_key": "bank.fees",
				"rule_version": 2,
				"content_hash": "a" * 12,
				"execution": "<Automatic>",
				"executed_by": "acting@example.com",
				"executed_at": MOMENT,
				"undone": 0,
				"undone_by": None,
				"undone_at": None,
				"undo_reason": None,
				"decision": "dec-1",
			},
		)
		second = rows[1]
		self.assertEqual(
			(second["posting_date"], second["execution"], second["executed_by"], second["executed_at"]),
			(NOVEMBER, "<Confirmed>", "manager@example.com", datetime(2026, 11, 4, 9)),
		)
		self.assertEqual(
			(second["undone"], second["undone_by"], second["undo_reason"]),
			(1, "manager@example.com", "Wrong account"),
		)
		self.assertEqual(len(rows), 2)

	def test_a_stable_order_by_posting_date_time_and_name_and_what_is_not_known(self):
		rows = postings(
			[
				executed("dec-3", DECEMBER),
				executed("dec-2", None, facts={}, rule_hash=None, rule_key=None, rule_version=None),
				executed("dec-1", DECEMBER, review="Changed", reviewed_by="manager@example.com"),
				executed("dec-0", DECEMBER, review="Changed", reviewed_at=datetime(2026, 12, 1)),
			],
			{},
			REGISTRY,
			translate,
		)
		self.assertEqual([row["decision"] for row in rows], ["dec-0", "dec-1", "dec-3", "dec-2"])
		last = rows[-1]
		self.assertEqual(
			(last["posting_date"], last["amount"], last["currency"], last["content_hash"], last["rule_key"]),
			(None, None, None, None, None),
		)
		self.assertEqual(execution({"executed": 0}), None)


def verdict(passed: bool, *reasons: Reason) -> GateVerdict:
	return GateVerdict(passed, 3, 2, 0, None, None, reasons)


class ShadowTest(TestCase):
	def shadow_decision(self, name, agreement, basis=None, **fields):
		return decision(
			name,
			mode="Shadow",
			shadow_agreement=agreement,
			comparison_basis=basis,
			compared_type="Journal Entry" if basis else None,
			compared_document=f"JV-{name}" if basis else None,
			compared_at=MOMENT if basis else None,
			**fields,
		)

	def test_counts_per_rule_version_with_the_bases_of_the_disagreeing_and_the_gate(self):
		decisions = [
			self.shadow_decision("dec-1", "Agreed", "voucher_agrees"),
			self.shadow_decision("dec-2", "Disagreed", "other_accounts"),
			self.shadow_decision("dec-3", "Disagreed", "other_accounts"),
			self.shadow_decision("dec-4", "Disagreed", "other_date"),
			self.shadow_decision("dec-5", "Unknown"),
			decision("dec-6"),
			self.shadow_decision("dec-7", "Unknown", rule_key=None, rule=None),
		]
		reasons = (Reason("too_few_decisions", "2 of 15"),)
		rows = shadow(decisions, {"bank.fees-2": verdict(False, *reasons)}, REGISTRY, FORMATTER)
		self.assertEqual(
			rows[0],
			{
				"rule_key": "bank.fees",
				"rule_version": 2,
				"rule": "bank.fees-2",
				"basis": None,
				"shadow": 5,
				"agreed": 1,
				"disagreed": 3,
				"pending": 1,
				"gate": REPORT_GATE_COUNTS.format(3, 2),
				"gate_reasons": GATE_REASONS["too_few_decisions"],
				"indent": 0,
			},
		)
		self.assertEqual(
			[(row["basis"], row["disagreed"], row["indent"]) for row in rows[1:]],
			[
				("Other accounts were posted.", 2, 1),
				("The voucher was posted on another date.", 1, 1),
			],
		)

	def test_the_gate_passed_unknown_and_with_a_reason_of_its_own(self):
		self.assertEqual(gate_texts(verdict(True), translate), (f"<{REPORT_GATE_PASSED}>", ""))
		self.assertEqual(gate_texts(None, translate), ("", ""))
		self.assertEqual(gate_texts(verdict(False, Reason("new_reason")), translate)[1], "<new_reason>")
		rows = shadow(
			[self.shadow_decision("dec-1", "Disagreed", rule=None, rule_version=None)],
			{},
			REGISTRY,
			FORMATTER,
		)
		self.assertEqual((rows[0]["gate"], rows[0]["rule_version"]), ("", None))
		self.assertEqual((rows[1]["basis"], rows[1]["disagreed"]), (None, 1))

	def test_a_basis_without_a_sentence_is_shown_by_its_code(self):
		values, _checks = stored(None, facts={}, subject=("Note", "note-1"), mode=Mode.SHADOW)
		fields = values | {"shadow_agreement": "Disagreed", "comparison_basis": "made_up"}
		rows = shadow([fields], {}, note_pack(), FORMATTER)
		self.assertEqual(rows[1]["basis"], "made_up")

	def test_the_list_of_disagreements_with_what_was_proposed_and_posted_instead(self):
		decisions = [
			self.shadow_decision("dec-2", "Disagreed", "other_accounts", creation=datetime(2026, 12, 2)),
			self.shadow_decision("dec-1", "Agreed", "voucher_agrees"),
			self.shadow_decision("dec-3", "Disagreed", "other_date", creation=datetime(2026, 12, 1)),
		]
		rows = disagreements(decisions, REGISTRY, FORMATTER)
		self.assertEqual([row["decision"] for row in rows], ["dec-3", "dec-2"])
		self.assertEqual(
			rows[1],
			{
				"decided_at": datetime(2026, 12, 2),
				"decision": "dec-2",
				"subject_type": "Bank Transaction",
				"subject": "row-1",
				"rule_key": "bank.fees",
				"rule_version": 2,
				"proposed": "Proposed: bank fee, Bank charges against Giro account",
				"compared_type": "Journal Entry",
				"compared_document": "JV-dec-2",
				"difference": "Other accounts were posted.",
				"compared_at": MOMENT,
			},
		)

	def test_a_disagreement_without_a_preview_time_or_comparison(self):
		values, _checks = stored(None, facts={}, mode=Mode.SHADOW)
		fields = values | {"shadow_agreement": "Disagreed", "creation": None}
		(row,) = disagreements([fields], REGISTRY, FORMATTER)
		self.assertEqual(
			(row["decided_at"], row["proposed"], row["difference"], row["compared_document"]),
			(None, None, None, None),
		)


def version(owner: str, at: datetime, *changed) -> dict:
	return {"owner": owner, "creation": at, "data": json.dumps({"changed": [list(item) for item in changed]})}


READINGS = {
	"Ausgesetzt": "Suspended",
	"Freigegeben": "Released",
	"Vorschlag": "Proposal",
	"Schatten": "Shadow",
}


class HistoryTest(TestCase):
	def test_the_release_and_every_change_of_state_and_mode_with_its_reason(self):
		events = history(
			[
				version(
					"m@example.com",
					datetime(2026, 11, 1),
					("mode", "Shadow", "Off"),
					("change_reason", None, "Not yet"),
				),
				version(
					"m@example.com",
					datetime(2026, 11, 2),
					("state", "Draft", "Released"),
					("docstatus", 0, 1),
					("content_hash", "a", "b"),
				),
				version(
					"m@example.com",
					datetime(2026, 11, 3),
					("state", "Freigegeben", "Ausgesetzt"),
					("change_reason", "Not yet", "Checking"),
				),
				version("n@example.com", datetime(2026, 11, 4), ("state", "Suspended", "Released")),
				version(
					"n@example.com",
					datetime(2026, 11, 5),
					("mode", "Schatten", "Vorschlag"),
					("change_reason", "Checking", "Agrees"),
				),
				version(
					"n@example.com",
					datetime(2026, 11, 6),
					("state", "Released", "Retired"),
					("change_reason", "Agrees", "Replaced by version 2"),
				),
			],
			READINGS,
		)
		self.assertEqual(
			[(event.kind, event.by, event.reason, event.before, event.after) for event in events],
			[
				("mode", "m@example.com", "Not yet", "Shadow", "Off"),
				("released", "m@example.com", None, "Draft", "Released"),
				("suspended", "m@example.com", "Checking", "Released", "Suspended"),
				("resumed", "n@example.com", "Checking", "Suspended", "Released"),
				("mode", "n@example.com", "Agrees", "Shadow", "Proposal"),
				("retired", "n@example.com", "Replaced by version 2", "Released", "Retired"),
			],
		)
		self.assertEqual(events[0].at, datetime(2026, 11, 1))

	def test_a_discarded_draft_an_odd_state_and_entries_that_do_not_read(self):
		events = history(
			[
				version("m@example.com", datetime(2026, 11, 1), ("state", "Draft", "Retired")),
				version(
					"m@example.com",
					datetime(2026, 11, 2),
					("state", "Retired", "Unbekannt"),
					("change_reason", "x", ""),
				),
				{"owner": None, "creation": "yesterday", "data": "not json"},
				{"owner": "m@example.com", "creation": None, "data": json.dumps({"changed": "nothing"})},
				{"owner": "m@example.com", "creation": None, "data": json.dumps([1])},
				{"owner": "m@example.com", "creation": None, "data": None},
				version(
					"m@example.com",
					datetime(2026, 11, 3),
					("title", "a", "b"),
					["state"],
					("mode", None, "Off"),
				),
			],
			READINGS,
		)
		self.assertEqual(
			[(event.kind, event.reason, event.before, event.after) for event in events],
			[
				("discarded", None, "Draft", "Retired"),
				("state", None, "Retired", "Unbekannt"),
				("mode", None, None, "Off"),
			],
		)


class LastModeChangeTest(TestCase):
	def test_the_latest_change_of_mode_whatever_the_order_of_the_log(self):
		versions = [
			version("m@example.com", datetime(2026, 11, 5), ("mode", "Shadow", "Proposal")),
			version("m@example.com", datetime(2026, 11, 7), ("state", "Released", "Suspended")),
			version("m@example.com", datetime(2026, 11, 2), ("mode", "Off", "Shadow")),
		]
		self.assertEqual(last_mode_change(versions), datetime(2026, 11, 5))

	def test_none_without_a_change_of_mode_that_has_a_time(self):
		self.assertIsNone(last_mode_change([]))
		self.assertIsNone(
			last_mode_change(
				[
					version("m@example.com", datetime(2026, 11, 2), ("state", "Draft", "Released")),
					{
						"owner": "m@example.com",
						"creation": None,
						"data": json.dumps({"changed": [["mode", "a", "b"]]}),
					},
				]
			)
		)


class RegisterTest(TestCase):
	def rule(self, name, key, version, state, mode="Shadow", **fields):
		return {
			"name": name,
			"rule_key": key,
			"version": version,
			"title": "Bank fees",
			"state": state,
			"mode": mode,
			"rule_trigger": "bank.transaction_submitted",
			"action": "bank.fee",
			"content_hash": "b" * 64,
			"owner": "m@example.com",
			"creation": datetime(2026, 10, 1),
		} | fields

	def test_every_version_with_its_release_its_end_and_its_decisions(self):
		histories = {
			"bank.fees-v1": (
				Event("released", datetime(2026, 10, 2), "m@example.com", None, "Draft", "Released"),
				Event(
					"suspended", datetime(2026, 10, 3), "m@example.com", "Checking", "Released", "Suspended"
				),
				Event("resumed", datetime(2026, 10, 4), "m@example.com", "Fine", "Suspended", "Released"),
				Event(
					"retired",
					datetime(2026, 10, 5),
					"n@example.com",
					"Replaced by version 2",
					"Released",
					"Retired",
				),
			),
			"bank.fees-v2": (
				Event("released", datetime(2026, 10, 5), "n@example.com", None, "Draft", "Released"),
			),
		}
		stats = {
			"bank.fees-v1": {
				"count": 3,
				"first": datetime(2026, 10, 2, 8),
				"last": date(2026, 10, 4),
				"held": 2,
			}
		}
		rows = register(
			[
				self.rule("bank.fees-v2", "bank.fees", 2, "Released", "Proposal"),
				self.rule("bank.fees-v1", "bank.fees", 1, "Retired"),
				self.rule("bank.alpha-v1", "bank.alpha", 1, "Draft", mode=None, creation=None),
			],
			histories,
			stats,
			translate,
		)
		self.assertEqual([row["rule"] for row in rows], ["bank.alpha-v1", "bank.fees-v1", "bank.fees-v2"])
		self.assertEqual(
			rows[1],
			{
				"rule": "bank.fees-v1",
				"rule_key": "bank.fees",
				"rule_version": 1,
				"title": "Bank fees",
				"state": "<Retired>",
				"mode": "<Shadow>",
				"trigger": "bank.transaction_submitted",
				"action": "bank.fee",
				"content_hash": "b" * 64,
				"created_by": "m@example.com",
				"created_at": datetime(2026, 10, 1),
				"released_by": "m@example.com",
				"released_at": datetime(2026, 10, 2),
				"ended": "<Retired>",
				"ended_at": datetime(2026, 10, 5),
				"ended_reason": "Replaced by version 2",
				"decisions": 3,
				"first_decision": date(2026, 10, 2),
				"last_decision": date(2026, 10, 4),
				"held_for_models": 2,
			},
		)
		self.assertEqual(
			(rows[2]["state"], rows[2]["ended"], rows[2]["released_by"], rows[2]["decisions"]),
			("<Released>", None, "n@example.com", 0),
		)
		self.assertEqual((rows[0]["held_for_models"], rows[2]["held_for_models"]), (0, 0))
		self.assertEqual(
			(rows[0]["mode"], rows[0]["released_at"], rows[0]["created_at"], rows[0]["first_decision"]),
			(None, None, None, None),
		)

	def test_the_trigger_and_the_action_read_as_the_form_offers_them(self):
		labels = {
			"bank.transaction_submitted": "When a Bank Transaction is submitted",
			"bank.fee": "Bank fee",
		}
		(row,) = register(
			[self.rule("bank.fees-v1", "bank.fees", 1, "Released")], {}, {}, translate, labels=labels
		)
		self.assertEqual(
			(row["trigger"], row["action"]), ("When a Bank Transaction is submitted", "Bank fee")
		)

	def test_a_suspended_version_whose_history_is_missing(self):
		(row,) = register([self.rule("bank.fees-v1", "bank.fees", 1, "Suspended")], {}, {}, translate)
		self.assertEqual((row["state"], row["ended"], row["ended_at"]), ("<Suspended>", None, None))
		(row,) = register([{"name": None}], {}, {}, translate)
		self.assertEqual((row["rule"], row["state"]), ("", None))


class DisagreementActionTest(TestCase):
	def test_the_action_of_the_rule_names_what_a_pack_without_a_description_proposed(self):
		values, _checks = stored({"description": "x"}, facts={}, subject=("Note", "note-1"), mode=Mode.SHADOW)
		fields = values | {"shadow_agreement": "Disagreed", "action": "todo.create"}
		(row,) = disagreements([fields], note_pack(), FORMATTER)
		self.assertEqual(row["proposed"], "Proposed: todo.create")


def _reading(model, ms, tokens_in=None, tokens_out=None, reused=False):
	item = {"reading": "text", "model": model, "duration_ms": ms, "answer": "valid", "raw_answer": "{}"}
	item |= {"tokens_in": tokens_in} if tokens_in is not None else {}
	item |= {"tokens_out": tokens_out} if tokens_out is not None else {}
	return item | ({"reused": True} if reused else {})


def _used(day, readings, then=(), key="documents.invoice.ex", version=1):
	call = {"readings": list(readings)} | ({"then": {"readings": list(then)}} if then else {})
	return {
		"creation": datetime(2026, 12, day, 9, 0),
		"rule_key": key,
		"rule_version": version,
		"canonical_json": json.dumps({"model_call": call}),
	}


class ModelUseTest(TestCase):
	def test_requests_tokens_and_seconds_are_summed_per_day_rule_and_model(self):
		from automatisierungsbote.records.reports import model_use

		rows = model_use(
			[
				_used(
					1,
					[_reading("A", 1500, 1000, 50), _reading("A", 2500, 3000, 70)],
					[_reading("A", 4000, 2000, 300)],
				),
				_used(1, [_reading("A", 500, None, None), _reading("A", 9000, 99, 99, reused=True)]),
				_used(2, [_reading("B", 1000)], key=None, version=None),
				{
					"creation": datetime(2026, 12, 2),
					"rule_key": "x",
					"rule_version": 1,
					"canonical_json": "{}",
				},
				{
					"creation": datetime(2026, 12, 2),
					"rule_key": "x",
					"rule_version": 1,
					"canonical_json": "not json",
				},
			]
		)
		self.assertEqual(
			rows,
			[
				{
					"day": date(2026, 12, 1),
					"rule_key": "documents.invoice.ex",
					"rule_version": 1,
					"model": "A",
					"decisions": 2,
					"requests": 4,
					"requests_without_tokens": 1,
					"requests_failed": 0,
					"tokens_in": 6000,
					"tokens_out": 420,
					"seconds": Decimal("8.5"),
				},
				{
					"day": date(2026, 12, 2),
					"rule_key": NO_SINGLE_RULE,
					"rule_version": None,
					"model": "B",
					"decisions": 1,
					"requests": 1,
					"requests_without_tokens": 1,
					"requests_failed": 0,
					"tokens_in": None,
					"tokens_out": None,
					"seconds": Decimal("1"),
				},
			],
		)

	def test_a_request_without_a_valid_answer_is_counted_as_failed_whatever_question_it_belongs_to(self):
		from automatisierungsbote.records.reports import model_use

		failed = _reading("A", 300) | {"answer": "no_answer", "reason": "model_provider_unavailable"}
		(row,) = model_use([_used(1, [_reading("A", 1000), failed], [_reading("A", 200)])])
		self.assertEqual((row["requests"], row["requests_failed"]), (3, 1))


class ShadowColumnsTest(TestCase):
	"""The columns of the shadow comparison are wide enough for their headings and for the verdict of the gate, in
	English and in German, at the size the desk writes them (about 8 pixels a character, and the padding of a cell)."""

	@staticmethod
	def german() -> dict[str, str]:
		import csv
		from pathlib import Path

		path = Path(__file__).resolve().parents[1] / "translations" / "de.csv"
		with path.open(encoding="utf-8", newline="") as file:
			return {row[0]: row[1] for row in csv.reader(file) if len(row) == 2}

	@staticmethod
	def fits(width: int, text: str) -> bool:
		return width >= 8 * len(text) + 24

	def test_every_heading_fits_its_column(self):
		german = self.german()
		for column in SHADOW_COLUMNS:
			for label in (column["label"], german[column["label"]]):
				with self.subTest(label=label):
					self.assertTrue(self.fits(column["width"], label), column["width"])

	def test_the_verdict_of_the_gate_fits_its_column(self):
		german = self.german()
		gate = next(column for column in SHADOW_COLUMNS if column["fieldname"] == "gate")
		for text in (REPORT_GATE_PASSED, REPORT_GATE_COUNTS):
			for shown in (text, german[text]):
				with self.subTest(text=shown):
					self.assertTrue(self.fits(gate["width"], shown.format(999, 999)), gate["width"])


class ModelUseAskedAgainTest(TestCase):
	def test_an_answer_asked_again_counts_both_requests_and_their_tokens(self):
		from automatisierungsbote.core.decision import ModelCall
		from automatisierungsbote.records.reports import model_use
		from automatisierungsbote.tests.test_evaluation_readings import (
			FIRST,
			STEP,
			SUPPLIER,
			Script,
			asking,
			classification,
		)

		decision = asking(classification(), STEP, Script(FIRST, "no JSON", SUPPLIER, tokens=(900, 12)))
		call: ModelCall = decision.model_call
		content = {"model_call": {"readings": [item.content() for item in call.readings]}}
		(row,) = model_use(
			[
				{
					"creation": datetime(2026, 12, 2),
					"rule_key": "x",
					"rule_version": 1,
					"canonical_json": json.dumps(content),
				}
			]
		)
		self.assertEqual((row["requests"], row["tokens_in"], row["tokens_out"]), (2, 1800, 24))
