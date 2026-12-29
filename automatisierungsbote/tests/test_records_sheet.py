"""The rule sheet of a rule version: what starts it, its conditions in words, what it does with its parameters by
label and value, its checks, its model step, its history and the other versions of its key, all as plain text in the
language of the reader."""

from datetime import datetime
from unittest import TestCase

from automatisierungsbote.core.conditions import Operator
from automatisierungsbote.core.display import Formatter, Found
from automatisierungsbote.core.questions import Choice, Extraction, Field
from automatisierungsbote.core.registry import (
	Action,
	Fact,
	FactProvider,
	FactType,
	Parameter,
	ParameterType,
	PromptTemplate,
	Registry,
	Trigger,
	build,
)
from automatisierungsbote.packs import accounting
from automatisierungsbote.packs.accounting.views import SUMMARIES
from automatisierungsbote.records.conditions import OPERATORS
from automatisierungsbote.records.reports import Event
from automatisierungsbote.records.sheet import (
	LABELS,
	PHRASES,
	TEXTS,
	condition_text,
	entry_labels,
	rule_sheet,
)

REGISTRY = build([accounting])
FORMATTER = Formatter()
LABELLED = {fact.key: fact.label for fact in REGISTRY.facts("bank.transaction_submitted")}


def rule(**fields) -> dict:
	"""The fields of a released fee rule of the accounting pack, changed by `fields`."""
	return {
		"name": "bank.fee.ext-v2",
		"title": "Bank fees",
		"rule_key": "bank.fee.ext",
		"version": 2,
		"company": "Example Trading GmbH",
		"state": "Released",
		"mode": "Shadow",
		"content_hash": "c" * 64,
		"rule_trigger": "bank.transaction_submitted",
		"action": "bank.fee",
		"parameters": '{"extra": {"a": 1}, "max_amount": 100, "phrases": ["Entgelt", "Gebühr"]}',
		"checks": "",
		"owner": "m@example.com",
		"creation": datetime(2026, 11, 1, 9),
	} | fields


def row(group, fact, operator, value=None, second_value=None) -> dict:
	return {
		"condition_group": group,
		"fact": fact,
		"operator": operator,
		"value": value,
		"second_value": second_value,
	}


CONDITIONS = (
	row(1, "direction", "equals", "withdrawal"),
	row(1, "description", "matches pattern", "kontoführung|entgelt"),
	row(2, "amount", "between", "1", "50"),
	row(2, "counterparty_iban", "is one of", "DE22123456780000000008\n\nDE17123456780000000001"),
	row(2, "reference", "is not set"),
)


