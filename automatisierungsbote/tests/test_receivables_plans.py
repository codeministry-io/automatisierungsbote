"""The Dunning of the receivables pack as a preview: the document the case is decided on, what Forderungsbote computes
for it, the actions of the level with their dispatch rules, what the checks read, the parameters of the rule, and how a
person reads the Dunning and its case. The pack writes no letter or e-mail text of its own."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.display import (
	DocumentView,
	Formatter,
	Link,
	Money,
	ProposalView,
	Reference,
	Sentence,
	Term,
	render,
)
from automatisierungsbote.core.recheck import OF_THE_DAY
from automatisierungsbote.core.registry import ParameterType
from automatisierungsbote.packs.receivables import facts as keys
from automatisierungsbote.packs.receivables import plans
from automatisierungsbote.packs.receivables.facts import Credit, actions_text, credits_text, periods_text

EMAIL = {
	"action": "Send by E-Mail",
	"channel": None,
	"print_format": "Example Dunning Letter",
	"execution": "By Confirmation",
	"dispatch_rule": "Example Letter by E-Mail",
}
PERIOD = {
	"sales_invoice": "ACC-SINV-2026-00042",
	"payment_schedule": "ps-1",
	"from_date": date(2026, 3, 22),
	"to_date": date(2026, 4, 6),
	"days": 16,
	"outstanding": Decimal("119.00"),
	"reference_rate": Decimal("1.27"),
	"spread": Decimal(9),
	"rate": Decimal("10.27"),
	"amount": Decimal("0.54"),
	"carried_from": None,
}
FACTS = {
	keys.INVOICE_KEY: "ACC-SINV-2026-00042",
	keys.CUSTOMER: "Example Customer",
	keys.CUSTOMER_NAME: "Example Customer GmbH",
	keys.CUSTOMER_DISABLED: False,
	keys.ROWS: '["ps-1"]',
	keys.RECIPIENT: "ap@example.com",
	keys.BANK_DATE: date(2026, 4, 4),
	keys.BANK_AGE: 2,
	keys.POSSIBLE_PAYMENTS: 2,
	keys.POSSIBLE_PAYMENT_NAMES: credits_text(
		(
			Credit("ACC-BTN-2026-00009", Decimal("119.00"), date(2026, 4, 1)),
			Credit("ACC-PAY-2026-00003", Decimal("0.02"), date(2026, 3, 1)),
		)
	),
	keys.CLAIMS_APP: True,
	keys.DISPATCH_APP: True,
	keys.CLAIMS_STATUS: "present",
	keys.DISPATCH_STATUS: "present",
	keys.EVALUATED_ON: date(2026, 4, 6),
	keys.PREVIOUS_DISPATCHES: '[{"dispatch": "DSP-00001", "status": "Sent"}]',
	keys.DUE_DATE: date(2026, 3, 2),
	keys.DAYS_OVERDUE: 35,
	keys.OUTSTANDING: Decimal("119.00"),
	keys.CURRENCY: "EUR",
	keys.LEVEL: 1,
	keys.NEXT_LEVEL: 2,
	keys.DUNNING_TYPE: "1. Mahnung - EX",
	keys.CUSTOMER_KIND: "Business",
	keys.DIRECT_DEBIT: False,
	keys.DUE_SINCE: date(2026, 3, 22),
	keys.LAST_REMINDER: "DUNN-03-26-00001",
	keys.DAYS_SINCE_REMINDER: 30,
	keys.ACTIONS: actions_text([EMAIL]),
	keys.DISPATCH_REFUSALS: "{}",
	keys.FLAT_SUM: Decimal(40),
	keys.INTEREST: Decimal("0.54"),
	keys.TOTAL: Decimal("159.54"),
	keys.DEADLINE: date(2026, 4, 20),
	keys.PERIODS: periods_text([PERIOD]),
	keys.CHARGES_NOTE: "DUNN-02-26-00004 is not carried forward (consumer).",
}
RULE = {"rule": {"key": "receivables.first_dunning.ext", "version": 1, "company": "Example GmbH"}}


class BuildTest(TestCase):
	def test_the_preview_holds_what_forderungsbote_computes_and_what_the_checks_read(self):
		preview = plans.build(FACTS, {**RULE, "excluded_customers": ["Example Excluded Customer", "", 3]})
		self.assertEqual(
			{key: preview[key] for key in preview if key not in (OF_THE_DAY, "actions")},
			{
				"subject": ["Dunning", "DUNN-03-26-00001"],
				"invoice": "ACC-SINV-2026-00042",
				"rows": ["ps-1"],
				"customer": "Example Customer",
				"customer_name": "Example Customer GmbH",
				"customer_kind": "Business",
				"customer_disabled": False,
				"reminder": "DUNN-03-26-00001",
				"level_reached": 1,
				"level": 2,
				"dunning_type": "1. Mahnung - EX",
				"outstanding": Decimal("119.00"),
				"currency": "EUR",
				"due_date": date(2026, 3, 2),
				"due_since": date(2026, 3, 22),
				"claims_app": True,
				"claims_status": "present",
				"refusal": "",
				"dispatch_app": True,
				"dispatch_status": "present",
				"previous_dispatches": [{"dispatch": "DSP-00001", "status": "Sent"}],
				"dispatch_refusals": {},
				"recipient": "ap@example.com",
				"direct_debit": False,
				"bank_data_date": date(2026, 4, 4),
				"bank_days": 3,
				"bank_data_fresh": True,
				"possible_payments": "ACC-BTN-2026-00009 (119.00, 2026-04-01)",
				"excluded_customers": ["Example Excluded Customer"],
				"within_automatic_days": True,
			},
		)
		self.assertEqual(preview["actions"], [{**EMAIL, "dispatch_rule_title": None}])
		day = preview[OF_THE_DAY]
		self.assertEqual(
			{key: day[key] for key in day if key != "periods"},
			{
				"day": date(2026, 4, 6),
				"flat_sum": Decimal(40),
				"total_interest": Decimal("0.54"),
				"grand_total": Decimal("159.54"),
				"payment_deadline": date(2026, 4, 20),
				"charges_note": "DUNN-02-26-00004 is not carried forward (consumer).",
				"interest_problem": "",
			},
		)
		self.assertEqual(day["periods"][0]["amount"], "0.54")

	def test_the_parameters_of_the_decision(self):
		for parameters, fresh, within, shown in (
			({"bank_days": 1}, False, True, "ACC-BTN-2026-00009 (119.00, 2026-04-01)"),
			({"bank_days": True}, True, True, "ACC-BTN-2026-00009 (119.00, 2026-04-01)"),
			({"bank_days": Decimal("1.5")}, True, True, "ACC-BTN-2026-00009 (119.00, 2026-04-01)"),
			({"max_automatic_days": 30}, True, False, "ACC-BTN-2026-00009 (119.00, 2026-04-01)"),
			({"max_automatic_days": 35}, True, True, "ACC-BTN-2026-00009 (119.00, 2026-04-01)"),
			({"ignored_credit": 200}, True, True, ""),
			(
				{"ignored_credit": 0},
				True,
				True,
				"ACC-BTN-2026-00009 (119.00, 2026-04-01), ACC-PAY-2026-00003 (0.02, 2026-03-01)",
			),
			({"ignored_credit": -1}, True, True, "ACC-BTN-2026-00009 (119.00, 2026-04-01)"),
			({"ignored_credit": True}, True, True, "ACC-BTN-2026-00009 (119.00, 2026-04-01)"),
		):
			with self.subTest(parameters=parameters):
				preview = plans.build(FACTS, parameters)
				self.assertEqual(
					(
						preview["bank_data_fresh"],
						preview["within_automatic_days"],
						preview["possible_payments"],
					),
					(fresh, within, shown),
				)
		self.assertEqual(
			plans.build(FACTS, {"excluded_customers": "Example Customer"})["excluded_customers"], []
		)

	def test_a_case_without_the_facts_of_the_claim_has_none_in_its_preview(self):
		preview = plans.build(
			{
				keys.INVOICE_KEY: "ACC-SINV-2026-00042",
				keys.CUSTOMER: "Example Customer",
				keys.CLAIMS_APP: False,
			},
			{},
		)
		self.assertEqual(
			(
				preview["subject"],
				preview["actions"],
				preview["level"],
				preview["claims_app"],
				preview["refusal"],
			),
			(None, None, None, False, ""),
		)
		self.assertEqual(
			(
				preview["bank_data_fresh"],
				preview["rows"],
				preview[OF_THE_DAY]["periods"],
				preview["previous_dispatches"],
			),
			(False, [], [], None),
		)
		self.assertIs(
			plans.build({**FACTS, keys.DAYS_OVERDUE: None}, {"max_automatic_days": 5})[
				"within_automatic_days"
			],
			False,
		)

	def test_the_document_each_case_is_decided_on(self):
		self.assertEqual(plans.subject(FACTS), ["Dunning", "DUNN-03-26-00001"])
		first = {**FACTS, keys.LEVEL: 0, keys.ROWS: '["ps-1", "ps-2"]'}
		self.assertEqual(plans.subject(first), ["Payment Schedule", "ps-1"])
		self.assertEqual(
			plans.subject({**first, keys.ROWS: '[""]'}), ["Sales Invoice", "ACC-SINV-2026-00042"]
		)
		self.assertEqual(
			plans.subject({**first, keys.ROWS: "not json"}), ["Sales Invoice", "ACC-SINV-2026-00042"]
		)
		self.assertEqual(
			plans.subject({**first, keys.ROWS: '{"a": 1}'}), ["Sales Invoice", "ACC-SINV-2026-00042"]
		)
		self.assertEqual(plans.subject({**FACTS, keys.LAST_REMINDER: ""}), ["Payment Schedule", "ps-1"])
		self.assertIsNone(plans.subject({**FACTS, keys.LEVEL: True}))
		self.assertIsNone(plans.subject({**FACTS, keys.INVOICE_KEY: None}))

	def test_the_parameters_the_rule_edits(self):
		self.assertEqual(
			[(item.key, item.type) for item in plans.PARAMETERS],
			[
				("bank_days", ParameterType.NUMBER),
				("excluded_customers", ParameterType.LINKS),
				("ignored_credit", ParameterType.NUMBER),
				("max_automatic_days", ParameterType.NUMBER),
			],
		)
		self.assertEqual(
			{item.key: item for item in plans.PARAMETERS}["excluded_customers"].document_type, "Customer"
		)


class DescribeTest(TestCase):
	def test_a_person_reads_the_case_what_forderungsbote_computes_and_the_actions(self):
		view = plans.describe(plans.build(FACTS, RULE))
		self.assertIsInstance(view, ProposalView)
		self.assertEqual(
			view.headline.values,
			{
				"level": 2,
				"invoice": Link("Sales Invoice", "ACC-SINV-2026-00042"),
				"dunning_type": Link("Dunning Type", "1. Mahnung - EX"),
			},
		)
		self.assertEqual(
			render(view.headline, Formatter()),
			"Dunning level 2 for ACC-SINV-2026-00042 with 1. Mahnung - EX",
		)
		rows = [(row.label, row.value) for row in view.voucher.rows]
		self.assertEqual(
			rows,
			[
				("Customer to dun", Reference("Example Customer", (("Customer", "name"),), titled=True)),
				("Kind of customer", Term("Business")),
				("Level reached so far", 1),
				("Outstanding amount", Money(Decimal("119.00"), "EUR")),
				("Computed for", date(2026, 4, 6)),
				("Flat sum", Money(Decimal(40), "EUR")),
				(
					"Interest period",
					Sentence(
						"{from_date} to {to_date}: {days} days at {rate} % on {outstanding}, {amount}",
						{
							"from_date": date(2026, 3, 22),
							"to_date": date(2026, 4, 6),
							"days": 16,
							"rate": Decimal("10.27"),
							"outstanding": Money(Decimal("119.00"), "EUR"),
							"amount": Money(Decimal("0.54"), "EUR"),
						},
					),
				),
				("Interest", Money(Decimal("0.54"), "EUR")),
				("Total", Money(Decimal("159.54"), "EUR")),
				("Payment deadline", date(2026, 4, 20)),
				("Notes on the charges", "DUNN-02-26-00004 is not carried forward (consumer)."),
				("Recipient", "ap@example.com"),
				(
					"Action",
					Sentence(
						"{action}, {execution}, by the rule {rule}",
						{
							"action": Term("Send by E-Mail"),
							"execution": Term("By Confirmation"),
							"rule": "Example Letter by E-Mail",
						},
					),
				),
			],
		)
		self.assertEqual([item.text for item in view.why], [plans.NOT_RECALLED, plans.COMPUTED_FOR_THE_DAY])
		self.assertEqual(view.why_states, ("info", "info"))

	def test_an_action_shows_the_title_of_its_rule_and_the_option_values_are_terms(self):
		titled = {**EMAIL, "dispatch_rule": "5p9lllnopl", "dispatch_rule_title": "Mahnung per E-Mail"}
		preview = plans.build({**FACTS, keys.ACTIONS: actions_text([titled])}, RULE)
		row = plans.describe(preview).voucher.rows[-1]
		self.assertEqual(
			row.value,
			Sentence(
				"{action}, {execution}, by the rule {rule}",
				{
					"action": Term("Send by E-Mail"),
					"execution": Term("By Confirmation"),
					"rule": "Mahnung per E-Mail",
				},
			),
		)
		for value in (
			"Business",
			"Consumer",
			"Send by E-Mail",
			"Send by Post",
			"Hand Over to Collection",
			"Automatic",
			"By Confirmation",
		):
			self.assertIn(value, plans.TEXTS)

	def test_a_refusal_of_forderungsbote_and_an_action_without_a_rule_are_shown(self):
		preview = plans.build(
			{
				**FACTS,
				keys.REFUSAL: "rows_differ",
				keys.ACTIONS: actions_text([{"action": "Send by Post"}]),
			},
			RULE,
		)
		rows = [(row.label, row.value) for row in plans.describe(preview).voucher.rows]
		self.assertIn(("Forderungsbote would not make it", "rows_differ"), rows)
		self.assertNotIn("Flat sum", [label for label, _value in rows])
		self.assertEqual(
			rows[-1],
			(
				"Action",
				Sentence(
					"{action}, {execution}, without a dispatch rule",
					{"action": Term("Send by Post"), "execution": Term("By Confirmation")},
				),
			),
		)

	def test_a_preview_without_values_is_shown_all_the_same(self):
		view = plans.describe(
			{OF_THE_DAY: {"interest_problem": "The rate is not known.", "periods": ["x"]}, "actions": ["x"]}
		)
		rows = {row.label: row.value for row in view.voucher.rows}
		self.assertEqual(
			(
				rows["Customer to dun"],
				rows["Kind of customer"],
				rows["Level reached so far"],
				rows["Outstanding amount"],
			),
			("", "", "", ""),
		)
		self.assertEqual((rows["Flat sum"], rows["Payment deadline"], rows["Recipient"]), ("", "", ""))
		self.assertEqual(rows["Why the interest cannot be computed"], "The rate is not known.")
		self.assertNotIn("Interest period", rows)
		self.assertNotIn("Action", rows)
		self.assertEqual(view.headline.values, {"level": "", "invoice": "", "dunning_type": ""})

	def test_amounts_and_days_that_do_not_read_are_left_empty(self):
		period = {
			"from_date": "not a date",
			"to_date": None,
			"outstanding": "x",
			"amount": "Infinity",
			"rate": "x",
		}
		view = plans.describe({OF_THE_DAY: {"periods": [period], "flat_sum": Decimal(3)}, "currency": 3})
		rows = {row.label: row.value for row in view.voucher.rows}
		self.assertEqual(rows["Flat sum"], Money(Decimal(3), None))
		values = rows["Interest period"].values
		self.assertEqual(
			(values["from_date"], values["to_date"], values["outstanding"], values["amount"], values["rate"]),
			("not a date", "", "", "", "x"),
		)


class CaseViewTest(TestCase):
	def test_a_first_level_is_read_by_its_invoice_and_due_date(self):
		view = plans.describe_case({**FACTS, keys.LAST_REMINDER: ""})
		self.assertIsInstance(view, DocumentView)
		self.assertEqual(
			view.headline,
			Sentence(
				"Invoice {invoice}, due {due_date}",
				{"invoice": Link("Sales Invoice", "ACC-SINV-2026-00042"), "due_date": date(2026, 3, 2)},
			),
		)
		self.assertEqual(view.unknown, ())
		self.assertEqual(
			[row.label for row in view.rows],
			[
				"Name of the customer",
				"Forderungsbote answers for the claims",
				"Outstanding amount of the case",
				"Days overdue",
				"Dunning level reached so far",
				"Dunning level due",
				"Dunning Type of the level due",
				"Kind of customer",
				"E-mail address of the invoice's contact",
			],
		)
		self.assertEqual(view.summary.amount, Decimal("119.00"))
		values = {row.label: row.value for row in view.rows}
		self.assertEqual(values["Kind of customer"], Term("Business"))

	def test_a_later_level_is_read_by_its_invoice_and_the_dunning(self):
		view = plans.describe_case({keys.LAST_REMINDER: "DUNN-03-26-00001", keys.CLAIMS_APP: False})
		self.assertEqual(
			view.headline,
			Sentence(
				"Invoice {invoice}, reminder {reminder}",
				{"invoice": "", "reminder": Link("Dunning", "DUNN-03-26-00001")},
			),
		)
		self.assertIn("Dunning level due", view.unknown)
		self.assertEqual(view.rows[0].value, False)
