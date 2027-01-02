"""The bounded question of a model step: the three kinds of question a template declares, the request built from
them, and the strict reading of an answer, which accepts exactly one of the allowed values or the declared structure
and nothing else."""

import json
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import ClassVar
from unittest import TestCase

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.questions import (
	ANSWER_LIMIT,
	DEPTH_LIMIT,
	ITEMS_LIMIT,
	MAX_TOKENS,
	MAX_TOKENS_LIMIT,
	MEMBERS_LIMIT,
	RECORD_ANSWER_LIMIT,
	TIMEOUT_LIMIT,
	TIMEOUT_SECONDS,
	VALUE_LIMIT,
	VALUES_LIMIT,
	Choice,
	Classification,
	Extraction,
	Field,
	Group,
	InvalidQuestion,
	Many,
	Question,
	QuestionKind,
	RawAnswer,
	Reading,
	Record,
	allowed_values,
	answer_fact_types,
	read_answer,
)

LABELS = ("transfer", "invoice_payment", "fee", "other")
INVOICE = Extraction(
	(
		Field("number", FactType.CODE, max_length=20),
		Field("amount", FactType.NUMBER, minimum=Decimal("0.01"), maximum=Decimal(10000), places=2),
		Field("due", FactType.DATE, required=False, earliest=date(2026, 1, 1), latest=date(2027, 12, 31)),
		Field("note", FactType.TEXT, required=False, max_length=30),
		Field("paid", FactType.BOOLEAN, required=False),
	)
)


def classification(**changes) -> Question:
	values = {
		"template": "bank.row_kind",
		"template_version": 1,
		"kind": QuestionKind.CLASSIFICATION,
		"facts_sent": {"description": "Account fee November"},
		"prompt": "What kind of row is this?",
		"allowed": LABELS,
	}
	return Question(**(values | changes))


def choice(**changes) -> Question:
	return classification(kind=QuestionKind.CHOICE, allowed=("4970", "4980 Bank fees"), **changes)


def extraction(**changes) -> Question:
	return classification(kind=QuestionKind.EXTRACTION, allowed=(), fields=INVOICE.fields, **changes)


def answer(**values) -> str:
	return json.dumps(values)


class DeclarationTest(TestCase):
	def test_a_choice_takes_its_values_from_one_parameter_or_one_fact(self):
		self.assertEqual(Choice(parameter="accounts").kind, QuestionKind.CHOICE)
		self.assertEqual(Choice(fact="open_invoices").fact, "open_invoices")
		for arguments in ({}, {"parameter": "a", "fact": "b"}, {"parameter": "Accounts"}, {"fact": ""}):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidQuestion):
				Choice(**arguments)

	def test_a_classification_has_at_least_two_distinct_plain_labels(self):
		self.assertEqual(Classification(list(LABELS)).labels, LABELS)
		self.assertEqual(Classification(LABELS).kind, QuestionKind.CLASSIFICATION)
		for labels in (
			"fee",
			("fee",),
			("fee", "fee"),
			("fee", "Bank Fee"),
			tuple(f"l{n}" for n in range(201)),
		):
			with self.subTest(labels=labels), self.assertRaises(InvalidQuestion):
				Classification(labels)

	def test_an_extraction_has_distinct_typed_fields_with_bounds_that_fit_their_type(self):
		self.assertEqual(Extraction([Field("number", "code")]).fields, (Field("number", FactType.CODE),))
		self.assertEqual(INVOICE.kind, QuestionKind.EXTRACTION)
		for fields in ("number", (), ("number",), (Field("a", "code"), Field("a", "text"))):
			with self.subTest(fields=fields), self.assertRaises(InvalidQuestion):
				Extraction(fields)
		wrong = (
			{"name": "invoice.number"},
			{"name": 7},
			{"type": "list"},
			{"required": 1},
			{"max_length": 0},
			{"max_length": True},
			{"minimum": Decimal(1)},
			{"places": 2},
			{"earliest": date(2026, 1, 1)},
			{"type": "number", "minimum": 1},
			{"type": "number", "maximum": Decimal("NaN")},
			{"type": "number", "places": -1},
			{"type": "number", "minimum": Decimal(2), "maximum": Decimal(1)},
			{"type": "date", "latest": datetime(2026, 1, 1)},
			{"type": "date", "earliest": "2026-01-01"},
			{"type": "date", "earliest": date(2026, 2, 1), "latest": date(2026, 1, 1)},
		)
		for changes in wrong:
			with self.subTest(changes=changes), self.assertRaises(InvalidQuestion):
				Field(**({"name": "number", "type": "code"} | changes))

	def test_a_field_records_only_the_bounds_it_has(self):
		self.assertEqual(
			[item.form() for item in INVOICE.fields],
			[
				{"name": "number", "type": "code", "required": True, "max_length": 20},
				{
					"name": "amount",
					"type": "number",
					"required": True,
					"minimum": Decimal("0.01"),
					"maximum": Decimal(10000),
					"places": 2,
				},
				{
					"name": "due",
					"type": "date",
					"required": False,
					"earliest": date(2026, 1, 1),
					"latest": date(2027, 12, 31),
				},
				{"name": "note", "type": "text", "required": False, "max_length": 30},
				{"name": "paid", "type": "boolean", "required": False},
			],
		)

	def test_a_valid_answer_adds_facts_under_the_name_the_rule_gives_it(self):
		self.assertEqual(answer_fact_types(Classification(LABELS), "row_kind"), {"row_kind": FactType.CODE})
		self.assertEqual(
			answer_fact_types(Choice(parameter="accounts"), "account"), {"account": FactType.CODE}
		)
		self.assertEqual(
			answer_fact_types(INVOICE, "invoice"),
			{
				"invoice.number": FactType.CODE,
				"invoice.amount": FactType.NUMBER,
				"invoice.due": FactType.DATE,
				"invoice.note": FactType.TEXT,
				"invoice.paid": FactType.BOOLEAN,
			},
		)


