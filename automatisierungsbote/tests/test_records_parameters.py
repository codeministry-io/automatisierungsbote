"""The parameters of a rule as the form edits them: each parameter its action declares as a value for its control,
read back exactly, and everything else kept as JSON beside them, so that nothing a person wrote by hand is lost."""

from decimal import Decimal
from unittest import TestCase

from automatisierungsbote import messages
from automatisierungsbote.core.canonical import canonical_json, freeze
from automatisierungsbote.core.display import Formatter, Found
from automatisierungsbote.core.registry import (
	RESERVED_PARAMETERS,
	RULE_COMPANY,
	Fact,
	FactType,
	LinkFilter,
	Parameter,
	ParameterType,
)
from automatisierungsbote.packs.accounting.actions import PARAMETERS
from automatisierungsbote.packs.accounting.starter import starter_rules
from automatisierungsbote.records.parameters import (
	InvalidParameters,
	ParameterProblem,
	build_parameters,
	editor_values,
	fact_problems,
	link_problems,
	linked_names,
	linked_text,
	parameters_text,
)
from automatisierungsbote.records.values import StoredValueError, parse_object
from automatisierungsbote.tests.test_accounting_starter import FULL

DECLARED = (
	Parameter("max_amount", ParameterType.NUMBER, "Largest Amount"),
	Parameter("phrases", ParameterType.LINES, "Phrases"),
	Parameter("accept_unknown", ParameterType.CHECK, "Accept"),
	Parameter("remark", ParameterType.TEXT, "Remark", placeholders=("amount", "rule_key")),
	Parameter("note", ParameterType.TEXT, "Note"),
)


def problems(values: dict, other: object = "") -> list[ParameterProblem]:
	with TestCase().assertRaises(InvalidParameters) as raised:
		build_parameters(DECLARED, values, other)
	return list(raised.exception.problems)


class EditorValuesTest(TestCase):
	def test_each_declared_parameter_as_the_value_of_its_control_and_the_rest_beside_them(self):
		stored = (
			'{"max_amount": 100.50, "phrases": ["Gebühr", "Entgelt"], "accept_unknown": true,'
			' "remark": "Fee {amount}", "codes": ["A1"], "limit": 2.0}'
		)
		values, other = editor_values(DECLARED, stored)
		self.assertEqual(
			values,
			{
				"max_amount": "100.5",
				"phrases": "Gebühr\nEntgelt",
				"accept_unknown": True,
				"remark": "Fee {amount}",
				"note": "",
			},
		)
		self.assertEqual(other, {"codes": ["A1"], "limit": Decimal("2.0")})

	def test_a_missing_parameter_is_an_empty_control_and_nothing_is_no_parameter(self):
		for stored in (None, "", " ", "{}"):
			with self.subTest(stored=stored):
				self.assertEqual(
					editor_values(DECLARED, stored),
					(
						{"max_amount": "", "phrases": "", "accept_unknown": False, "remark": "", "note": ""},
						{},
					),
				)
		self.assertEqual(editor_values((), '{"a": 1}'), ({}, {"a": 1}))

	def test_a_whole_number_reads_as_it_was_written(self):
		values, other = editor_values(DECLARED, '{"max_amount": 100}')
		self.assertEqual((values["max_amount"], other), ("100", {}))
		self.assertEqual(editor_values(DECLARED, '{"max_amount": -0.5}')[0]["max_amount"], "-0.5")
		self.assertEqual(editor_values(DECLARED, '{"max_amount": 2.00}')[0]["max_amount"], "2.0")

	def test_a_value_that_does_not_fit_its_control_stays_beside_the_controls_unchanged(self):
		"""A control would change it, so it stays where the person sees it as it is."""
		misfits = {
			"max_amount": ("100", True, None, [1]),
			"phrases": ("Gebühr", [1], [" Gebühr"], [""], ["a\nb"], []),
			"accept_unknown": (1, "true", None),
			"remark": (5, " Fee", "", None),
		}
		for key, wrong in misfits.items():
			for value in wrong:
				with self.subTest(key=key, value=value):
					stored = {key: value}
					values, other = editor_values(DECLARED, canonical_json(stored))
					self.assertEqual(other, stored)
					self.assertIn(values[key], ("", False))

	def test_a_check_that_is_off_shows_as_off(self):
		self.assertEqual(
			editor_values(DECLARED, '{"accept_unknown": false}'), (editor_values(DECLARED, "")[0], {})
		)

	def test_parameters_that_are_no_json_object_with_exact_numbers_are_refused(self):
		for stored in ("[]", "{", '{"a": NaN}', '"text"', '{"max_amount": 1e400}'):
			with self.subTest(stored=stored), self.assertRaises(StoredValueError):
				editor_values(DECLARED, stored)


