"""The parameters of a rule as the form of a rule edits them.

Each parameter the action declares (`core.registry.Parameter`) has a control: a check is on or off, a number is text
read exactly, a list of lines is text with one entry per line, a text is text, a link is the name of a document and
links a list of names. Everything else the parameters
hold stays beside the controls as a JSON object, so that nothing a person wrote by hand is lost. A stored value that
a control would change, such as a number written as a string, stays there too.

On the way back an empty control and a check that is off leave their parameter out; a number written without a
fraction is an integer and one with a fraction a `Decimal`, never a float; and the parameters are written as
`core.canonical.written_json` writes them. Every problem is named with the parameter it is in and a code the desk
translates.

Whether the documents the link parameters name exist, are enabled and meet their filters, `link_problems` asks the
site through a lookup it is given, so that saving, releasing and executing a rule check them the same way."""

import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from automatisierungsbote.core.canonical import CanonicalError, decimal_text, plain, written_json
from automatisierungsbote.core.display import Formatter, text
from automatisierungsbote.core.registry import COMPANIONS, LINK_TYPES, Fact, Parameter, ParameterType
from automatisierungsbote.records.values import StoredValueError, parse_object

NUMBER = re.compile(r"[+-]?[0-9]+(?:[.,][0-9]+)?")
"""A number as a person types it: digits with at most one decimal point or comma, and no thousands separators."""
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
OTHER = ""
"""The place of a problem of the other parameters, which have no key of their own."""
ON, OFF = (True, 1, "1"), (False, 0, "0", "", None)
DISABLED = "disabled"
"""The field that marks a document as disabled, on the document types that have it."""

type Lookup = Callable[[str, str, tuple[str, ...]], Mapping[str, object] | None]
"""How the site finds a document by its type and its exact name: the values of those of the fields asked for that
its type has, or None when there is no such document."""


@dataclass(frozen=True)
class ParameterProblem:
	"""What is wrong with a parameter: its key, a code, the value at fault, and for a document that does not meet a
	filter what the parameter takes instead."""

	key: str
	code: str
	detail: str = ""
	requirement: str = ""


class InvalidParameters(ValueError):
	def __init__(self, problems: tuple[ParameterProblem, ...]) -> None:
		super().__init__("; ".join(f"{problem.key}: {problem.code}" for problem in problems))
		self.problems = problems


def _fits(parameter: Parameter, value: object) -> bool:
	"""Whether a control shows the value so that it comes back the same."""
	match parameter.type:
		case ParameterType.CHECK:
			return isinstance(value, bool)
		case ParameterType.NUMBER:
			return isinstance(value, Decimal) or (isinstance(value, int) and not isinstance(value, bool))
		case ParameterType.LINES:
			return (
				isinstance(value, list)
				and bool(value)
				and all(isinstance(item, str) and _line(item) for item in value)
			)
		case ParameterType.LINK:
			return isinstance(value, str) and _line(value)
		case ParameterType.LINKS:
			return linked_names(parameter, value) is not None
		case _:
			return isinstance(value, str) and bool(value) and value == value.strip()


def _line(item: str) -> bool:
	return bool(item) and item == item.strip() and _one_line(item)


def _one_line(item: str) -> bool:
	return "\n" not in item and "\r" not in item


def _shown(parameter: Parameter, value: object) -> object:
	match parameter.type:
		case ParameterType.CHECK:
			return value is True
		case ParameterType.NUMBER:
			if value is None:
				return ""
			if isinstance(value, Decimal):
				text = decimal_text(value)
				return text if "." in text else f"{text}.0"
			return str(value)
		case ParameterType.LINES:
			return "\n".join(value) if isinstance(value, list) else ""
		case ParameterType.LINKS:
			return list(value) if isinstance(value, list) else []
		case _:
			return value if isinstance(value, str) else ""


def editor_values(
	declared: Iterable[Parameter], stored: str | None
) -> tuple[dict[str, object], dict[str, object]]:
	"""The value of each declared parameter for its control, and the other parameters as they are stored. Raises
	`StoredValueError` when the stored parameters are no JSON object with exact numbers."""
	other = parse_object(stored)
	values: dict[str, object] = {}
	for parameter in declared:
		value = other.get(parameter.key)
		if parameter.key in other and _fits(parameter, value):
			del other[parameter.key]
		else:
			value = None
		values[parameter.key] = _shown(parameter, value)
	return values, other