class PhrasesTest(TestCase):
	def test_every_comparison_of_the_rule_model_has_a_phrase(self):
		self.assertEqual(set(PHRASES), set(Operator))
		self.assertEqual(set(OPERATORS), set(Operator))
		for template in PHRASES.values():
			with self.subTest(template=template):
				self.assertIn(template, TEXTS)
				self.assertIn("{fact}", template)

	def test_each_row_in_words(self):
		expected = {
			"equals": "Direction (deposit or withdrawal) is “withdrawal”",
			"is one of": "Direction (deposit or withdrawal) is one of “a”, “b”",
			"is not one of": "Direction (deposit or withdrawal) is not one of “a”, “b”",
			"is not": "Direction (deposit or withdrawal) is not “withdrawal”",
			"starts with": "Direction (deposit or withdrawal) starts with “a”",
			"ends with": "Direction (deposit or withdrawal) ends with “a”",
			"contains": "Direction (deposit or withdrawal) contains “a”",
			"matches pattern": "Direction (deposit or withdrawal) matches the pattern “a”",
			"between": "Direction (deposit or withdrawal) is between “a” and “b”",
			"greater than": "Direction (deposit or withdrawal) is greater than “a”",
			"less than": "Direction (deposit or withdrawal) is less than “a”",
			"is set": "Direction (deposit or withdrawal) is set",
			"is not set": "Direction (deposit or withdrawal) is known to be empty",
		}
		for option in OPERATORS.values():
			value = {
				"is one of": "a\nb",
				"is not one of": "a\nb",
				"equals": "withdrawal",
				"is not": "withdrawal",
			}.get(option, "a")
			with self.subTest(option=option):
				self.assertEqual(
					condition_text(row(1, "direction", option, value, "b"), LABELLED, None, FORMATTER),
					expected[option],
				)

	def test_a_value_the_fact_offers_reads_by_its_label_in_the_language_of_the_reader(self):
		words = {"Deposit": "Eingang", "Withdrawal": "Ausgang"}
		german = Formatter(translate=lambda text: words.get(text, text))
		choices = {"direction": {"deposit": "Deposit", "withdrawal": "Withdrawal"}}
		cases = {
			("equals", " withdrawal "): "Direction (deposit or withdrawal) is “Ausgang”",
			("is one of", "deposit\nWITH DRAWAL\nrefund"): (
				"Direction (deposit or withdrawal) is one of “Eingang”, “Ausgang”, “refund”"
			),
			("equals", "refund"): "Direction (deposit or withdrawal) is “refund”",
			("is not one of", "deposit\nrefund"): (
				"Direction (deposit or withdrawal) is not one of “Eingang”, “refund”"
			),
			("is not", "withdrawal"): "Direction (deposit or withdrawal) is not “Ausgang”",
		}
		for (option, value), expected in cases.items():
			with self.subTest(option=option, value=value):
				self.assertEqual(
					condition_text(row(1, "direction", option, value), LABELLED, None, german, choices),
					expected,
				)
		self.assertEqual(
			condition_text(row(1, "reference", "equals", "deposit"), LABELLED, None, german, choices),
			"Reference is “deposit”",
		)

	def test_a_comparison_the_rule_model_does_not_know_and_a_fact_without_a_label(self):
		self.assertEqual(
			condition_text(row(1, "odd_fact", "sounds like", "x"), LABELLED, None, FORMATTER),
			"odd_fact sounds like “x”",
		)

	def test_the_answer_of_a_model_step_is_named_as_such(self):
		self.assertEqual(
			condition_text(row(1, "kind", "equals", "fee"), LABELLED, "kind", FORMATTER),
			"Answer of the model step: kind is “fee”",
		)
		self.assertEqual(
			condition_text(row(1, "kind.amount", "is set"), LABELLED, "kind", FORMATTER),
			"Answer of the model step: kind.amount is set",
		)