class BuildParametersTest(TestCase):
	def test_the_controls_and_the_other_parameters_become_one_object(self):
		built = build_parameters(
			DECLARED,
			{
				"max_amount": " 100,50 ",
				"phrases": "Gebühr\n\n  Entgelt  \n",
				"accept_unknown": 1,
				"remark": " Fee {amount} of {rule_key} ",
				"note": "",
			},
			'{"codes": ["A1"], "limit": 2.0}',
		)
		self.assertEqual(
			built,
			{
				"max_amount": Decimal("100.50"),
				"phrases": ["Gebühr", "Entgelt"],
				"accept_unknown": True,
				"remark": "Fee {amount} of {rule_key}",
				"codes": ["A1"],
				"limit": Decimal("2.0"),
			},
		)
		self.assertIsInstance(built["max_amount"], Decimal)

	def test_a_number_is_read_exactly_and_one_written_without_a_fraction_is_an_integer(self):
		for typed, expected in (
			("100", 100),
			("100.00", Decimal("100.00")),
			("-3", -3),
			("+7.25", Decimal("7.25")),
			("0,1", Decimal("0.1")),
			(5, 5),
		):
			with self.subTest(typed=typed):
				value = build_parameters(DECLARED, {"max_amount": typed})["max_amount"]
				self.assertEqual(value, expected)
				self.assertIs(type(value), type(expected))

	def test_a_number_that_is_not_exact_or_not_written_plainly_is_refused(self):
		for typed in ("1.000,50", "1e3", "12 EUR", "abc", ".5", "5.", 1.5, True, [1]):
			with self.subTest(typed=typed):
				self.assertEqual(
					problems({"max_amount": typed}),
					[ParameterProblem("max_amount", "number_invalid", str(typed))],
				)

	def test_empty_controls_and_a_check_that_is_off_leave_their_parameter_out(self):
		for empty in (
			{},
			{"max_amount": " ", "phrases": "\n", "accept_unknown": 0, "remark": "  ", "note": None},
		):
			with self.subTest(values=empty):
				self.assertEqual(build_parameters(DECLARED, empty, None), {})
		for off in (False, 0, "0", "", None):
			with self.subTest(off=off):
				self.assertEqual(build_parameters(DECLARED, {"accept_unknown": off}), {})
		for on in (True, 1, "1"):
			with self.subTest(on=on):
				self.assertEqual(build_parameters(DECLARED, {"accept_unknown": on}), {"accept_unknown": True})

	def test_lines_come_as_text_or_as_a_list(self):
		self.assertEqual(
			build_parameters(DECLARED, {"phrases": [" Gebühr ", "", "Entgelt"]}),
			{"phrases": ["Gebühr", "Entgelt"]},
		)
		self.assertEqual(problems({"phrases": 5}), [ParameterProblem("phrases", "lines_invalid", "5")])
		self.assertEqual(
			problems({"phrases": ["a", 1]}), [ParameterProblem("phrases", "lines_invalid", "['a', 1]")]
		)

	def test_a_text_uses_only_its_placeholders_and_no_brace_of_its_own(self):
		self.assertEqual(
			problems({"remark": "Fee {amount} {currency} {}"}),
			[
				ParameterProblem("remark", "placeholder_unknown", "currency"),
				ParameterProblem("remark", "placeholder_unknown", ""),
			],
		)
		for remark in ("Fee {amount", "Fee amount}", "{{amount}}"):
			with self.subTest(remark=remark):
				self.assertEqual(
					problems({"remark": remark}), [ParameterProblem("remark", "brace_invalid", remark)]
				)
		self.assertEqual(build_parameters(DECLARED, {"note": "{anything}"}), {"note": "{anything}"})
		self.assertEqual(problems({"note": 5}), [ParameterProblem("note", "text_invalid", "5")])

	def test_a_check_that_is_neither_on_nor_off_is_refused(self):
		self.assertEqual(
			problems({"accept_unknown": "yes"}), [ParameterProblem("accept_unknown", "check_invalid", "yes")]
		)

	def test_a_control_the_action_does_not_declare_is_refused(self):
		self.assertEqual(problems({"codes": "A1"}), [ParameterProblem("codes", "parameter_unknown", "codes")])

	def test_the_other_parameters_are_a_json_object_with_exact_numbers_and_repeat_no_control(self):
		for other in ("[]", "{", '{"limit": 1.5e400}', '{"$decimal": "1"}', 5):
			with self.subTest(other=other):
				self.assertEqual(problems({}, other), [ParameterProblem("", "other_invalid", "")])
		self.assertEqual(
			problems({"max_amount": "5", "remark": "Fee"}, '{"max_amount": 6, "remark": "", "codes": []}'),
			[
				ParameterProblem("", "other_repeats", "max_amount"),
				ParameterProblem("", "other_repeats", "remark"),
			],
		)
		self.assertEqual(
			build_parameters(DECLARED, {}, {"max_amount": Decimal("6.5")}), {"max_amount": Decimal("6.5")}
		)
		self.assertEqual(problems({}, {"limit": 1.5}), [ParameterProblem("", "other_invalid", "")])

	def test_every_problem_is_named_at_once(self):
		self.assertEqual(
			[problem.code for problem in problems({"max_amount": "x", "remark": "{x}"}, "[")],
			["number_invalid", "placeholder_unknown", "other_invalid"],
		)