class AllowedValuesTest(TestCase):
	def test_the_allowed_values_are_a_list_of_distinct_texts(self):
		self.assertEqual(allowed_values(["4970", "4980"]), ("4970", "4980"))
		self.assertEqual(allowed_values(("RE-2026-0001",)), ("RE-2026-0001",))
		self.assertEqual(
			len(allowed_values(["x" * VALUE_LIMIT] + [str(n) for n in range(1, VALUES_LIMIT)])), 200
		)
		for value in (
			None,
			"4970",
			{"4970": 1},
			[],
			["4970", "4970"],
			["4970", 4980],
			[""],
			[" 4970"],
			["x" * (VALUE_LIMIT + 1)],
			[str(n) for n in range(VALUES_LIMIT + 1)],
		):
			with self.subTest(value=value):
				self.assertIsNone(allowed_values(value))


class QuestionTest(TestCase):
	def test_a_question_holds_what_is_asked_read_only(self):
		question = classification()
		self.assertIsInstance(question.facts_sent, MappingProxyType)
		limits = {"max_tokens": 512, "timeout_seconds": 30}
		self.assertEqual(question.form(), {"kind": "classification", "allowed": list(LABELS)} | limits)
		self.assertEqual(choice().form(), {"kind": "choice", "allowed": ["4970", "4980 Bank fees"]} | limits)
		self.assertEqual(
			extraction().form(),
			{"kind": "extraction", "fields": [item.form() for item in INVOICE.fields]} | limits,
		)
		self.assertNotIn("Account fee", repr(question))
		self.assertNotIn("What kind", repr(question))

	def test_a_malformed_question_is_refused(self):
		wrong = (
			{"template": "Row Kind"},
			{"template_version": 0},
			{"kind": "guess"},
			{"prompt": " "},
			{"prompt": None},
			{"facts_sent": [("a", 1)]},
			{"facts_sent": {"amount": 1.5}},
			{"allowed": ()},
			{"allowed": ("fee", "fee")},
			{"fields": INVOICE.fields},
			{"kind": QuestionKind.EXTRACTION},
			{"kind": QuestionKind.EXTRACTION, "fields": INVOICE.fields},
			{"max_tokens": 0},
			{"max_tokens": MAX_TOKENS_LIMIT + 1},
			{"max_tokens": True},
			{"max_tokens": "512"},
			{"timeout_seconds": 0},
			{"timeout_seconds": TIMEOUT_LIMIT + 1},
			{"timeout_seconds": 1.5},
		)
		for changes in wrong:
			with self.subTest(changes=changes), self.assertRaises((InvalidQuestion, ValueError)):
				classification(**changes)

	def test_a_question_carries_the_limits_of_its_call(self):
		self.assertEqual(
			(MAX_TOKENS, TIMEOUT_SECONDS, MAX_TOKENS_LIMIT, TIMEOUT_LIMIT), (512, 30, 64000, 900)
		)
		self.assertEqual((classification().max_tokens, classification().timeout_seconds), (512, 30))
		question = classification(max_tokens=MAX_TOKENS_LIMIT, timeout_seconds=TIMEOUT_LIMIT)
		self.assertEqual((question.form()["max_tokens"], question.form()["timeout_seconds"]), (64000, 900))
		self.assertEqual((classification(max_tokens=1, timeout_seconds=1).max_tokens), 1)

	def test_the_instructions_name_the_only_answers_accepted(self):
		text = classification().instructions()
		self.assertIn("exactly one JSON object and nothing else", text)
		self.assertIn('the one key "answer", whose value is exactly one of these labels', text)
		self.assertIn(json.dumps(list(LABELS)), text)
		self.assertIn("exactly one of these values", choice().instructions())
		self.assertEqual(
			extraction().instructions().splitlines()[1:],
			[
				"The object has exactly these keys:",
				'- "number": required, a string of at most 20 characters',
				'- "amount": required, a JSON number with at most 2 decimal places, at least 0.01, at most 10000',
				'- "due": optional, a date as a string YYYY-MM-DD, not before 2026-01-01, not after 2027-12-31',
				'- "note": optional, a string of at most 30 characters',
				'- "paid": optional, true or false',
				"Write null for an optional key the record does not state. Never guess a value.",
			],
		)
		bare = classification(
			kind=QuestionKind.EXTRACTION,
			allowed=(),
			fields=(Field("amount", FactType.NUMBER), Field("due", FactType.DATE)),
		)
		self.assertIn('"amount": required, a JSON number\n', bare.instructions())
		self.assertIn('"due": required, a date as a string YYYY-MM-DD\n', bare.instructions())

	def test_the_messages_are_the_instructions_and_then_the_prompt(self):
		question = classification()
		self.assertEqual(
			question.messages(),
			[
				{"role": "system", "content": question.instructions()},
				{"role": "user", "content": "What kind of row is this?"},
			],
		)

	def test_the_schema_of_the_answer_is_closed(self):
		self.assertEqual(
			classification().json_schema(),
			{
				"type": "object",
				"properties": {"answer": {"type": "string", "enum": list(LABELS)}},
				"required": ["answer"],
				"additionalProperties": False,
			},
		)
		self.assertEqual(
			extraction().json_schema(),
			{
				"type": "object",
				"properties": {
					"number": {"type": "string"},
					"amount": {"type": "number"},
					"due": {"type": ["string", "null"]},
					"note": {"type": ["string", "null"]},
					"paid": {"type": ["boolean", "null"]},
				},
				"required": ["number", "amount", "due", "note", "paid"],
				"additionalProperties": False,
			},
		)