class SheetTest(TestCase):
	def setUp(self):
		self.sheet = rule_sheet(
			rule(checks="bank.stop_list\nother.check"),
			CONDITIONS,
			REGISTRY,
			FORMATTER,
			events=(
				Event("released", datetime(2026, 11, 2, 9), "m@example.com", None, "Draft", "Released"),
				Event("mode", datetime(2026, 11, 3, 9), "n@example.com", "Agrees", "Shadow", "Proposal"),
				Event("odd", None, None, None, None, None),
			),
			versions=(
				{
					"name": "bank.fee.ext-v2",
					"version": 2,
					"state": "Released",
					"mode": "Shadow",
					"content_hash": "c" * 64,
				},
				{
					"name": "bank.fee.ext-v1",
					"version": 1,
					"state": "Retired",
					"mode": "Proposal",
					"content_hash": "d" * 64,
				},
			),
			people={"m@example.com": "Example Manager"},
			printed=(datetime(2026, 12, 1, 8), "m@example.com"),
		)

	def test_the_head_of_the_sheet(self):
		sheet = self.sheet
		self.assertEqual(
			(sheet["title"], sheet["key"], sheet["version"], sheet["state"], sheet["mode"], sheet["hash"]),
			("Bank fees", "bank.fee.ext", 2, "Released", "Shadow", "c" * 64),
		)
		self.assertEqual(sheet["labels"], dict(LABELS))
		self.assertEqual(
			sheet["trigger"],
			{"name": "bank.transaction_submitted", "text": "When a Bank Transaction is submitted"},
		)
		self.assertEqual(sheet["printed"], "Printed on 2026-12-01T08:00:00 by Example Manager")

	def test_the_conditions_group_by_group(self):
		self.assertEqual(
			self.sheet["conditions"],
			[
				{
					"title": "Group 1",
					"text": "Direction (deposit or withdrawal) is “Withdrawal” and Description matches the pattern "
					"“kontoführung|entgelt”",
				},
				{
					"title": "Group 2",
					"text": "Amount is between “1” and “50” and Counterparty IBAN is one of “DE22123456780000000008”, "
					"“DE17123456780000000001” and Reference is known to be empty",
				},
			],
		)
		self.assertEqual((self.sheet["no_conditions"], self.sheet["or"]), ("", "or"))

	def test_what_it_does_with_its_parameters_by_label(self):
		action = self.sheet["action"]
		self.assertEqual(
			(action["name"], action["summary"], action["problem"]), ("bank.fee", SUMMARIES["bank.fee"], "")
		)
		self.assertEqual(action["title"], "Bank fee")
		self.assertEqual(
			action["parameters"],
			[
				{"label": "Bank Transaction Codes", "value": "not set"},
				{"label": "Phrases of the Text", "value": "Entgelt; Gebühr"},
				{"label": "Phrases of the Other Kind", "value": "not set"},
				{"label": "Largest Amount", "value": "100"},
				{"label": "Accept a Row Without a Counterparty", "value": "No"},
				{"label": "Remark of the Voucher", "value": "not set"},
			],
		)
		self.assertEqual(action["other"], [{"label": "extra", "value": '{\n  "a": 1\n}'}])

	def test_the_checks_of_the_action_and_those_the_rule_adds(self):
		checks = {check["name"]: (check["title"], check["note"]) for check in self.sheet["checks"]}
		self.assertEqual(checks["bank.stop_list"], ("Counterparty not on the stop list", ""))
		self.assertEqual(checks["other.check"], ("other.check", "added by the rule"))
		self.assertEqual(len(checks), 14)

	def test_the_history_from_the_creation_and_the_versions_of_the_key(self):
		self.assertEqual(
			self.sheet["history"],
			[
				{"when": "2026-11-01T09:00:00", "who": "Example Manager", "what": "Created", "reason": ""},
				{"when": "2026-11-02T09:00:00", "who": "Example Manager", "what": "Released", "reason": ""},
				{
					"when": "2026-11-03T09:00:00",
					"who": "n@example.com",
					"what": "Mode changed from Shadow to Proposal",
					"reason": "Agrees",
				},
				{"when": "", "who": "", "what": "State changed from  to ", "reason": ""},
			],
		)
		self.assertEqual(
			[(item["version"], item["state"], item["hash"], item["this"]) for item in self.sheet["versions"]],
			[(1, "Retired", "d" * 12, False), (2, "Released", "c" * 12, True)],
		)
		self.assertIsNone(self.sheet["model_step"])

	def test_a_draft_without_conditions_parameters_that_do_not_read_and_checks_that_are_no_names(self):
		sheet = rule_sheet(
			rule(parameters="[1]", checks="Not A Name", state="", mode=""), (), REGISTRY, FORMATTER
		)
		self.assertEqual(sheet["no_conditions"], "The rule has no conditions yet.")
		self.assertEqual(sheet["conditions"], [])
		self.assertEqual(
			sheet["action"]["problem"],
			"The parameters are not a JSON object whose numbers are exact; correct them as JSON.",
		)
		self.assertIn(
			("Not A Name", "added by the rule"), [(item["name"], item["note"]) for item in sheet["checks"]]
		)
		self.assertEqual((sheet["state"], sheet["mode"], sheet["printed"]), ("", "", ""))
		self.assertEqual(sheet["history"][0]["what"], "Created")

	def test_a_rule_whose_trigger_action_and_group_the_packs_do_not_know(self):
		sheet = rule_sheet(
			rule(
				rule_trigger="gone.trigger",
				action="gone.action",
				parameters='{"a": 1}',
				checks=None,
				owner=None,
			),
			(row("x", "amount", "equals", "1"),),
			REGISTRY,
			FORMATTER,
		)
		self.assertEqual(sheet["trigger"]["text"], "gone.trigger")
		self.assertEqual(sheet["conditions"], [{"title": "Group 0", "text": "amount is “1”"}])
		self.assertEqual(
			(sheet["action"]["summary"], sheet["action"]["parameters"], sheet["action"]["other"]),
			("", [], [{"label": "a", "value": "1"}]),
		)
		self.assertEqual(sheet["checks"], [])
		self.assertEqual(sheet["history"][0]["who"], "")
		empty = rule_sheet(rule(action=None), (), REGISTRY, FORMATTER)
		self.assertEqual((empty["action"]["name"], empty["checks"]), ("", []))

	def test_a_trigger_on_another_event_and_an_action_without_a_summary(self):
		registry = steps()
		sheet = rule_sheet(
			rule(rule_trigger="note.saved", action="todo.create", parameters=""), (), registry, FORMATTER
		)
		self.assertEqual(sheet["trigger"]["text"], "When the event on_update of a Note occurs")
		self.assertEqual(sheet["action"]["summary"], "")

	def test_a_document_a_link_names_reads_with_its_title(self):
		registry = steps()
		registry.declare(
			Action(
				"todo.assign",
				lambda facts, parameters: {},
				lambda preview: None,
				lambda reference, reason: None,
				parameters=(
					Parameter("employee", ParameterType.LINK, "Employee", document_type="Employee"),
					Parameter("suppliers", ParameterType.LINKS, "Suppliers", document_type="Supplier"),
					Parameter("account", ParameterType.LINK, "Account", document_type="Account"),
				),
			),
			pack="notes",
		)
		titles = {
			("Employee", "HR-EMP-00001"): "Erika Example",
			("Supplier", "SUP-0001"): "Example Supplies Ltd",
		}

		def find(reference):
			doctype = reference.places[0][0]
			return Found(doctype, reference.value, reference.value, titles.get((doctype, reference.value)))

		sheet = rule_sheet(
			rule(
				rule_trigger="note.saved",
				action="todo.assign",
				parameters='{"employee": "HR-EMP-00001", "suppliers": ["SUP-0001", "SUP-0002"]}',
			),
			(),
			registry,
			Formatter(find=find),
		)
		self.assertEqual(
			sheet["action"]["parameters"],
			[
				{"label": "Employee", "value": "Erika Example (HR-EMP-00001)"},
				{"label": "Suppliers", "value": "Example Supplies Ltd (SUP-0001); SUP-0002"},
				{"label": "Account", "value": "not set"},
			],
		)


