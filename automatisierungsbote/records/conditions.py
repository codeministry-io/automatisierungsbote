"""The condition table of a rule (Automation Rule Condition) as the core's conditions.

Each row has a group number, a fact, an operator in words, a value and a second value, all as the desk holds them:
the value is text and is read in the type of its fact. The rows of a group are joined by AND, the groups by OR, in
the order of their numbers. What does not fit is named by the position of its row and a code that the desk
translates; nothing is guessed.

- number: digits with an optional sign and one decimal separator, a point or a comma, such as `12.50` or `-3,5`;
  no thousands separators and no exponent.
- date: `YYYY-MM-DD`.
- boolean: yes, true, 1 or ja for true; no, false, 0 or nein for false.
- text and code: the text as written; the core compares it without regard to case.
- `in` and `not in` take one value per line, `between` the lowest value as the value and the highest as the second value, and
  `is set` and `is not set` take none.

A value chosen from the rows (`core.observed`) is written as a person would type it: `chosen_value`."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.conditions import OPERATORS as ALLOWED
from automatisierungsbote.core.conditions import Conditions, Group, Operator, Row
from automatisierungsbote.core.pattern import PatternError, compile_pattern, refusal_detail
from automatisierungsbote.core.registry import FactType

OPERATORS: Mapping[Operator, str] = {
	Operator.EQUALS: "equals",
	Operator.NOT_EQUALS: "is not",
	Operator.IN: "is one of",
	Operator.NOT_IN: "is not one of",
	Operator.STARTS_WITH: "starts with",
	Operator.ENDS_WITH: "ends with",
	Operator.CONTAINS: "contains",
	Operator.REGEX: "matches pattern",
	Operator.BETWEEN: "between",
	Operator.GREATER_THAN: "greater than",
	Operator.LESS_THAN: "less than",
	Operator.IS_SET: "is set",
	Operator.IS_NOT_SET: "is not set",
}
"""The option of each operator in the condition table."""

_BY_OPTION = {option: operator for operator, option in OPERATORS.items()}
_PRESENCE = frozenset({Operator.IS_SET, Operator.IS_NOT_SET})
_LISTS = frozenset({Operator.IN, Operator.NOT_IN})
SHAPES: Mapping[str, str] = {
	option: "none"
	if operator in _PRESENCE
	else "lines"
	if operator in _LISTS
	else "range"
	if operator == Operator.BETWEEN
	else "one"
	for operator, option in OPERATORS.items()
}
"""The values each option takes, so that the form of a condition shows the controls it needs: none, one value per
line, a lowest and a highest value, or one value."""

_CHOSEN = (
	Operator.EQUALS,
	Operator.NOT_EQUALS,
	Operator.IN,
	Operator.NOT_IN,
	Operator.IS_SET,
	Operator.IS_NOT_SET,
)
_OFFERED: Mapping[FactType, tuple[Operator, ...]] = {
	FactType.TEXT: (
		Operator.EQUALS,
		Operator.NOT_EQUALS,
		Operator.IN,
		Operator.NOT_IN,
		Operator.STARTS_WITH,
		Operator.ENDS_WITH,
		Operator.CONTAINS,
		Operator.REGEX,
		Operator.IS_SET,
		Operator.IS_NOT_SET,
	),
	FactType.NUMBER: (
		Operator.EQUALS,
		Operator.NOT_EQUALS,
		Operator.IN,
		Operator.NOT_IN,
		Operator.BETWEEN,
		Operator.GREATER_THAN,
		Operator.LESS_THAN,
		Operator.IS_SET,
		Operator.IS_NOT_SET,
	),
	FactType.BOOLEAN: (Operator.EQUALS, Operator.IS_SET, Operator.IS_NOT_SET),
}


def offered(fact_type: FactType, *, chosen: bool = False) -> tuple[str, ...]:
	"""The options the form offers for a fact, in the order it shows them: for a fact with a closed set of values or
	one that names a document (`chosen`) equality, one of several, the opposites of both, and presence; for a text the text
	comparisons; for a number or a date the ordered ones. The core allows a few more, which a stored condition may
	use and which then stay as they are."""
	kind = FactType(fact_type)
	if kind is FactType.BOOLEAN:
		found = _OFFERED[FactType.BOOLEAN]
	elif chosen:
		found = _CHOSEN
	else:
		found = _OFFERED[FactType.NUMBER if kind in (FactType.NUMBER, FactType.DATE) else FactType.TEXT]
	return tuple(OPERATORS[operator] for operator in found)


_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_TRUE = frozenset({"yes", "true", "1", "ja"})
_FALSE = frozenset({"no", "false", "0", "nein"})


@dataclass(frozen=True)
class ConditionRow:
	group: object
	fact: object
	operator: object
	value: str | None = None
	second_value: str | None = None


@dataclass(frozen=True)
class RowProblem:
	"""What is wrong with the row at a position from 1, as a code and what it is about."""

	row: int
	code: str
	detail: str = ""


class InvalidRows(ValueError):
	def __init__(self, problems: tuple[RowProblem, ...]) -> None:
		super().__init__("; ".join(f"row {problem.row}: {problem.code}" for problem in problems))
		self.problems = problems


def parse_value(fact_type: FactType, text: str) -> object:
	"""The value of a text in the type of a fact; raises ValueError when it does not fit."""
	stripped = text.strip()
	if fact_type == FactType.NUMBER:
		if not _NUMBER.fullmatch(stripped):
			raise ValueError(text)
		return Decimal(stripped.replace(",", "."))
	if fact_type == FactType.DATE:
		if not _DATE.fullmatch(stripped):
			raise ValueError(text)
		return date.fromisoformat(stripped)
	if fact_type == FactType.BOOLEAN:
		word = stripped.casefold()
		if word in _TRUE:
			return True
		if word in _FALSE:
			return False
		raise ValueError(text)
	if not stripped:
		raise ValueError(text)
	return text


def _empty(text: str | None) -> bool:
	return text is None or not text.strip()


def _is_group(value: object) -> bool:
	return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _row(position: int, row: ConditionRow, fact_types: Mapping[str, FactType]) -> Row:
	"""The core's row of a table row; raises InvalidRows with its one problem."""

	def refuse(code: str, detail: str = "") -> InvalidRows:
		return InvalidRows((RowProblem(position, code, detail),))

	if not _is_group(row.group):
		raise refuse("group_invalid")
	if not isinstance(row.fact, str) or row.fact not in fact_types:
		raise refuse("fact_unknown", str(row.fact or ""))
	fact_type = FactType(fact_types[row.fact])
	operator = _BY_OPTION.get(row.operator) if isinstance(row.operator, str) else None
	if operator is None:
		raise refuse("operator_unknown", str(row.operator or ""))
	if operator not in ALLOWED[fact_type]:
		raise refuse("operator_not_for_type", str(row.operator))
	if operator in _PRESENCE:
		if not _empty(row.value):
			raise refuse("value_not_allowed")
		if not _empty(row.second_value):
			raise refuse("second_value_not_allowed")
		return Row(row.fact, operator)
	if _empty(row.value):
		raise refuse("value_missing")
	if operator != Operator.BETWEEN and not _empty(row.second_value):
		raise refuse("second_value_not_allowed")
	if operator == Operator.BETWEEN and _empty(row.second_value):
		raise refuse("second_value_missing")
	texts: tuple[str, ...]
	if operator in _LISTS:
		texts = tuple(line.strip() for line in str(row.value).splitlines() if line.strip())
	elif operator == Operator.BETWEEN:
		texts = (str(row.value), str(row.second_value))
	else:
		texts = (str(row.value),)
	values = []
	for text in texts:
		try:
			values.append(parse_value(fact_type, text))
		except ValueError:
			raise refuse("value_invalid", text) from None
	if operator == Operator.REGEX:
		try:
			compile_pattern(values[0])
		except PatternError as error:
			raise refuse("pattern_invalid", refusal_detail(error)) from None
	if operator == Operator.BETWEEN:
		if values[0] > values[1]:  # type: ignore[operator]
			raise refuse("between_order")
		return Row(row.fact, operator, tuple(values))
	if operator in _LISTS:
		return Row(row.fact, operator, tuple(values))
	return Row(row.fact, operator, values[0])