class RawAnswerTest(TestCase):
	def test_a_raw_answer_names_the_model_the_duration_and_a_failure_by_code(self):
		raw = RawAnswer('{"answer": "fee"}', "example-model (custom/example-1)", 120)
		self.assertEqual(raw.failure, "")
		self.assertNotIn("fee", repr(raw))
		self.assertEqual(RawAnswer("", "example-model", 0, "model_timeout").failure, "model_timeout")
		cut = RawAnswer('{"answer": "fe', "example-model", 900, "model_answer_truncated")
		self.assertEqual((cut.text, cut.failure), ('{"answer": "fe', "model_answer_truncated"))
		for arguments in (
			(None, "m", 1),
			("", " ", 1),
			("", None, 1),
			("", "m", -1),
			("", "m", 1.5),
			("", "m", True),
			("", "m", 1, "Timeout!"),
		):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidQuestion):
				RawAnswer(*arguments)


class RawAnswerUsageTest(TestCase):
	def test_a_raw_answer_carries_the_tokens_the_provider_reported_and_nothing_where_it_reported_none(self):
		raw = RawAnswer("{}", "example-model", 10, tokens_in=1200, tokens_out=80)
		self.assertEqual((raw.tokens_in, raw.tokens_out), (1200, 80))
		self.assertEqual(RawAnswer("{}", "example-model", 10).tokens_in, None)
		for changes in ({"tokens_in": -1}, {"tokens_out": 1.5}, {"tokens_in": True}, {"tokens_out": "80"}):
			with self.subTest(changes=changes), self.assertRaises(InvalidQuestion):
				RawAnswer("{}", "example-model", 10, **changes)


class ReadChoiceTest(TestCase):
	def test_a_label_or_a_value_from_the_allowed_set_is_valid(self):
		reading = read_answer(classification(), answer(answer="fee"), "row_kind")
		self.assertEqual(
			(reading.valid, dict(reading.facts), reading.problem), (True, {"row_kind": "fee"}, "")
		)
		self.assertIsInstance(reading.facts, MappingProxyType)
		self.assertEqual(
			dict(read_answer(choice(), answer(answer="4980 Bank fees"), "account").facts),
			{"account": "4980 Bank fees"},
		)

	def test_the_whole_text_is_the_object_and_one_fenced_block_is_taken_off(self):
		for text in (
			'  {"answer": "fee"}\n',
			'```json\n{"answer": "fee"}\n```',
			'```\n{"answer": "fee"}\n  ```',
		):
			with self.subTest(text=text):
				self.assertTrue(read_answer(classification(), text, "row_kind").valid)

	def test_anything_else_is_no_valid_answer(self):
		cases = {
			"": "answer_empty",
			"   ": "answer_empty",
			"fee": "answer_not_json",
			'The answer is {"answer": "fee"}': "answer_not_json",
			'{"answer": "fee"} because it is a fee': "answer_not_json",
			'```json\n{"answer": "fee"}\n```\nIt is a fee.': "answer_not_json",
			'{"answer": "fee", "answer": "other"}': "answer_not_json",
			'{"answer": NaN}': "answer_not_json",
			"[" * 100000 + "]" * 100000: "answer_too_long",
			"[" * 5000 + "]" * 5000: "answer_not_an_object",
			'["fee"]': "answer_not_an_object",
			'"fee"': "answer_not_an_object",
			"{}": "answer_keys",
			'{"answer": "fee", "why": "the text says so"}': "answer_keys",
			'{"label": "fee"}': "answer_keys",
			'{"answer": "Fee"}': "answer_not_allowed",
			'{"answer": " fee"}': "answer_not_allowed",
			'{"answer": "interest"}': "answer_not_allowed",
			'{"answer": ["fee"]}': "answer_not_allowed",
			'{"answer": 4970}': "answer_not_allowed",
		}
		for text, problem in cases.items():
			with self.subTest(text=text[:60]):
				reading = read_answer(classification(), text, "row_kind")
				self.assertEqual((reading.valid, reading.facts, reading.problem), (False, None, problem))
		for text in (None, 42, b'{"answer": "fee"}'):
			with self.subTest(text=text):
				self.assertEqual(read_answer(classification(), text, "row_kind").problem, "answer_empty")
		self.assertEqual(len("x" * ANSWER_LIMIT), ANSWER_LIMIT)
		self.assertEqual(
			read_answer(choice(), answer(answer="4990"), "account").problem, "answer_not_allowed"
		)

	def test_markup_in_an_answer_is_only_an_answer_that_is_not_allowed(self):
		reading = read_answer(classification(), '{"answer": "<img src=x onerror=alert(1)>"}', "row_kind")
		self.assertEqual(reading, Reading(None, "answer_not_allowed"))