def _number(value: object) -> int | Decimal | None:
	if value is None:
		return None
	if isinstance(value, int) and not isinstance(value, bool):
		return value
	if not isinstance(value, str):
		raise ValueError
	text = value.strip()
	if not text:
		return None
	if NUMBER.fullmatch(text) is None:
		raise ValueError
	if "." in text or "," in text:
		return Decimal(text.replace(",", "."))
	return int(text)


def _lines(value: object) -> list[str] | None:
	if value is None:
		return None
	if isinstance(value, str):
		items = value.splitlines()
	elif isinstance(value, list) and all(isinstance(item, str) for item in value):
		items = list(value)
	else:
		raise ValueError
	lines = [item.strip() for item in items if item.strip()]
	return lines or None


def _names(value: object) -> list[str] | None:
	"""The distinct names of a control of links, in their order, from a list or from text with one per line."""
	if value is None:
		return None
	if isinstance(value, str):
		items = value.splitlines()
	elif isinstance(value, list) and all(isinstance(item, str) and _one_line(item) for item in value):
		items = list(value)
	else:
		raise ValueError
	names = list(dict.fromkeys(item.strip() for item in items if item.strip()))
	return names or None


def _stray_brace(text: str) -> bool:
	rest = PLACEHOLDER.sub("", text)
	return "{" in rest or "}" in rest


def _text_problems(parameter: Parameter, text: str) -> list[ParameterProblem]:
	if parameter.fact_document_type is not None and not _one_line(text):
		return [ParameterProblem(parameter.key, "text_invalid", text)]
	if parameter.trigger_facts and _stray_brace(text):
		return [ParameterProblem(parameter.key, "brace_invalid", text)]
	if not parameter.placeholders:
		return []
	found = [
		ParameterProblem(parameter.key, "placeholder_unknown", name)
		for name in PLACEHOLDER.findall(text)
		if name not in parameter.placeholders
	]
	if not found and _stray_brace(text):
		found.append(ParameterProblem(parameter.key, "brace_invalid", text))
	return found


def _read(parameter: Parameter, value: object) -> tuple[object, list[ParameterProblem]]:
	"""The value of a control as the parameter stores it, `None` to leave it out, and its problems."""
	invalid = [ParameterProblem(parameter.key, f"{parameter.type.value}_invalid", str(value))]
	match parameter.type:
		case ParameterType.CHECK:
			if value in ON and not isinstance(value, float):
				return True, []
			if value in OFF and not isinstance(value, float):
				return None, []
			return None, invalid
		case ParameterType.NUMBER:
			try:
				return _number(value), []
			except ValueError:
				return None, invalid
		case ParameterType.LINES:
			try:
				return _lines(value), []
			except ValueError:
				return None, invalid
		case ParameterType.LINKS:
			try:
				return _names(value), []
			except ValueError:
				return None, invalid
		case ParameterType.LINK:
			if value is None:
				return None, []
			if not isinstance(value, str) or not _one_line(value):
				return None, invalid
			return (value.strip() or None), []
		case _:
			if value is None:
				return None, []
			if not isinstance(value, str):
				return None, invalid
			text = value.strip()
			return (text or None), _text_problems(parameter, text)


def _other(other: object) -> dict[str, object] | None:
	if other is None or isinstance(other, str):
		try:
			return parse_object(other)
		except StoredValueError:
			return None
	if not isinstance(other, Mapping):
		return None
	try:
		plain(other)
	except CanonicalError:
		return None
	return dict(other)


def build_parameters(
	declared: Iterable[Parameter], values: Mapping[str, object], other: object = None
) -> dict[str, object]:
	"""The parameters from the values of the controls and the other parameters, as JSON text or as an object.
	Raises `InvalidParameters` with every problem."""
	declared = tuple(declared)
	by_key = {parameter.key: parameter for parameter in declared}
	problems = [ParameterProblem(key, "parameter_unknown", key) for key in values if key not in by_key]
	built: dict[str, object] = {}
	for parameter in declared:
		value, found = _read(parameter, values.get(parameter.key))
		problems += found
		if value is not None and not found:
			built[parameter.key] = value
	rest = _other(other)
	if rest is None:
		problems.append(ParameterProblem(OTHER, "other_invalid"))
	else:
		problems += [
			ParameterProblem(OTHER, "other_repeats", parameter.key)
			for parameter in declared
			if parameter.key in rest and parameter.key in built
		]
	if problems:
		raise InvalidParameters(tuple(problems))
	return {**built, **(rest or {})}