class ParametersTextTest(TestCase):
	def test_the_parameters_are_written_with_sorted_keys_two_spaces_and_exact_numbers(self):
		text = parameters_text(
			{"remark": "Gebühr {amount}", "max_amount": Decimal("100.50"), "codes": ["A1"]}
		)
		self.assertEqual(
			text,
			'{\n  "codes": [\n    "A1"\n  ],\n  "max_amount": 100.5,\n  "remark": "Gebühr {amount}"\n}',
		)
		self.assertEqual(parameters_text({}), "")

	def test_what_the_form_writes_reads_back_as_the_same_parameters(self):
		values = {"max_amount": "0,10", "phrases": "Zinsen", "accept_unknown": 1, "remark": "{amount}"}
		built = build_parameters(DECLARED, values, '{"limit": 2.0, "count": 3}')
		self.assertEqual(canonical_json(parse_object(parameters_text(built))), canonical_json(built))
		again, other = editor_values(DECLARED, parameters_text(built))
		self.assertEqual(build_parameters(DECLARED, again, other), built)

	def test_each_starter_rule_goes_through_the_form_unchanged(self):
		"""Opening the parameters of a starter rule in the form and applying them changes neither them nor the hash."""
		rules, _missing = starter_rules(FULL, "ext")
		for rule in rules:
			with self.subTest(case=rule.case):
				declared = PARAMETERS[rule.action]
				stored = canonical_json(rule.parameters)
				values, other = editor_values(declared, stored)
				self.assertLessEqual(set(other), RESERVED_PARAMETERS)
				built = build_parameters(declared, values, other)
				self.assertEqual(canonical_json(built), canonical_json(parse_object(stored)))


COMPANY = "Example GmbH"
ACCOUNT = Parameter(
	"account",
	ParameterType.LINK,
	"Account",
	document_type="Account",
	filters=(
		LinkFilter("company", "=", RULE_COMPANY, "accounts of the company of the rule"),
		LinkFilter("is_group", "=", 0, "accounts that are no group"),
		LinkFilter("account_type", "not in", ("Bank", "Cash"), "accounts that are no bank and no cash"),
	),
)
SUPPLIERS = Parameter("suppliers", ParameterType.LINKS, "Suppliers", document_type="Supplier")
LINKED = (ACCOUNT, SUPPLIERS, Parameter("note", ParameterType.TEXT, "Note"))
DOCUMENTS = {
	("Account", "4900 - Fees - EXG"): {
		"company": COMPANY,
		"is_group": 0,
		"account_type": None,
		"disabled": 0,
	},
	("Account", "1200 - Bank - EXG"): {
		"company": COMPANY,
		"is_group": 0,
		"account_type": "Bank",
		"disabled": 0,
	},
	("Account", "4000 - Expenses - EXG"): {
		"company": COMPANY,
		"is_group": 1,
		"account_type": "",
		"disabled": 0,
	},
	("Account", "4900 - Fees - OTH"): {
		"company": "Other GmbH",
		"is_group": 0,
		"account_type": None,
		"disabled": 0,
	},
	("Account", "4910 - Old fees - EXG"): {
		"company": COMPANY,
		"is_group": 0,
		"account_type": None,
		"disabled": 1,
	},
	("Account", "4920 - Fees - EXG"): {"disabled": 0},
	("Supplier", "Example Supplies Ltd"): {"disabled": 0},
	("Supplier", "Example Paper Ltd"): {},
	("Supplier", "Example Closed Ltd"): {"disabled": 1},
}