class ReadExtractionTest(TestCase):
	def test_typed_fields_within_their_bounds_are_valid_and_numbers_are_exact(self):
		reading = read_answer(
			extraction(),
			'{"number": "RE-2026-0015", "amount": 1250.50, "due": "2026-12-01", "note": null, "paid": false}',
			"invoice",
		)
		self.assertTrue(reading.valid)
		self.assertEqual(
			dict(reading.facts),
			{
				"invoice.number": "RE-2026-0015",
				"invoice.amount": Decimal("1250.50"),
				"invoice.due": date(2026, 12, 1),
				"invoice.paid": False,
			},
		)
		self.assertNotIsInstance(reading.facts["invoice.amount"], float)
		whole = read_answer(extraction(), '{"number": "7", "amount": 12}', "invoice")
		self.assertEqual(dict(whole.facts), {"invoice.number": "7", "invoice.amount": Decimal(12)})
		self.assertEqual(
			read_answer(extraction(), '{"number": "7", "amount": 1E+3}', "invoice").facts["invoice.amount"],
			Decimal(1000),
		)

	def test_a_field_that_is_missing_of_another_type_or_out_of_bounds_is_no_valid_answer(self):
		cases = {
			'{"amount": 12}': "field_missing.number",
			'{"number": null, "amount": 12}': "field_missing.number",
			'{"number": "7", "amount": 12, "currency": "EUR"}': "answer_keys",
			'{"number": 7, "amount": 12}': "field_invalid.number",
			'{"number": " ", "amount": 12}': "field_invalid.number",
			'{"number": "' + "7" * 21 + '", "amount": 12}': "field_out_of_bounds.number",
			'{"number": "7", "amount": "12.00"}': "field_invalid.amount",
			'{"number": "7", "amount": true}': "field_invalid.amount",
			'{"number": "7", "amount": 12.005}': "field_out_of_bounds.amount",
			'{"number": "7", "amount": 0}': "field_out_of_bounds.amount",
			'{"number": "7", "amount": 10000.01}': "field_out_of_bounds.amount",
			'{"number": "7", "amount": 1e999999999}': "field_out_of_bounds.amount",
			'{"number": "7", "amount": 12, "due": "01.12.2026"}': "field_invalid.due",
			'{"number": "7", "amount": 12, "due": "20261201"}': "field_invalid.due",
			'{"number": "7", "amount": 12, "due": "2026-02-30"}': "field_invalid.due",
			'{"number": "7", "amount": 12, "due": 20261201}': "field_invalid.due",
			'{"number": "7", "amount": 12, "due": "2025-12-31"}': "field_out_of_bounds.due",
			'{"number": "7", "amount": 12, "due": "2028-01-01"}': "field_out_of_bounds.due",
			'{"number": "7", "amount": 12, "paid": "no"}': "field_invalid.paid",
			'{"number": "7", "amount": 12, "note": "\\ud800"}': "answer_not_exact",
		}
		for text, problem in cases.items():
			with self.subTest(text=text[:70]):
				self.assertEqual(read_answer(extraction(), text, "invoice"), Reading(None, problem))

	def test_an_extraction_with_only_optional_fields_needs_one_of_them(self):
		optional = classification(
			kind=QuestionKind.EXTRACTION, allowed=(), fields=(Field("note", FactType.TEXT, required=False),)
		)
		self.assertEqual(read_answer(optional, '{"note": null}', "invoice").problem, "answer_empty")
		self.assertEqual(read_answer(optional, "{}", "invoice").problem, "answer_empty")
		self.assertTrue(read_answer(optional, '{"note": "Paid in cash"}', "invoice").valid)
		self.assertEqual(read_answer(extraction(), "[]", "invoice").problem, "answer_not_an_object")

	def test_a_number_beyond_what_the_core_stores_exactly_is_no_valid_answer(self):
		unbounded = classification(
			kind=QuestionKind.EXTRACTION, allowed=(), fields=(Field("amount", FactType.NUMBER),)
		)
		self.assertEqual(
			read_answer(unbounded, '{"amount": 1e999999999}', "invoice").problem, "answer_not_exact"
		)
		self.assertTrue(read_answer(unbounded, '{"amount": -12.5}', "invoice").valid)


RECORD = Record(
	(
		Field("number", FactType.CODE, max_length=20, description="the invoice number as printed"),
		Field("issued", FactType.DATE, required=False),
		Group(
			"seller",
			(
				Field("name", FactType.TEXT, max_length=40),
				Field("vat_id", FactType.CODE, required=False),
				Group("address", (Field("city", FactType.TEXT, required=False),)),
			),
			description="who issued the document",
		),
		Many(
			"lines",
			(
				Field("text", FactType.TEXT, required=False),
				Field("net", FactType.NUMBER, places=2, minimum=Decimal(0)),
			),
			max_items=3,
			description="every line in order",
		),
		Many("notes", (Field("text", FactType.TEXT),)),
	)
)


def record(**changes) -> Question:
	return classification(**({"kind": QuestionKind.RECORD, "allowed": (), "fields": RECORD.fields} | changes))


VALID_RECORD = {
	"number": "RE-2026-0015",
	"issued": "2026-12-01",
	"seller": {"name": "Quorvex Musterbau GmbH", "vat_id": "DE123456789", "address": {"city": "Musterstadt"}},
	"lines": [{"text": "Beratung", "net": 100.5}, {"text": None, "net": 20}],
	"notes": [],
}


def read_record(value: object, **changes) -> Reading:
	text = value if isinstance(value, str) else json.dumps(value)
	return read_answer(record(**changes), text, "doc")


class RecordDeclarationTest(TestCase):
	def test_a_record_is_a_tree_of_fields_groups_and_lists_of_objects(self):
		self.assertEqual(Record(list(RECORD.fields)).fields, RECORD.fields)
		self.assertEqual(Record(RECORD.fields).kind, QuestionKind.RECORD)
		many = RECORD.fields[3]
		self.assertEqual((many.max_items, many.min_items), (3, 0))
		self.assertEqual(Many("rows", [Field("a", "text")]).fields, (Field("a", FactType.TEXT),))
		self.assertEqual(Many("rows", (Field("a", "text"),)).max_items, ITEMS_LIMIT)

	def test_a_malformed_record_is_refused(self):
		deep: object = Field("leaf", FactType.TEXT)
		for level in range(DEPTH_LIMIT + 1):
			deep = Group(f"level_{level}", (deep,))
		wide = tuple(Field(f"f_{n}", FactType.TEXT) for n in range(MEMBERS_LIMIT + 1))
		wrong = (
			"seller",
			(),
			(Field("a", FactType.TEXT), Field("a", FactType.TEXT)),
			(Field("a", FactType.TEXT), Group("a", (Field("b", FactType.TEXT),))),
			("a",),
			(deep,),
			wide,
		)
		for fields in wrong:
			with self.subTest(fields=str(fields)[:60]), self.assertRaises(InvalidQuestion):
				Record(fields)
		self.assertEqual(len(Record(wide[:MEMBERS_LIMIT]).fields), MEMBERS_LIMIT)

	def test_a_group_and_a_list_have_a_plain_name_members_and_bounds_that_fit(self):
		member = Field("a", FactType.TEXT)
		wrong = (
			(Group, ("Seller", (member,))),
			(Group, ("seller", ())),
			(Group, ("seller", "a")),
			(Group, ("seller", (member, member))),
			(Group, ("seller", (3,))),
			(Group, ("seller", (member,), 5)),
			(Many, ("rows", ())),
			(Many, ("rows", (member,), 0)),
			(Many, ("rows", (member,), ITEMS_LIMIT + 1)),
			(Many, ("rows", (member,), True)),
			(Many, ("rows", (member,), 5, -1)),
			(Many, ("rows", (member,), 5, 6)),
			(Many, ("rows", (member,), 5, 0, 7)),
			(Many, ("Rows", (member,))),
		)
		for kind, arguments in wrong:
			with (
				self.subTest(kind=kind.__name__, arguments=str(arguments)[:50]),
				self.assertRaises(InvalidQuestion),
			):
				kind(*arguments)
		with self.assertRaises(InvalidQuestion):
			Field("a", FactType.TEXT, description=3)

	def test_a_record_names_its_fields_and_the_kind_is_part_of_a_question(self):
		self.assertEqual(
			answer_fact_types(RECORD, "doc"),
			{
				"doc.number": FactType.CODE,
				"doc.issued": FactType.DATE,
				"doc.seller.name": FactType.TEXT,
				"doc.seller.vat_id": FactType.CODE,
				"doc.seller.address.city": FactType.TEXT,
			},
		)
		self.assertEqual(record().kind, QuestionKind.RECORD)
		for changes in (
			{"allowed": ("a", "b")},
			{"fields": ()},
			{"fields": (Field("a", FactType.TEXT),) * 2},
		):
			with self.subTest(changes=changes), self.assertRaises(InvalidQuestion):
				record(**changes)


