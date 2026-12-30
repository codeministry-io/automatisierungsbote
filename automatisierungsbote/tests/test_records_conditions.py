"""The rows of the condition table of a rule as the core's conditions: grouped by their group number, each value read
as text in the type of its fact, and every problem named by row with a code the desk translates."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.conditions import OPERATORS as ALLOWED
from automatisierungsbote.core.conditions import Conditions, Group, Operator, Row
from automatisierungsbote.core.pattern import read_refusal
from automatisierungsbote.core.registry import FactType
from automatisierungsbote.records.conditions import (
	OPERATORS,
	SHAPES,
	ConditionRow,
	InvalidRows,
	RowProblem,
	chosen_value,
	condition_values,
	offered,
	parse_value,
	to_conditions,
)

FACT_TYPES = {
	"amount": FactType.NUMBER,
	"booked_on": FactType.DATE,
	"description": FactType.TEXT,
	"iban": FactType.CODE,
	"outgoing": FactType.BOOLEAN,
}


def row(fact="amount", operator="equals", value="1", second_value=None, group=1) -> ConditionRow:
	return ConditionRow(group=group, fact=fact, operator=operator, value=value, second_value=second_value)


def problems(*rows: ConditionRow) -> tuple[RowProblem, ...]:
	with TestCase().assertRaises(InvalidRows) as raised:
		to_conditions(rows, FACT_TYPES)
	return raised.exception.problems


class OperatorsTest(TestCase):
	def test_every_operator_of_the_core_has_one_option_in_words(self):
		self.assertEqual(set(OPERATORS), set(Operator))
		self.assertEqual(len(set(OPERATORS.values())), len(Operator))
		self.assertEqual(OPERATORS[Operator.STARTS_WITH], "starts with")
		self.assertEqual(OPERATORS[Operator.IS_NOT_SET], "is not set")
		self.assertEqual(OPERATORS[Operator.NOT_EQUALS], "is not")
		self.assertEqual(OPERATORS[Operator.NOT_IN], "is not one of")

	def test_is_not_takes_one_value_of_the_type_of_its_fact(self):
		self.assertEqual(
			to_conditions([row("amount", "is not", "12,50")], FACT_TYPES),
			Conditions((Group((Row("amount", Operator.NOT_EQUALS, Decimal("12.50")),)),)),
		)
		self.assertEqual(SHAPES["is not"], "one")
		self.assertEqual(
			[problem.code for problem in problems(row("outgoing", "is not", "yes"))],
			["operator_not_for_type"],
		)

	def test_the_values_each_comparison_takes_so_that_a_form_shows_the_controls_it_needs(self):
		"""None for a test of presence, one value per line for is one of, a lowest and a highest for between, and one
		value for every other comparison."""
		self.assertEqual(set(SHAPES), set(OPERATORS.values()))
		self.assertEqual(
			{
				option: SHAPES[option]
				for option in (
					"is set",
					"is not set",
					"is one of",
					"is not one of",
					"between",
					"equals",
					"is not",
				)
			},
			{
				"is set": "none",
				"is not set": "none",
				"is one of": "lines",
				"is not one of": "lines",
				"between": "range",
				"equals": "one",
				"is not": "one",
			},
		)
		self.assertEqual(
			{SHAPES[OPERATORS[operator]] for operator in Operator}, {"none", "lines", "range", "one"}
		)


class OfferedTest(TestCase):
	"""The comparisons the form offers for a fact follow its kind: a fact with a closed set of values or one that
	names a document is equal to a value, not equal to it, one of several, set or not set; a text is compared as a
	text; a number and a date in their order. What the core allows besides stays allowed for a stored condition."""

	def test_the_comparisons_offered_for_each_kind_of_fact(self):
		chosen = ("equals", "is not", "is one of", "is not one of", "is set", "is not set")
		self.assertEqual(offered(FactType.CODE, chosen=True), chosen)
		self.assertEqual(offered(FactType.TEXT, chosen=True), chosen)
		self.assertEqual(
			offered(FactType.TEXT),
			(
				"equals",
				"is not",
				"is one of",
				"is not one of",
				"starts with",
				"ends with",
				"contains",
				"matches pattern",
				"is set",
				"is not set",
			),
		)
		self.assertEqual(offered(FactType.CODE), offered(FactType.TEXT))
		ordered = (
			"equals",
			"is not",
			"is one of",
			"is not one of",
			"between",
			"greater than",
			"less than",
			"is set",
			"is not set",
		)
		self.assertEqual(offered(FactType.NUMBER), ordered)
		self.assertEqual(offered(FactType.DATE), ordered)
		self.assertEqual(offered(FactType.BOOLEAN), ("equals", "is set", "is not set"))

	def test_everything_offered_is_allowed_for_the_type(self):
		for fact_type in FactType:
			for chosen in (False, True):
				with self.subTest(fact_type=fact_type, chosen=chosen):
					allowed = {OPERATORS[operator] for operator in ALLOWED[fact_type]}
					self.assertLessEqual(set(offered(fact_type, chosen=chosen)), allowed)


class GroupsTest(TestCase):
	def test_rows_are_grouped_by_their_number_in_order_of_the_number(self):
		conditions = to_conditions(
			[
				row("amount", "less than", "50", group=2),
				row("iban", "equals", "DE00 1234", group=1),
				row("description", "contains", "Gebühr", group=2),
			],
			FACT_TYPES,
		)
		self.assertEqual(
			conditions,
			Conditions(
				(
					Group((Row("iban", Operator.EQUALS, "DE00 1234"),)),
					Group(
						(
							Row("amount", Operator.LESS_THAN, Decimal("50")),
							Row("description", Operator.CONTAINS, "Gebühr"),
						)
					),
				)
			),
		)

	def test_no_rows_are_conditions_without_groups(self):
		self.assertEqual(to_conditions([], FACT_TYPES), Conditions(()))

	def test_a_group_is_a_whole_number_from_1(self):
		for group in (0, -1, None, True, "1"):
			with self.subTest(group=group):
				self.assertEqual(problems(row(group=group)), (RowProblem(1, "group_invalid"),))


class FactsAndOperatorsTest(TestCase):
	def test_a_fact_the_trigger_does_not_declare_is_refused(self):
		self.assertEqual(
			problems(row(), row(fact="counterparty")), (RowProblem(2, "fact_unknown", "counterparty"),)
		)

	def test_an_operator_must_be_one_of_the_options(self):
		self.assertEqual(
			problems(row(operator="starts_with")), (RowProblem(1, "operator_unknown", "starts_with"),)
		)

	def test_an_operator_must_fit_the_type_of_the_fact(self):
		self.assertEqual(
			problems(row(fact="outgoing", operator="contains", value="x")),
			(RowProblem(1, "operator_not_for_type", "contains"),),
		)


class ValuesTest(TestCase):
	def test_each_type_reads_its_value_from_text(self):
		cases = {
			(FactType.NUMBER, "12.50"): Decimal("12.50"),
			(FactType.NUMBER, "-3,5"): Decimal("-3.5"),
			(FactType.NUMBER, " 7 "): Decimal("7"),
			(FactType.DATE, "2026-11-29"): date(2026, 11, 29),
			(FactType.TEXT, "Gebühr"): "Gebühr",
			(FactType.CODE, "DE00 1234"): "DE00 1234",
		}
		for (fact_type, text), expected in cases.items():
			with self.subTest(text=text):
				value = parse_value(fact_type, text)
				self.assertEqual(value, expected)
				self.assertIs(type(value), type(expected))
		for text, expected in (("yes", True), ("Ja", True), ("1", True), ("true", True), ("no", False)):
			with self.subTest(text=text):
				self.assertIs(parse_value(FactType.BOOLEAN, text), expected)
		for text in ("nein", "0", "False"):
			with self.subTest(text=text):
				self.assertIs(parse_value(FactType.BOOLEAN, text), False)

	def test_a_value_that_does_not_fit_its_type_is_refused(self):
		for fact_type, text in (
			(FactType.NUMBER, "1.000,50"),
			(FactType.NUMBER, "12e3"),
			(FactType.NUMBER, "NaN"),
			(FactType.NUMBER, ""),
			(FactType.DATE, "29.11.2026"),
			(FactType.DATE, "20261129"),
			(FactType.DATE, "2026-02-30"),
			(FactType.BOOLEAN, "maybe"),
			(FactType.TEXT, "   "),
		):
			with self.subTest(text=text), self.assertRaises(ValueError):
				parse_value(fact_type, text)

	def test_a_row_names_the_value_that_does_not_fit(self):
		self.assertEqual(
			problems(row(value="12e3"), row(fact="booked_on", value="29.11.2026")),
			(RowProblem(1, "value_invalid", "12e3"), RowProblem(2, "value_invalid", "29.11.2026")),
		)

	def test_a_value_is_needed_unless_the_operator_tests_presence(self):
		self.assertEqual(problems(row(value=" ")), (RowProblem(1, "value_missing"),))
		self.assertEqual(
			to_conditions(
				[row(operator="is set", value=None), row(operator="is not set", value="")], FACT_TYPES
			),
			Conditions((Group((Row("amount", Operator.IS_SET), Row("amount", Operator.IS_NOT_SET))),)),
		)
		self.assertEqual(problems(row(operator="is set", value="1")), (RowProblem(1, "value_not_allowed"),))
		self.assertEqual(
			problems(row(operator="is set", value=None, second_value="1")),
			(RowProblem(1, "second_value_not_allowed"),),
		)

	def test_a_second_value_belongs_to_between_only(self):
		self.assertEqual(problems(row(second_value="2")), (RowProblem(1, "second_value_not_allowed"),))
		self.assertEqual(
			problems(row(operator="between", value="1")), (RowProblem(1, "second_value_missing"),)
		)

	def test_between_takes_the_lowest_and_the_highest_value(self):
		conditions = to_conditions(
			[row(operator="between", value="2026-01-01", second_value="2026-12-31", fact="booked_on")],
			FACT_TYPES,
		)
		self.assertEqual(
			conditions.groups[0].rows[0],
			Row("booked_on", Operator.BETWEEN, (date(2026, 1, 1), date(2026, 12, 31))),
		)
		self.assertEqual(
			problems(row(operator="between", value="10", second_value="2")), (RowProblem(1, "between_order"),)
		)
		self.assertEqual(
			problems(row(operator="between", value="1", second_value="x")),
			(RowProblem(1, "value_invalid", "x"),),
		)

	def test_in_takes_one_value_per_line(self):
		conditions = to_conditions(
			[row(fact="iban", operator="is one of", value="DE01\n\n DE02 \n")], FACT_TYPES
		)
		self.assertEqual(conditions.groups[0].rows[0], Row("iban", Operator.IN, ("DE01", "DE02")))
		self.assertEqual(
			problems(row(operator="is one of", value="1\nzwei")), (RowProblem(1, "value_invalid", "zwei"),)
		)

	def test_is_not_one_of_takes_one_value_per_line_and_is_not_one_value(self):
		conditions = to_conditions(
			[
				row(fact="iban", operator="is not one of", value="DE01\n\n DE02 \n"),
				row(fact="amount", operator="is not", value="12,50"),
			],
			FACT_TYPES,
		)
		self.assertEqual(
			conditions.groups[0].rows,
			(
				Row("iban", Operator.NOT_IN, ("DE01", "DE02")),
				Row("amount", Operator.NOT_EQUALS, Decimal("12.50")),
			),
		)
		self.assertEqual(
			problems(row(operator="is not one of", value="1\nzwei")),
			(RowProblem(1, "value_invalid", "zwei"),),
		)
		self.assertEqual(
			problems(row(fact="outgoing", operator="is not", value="yes")),
			(RowProblem(1, "operator_not_for_type", "is not"),),
		)

	def test_a_pattern_is_checked_as_the_core_checks_it(self):
		self.assertEqual(
			to_conditions([row("description", "matches pattern", "^RE-\\d+")], FACT_TYPES).groups[0].rows[0],
			Row("description", Operator.REGEX, "^RE-\\d+"),
		)
		(problem,) = problems(row("description", "equals", "x"), row("description", "matches pattern", "(a)"))
		self.assertEqual((problem.row, problem.code), (2, "pattern_invalid"))
		self.assertEqual(read_refusal(problem.detail), ("pattern_group", {}))

	def test_every_problem_of_every_row_is_named(self):
		self.assertEqual(
			[(problem.row, problem.code) for problem in problems(row(fact="x"), row(value=""), row(group=0))],
			[(1, "fact_unknown"), (2, "value_missing"), (3, "group_invalid")],
		)


class ChosenValueTest(TestCase):
	"""What "Choose from the rows" writes into the value of a condition: one value for a comparison that takes one,
	one value per line for is one of, with the lines the person keeps in their place and spelling."""

	def test_the_values_a_condition_holds_for_a_comparison_that_takes_one_or_one_per_line(self):
		self.assertEqual(condition_values("equals", " DE01 "), ["DE01"])
		self.assertEqual(condition_values("is one of", "DE01\n\n de02 \nDE01"), ["DE01", "de02"])
		self.assertEqual(condition_values("equals", None), [])
		self.assertEqual(condition_values("equals", "  "), [])
		for option in ("between", "is set", "no such comparison"):
			with self.subTest(option=option):
				self.assertEqual(condition_values(option, "DE01"), [])

	def test_a_comparison_that_takes_one_value_takes_the_one_chosen(self):
		self.assertEqual(chosen_value("equals", "DE01", ["DE02"]), "DE02")
		self.assertEqual(chosen_value("starts with", None, ["de01"]), "de01")
		self.assertIsNone(chosen_value("equals", "DE01", []))
		self.assertIsNone(chosen_value("equals", "DE01", ["DE01", "DE02"]))

	def test_is_one_of_keeps_the_lines_still_chosen_as_typed_and_adds_the_others(self):
		self.assertEqual(
			chosen_value("is one of", "de02\nDE01\nT0006", ["DE01", "DE03", "DE02", "DE03"]),
			"de02\nDE01\nDE03",
		)
		self.assertIsNone(chosen_value("is one of", "DE01", []))

	def test_is_not_one_of_is_chosen_as_is_one_of_and_is_not_as_equals(self):
		self.assertEqual(condition_values("is not one of", "DE01\n de02 "), ["DE01", "de02"])
		self.assertEqual(chosen_value("is not one of", "de02\nT0006", ["DE01", "DE02"]), "de02\nDE01")
		self.assertEqual(condition_values("is not", " DE01 "), ["DE01"])
		self.assertEqual(chosen_value("is not", "DE01", ["DE02"]), "DE02")
		self.assertIsNone(chosen_value("is not", None, ["DE01", "DE02"]))

	def test_no_value_for_a_comparison_that_takes_none_or_a_range(self):
		for option in ("between", "is set", "is not set", "no such comparison"):
			with self.subTest(option=option):
				self.assertIsNone(chosen_value(option, None, ["DE01"]))