def lookup(asked: list):
	def find(doctype: str, name: str, fields: tuple[str, ...]):
		asked.append((doctype, name, fields))
		row = DOCUMENTS.get((doctype, name))
		return None if row is None else {field: row[field] for field in fields if field in row}

	return find


def link_problems_of(parameters: dict, company: str | None = COMPANY) -> list[ParameterProblem]:
	return list(link_problems(LINKED, parameters, company, lookup([])))


class LinkEditorTest(TestCase):
	def test_a_link_shows_its_name_and_links_their_list_and_both_are_stored_as_they_are(self):
		stored = (
			'{"account": "4900 - Fees - EXG", "suppliers": ["Example Supplies Ltd", "Example Paper Ltd"]}'
		)
		values, other = editor_values(LINKED, stored)
		self.assertEqual(
			values,
			{
				"account": "4900 - Fees - EXG",
				"suppliers": ["Example Supplies Ltd", "Example Paper Ltd"],
				"note": "",
			},
		)
		self.assertEqual(other, {})
		self.assertEqual(build_parameters(LINKED, values, other), parse_object(stored))
		self.assertEqual(
			canonical_json(build_parameters(LINKED, values, other)), canonical_json(parse_object(stored))
		)
		self.assertEqual(editor_values(LINKED, "")[0], {"account": "", "suppliers": [], "note": ""})

	def test_a_stored_value_that_is_no_name_or_list_of_names_stays_beside_the_controls(self):
		misfits = {
			"account": (5, " 4900 - Fees - EXG", "", ["4900 - Fees - EXG"], "a\nb"),
			"suppliers": ("Example Supplies Ltd", [], [5], [" A"], ["A", "A"], [""]),
		}
		for key, wrong in misfits.items():
			for value in wrong:
				with self.subTest(key=key, value=value):
					values, other = editor_values(LINKED, canonical_json({key: value}))
					self.assertEqual(other, {key: value})
					self.assertIn(values[key], ("", []))

	def test_the_controls_give_a_name_and_a_list_of_distinct_names(self):
		self.assertEqual(
			build_parameters(
				LINKED,
				{
					"account": " 4900 - Fees - EXG ",
					"suppliers": ["Example Supplies Ltd", " Example Paper Ltd ", "", "Example Supplies Ltd"],
				},
			),
			{"account": "4900 - Fees - EXG", "suppliers": ["Example Supplies Ltd", "Example Paper Ltd"]},
		)
		self.assertEqual(
			build_parameters(LINKED, {"suppliers": "Example Supplies Ltd\nExample Paper Ltd\n"}),
			{"suppliers": ["Example Supplies Ltd", "Example Paper Ltd"]},
		)
		self.assertEqual(build_parameters(LINKED, {"account": "", "suppliers": [], "note": None}), {})
		self.assertEqual(build_parameters(LINKED, {"account": None, "suppliers": None}), {})

	def test_a_control_that_gives_no_name_or_no_list_of_names_is_refused(self):
		for values, expected in (
			({"account": 5}, [ParameterProblem("account", "link_invalid", "5")]),
			({"account": "a\nb"}, [ParameterProblem("account", "link_invalid", "a\nb")]),
			({"account": ["A"]}, [ParameterProblem("account", "link_invalid", "['A']")]),
			({"suppliers": 5}, [ParameterProblem("suppliers", "links_invalid", "5")]),
			({"suppliers": ["A", 5]}, [ParameterProblem("suppliers", "links_invalid", "['A', 5]")]),
			({"suppliers": ["a\nb"]}, [ParameterProblem("suppliers", "links_invalid", "['a\\nb']")]),
		):
			with self.subTest(values=values), self.assertRaises(InvalidParameters) as raised:
				build_parameters(LINKED, values)
			self.assertEqual(list(raised.exception.problems), expected)

	def test_the_names_a_stored_value_holds(self):
		self.assertEqual(linked_names(ACCOUNT, "4900 - Fees - EXG"), ("4900 - Fees - EXG",))
		self.assertEqual(linked_names(SUPPLIERS, ["A", "B"]), ("A", "B"))
		self.assertEqual(linked_names(SUPPLIERS, ("A", "B")), ("A", "B"))
		for parameter, value in ((ACCOUNT, ""), (ACCOUNT, None), (SUPPLIERS, ["A", "A"]), (SUPPLIERS, "A")):
			with self.subTest(value=value):
				self.assertIsNone(linked_names(parameter, value))
		self.assertIsNone(linked_names(LINKED[2], "Note"))