def parameters_text(parameters: Mapping[str, object]) -> str:
	"""The text of the field Parameters: the JSON a person would write, or nothing for no parameters."""
	return written_json(parameters) if parameters else ""


def linked_names(parameter: Parameter, value: object) -> tuple[str, ...] | None:
	"""The names a stored value of a link parameter holds: one name for a link, distinct names for links; None when
	the value is not one in the form the parameter stores, or the parameter is no link."""
	if parameter.type == ParameterType.LINK:
		return (value,) if isinstance(value, str) and _line(value) else None
	if (
		parameter.type != ParameterType.LINKS
		or not isinstance(value, list | tuple)
		or not value
		or not all(isinstance(item, str) and _line(item) for item in value)
		or len(set(value)) != len(value)
	):
		return None
	return tuple(value)


def link_problems(
	declared: Iterable[Parameter], parameters: Mapping[str, object], company: str | None, lookup: Lookup
) -> tuple[ParameterProblem, ...]:
	"""What is wrong with the documents the link parameters name, as the site finds them for a rule of the company: a
	value that is not a name or a list of names, a document that does not exist, one that is disabled, and one that
	does not meet a filter, once for each filter. A parameter that is not set has no problem."""
	found: list[ParameterProblem] = []
	for parameter in declared:
		if parameter.type not in LINK_TYPES or parameter.key not in parameters:
			continue
		value = parameters[parameter.key]
		names = linked_names(parameter, value)
		if names is None:
			found.append(ParameterProblem(parameter.key, f"{parameter.type.value}_invalid", str(value)))
			continue
		fields = tuple(dict.fromkeys((DISABLED, *(item.field for item in parameter.filters))))
		for name in names:
			row = lookup(parameter.document_type, name, fields)  # type: ignore[arg-type]
			if row is None:
				found.append(ParameterProblem(parameter.key, "link_missing", name))
				continue
			if row.get(DISABLED):
				found.append(ParameterProblem(parameter.key, "link_disabled", name))
			found += [
				ParameterProblem(parameter.key, "link_unfit", name, item.requirement)
				for item in parameter.filters
				if item.field not in row or not item.holds(row[item.field], company)
			]
	return tuple(found)


def linked_text(parameter: Parameter, value: object, formatter: Formatter) -> str:
	"""The documents a link parameter names as a person reads them, each with its title where the site finds one;
	nothing when it names none."""
	return "; ".join(
		text(parameter.reference(name), formatter) for name in linked_names(parameter, value) or ()
	)


def fact_problems(
	declared: Iterable[Parameter],
	parameters: Mapping[str, object],
	facts: Iterable[Fact],
	tested: Collection[str] = (),
) -> tuple[ParameterProblem, ...]:
	"""What is wrong with the facts of the trigger of a rule that its parameters use: a fact a text names that the
	trigger does not declare, or declares without the document type the parameter takes, and a placeholder of a text
	that uses the facts of the trigger that is none of them; a value that is no text or has a brace of its own; and a
	fact a parameter keeps from being tested (`Parameter.untested`) that the conditions of the rule test. A
	parameter that is not set has no problem."""
	by_key = {fact.key: fact for fact in facts}
	found: list[ParameterProblem] = []
	for parameter in declared:
		if not (parameter.trigger_facts or parameter.fact_document_type) or parameter.key not in parameters:
			continue
		value = parameters[parameter.key]
		if not isinstance(value, str):
			found.append(ParameterProblem(parameter.key, "text_invalid", str(value)))
		elif parameter.fact_document_type is not None:
			fact = by_key.get(value)
			if fact is None:
				found.append(ParameterProblem(parameter.key, "fact_unknown", value))
			elif fact.document_type != parameter.fact_document_type:
				found.append(
					ParameterProblem(parameter.key, "fact_not_of_type", value, parameter.fact_document_type)
				)
			elif parameter.untested:
				kept = (value, *(f"{value}_{name}" for name in COMPANIONS))
				found += [
					ParameterProblem(parameter.key, "fact_tested", key) for key in kept if key in tested
				]
		elif _stray_brace(value):
			found.append(ParameterProblem(parameter.key, "brace_invalid", value))
		else:
			found += [
				ParameterProblem(parameter.key, "placeholder_not_a_fact", name)
				for name in dict.fromkeys(PLACEHOLDER.findall(value))
				if name not in by_key
			]
	return tuple(found)