def steps() -> Registry:
	"""A pack with a note trigger and three templates: a choice from a parameter, one from a fact, and an extraction
	whose question cannot be rendered."""
	registry = Registry()
	registry.declare(Trigger("note.saved", "Note", "on_update", lambda document: True), pack="notes")
	registry.declare(
		FactProvider(
			"note.facts", ("note.saved",), (Fact("note.title", FactType.TEXT, "Title"),), lambda document: {}
		),
		pack="notes",
	)
	registry.declare(
		Action(
			"todo.create", lambda facts, parameters: {}, lambda preview: None, lambda reference, reason: None
		),
		pack="notes",
	)

	def broken(facts):
		raise ValueError("no question")

	for name, answer, render in (
		("note.pick", Choice(parameter="choices"), lambda facts: f"Pick for {facts['note.title']}"),
		("note.fact", Choice(fact="note.title"), lambda facts: 7),
		("note.read", Extraction((Field("total", FactType.NUMBER), Field("day", FactType.DATE))), broken),
	):
		registry.declare(PromptTemplate(name, 3, ("note.title",), render, answer=answer), pack="notes")
	registry.declare(PromptTemplate("note.none", 1, ("note.title",), lambda facts: "Hello"), pack="notes")
	return registry


class ModelStepTest(TestCase):
	def step(self, template, registry=REGISTRY, trigger="bank.transaction_submitted"):
		fields = rule(rule_trigger=trigger, prompt_template=template, template_version=1, answer_as="kind")
		return rule_sheet(fields, (row(1, "kind", "equals", "fee"),), registry, FORMATTER)

	def test_the_template_its_facts_its_answers_and_its_question(self):
		sheet = self.step("bank.row_kind")
		step = sheet["model_step"]
		self.assertEqual((step["template"], step["version"], step["answer_as"]), ("bank.row_kind", 1, "kind"))
		self.assertEqual(step["facts"], ["Description", "Counterparty name", "Bank transaction code"])
		self.assertEqual(
			step["answers"],
			"One of: transfer, invoice_payment, fee, interest, tax_or_social_security, wages, other",
		)
		self.assertIn("Text: [Description]", step["question"])
		self.assertEqual(sheet["conditions"][0]["text"], "Answer of the model step: kind is “fee”")

	def test_a_template_the_packs_do_not_declare(self):
		step = self.step("gone.template")["model_step"]
		self.assertEqual((step["facts"], step["answers"], step["question"]), ([], "", ""))

	def test_the_answers_of_a_choice_and_an_extraction_and_a_question_that_cannot_be_rendered(self):
		registry = steps()
		found = {
			name: self.step(name, registry, "note.saved")["model_step"]
			for name in ("note.pick", "note.fact", "note.read", "note.none")
		}
		self.assertEqual(
			(found["note.pick"]["answers"], found["note.pick"]["question"]),
			("One value of the parameter choices", "Pick for [Title]"),
		)
		self.assertEqual(
			(found["note.fact"]["answers"], found["note.fact"]["question"]),
			("One value of the fact note.title", ""),
		)
		self.assertEqual(
			(found["note.read"]["answers"], found["note.read"]["question"]), ("The fields total, day", "")
		)
		self.assertEqual((found["note.none"]["answers"], found["note.none"]["question"]), ("", "Hello"))