class LinkProblemsTest(TestCase):
	def test_documents_that_exist_are_enabled_and_meet_the_filters_have_no_problem(self):
		asked: list = []
		parameters = freeze(
			{
				"account": "4900 - Fees - EXG",
				"suppliers": ["Example Supplies Ltd", "Example Paper Ltd"],
				"note": "x",
				"other": 1,
			}
		)
		self.assertEqual(link_problems(LINKED, parameters, COMPANY, lookup(asked)), ())
		self.assertEqual(
			asked,
			[
				("Account", "4900 - Fees - EXG", ("disabled", "company", "is_group", "account_type")),
				("Supplier", "Example Supplies Ltd", ("disabled",)),
				("Supplier", "Example Paper Ltd", ("disabled",)),
			],
		)

	def test_a_parameter_that_is_not_set_is_not_looked_up(self):
		asked: list = []
		self.assertEqual(link_problems(LINKED, {}, COMPANY, lookup(asked)), ())
		self.assertEqual(asked, [])

	def test_a_document_that_does_not_exist_or_is_disabled(self):
		self.assertEqual(
			link_problems_of(
				{"account": "4999 - Gone - EXG", "suppliers": ["Example Closed Ltd", "Nobody Ltd"]}
			),
			[
				ParameterProblem("account", "link_missing", "4999 - Gone - EXG"),
				ParameterProblem("suppliers", "link_disabled", "Example Closed Ltd"),
				ParameterProblem("suppliers", "link_missing", "Nobody Ltd"),
			],
		)
		self.assertEqual(
			link_problems_of({"account": "4910 - Old fees - EXG"}),
			[ParameterProblem("account", "link_disabled", "4910 - Old fees - EXG")],
		)

	def test_a_document_that_does_not_meet_a_filter_names_what_the_parameter_takes(self):
		cases = {
			"1200 - Bank - EXG": ["accounts that are no bank and no cash"],
			"4000 - Expenses - EXG": ["accounts that are no group"],
			"4900 - Fees - OTH": ["accounts of the company of the rule"],
			"4920 - Fees - EXG": [
				"accounts of the company of the rule",
				"accounts that are no group",
				"accounts that are no bank and no cash",
			],
		}
		for name, requirements in cases.items():
			with self.subTest(name=name):
				self.assertEqual(
					link_problems_of({"account": name}),
					[
						ParameterProblem("account", "link_unfit", name, requirement)
						for requirement in requirements
					],
				)

	def test_without_the_company_of_the_rule_no_document_meets_a_filter_on_it(self):
		self.assertEqual(
			link_problems_of({"account": "4900 - Fees - EXG"}, None),
			[
				ParameterProblem(
					"account", "link_unfit", "4900 - Fees - EXG", "accounts of the company of the rule"
				)
			],
		)

	def test_a_stored_value_that_is_no_name_or_list_of_names(self):
		self.assertEqual(
			link_problems_of({"account": 5, "suppliers": ["A", "A"]}),
			[
				ParameterProblem("account", "link_invalid", "5"),
				ParameterProblem("suppliers", "links_invalid", "['A', 'A']"),
			],
		)


class LinkTextTest(TestCase):
	def test_each_document_reads_with_its_title_where_the_site_finds_one(self):
		titles = {"SUP-0001": "Example Supplies Ltd"}

		def find(reference):
			return Found("Supplier", reference.value, reference.value, titles.get(reference.value))

		formatter = Formatter(find=find)
		self.assertEqual(
			linked_text(SUPPLIERS, ["SUP-0001", "SUP-0002"], formatter),
			"Example Supplies Ltd (SUP-0001); SUP-0002",
		)
		self.assertEqual(linked_text(ACCOUNT, "4900 - Fees - EXG", Formatter()), "4900 - Fees - EXG")
		self.assertEqual(linked_text(ACCOUNT, "", formatter), "")
		self.assertEqual(linked_text(SUPPLIERS, [], formatter), "")