class RecordQuestionTest(TestCase):
	def test_the_form_holds_the_whole_tree_and_the_limits(self):
		form = record(max_tokens=64000, timeout_seconds=900).form()
		self.assertEqual((form["kind"], form["max_tokens"], form["timeout_seconds"]), ("record", 64000, 900))
		first, issued, seller, lines, notes = form["fields"]
		self.assertEqual(
			first,
			{
				"name": "number",
				"type": "code",
				"required": True,
				"max_length": 20,
				"description": "the invoice number as printed",
			},
		)
		self.assertEqual(issued, {"name": "issued", "type": "date", "required": False})
		self.assertEqual(
			(seller["name"], seller["type"], seller["description"], len(seller["fields"])),
			("seller", "object", "who issued the document", 3),
		)
		self.assertEqual(
			seller["fields"][2]["fields"],
			[{"name": "city", "type": "text", "required": False, "max_length": 200}],
		)
		self.assertEqual(
			(lines["name"], lines["type"], lines["max_items"], lines["min_items"]), ("lines", "list", 3, 0)
		)
		self.assertEqual([item["name"] for item in lines["fields"]], ["text", "net"])
		self.assertEqual(notes["max_items"], ITEMS_LIMIT)
		self.assertNotIn("description", notes)

	def test_the_instructions_describe_every_key_and_show_the_shape_of_the_object(self):
		text = record().instructions()
		for line in (
			'- "number": required, a string of at most 20 characters: the invoice number as printed',
			'- "issued": optional, a date as a string YYYY-MM-DD',
			'- "seller": an object, who issued the document',
			'  - "seller.name": required, a string of at most 40 characters',
			'  - "seller.address": an object',
			'    - "seller.address.city": optional, a string of at most 200 characters',
			'- "lines": a list of at most 3 objects, every line in order',
			'  - "lines[].net": required, a JSON number with at most 2 decimal places, at least 0',
			'- "notes": a list of at most 500 objects',
			'  - "notes[].text": required, a string of at most 200 characters',
		):
			self.assertIn(line, text)
		self.assertIn("exactly one JSON object and nothing else", text)
		shape = text.splitlines()[-1]
		self.assertEqual(
			json.loads(shape),
			{
				"number": None,
				"issued": None,
				"seller": {"name": None, "vat_id": None, "address": {"city": None}},
				"lines": [{"text": None, "net": None}],
				"notes": [{"text": None}],
			},
		)
		self.assertIn("Every key of the shape is present", text)
		self.assertIn("null for a value", text)
		self.assertIn("[] for a list", text)

	def test_a_record_is_described_by_its_instructions_and_asked_without_a_grammar(self):
		self.assertFalse(record().grammar)
		self.assertTrue(extraction().grammar)
		self.assertTrue(classification().grammar)
		with self.assertRaises(InvalidQuestion):
			record().json_schema()