class TextsTest(TestCase):
	def test_every_text_is_listed_and_every_placeholder_named(self):
		for text in (*LABELS.values(), *PHRASES.values()):
			with self.subTest(text=text):
				self.assertIn(text, TEXTS)
				self.assertNotRegex(text, r"\{\d")


class EntryLabelsTest(TestCase):
	def test_a_trigger_in_words_and_an_action_by_its_title_or_its_name(self):
		labels = entry_labels(REGISTRY, FORMATTER)
		self.assertEqual(labels["bank.transaction_submitted"], "When a Bank Transaction is submitted")
		self.assertEqual(labels["bank.fee"], "Bank fee")
		registry = Registry()
		registry.declare(Action("todo.create", dict, str, str), pack="test")
		self.assertEqual(entry_labels(registry, FORMATTER), {"todo.create": "todo.create"})

	def test_a_trigger_whose_documents_become_due_says_so(self):
		registry = Registry()
		registry.declare(
			Trigger(
				"invoice.overdue",
				"Sales Invoice",
				"on_submit",
				lambda document: True,
				due=lambda company, day: (),
			),
			pack="test",
		)
		self.assertEqual(
			entry_labels(registry, FORMATTER),
			{"invoice.overdue": "When a Sales Invoice becomes due as time passes"},
		)


class CrossCheckSheetTest(TestCase):
	def sheet(self, parameters):
		fields = rule(
			prompt_template="bank.row_kind", template_version=1, answer_as="kind", parameters=parameters
		)
		return rule_sheet(fields, (row(1, "kind", "equals", "fee"),), REGISTRY, FORMATTER)

	def test_the_sheet_of_a_cross_check_says_so(self):
		german = Formatter(lambda text_: {"Yes": "Ja"}.get(text_, text_))
		self.assertEqual(self.sheet('{"cross_check": true}')["model_step"]["cross_check"], "Yes")
		fields = rule(
			prompt_template="bank.row_kind",
			template_version=1,
			answer_as="kind",
			parameters='{"cross_check": true}',
		)
		found = rule_sheet(fields, (row(1, "kind", "equals", "fee"),), REGISTRY, german)
		self.assertEqual(found["model_step"]["cross_check"], "Ja")
		self.assertEqual(found["labels"]["cross_check"], "Cross-Check")

	def test_the_sheet_of_any_other_model_step_does_not(self):
		for parameters in (None, "", "{}", '{"cross_check": false}'):
			with self.subTest(parameters=parameters):
				self.assertEqual(self.sheet(parameters)["model_step"]["cross_check"], "")