FACTUAL = (
	Parameter("file_fact", ParameterType.TEXT, "Fact of the file", fact_document_type="File"),
	Parameter("fields", ParameterType.TEXT, "Form fields", trigger_facts=True),
	Parameter("note", ParameterType.TEXT, "Note"),
)
TRIGGER_FACTS = (
	Fact("statement_file", FactType.TEXT, "Statement file", document_type="File"),
	Fact("statement_date", FactType.DATE, "Statement date"),
	Fact("account", FactType.TEXT, "Account", document_type="Bank Account"),
)


class FactParametersTest(TestCase):
	"""A text that names a fact or uses facts as placeholders, checked against the facts of the trigger of the rule when
	the rule is saved; the form checks only what it can without the trigger."""

	def test_the_form_reads_them_with_their_braces_and_one_line_for_a_fact(self):
		self.assertEqual(
			build_parameters(
				FACTUAL, {"file_fact": " statement_file ", "fields": "title: {statement_date}\n tag: {x}"}
			),
			{"file_fact": "statement_file", "fields": "title: {statement_date}\n tag: {x}"},
		)
		with self.assertRaises(InvalidParameters) as raised:
			build_parameters(
				FACTUAL, {"file_fact": "statement_file\naccount", "fields": "title: {statement_date"}
			)
		self.assertEqual(
			raised.exception.problems,
			(
				ParameterProblem("file_fact", "text_invalid", "statement_file\naccount"),
				ParameterProblem("fields", "brace_invalid", "title: {statement_date"),
			),
		)

	def test_the_facts_fit_those_of_the_trigger(self):
		parameters = {
			"file_fact": "statement_file",
			"fields": "title: {statement_date}",
			"note": "{anything}",
		}
		self.assertEqual(fact_problems(FACTUAL, parameters, TRIGGER_FACTS), ())
		self.assertEqual(fact_problems(FACTUAL, {}, TRIGGER_FACTS), ())

	def test_a_fact_the_trigger_lacks_or_declares_with_another_document_type(self):
		self.assertEqual(
			fact_problems(
				FACTUAL,
				{
					"file_fact": "account",
					"fields": "title: {statement_day} {statement_date} {} {statement_day}",
				},
				TRIGGER_FACTS,
			),
			(
				ParameterProblem("file_fact", "fact_not_of_type", "account", "File"),
				ParameterProblem("fields", "placeholder_not_a_fact", "statement_day"),
				ParameterProblem("fields", "placeholder_not_a_fact", ""),
			),
		)
		self.assertEqual(
			fact_problems(FACTUAL, {"file_fact": "statement_day"}, TRIGGER_FACTS),
			(ParameterProblem("file_fact", "fact_unknown", "statement_day"),),
		)

	def test_a_value_that_is_no_text_or_has_a_brace_of_its_own(self):
		self.assertEqual(
			fact_problems(FACTUAL, {"file_fact": 5, "fields": "a: {statement_date"}, TRIGGER_FACTS),
			(
				ParameterProblem("file_fact", "text_invalid", "5"),
				ParameterProblem("fields", "brace_invalid", "a: {statement_date"),
			),
		)
		self.assertEqual(
			fact_problems(FACTUAL, {"fields": ["a"]}, TRIGGER_FACTS),
			(ParameterProblem("fields", "text_invalid", "['a']"),),
		)

	def test_a_fact_that_would_hide_a_document_cannot_be_a_condition(self):
		kept = (Parameter("file_fact", "text", "File", fact_document_type="File", untested=True),)
		given = {"file_fact": "statement_file"}
		self.assertEqual(
			fact_problems(kept, given, TRIGGER_FACTS, {"statement_file"}),
			(ParameterProblem("file_fact", "fact_tested", "statement_file"),),
		)
		for name in ("kind", "digest", "problem"):
			with self.subTest(name=name):
				self.assertEqual(
					fact_problems(kept, given, TRIGGER_FACTS, {f"statement_file_{name}"}),
					(ParameterProblem("file_fact", "fact_tested", f"statement_file_{name}"),),
				)
		self.assertEqual(
			fact_problems(kept, given, TRIGGER_FACTS, {"statement_day", "statement_file_name"}), ()
		)
		self.assertEqual(fact_problems(FACTUAL, given, TRIGGER_FACTS, {"statement_file"}), ())

	def test_every_problem_has_a_message(self):
		for code in ("placeholder_not_a_fact", "fact_unknown", "fact_not_of_type", "fact_tested"):
			with self.subTest(code=code):
				self.assertIn(code, messages.PARAMETER_PROBLEMS)