class ReadRecordTest(TestCase):
	def test_a_whole_answer_gives_typed_facts_and_the_lists_as_they_are_read(self):
		reading = read_record(VALID_RECORD)
		self.assertTrue(reading.valid)
		facts = dict(reading.facts)
		self.assertEqual(
			{key: value for key, value in facts.items() if key not in ("doc.lines", "doc.notes")},
			{
				"doc.number": "RE-2026-0015",
				"doc.issued": date(2026, 12, 1),
				"doc.seller.name": "Quorvex Musterbau GmbH",
				"doc.seller.vat_id": "DE123456789",
				"doc.seller.address.city": "Musterstadt",
			},
		)
		first, second = facts["doc.lines"]
		self.assertEqual((first["text"], first["net"]), ("Beratung", Decimal("100.5")))
		self.assertEqual((second["text"], second["net"]), (None, Decimal(20)))
		self.assertNotIsInstance(first["net"], float)
		self.assertEqual(facts["doc.notes"], ())
		self.assertIsInstance(reading.facts, MappingProxyType)
		self.assertIsInstance(first, MappingProxyType)

	def test_absent_keys_are_empty(self):
		reading = read_record({"number": "7", "seller": {"name": "Quorvex"}})
		self.assertTrue(reading.valid)
		self.assertEqual(
			dict(reading.facts),
			{"doc.number": "7", "doc.seller.name": "Quorvex", "doc.lines": (), "doc.notes": ()},
		)
		empty = read_record(
			{
				"number": "7",
				"issued": "",
				"seller": {"name": "Quorvex", "vat_id": " ", "address": None},
				"lines": [{"net": 1}, {"text": "", "net": 2}],
				"notes": None,
			}
		)
		self.assertEqual(
			dict(empty.facts),
			{
				"doc.number": "7",
				"doc.seller.name": "Quorvex",
				"doc.lines": ({"text": None, "net": Decimal(1)}, {"text": None, "net": Decimal(2)}),
				"doc.notes": (),
			},
		)
		item = read_record({"number": "7", "seller": {"name": "q"}, "lines": [{"net": 1}]}).facts[
			"doc.lines"
		][0]
		self.assertEqual(dict(item), {"text": None, "net": Decimal(1)})

	def test_the_text_is_read_like_any_answer_but_may_be_much_longer(self):
		fenced = "```json\n" + json.dumps(VALID_RECORD) + "\n```"
		self.assertTrue(read_record(fenced).valid)
		many = {"number": "7", "seller": {"name": "q"}, "notes": [{"text": "x" * 190}] * 400}
		text = json.dumps(many)
		self.assertGreater(len(text), ANSWER_LIMIT)
		self.assertTrue(read_record(text).valid)
		self.assertLess(RECORD_ANSWER_LIMIT, 10**7)
		self.assertEqual(read_record("x" * (RECORD_ANSWER_LIMIT + 1)).problem, "answer_too_long")
		for text, problem in (("", "answer_empty"), ("[]", "answer_not_an_object"), ("{", "answer_not_json")):
			with self.subTest(text=text):
				self.assertEqual(read_record(text), Reading(None, problem))

	def test_anything_that_does_not_fit_the_structure_is_no_valid_answer_and_names_the_place(self):
		ok = {"number": "7", "seller": {"name": "q"}}
		cases = (
			({}, "field_missing.number"),
			({"number": None, "seller": {}, "lines": [], "notes": []}, "field_missing.number"),
			({"number": "7", "colour": "red"}, "answer_keys"),
			({**ok, "seller": {"name": "q", "fax": "1"}}, "answer_keys.seller"),
			({**ok, "seller": {"name": "q", "address": {"zip": "1"}}}, "answer_keys.seller.address"),
			({**ok, "lines": [{"net": 1, "tax": 2}]}, "answer_keys.lines.0"),
			({"seller": {"name": "q"}}, "field_missing.number"),
			({"number": "7"}, "field_missing.seller.name"),
			({**ok, "lines": [{"net": 1}, {"text": "x"}]}, "field_missing.lines.1.net"),
			({**ok, "notes": [{"text": ""}]}, "field_missing.notes.0.text"),
			({**ok, "number": 7}, "field_invalid.number"),
			({**ok, "number": "7" * 21}, "field_out_of_bounds.number"),
			({**ok, "issued": "01.12.2026"}, "field_invalid.issued"),
			({**ok, "seller": {"name": "q" * 41}}, "field_out_of_bounds.seller.name"),
			({**ok, "seller": "q"}, "field_invalid.seller"),
			({**ok, "seller": {"name": "q", "address": []}}, "field_invalid.seller.address"),
			({**ok, "lines": {"net": 1}}, "field_invalid.lines"),
			({**ok, "lines": ["x"]}, "field_invalid.lines.0"),
			({**ok, "lines": [{"net": "1.00"}]}, "field_invalid.lines.0.net"),
			({**ok, "lines": [{"net": 1.005}]}, "field_out_of_bounds.lines.0.net"),
			({**ok, "lines": [{"net": -1}]}, "field_out_of_bounds.lines.0.net"),
			({**ok, "lines": [{"net": 1}] * 4}, "field_out_of_bounds.lines"),
			({**ok, "notes": [{"text": "x\ud800"}]}, "answer_not_exact"),
		)
		for value, problem in cases:
			with self.subTest(problem=problem, value=str(value)[:60]):
				text = json.dumps(value)
				self.assertEqual(read_record(text), Reading(None, problem))

	def test_a_list_can_be_required_to_have_entries(self):
		needs = Record(
			(Field("number", FactType.CODE), Many("lines", (Field("net", FactType.NUMBER),), min_items=1))
		)
		question = classification(kind=QuestionKind.RECORD, allowed=(), fields=needs.fields)
		self.assertEqual(
			read_answer(question, '{"number": "7", "lines": []}', "doc"), Reading(None, "field_missing.lines")
		)
		self.assertEqual(
			read_answer(question, '{"number": "7"}', "doc"), Reading(None, "field_missing.lines")
		)
		self.assertTrue(read_answer(question, '{"number": "7", "lines": [{"net": 1}]}', "doc").valid)

	def test_a_number_beyond_what_the_core_stores_exactly_is_no_valid_answer(self):
		loose = Record((Field("net", FactType.NUMBER, required=False),))
		question = classification(kind=QuestionKind.RECORD, allowed=(), fields=loose.fields)
		self.assertEqual(read_answer(question, '{"net": 1e999999999}', "doc").problem, "answer_not_exact")

	def test_a_record_of_empty_values_is_no_answer(self):
		loose = Record(
			(Field("net", FactType.NUMBER, required=False), Many("rows", (Field("a", FactType.TEXT),)))
		)
		question = classification(kind=QuestionKind.RECORD, allowed=(), fields=loose.fields)
		for text in ("{}", '{"net": null, "rows": []}', '{"net": "", "rows": null}'):
			with self.subTest(text=text):
				self.assertEqual(read_answer(question, text, "doc"), Reading(None, "answer_empty"))
		self.assertTrue(read_answer(question, '{"rows": [{"a": "x"}]}', "doc").valid)

	def test_a_list_inside_a_list_is_read_within_its_entry_and_is_no_fact_of_its_own(self):
		nested = Record(
			(
				Many(
					"lines",
					(
						Field("net", FactType.NUMBER),
						Many("taxes", (Field("rate", FactType.NUMBER),), min_items=1),
					),
				),
			)
		)
		question = classification(kind=QuestionKind.RECORD, allowed=(), fields=nested.fields)
		self.assertIn('- "lines[].taxes": a list of at most 500 objects, at least 1', question.instructions())
		reading = read_answer(question, '{"lines": [{"net": 10, "taxes": [{"rate": 19}]}]}', "doc")
		self.assertEqual(
			dict(reading.facts),
			{"doc.lines": ({"net": Decimal(10), "taxes": ({"rate": Decimal(19)},)},)},
		)
		self.assertEqual(
			read_answer(question, '{"lines": [{"net": 10, "taxes": []}]}', "doc"),
			Reading(None, "field_missing.lines.0.taxes"),
		)


