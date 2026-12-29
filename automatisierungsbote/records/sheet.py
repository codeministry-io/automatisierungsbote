"""The rule sheet: one rule version as a person files it with the documentation of the procedure, in the language of
the reader.

`rule_sheet` builds the whole content as plain data from the fields of the rule document, its rows of conditions,
the declarations of the packs, its history (`reports.history`) and the other versions of its key; the print format
only lays it out. Every text is translated and every value is plain text, which the print format escapes.

- **What starts it:** the trigger, as the document type and event it reacts to.
- **Conditions in words**, group by group: the rows of a group joined by "and", one sentence per row with the label
  of the fact, the phrase of its comparison (`PHRASES`, one for every operator of the rule model) and the values as
  written in the condition table; a value the fact offers, such as the direction `withdrawal`, by its label.
- **What it does:** the action, what the pack says it produces, and the parameters the action declares by label and
  value, a document a link names with its title, with the other parameters as JSON.
- **The checks** of the action and those the rule adds, by title.
- **The model step:** its template, version, the name of its answer, the facts it sends, the answers it allows and
  the text of its question with each fact as a placeholder, where the template renders one.
- **The history** of the version from its creation, and the other versions of the key."""

from collections.abc import Mapping, Sequence
from datetime import datetime

from automatisierungsbote.core.canonical import written_json
from automatisierungsbote.core.conditions import Operator
from automatisierungsbote.core.display import Formatter, Sentence, Term, render, text
from automatisierungsbote.core.questions import Choice, Classification, Extraction
from automatisierungsbote.core.registry import (
	LINK_TYPES,
	Kind,
	Parameter,
	ParameterType,
	Registry,
	RegistryError,
)
from automatisierungsbote.messages import ANSWER_FACT, OTHER_PARAMETERS, PARAMETERS_UNREADABLE
from automatisierungsbote.records.conditions import OPERATORS
from automatisierungsbote.records.parameters import editor_values, linked_text
from automatisierungsbote.records.reports import (
	DISCARD,
	MODE,
	RELEASE,
	RESUME,
	RETIRE,
	STATE,
	SUSPEND,
	Event,
)
from automatisierungsbote.records.rules import declares_cross_check, parse_checks
from automatisierungsbote.records.values import StoredValueError

PHRASES: Mapping[Operator, str] = {
	Operator.EQUALS: "{fact} is {value}",
	Operator.NOT_EQUALS: "{fact} is not {value}",
	Operator.IN: "{fact} is one of {value}",
	Operator.NOT_IN: "{fact} is not one of {value}",
	Operator.STARTS_WITH: "{fact} starts with {value}",
	Operator.ENDS_WITH: "{fact} ends with {value}",
	Operator.CONTAINS: "{fact} contains {value}",
	Operator.REGEX: "{fact} matches the pattern {value}",
	Operator.BETWEEN: "{fact} is between {value} and {second}",
	Operator.GREATER_THAN: "{fact} is greater than {value}",
	Operator.LESS_THAN: "{fact} is less than {value}",
	Operator.IS_SET: "{fact} is set",
	Operator.IS_NOT_SET: "{fact} is known to be empty",
}
"""The phrase of each comparison of the rule model, with the label of the fact and the values as written."""
UNKNOWN_PHRASE = "{fact} {operator} {value}"
QUOTED = "“{value}”"
AND = "and"
OR = "or"
NO_CONDITIONS = "The rule has no conditions yet."
GROUPS = "The rows of a group must all hold; one of the groups must hold."
GROUP = "Group {number}"
EVENTS: Mapping[str, str] = {
	RELEASE: "Released",
	SUSPEND: "Suspended",
	RESUME: "Resumed",
	RETIRE: "Retired",
	DISCARD: "Discarded",
	MODE: "Mode changed from {before} to {after}",
	STATE: "State changed from {before} to {after}",
}
CREATED = "Created"
TRIGGERS: Mapping[str, str] = {"on_submit": "When a {doctype} is submitted"}
TRIGGER_EVENT = "When the event {event} of a {doctype} occurs"
TRIGGER_DUE = "When a {doctype} becomes due as time passes"
NOT_SET = "not set"
ADDED_BY_RULE = "added by the rule"
ANSWER_CLASSIFICATION = "One of: {labels}"
ANSWER_CHOICE_PARAMETER = "One value of the parameter {name}"
ANSWER_CHOICE_FACT = "One value of the fact {name}"
ANSWER_EXTRACTION = "The fields {fields}"
PRINTED = "Printed on {moment} by {person}"
SHEET = "Rule Sheet"
LABELS: Mapping[str, str] = {
	"sheet": SHEET,
	"key": "Rule Key",
	"version": "Version",
	"company": "Company",
	"state": "Rule State",
	"mode": "Rule Mode",
	"hash": "Content Hash",
	"trigger_section": "What Starts It",
	"conditions_section": "Conditions",
	"action_section": "What It Does",
	"action": "Action",
	"parameters": "Parameters",
	"other": OTHER_PARAMETERS,
	"checks_section": "Checks",
	"model_section": "Model Step",
	"template": "Prompt Template",
	"template_version": "Template Version",
	"answer_as": "Answer As",
	"cross_check": "Cross-Check",
	"facts_sent": "Facts Sent",
	"answers": "Answers",
	"question": "Question",
	"history_section": "History",
	"when": "When",
	"who": "Who",
	"what": "What",
	"reason": "Reason",
	"versions_section": "Versions of the Key",
	"this_version": "this sheet",
}
"""The headings and labels of the sheet, by the name the print format uses."""