def to_conditions(rows: Sequence[ConditionRow], fact_types: Mapping[str, FactType]) -> Conditions:
	"""The conditions of the rows, checked against the fact types of the trigger as the core checks them when it
	compiles them; raises `InvalidRows` with every problem. No rows are conditions without groups, which a draft may
	have and a release refuses."""
	problems: list[RowProblem] = []
	groups: dict[int, list[Row]] = {}
	for position, row in enumerate(rows, start=1):
		try:
			converted = _row(position, row, fact_types)
		except InvalidRows as error:
			problems += error.problems
			continue
		groups.setdefault(row.group, []).append(converted)  # type: ignore[arg-type]
	if problems:
		raise InvalidRows(tuple(problems))
	return Conditions(tuple(Group(tuple(groups[number])) for number in sorted(groups)))


def condition_values(option: str, value: str | None) -> list[str]:
	"""The values a condition holds, each once and without the blanks around it, for a comparison that takes one
	value or one per line; none for another comparison."""
	shape = SHAPES.get(option)
	if shape not in ("one", "lines") or value is None:
		return []
	lines = value.splitlines() if shape == "lines" else [value]
	return list(dict.fromkeys(line.strip() for line in lines if line.strip()))


def chosen_value(option: str, current: str | None, chosen: list[str]) -> str | None:
	"""The value of a condition from the values a person chose from the rows: for a comparison that takes one value,
	the one chosen; for one that takes one per line, the values of the condition that stay chosen, in their order and
	spelling, then the others in the order chosen. None when nothing is chosen, when the comparison takes no such
	values, or when it takes one value and several were chosen."""
	shape = SHAPES.get(option)
	wanted = list(dict.fromkeys(chosen))
	if not wanted or shape not in ("one", "lines") or (shape == "one" and len(wanted) > 1):
		return None
	if shape == "one":
		return wanted[0]
	folded = {value.casefold() for value in wanted}
	kept = [value for value in condition_values(option, current) if value.casefold() in folded]
	held = {value.casefold() for value in kept}
	return "\n".join([*kept, *(value for value in wanted if value.casefold() not in held)])