TOLERANT = Record(
	(
		Field("number", FactType.CODE),
		Field("kind", FactType.CODE, required=False, values=("invoice", "credit_note")),
		Group("seller", (Field("name", FactType.TEXT), Field("vat_id", FactType.CODE, required=False))),
		Many("lines", (Field("ref", FactType.TEXT, required=False), Field("net", FactType.NUMBER))),
	),
	tolerant=True,
)


def tolerant(value: object, **changes) -> Reading:
	question = classification(
		**(
			{"kind": QuestionKind.RECORD, "allowed": (), "fields": TOLERANT.fields, "tolerant": True}
			| changes
		)
	)
	return read_answer(question, value if isinstance(value, str) else json.dumps(value), "doc")


HINTS = (
	Field("number", FactType.CODE),
	Field("hint", FactType.TEXT, required=False, max_length=10, lenient=True),
	Field("note", FactType.TEXT, required=False, max_length=10),
)


class LenientTextTest(TestCase):
	"""A lenient text of a tolerant record takes a list joined and a text that is too long cut, each as a repair."""

	def read(self, value, tolerant_=True):
		question = classification(kind=QuestionKind.RECORD, allowed=(), fields=HINTS, tolerant=tolerant_)
		return read_answer(question, json.dumps(value), "doc")

	def test_a_list_is_joined_and_a_long_text_cut(self):
		facts = self.read({"number": "7", "hint": ["4930", 4980, " 3300 "]}).facts
		self.assertEqual(facts["doc.hint"], "4930, 4980")
		self.assertEqual(facts["doc.repaired"], ("list_as_text.hint", "cut.hint"))
		self.assertEqual(self.read({"number": "7", "hint": "12345678901234"}).facts["doc.hint"], "1234567890")

	def test_only_a_lenient_field_of_a_tolerant_record_is_forgiven(self):
		self.assertEqual(
			self.read({"number": "7", "note": "12345678901234"}), Reading(None, "field_out_of_bounds.note")
		)
		self.assertEqual(self.read({"number": "7", "hint": ["a", True]}), Reading(None, "field_invalid.hint"))
		self.assertEqual(
			self.read({"number": "7", "hint": ["a", "b"]}, tolerant_=False),
			Reading(None, "field_invalid.hint"),
		)

	def test_only_a_text_field_can_be_lenient_and_it_is_part_of_the_form(self):
		for field_type in (FactType.CODE, FactType.NUMBER):
			with self.subTest(field_type=field_type), self.assertRaises(InvalidQuestion):
				Field("hint", field_type, lenient=True)
		with self.assertRaises(InvalidQuestion):
			Field("hint", FactType.TEXT, lenient="yes")
		self.assertTrue(HINTS[1].form()["lenient"])
		self.assertNotIn("lenient", HINTS[2].form())