TEXTS = tuple(
	dict.fromkeys(
		(
			*PHRASES.values(),
			UNKNOWN_PHRASE,
			QUOTED,
			AND,
			OR,
			NO_CONDITIONS,
			GROUPS,
			GROUP,
			*EVENTS.values(),
			CREATED,
			*TRIGGERS.values(),
			TRIGGER_EVENT,
			TRIGGER_DUE,
			NOT_SET,
			ADDED_BY_RULE,
			ANSWER_CLASSIFICATION,
			ANSWER_CHOICE_PARAMETER,
			ANSWER_CHOICE_FACT,
			ANSWER_EXTRACTION,
			PRINTED,
			*LABELS.values(),
			"Yes",
			"No",
		)
	)
)
"""Every English text of the sheet, for the test of the translations."""

_BY_OPTION = {option: operator for operator, option in OPERATORS.items()}


def _say(sentence: Sentence, formatter: Formatter) -> str:
	return render(sentence, formatter)


def _quoted(value: object) -> Sentence:
	return Sentence(QUOTED, {"value": value})


def _compared(text: str) -> str:
	"""A text as a code fact compares it: without whitespace and without regard to case."""
	return "".join(text.split()).casefold()


def _value(text: str, choices: Mapping[str, str]) -> Sentence:
	"""A value as written, or the label of the value of the fact it is, which the reader reads translated."""
	labels = {_compared(value): label for value, label in choices.items()}
	label = labels.get(_compared(text))
	return _quoted(Term(label) if label else text)


def _fact_label(key: str, labels: Mapping[str, str], answer_as: str | None, formatter: Formatter) -> object:
	if key in labels:
		return Term(labels[key])
	if answer_as and (key == answer_as or key.startswith(f"{answer_as}.")):
		return formatter.translate(ANSWER_FACT).replace("{0}", key)
	return key


def condition_text(
	row: Mapping[str, object],
	labels: Mapping[str, str],
	answer_as: str | None,
	formatter: Formatter,
	choices: Mapping[str, Mapping[str, str]] | None = None,
) -> str:
	"""One row of the conditions as a sentence: the fact by its label, the phrase of its comparison and its values as
	written, a value the fact offers by its label (`choices`, by fact and value); a comparison the rule model does
	not know keeps its word."""
	key = str(row.get("fact") or "")
	offered = (choices or {}).get(key, {})
	fact = _fact_label(key, labels, answer_as, formatter)
	option = str(row.get("operator") or "")
	value = str(row.get("value") or "")
	operator = _BY_OPTION.get(option)
	if operator is None:
		values = {"fact": fact, "operator": option, "value": _quoted(value)}
		return _say(Sentence(UNKNOWN_PHRASE, values), formatter)
	if operator in (Operator.IN, Operator.NOT_IN):
		shown: object = tuple(_value(line.strip(), offered) for line in value.splitlines() if line.strip())
	else:
		shown = _value(value, offered)
	values = {"fact": fact, "value": shown, "second": _value(str(row.get("second_value") or ""), offered)}
	return _say(Sentence(PHRASES[operator], values), formatter)


def _conditions(
	rows: Sequence[Mapping[str, object]],
	labels: Mapping[str, str],
	answer_as: str | None,
	formatter: Formatter,
	choices: Mapping[str, Mapping[str, str]],
) -> list[dict[str, object]]:
	groups: dict[int, list[str]] = {}
	for row in rows:
		number = row.get("condition_group")
		number = number if isinstance(number, int) and not isinstance(number, bool) else 0
		groups.setdefault(number, []).append(condition_text(row, labels, answer_as, formatter, choices))
	joiner = f" {formatter.translate(AND)} "
	return [
		{"title": _say(Sentence(GROUP, {"number": number}), formatter), "text": joiner.join(texts)}
		for number, texts in sorted(groups.items())
	]


def trigger_text(name: str, registry: Registry, formatter: Formatter) -> str:
	"""What starts a trigger in words, such as When a Bank Transaction is submitted, or When a Sales Invoice becomes due
	as time passes for a trigger that names its due documents; an unknown trigger by its name."""
	try:
		trigger = registry.trigger(name)
	except RegistryError:
		return name
	doctype = Term(trigger.document_type)
	if trigger.due is not None:
		return _say(Sentence(TRIGGER_DUE, {"doctype": doctype}), formatter)
	template = TRIGGERS.get(trigger.event)
	if template is None:
		return _say(Sentence(TRIGGER_EVENT, {"event": trigger.event, "doctype": doctype}), formatter)
	return _say(Sentence(template, {"doctype": doctype}), formatter)


def entry_labels(registry: Registry, formatter: Formatter) -> dict[str, str]:
	"""How the form of a rule offers each trigger and each action, by its name: a trigger in words, an action by its
	translated title or else its name."""
	labels = {name: trigger_text(name, registry, formatter) for name in registry.names(Kind.TRIGGER)}
	for name in registry.names(Kind.ACTION):
		title = registry.action(name).title
		labels[name] = formatter.translate(title) if title else name
	return labels


def _parameter_value(parameter: Parameter, value: object, formatter: Formatter) -> str:
	if parameter.type == ParameterType.CHECK:
		return formatter.translate("Yes" if value else "No")
	if value in ("", None, []):
		return formatter.translate(NOT_SET)
	if parameter.type in LINK_TYPES:
		return linked_text(parameter, value, formatter)
	if parameter.type == ParameterType.LINES:
		return "; ".join(str(value).splitlines())
	return str(value)


def _action(fields: Mapping[str, object], registry: Registry, formatter: Formatter) -> dict[str, object]:
	name = str(fields.get("action") or "")
	try:
		action = registry.action(name)
	except RegistryError:
		action = None
	declared = action.parameters if action is not None else ()
	section: dict[str, object] = {
		"name": name,
		"title": formatter.translate(action.title) if action is not None and action.title else name,
		"summary": formatter.translate(action.summary) if action is not None and action.summary else "",
		"parameters": [],
		"other": [],
		"problem": "",
	}
	try:
		values, other = editor_values(declared, fields.get("parameters"))  # type: ignore[arg-type]
	except StoredValueError:
		section["problem"] = formatter.translate(PARAMETERS_UNREADABLE)
		return section
	section["parameters"] = [
		{
			"label": formatter.translate(parameter.label),
			"value": _parameter_value(parameter, values[parameter.key], formatter),
		}
		for parameter in declared
	]
	section["other"] = [{"label": key, "value": written_json(value)} for key, value in sorted(other.items())]
	return section


def _checks(
	fields: Mapping[str, object], registry: Registry, formatter: Formatter
) -> list[dict[str, object]]:
	action = str(fields.get("action") or "")
	declared = {check.name for check in registry.checks_for(action)} if action else set()
	try:
		added = set(parse_checks(fields.get("checks")))  # type: ignore[arg-type]
	except ValueError:
		added = {line.strip() for line in str(fields.get("checks") or "").splitlines() if line.strip()}
	found = []
	for name in sorted(declared | added):
		try:
			title = registry.check(name).title
		except RegistryError:
			title = None
		found.append(
			{
				"name": name,
				"title": formatter.translate(title) if title else name,
				"note": formatter.translate(ADDED_BY_RULE) if name in added - declared else "",
			}
		)
	return found


def _answers(answer: object, formatter: Formatter) -> str:
	if isinstance(answer, Classification):
		return _say(Sentence(ANSWER_CLASSIFICATION, {"labels": answer.labels}), formatter)
	if isinstance(answer, Choice):
		if answer.parameter:
			return _say(Sentence(ANSWER_CHOICE_PARAMETER, {"name": answer.parameter}), formatter)
		return _say(Sentence(ANSWER_CHOICE_FACT, {"name": answer.fact}), formatter)
	if isinstance(answer, Extraction):
		names = tuple(item.name for item in answer.fields)
		return _say(Sentence(ANSWER_EXTRACTION, {"fields": names}), formatter)
	return ""