class TolerantRecordTest(TestCase):
	BASE: ClassVar[dict] = {"number": "7", "seller": {"name": "Quorvex"}, "lines": [{"net": 1}]}

	def test_the_option_is_off_by_default_and_is_part_of_the_question(self):
		self.assertFalse(RECORD.tolerant)
		self.assertTrue(TOLERANT.tolerant)
		self.assertIs(type(TOLERANT.fields), tuple)
		question = classification(kind=QuestionKind.RECORD, allowed=(), fields=TOLERANT.fields, tolerant=True)
		self.assertTrue(question.tolerant)
		self.assertFalse(
			classification(kind=QuestionKind.RECORD, allowed=(), fields=TOLERANT.fields).tolerant
		)
		self.assertFalse(classification(tolerant=True).tolerant)
		self.assertEqual(question.form()["tolerant"], True)
		self.assertNotIn("tolerant", record().form())
		self.assertFalse(record().tolerant)
		self.assertTrue(record(tolerant=True).tolerant)
		self.assertIn("Unknown keys are dropped", question.instructions())
		self.assertNotIn("Unknown keys are dropped", record().instructions())
		with self.assertRaises(InvalidQuestion):
			Record((Field("repairs", FactType.NUMBER),), tolerant=True)
		with self.assertRaises(InvalidQuestion):
			Record((Field("a", FactType.TEXT),), tolerant="yes")
		Record((Field("repairs", FactType.NUMBER),))

	def test_a_closed_field_names_its_values(self):
		self.assertEqual(TOLERANT.fields[1].form()["values"], ["invoice", "credit_note"])
		asked = classification(kind=QuestionKind.RECORD, allowed=(), fields=TOLERANT.fields)
		self.assertIn('one of ["invoice", "credit_note"]', asked.instructions())
		for values in ("invoice", (), ("a", "a"), ("",), (" a",), ("x" * 201,), (1,)):
			with self.subTest(values=values), self.assertRaises(InvalidQuestion):
				Field("kind", FactType.CODE, values=values)
		with self.assertRaises(InvalidQuestion):
			Field("n", FactType.NUMBER, values=("1",))

	def test_a_closed_field_is_strict_where_the_option_is_off(self):
		strict = Record((Field("number", FactType.CODE), Field("kind", FactType.CODE, values=("invoice",))))
		question = classification(kind=QuestionKind.RECORD, allowed=(), fields=strict.fields)
		self.assertTrue(read_answer(question, '{"number": "7", "kind": "invoice"}', "doc").valid)
		for kind in ("Invoice", "other"):
			self.assertEqual(
				read_answer(question, json.dumps({"number": "7", "kind": kind}), "doc"),
				Reading(None, "field_out_of_bounds.kind"),
			)

	def test_a_clean_answer_has_no_repair(self):
		facts = tolerant(self.BASE).facts
		self.assertEqual((facts["doc.repairs"], facts["doc.repaired"]), (Decimal(0), ()))
		self.assertEqual(answer_fact_types(TOLERANT, "doc")["doc.repairs"], FactType.NUMBER)
		self.assertNotIn("doc.repaired", answer_fact_types(TOLERANT, "doc"))
		self.assertNotIn("doc.repairs", answer_fact_types(RECORD, "doc"))
		self.assertNotIn("doc.repairs", read_record(VALID_RECORD).facts)

	def test_an_unknown_key_is_dropped_at_any_level_and_recorded(self):
		value = {
			**self.BASE,
			"colour": "red",
			"seller": {"name": "Quorvex", "fax": "1"},
			"lines": [{"net": 1, "tax": 2}],
		}
		facts = tolerant(value).facts
		self.assertEqual(
			facts["doc.repaired"], ("dropped_key.colour", "dropped_key.seller.fax", "dropped_key.lines.0.tax")
		)
		self.assertEqual(facts["doc.repairs"], Decimal(3))
		self.assertNotIn("doc.seller.fax", facts)

	def test_a_number_given_for_a_text_is_taken_as_its_exact_text(self):
		value = {**self.BASE, "number": 4711, "lines": [{"ref": 12.50, "net": 1}, {"ref": True, "net": 2}]}
		self.assertEqual(tolerant(value), Reading(None, "field_invalid.lines.1.ref"))
		value["lines"] = [{"ref": 12.50, "net": 1}]
		facts = tolerant(value).facts
		self.assertEqual(facts["doc.number"], "4711")
		self.assertEqual(facts["doc.lines"][0]["ref"], "12.5")
		self.assertEqual(facts["doc.repaired"], ("number_as_text.number", "number_as_text.lines.0.ref"))
		strict = read_record({"number": 7, "seller": {"name": "q"}})
		self.assertEqual(strict.problem, "field_invalid.number")

	def test_a_number_field_does_not_take_a_text(self):
		value = {**self.BASE, "lines": [{"net": "1.00"}]}
		self.assertEqual(tolerant(value), Reading(None, "field_invalid.lines.0.net"))

	def test_a_value_outside_a_closed_field_is_empty_and_its_case_is_the_declared_one(self):
		facts = tolerant({**self.BASE, "kind": "Credit_Note"}).facts
		self.assertEqual((facts["doc.kind"], facts["doc.repairs"]), ("credit_note", Decimal(0)))
		facts = tolerant({**self.BASE, "kind": "receipt"}).facts
		self.assertNotIn("doc.kind", facts)
		self.assertEqual(facts["doc.repaired"], ("outside_list.kind",))

	def test_a_placeholder_for_a_value_is_empty_and_text_is_stripped(self):
		value = {**self.BASE, "seller": {"name": "  Quorvex  ", "vat_id": "n/a"}, "number": " 7 "}
		facts = tolerant(value).facts
		self.assertEqual((facts["doc.number"], facts["doc.seller.name"]), ("7", "Quorvex"))
		self.assertNotIn("doc.seller.vat_id", facts)
		self.assertEqual(facts["doc.repaired"], ("placeholder.seller.vat_id",))
		for word in ("none", "unknown", "na", "None"):
			with self.subTest(word=word):
				kept = tolerant({**self.BASE, "seller": {"name": word}}).facts
				self.assertEqual((kept["doc.seller.name"], kept["doc.repairs"]), (word, Decimal(0)))

	def test_a_required_value_that_a_repair_emptied_is_still_missing(self):
		self.assertEqual(tolerant({**self.BASE, "number": "null"}), Reading(None, "field_missing.number"))

	def test_surplus_closing_brackets_after_a_complete_answer_are_dropped_and_recorded(self):
		whole = json.dumps({**self.BASE, "colour": "red"})
		for text in (whole + "}", whole + " }\n", whole + "]}", "```json\n" + whole + "}\n```"):
			with self.subTest(text=text):
				facts = tolerant(text).facts
				self.assertEqual(facts["doc.repaired"], ("surplus_closing", "dropped_key.colour"))
				self.assertEqual(facts["doc.repairs"], Decimal(2))
				self.assertEqual(facts["doc.number"], "7")
		self.assertEqual(tolerant(json.dumps(self.BASE) + "}").facts["doc.repaired"], ("surplus_closing",))

	def test_nothing_else_after_an_answer_is_repaired(self):
		whole = json.dumps(self.BASE)
		for text in (
			whole + "} x",
			whole + "{",
			whole + ",",
			whole + whole,
			"}" + whole,
			whole[:-1],
			'{"number": "7", "number": "8"}}',
			'{"number": NaN}}',
		):
			with self.subTest(text=text[:40]):
				self.assertEqual(tolerant(text), Reading(None, "answer_not_json"))
		self.assertEqual(tolerant("[]}"), Reading(None, "answer_not_an_object"))

	def test_surplus_closing_brackets_hold_an_answer_that_is_not_tolerant(self):
		self.assertEqual(
			tolerant(json.dumps(self.BASE) + "}", tolerant=False), Reading(None, "answer_not_json")
		)
		self.assertEqual(
			read_answer(classification(), '{"answer": "fee"}}', "doc"), Reading(None, "answer_not_json")
		)

	def test_everything_else_stays_strict(self):
		cases = (
			({**self.BASE, "seller": "q"}, "field_invalid.seller"),
			({**self.BASE, "lines": {"net": 1}}, "field_invalid.lines"),
			({**self.BASE, "lines": ["x"]}, "field_invalid.lines.0"),
			({**self.BASE, "lines": [{"net": True}]}, "field_invalid.lines.0.net"),
			({**self.BASE, "lines": [{}]}, "field_missing.lines.0.net"),
			({**self.BASE, "number": "7" * 201}, "field_out_of_bounds.number"),
			({**self.BASE, "number": ["7"]}, "field_invalid.number"),
		)
		for value, problem in cases:
			with self.subTest(problem=problem):
				self.assertEqual(tolerant(value), Reading(None, problem))