def _model_step(
	fields: Mapping[str, object], registry: Registry, labels: Mapping[str, str], formatter: Formatter
) -> dict[str, object] | None:
	name = fields.get("prompt_template")
	if not name:
		return None
	step: dict[str, object] = {
		"template": name,
		"version": fields.get("template_version"),
		"answer_as": fields.get("answer_as") or "",
		"cross_check": formatter.translate("Yes") if declares_cross_check(fields) else "",
		"facts": [],
		"answers": "",
		"question": "",
	}
	try:
		template = registry.prompt_template(str(name))
	except RegistryError:
		return step
	shown = {key: text(_fact_label(key, labels, None, formatter), formatter) for key in template.facts}
	step["facts"] = list(shown.values())
	step["answers"] = _answers(template.answer, formatter)
	try:
		question = template.render({key: f"[{label}]" for key, label in shown.items()})
	except Exception:
		question = None
	step["question"] = question if isinstance(question, str) else ""
	return step


def _moment(value: object, formatter: Formatter) -> str:
	return formatter.moment(value) if isinstance(value, datetime) else ""


def _history(
	fields: Mapping[str, object], events: Sequence[Event], people: Mapping[str, str], formatter: Formatter
) -> list[dict[str, str]]:
	def person(user: object) -> str:
		return people.get(user, user) if isinstance(user, str) else ""

	found = [
		{
			"when": _moment(fields.get("creation"), formatter),
			"who": person(fields.get("owner")),
			"what": formatter.translate(CREATED),
			"reason": "",
		}
	]
	for event in events:
		words = {"before": Term(event.before or ""), "after": Term(event.after or "")}
		found.append(
			{
				"when": _moment(event.at, formatter),
				"who": person(event.by),
				"what": _say(Sentence(EVENTS.get(event.kind, EVENTS[STATE]), words), formatter),
				"reason": event.reason or "",
			}
		)
	return found


def _versions(
	name: str, versions: Sequence[Mapping[str, object]], formatter: Formatter
) -> list[dict[str, object]]:
	return [
		{
			"name": version.get("name"),
			"version": version.get("version"),
			"state": formatter.translate(str(version.get("state") or "")),
			"mode": formatter.translate(str(version.get("mode") or "")),
			"hash": str(version.get("content_hash") or "")[:12],
			"this": version.get("name") == name,
		}
		for version in sorted(versions, key=lambda item: item.get("version") or 0)
	]


def rule_sheet(
	fields: Mapping[str, object],
	conditions: Sequence[Mapping[str, object]],
	registry: Registry,
	formatter: Formatter,
	*,
	events: Sequence[Event] = (),
	versions: Sequence[Mapping[str, object]] = (),
	people: Mapping[str, str] | None = None,
	printed: tuple[datetime, str] | None = None,
) -> dict[str, object]:
	"""The content of the rule sheet of a rule version for the person reading it."""
	people = people or {}
	trigger = str(fields.get("rule_trigger") or "")
	labels = {fact.key: fact.label for fact in registry.facts(trigger)}
	choices = {fact.key: dict(fact.choices) for fact in registry.facts(trigger) if fact.choices}
	answer_as = str(fields.get("answer_as") or "") or None
	state, mode = str(fields.get("state") or ""), str(fields.get("mode") or "")
	printed_line = ""
	if printed is not None:
		moment, person = printed
		printed_line = _say(
			Sentence(PRINTED, {"moment": moment, "person": people.get(person, person)}), formatter
		)
	return {
		"labels": {key: formatter.translate(label) for key, label in LABELS.items()},
		"name": fields.get("name"),
		"title": fields.get("title") or "",
		"key": fields.get("rule_key") or "",
		"version": fields.get("version"),
		"company": fields.get("company") or "",
		"state": formatter.translate(state) if state else "",
		"mode": formatter.translate(mode) if mode else "",
		"hash": fields.get("content_hash") or "",
		"trigger": {"name": trigger, "text": trigger_text(trigger, registry, formatter)},
		"conditions": _conditions(conditions, labels, answer_as, formatter, choices),
		"no_conditions": "" if conditions else formatter.translate(NO_CONDITIONS),
		"groups_note": formatter.translate(GROUPS),
		"or": formatter.translate(OR),
		"action": _action(fields, registry, formatter),
		"checks": _checks(fields, registry, formatter),
		"model_step": _model_step(fields, registry, labels, formatter),
		"history": _history(fields, events, people, formatter),
		"versions": _versions(str(fields.get("name") or ""), versions, formatter),
		"printed": printed_line,
	}
