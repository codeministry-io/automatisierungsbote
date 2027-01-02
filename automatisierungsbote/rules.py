"""What a person does with a rule (Automation Rule), and what its controller asks of the core.

- A draft is checked against the facts of its trigger whenever it is saved (`core_rule`) and against everything the
  packs declare when it is released (`release`), which is the submit of the document; both check that the documents
  its link parameters name exist, are enabled and fit (`parameter_links`).
- The state and the mode change only through `change_state` and `change_mode`, which ask the core's transition
  tables with the role the person acts in and a reason, and record the reason in the timeline of the rule. A change
  of the mode of a released version has the decisions that wait on it evaluated again in the new mode, in the
  background (`engine.evaluate_after_mode_change`).
- A change of content is a new version: `amend` makes the next version of the key as a draft, and its release
  retires the version before it in the same transaction.
- `parameter_form` and `parameters_from_form` give the form the parameters its action declares, as controls with
  the others as JSON, a link with its document type, the filters of its control and its document by title, and turn
  the controls back into the text of the field Parameters; they save nothing. `parameter_suggestions` gives the
  values an action suggests for its link parameters (`Action.suggest_parameters`), each with why, which Edit
  Parameters pre-selects where a parameter is empty and marks for the person to confirm.
- `gate` shows the verdict of the hit-rate gate for the switch from shadow to automatic; `change_mode` asks the same
  gate and refuses the switch when it does not pass.
- `observed_values` and `apply_observed` let the dialog of a condition choose the value of an observed fact from the
  rows of the rule's company (`core.observed`): the values are listed in full, and the server writes the chosen ones
  into the value it returns; they save nothing either."""

from datetime import date
from functools import partial

import frappe
from frappe import _
from frappe.utils import escape_html, formatdate

from automatisierungsbote import access, flow_adapter, messages, parameter_links, site_registry
from automatisierungsbote.automatisierungsbote.doctype.automation_company_settings.automation_company_settings import (
	model_of,
	model_steps_allowed,
	second_model_of,
)
from automatisierungsbote.core import observed
from automatisierungsbote.core.canonical import written_json
from automatisierungsbote.core.conditions import OPERATORS as ALLOWED
from automatisierungsbote.core.conditions import Operator
from automatisierungsbote.core.display import Formatter
from automatisierungsbote.core.evaluation import log_line
from automatisierungsbote.core.gate import GateSubject, GateVerdict, hit_rate_gate
from automatisierungsbote.core.lifecycle import (
	Mode,
	RuleState,
	TransitionRefused,
	mode_allowed,
	mode_transition,
	state_transition,
)
from automatisierungsbote.core.pattern import worded
from automatisierungsbote.core.readings import model_set_identity
from automatisierungsbote.core.registry import LINK_TYPES, FactType, Kind, RegistryError, offered_suggestions
from automatisierungsbote.core.rules import (
	InvalidRule,
	Rule,
	RuleProblem,
	answer_facts,
	condition_fact_types,
	next_version,
	rule_hash,
	validate_rule,
)
from automatisierungsbote.decisions import _formatter, shadow_records
from automatisierungsbote.guard import writing
from automatisierungsbote.records.conditions import (
	OPERATORS,
	SHAPES,
	ConditionRow,
	InvalidRows,
	chosen_value,
	condition_values,
	offered,
	to_conditions,
)
from automatisierungsbote.records.parameters import (
	InvalidParameters,
	build_parameters,
	editor_values,
	linked_text,
	parameters_text,
	text_problems,
)
from automatisierungsbote.records.rules import (
	InvalidFields,
	acting_role,
	amended_mode,
	model_step_of,
	rule_from_fields,
	rule_name,
	state_target,
)
from automatisierungsbote.records.sheet import trigger_text
from automatisierungsbote.records.values import MODES, STATES, StoredValueError, from_stored

RULE = "Automation Rule"
EVALUATE_AFTER_MODE_CHANGE = "automatisierungsbote.engine.evaluate_after_mode_change"
CONTENT_FIELDS = (
	"rule_key",
	"version",
	"company",
	"rule_trigger",
	"action",
	"parameters",
	"checks",
	"prompt_template",
	"template_version",
	"answer_as",
	"title",
)
# The fields of the core's rule that the document names otherwise.
FIELD_NAMES = {"trigger": "rule_trigger"}
CONDITION_FIELDS = ("condition_group", "fact", "operator", "value", "second_value")


def _only_acting_roles() -> None:
	"""Refuses a person who acts in no role of the core's transitions, such as a reviewer, with a sentence that names
	the manager; the core's tables decide what the manager and the engine may change."""
	if not acting_role(frappe.get_roles()):
		access.only_managers()


def _refuse(refused: TransitionRefused) -> None:
	frappe.throw(_(messages.TRANSITION_REFUSALS[refused.code]))


def core_rule(doc) -> Rule:
	"""The rule version of a document, with its conditions checked against the facts its trigger declares and the
	documents its link parameters name against the site; throws with every problem in the words of the desk."""
	registry = site_registry.registry()
	try:
		registry.trigger(doc.rule_trigger)
	except RegistryError:
		frappe.throw(_(messages.TRIGGER_UNKNOWN).format(doc.rule_trigger))
	rows = [
		ConditionRow(row.condition_group, row.fact, row.operator, row.value, row.second_value)
		for row in doc.conditions
	]
	fields = {name: doc.get(name) for name in CONTENT_FIELDS}
	try:
		conditions = to_conditions(
			rows, condition_fact_types(registry, doc.rule_trigger, model_step_of(fields))
		)
	except InvalidRows as error:
		frappe.throw(
			"<br>".join(
				_(messages.ROW_PROBLEMS[problem.code]).format(
					problem.row,
					escape_html(
						worded(problem.detail, _) if problem.code == "pattern_invalid" else problem.detail
					),
				)
				for problem in error.problems
			)
		)
	fields["trigger"] = doc.rule_trigger
	try:
		rule = rule_from_fields(fields, conditions)
	except InvalidFields as error:
		frappe.throw(
			"<br>".join(
				_(messages.FIELD_PROBLEMS[problem.code]).format(
					_(doc.meta.get_label(FIELD_NAMES.get(problem.field, problem.field))),
					escape_html(problem.detail),
				)
				for problem in error.problems
			)
		)
	declared = _declared(doc.action)
	found = text_problems(declared, rule.parameters)
	if found:
		frappe.throw("<br>".join(parameter_links.problem_text(declared, problem) for problem in found))
	parameter_links.refuse(declared, rule.parameters, doc.company)
	return rule


def _subject(problem: RuleProblem) -> str:
	"""What a problem is about, an operator of the core in the words of the condition table."""
	try:
		return _(OPERATORS[Operator(problem.subject)])
	except ValueError:
		return problem.subject


def release_problem(problem: RuleProblem) -> str:
	"""One problem of a release in the language of the user; the core's English message is not shown."""
	text = messages.RELEASE_PROBLEMS.get(problem.code)
	if text is None:
		return _(messages.RULE_NOT_WELL_FORMED)
	if problem.code == "group_empty":
		return _(text).format((problem.group or 0) + 1)
	sentence = _(text).format(escape_html(_subject(problem)))
	if problem.group is not None and problem.row is not None:
		return _(messages.CONDITION_PLACE).format(problem.group + 1, problem.row + 1, sentence)
	return sentence


def content_snapshot(doc) -> tuple:
	"""What a released version may never change: its content fields and its rows of conditions."""
	return (
		tuple(doc.get(name) for name in CONTENT_FIELDS),
		tuple(tuple(row.get(name) for name in CONDITION_FIELDS) for row in doc.get("conditions") or ()),
	)


def release(doc) -> None:
	"""Before the submit: the change from draft to released for the role of the person, the rule checked against
	everything the packs declare, and the hash of exactly what is released."""
	try:
		state_transition(
			from_stored(STATES, doc.state), RuleState.RELEASED, role=acting_role(frappe.get_roles())
		)
	except TransitionRefused as refused:
		_refuse(refused)
	rule = core_rule(doc)
	try:
		validate_rule(rule, site_registry.registry())
	except InvalidRule as error:
		problems = [release_problem(item) for item in error.details] or [_(messages.RULE_NOT_WELL_FORMED)]
		frappe.throw(_(messages.RELEASE_REFUSED).format("<br>".join(problems)))
	if rule.model_step is not None and not model_steps_allowed(doc.company):
		frappe.throw(_(messages.MODEL_STEPS_NOT_ALLOWED).format(doc.company))
	try:
		mode_allowed(from_stored(MODES, doc.mode), fallback=is_fallback(rule.action))
	except TransitionRefused as refused:
		_refuse(refused)
	doc.state = STATES[RuleState.RELEASED]
	doc.content_hash = rule_hash(rule)


def is_fallback(action: str) -> bool:
	"""Whether an action of the registry is a fallback; an action no pack declares is none, and a rule on it is
	refused or left out as invalid elsewhere."""
	try:
		return site_registry.registry().action(action).fallback
	except RegistryError:
		return False


def retire_previous(doc) -> None:
	"""After the submit of a version: every other released or suspended version of the key retires, in the same
	transaction as the release."""
	previous = frappe.db.sql(
		"""select name from `tabAutomation Rule`
		where rule_key = %s and name != %s and docstatus = 1 and state in ('Released', 'Suspended')
		for update""",
		(doc.rule_key, doc.name),
		pluck=True,
	)
	reason = _(messages.REPLACED).format(doc.version)
	for name in previous:
		old = frappe.get_doc(RULE, name)
		try:
			state_transition(
				from_stored(STATES, old.state),
				RuleState.RETIRED,
				role=acting_role(frappe.get_roles()),
				reason=reason,
			)
		except TransitionRefused as refused:
			_refuse(refused)
		_apply(old, reason, state=RuleState.RETIRED)


def _apply(doc, reason: str, *, state: RuleState | None = None, mode: Mode | None = None) -> None:
	"""Writes a change of state or mode with the guard open, and its reason into the timeline of the rule; the
	Version of the change records who made it and when."""
	before = (doc.state, doc.mode)
	with writing():
		if state is not None:
			doc.state = STATES[state]
		if mode is not None:
			doc.mode = MODES[mode]
		doc.change_reason = reason
		doc.save(ignore_permissions=True, ignore_version=False)
	if state is not None:
		text = _(messages.STATE_CHANGED).format(_(before[0]), _(doc.state), escape_html(reason))
	else:
		text = _(messages.MODE_CHANGED).format(_(before[1]), _(doc.mode), escape_html(reason))
	doc.add_comment("Info", text)


def _locked(rule: str):
	doc = frappe.get_doc(RULE, rule, for_update=True)
	doc.check_permission("read")
	return doc


@frappe.whitelist(methods=["POST"])
def change_state(rule: str, change: str, reason: str = "") -> str:
	"""Suspend, resume or retire a released version, or discard a draft; returns the new state."""
	doc = _locked(rule)
	_only_acting_roles()
	try:
		target = state_target(change)
	except ValueError:
		frappe.throw(_(messages.CHANGE_UNKNOWN).format(escape_html(str(change))))
	try:
		found = state_transition(
			from_stored(STATES, doc.state), target, role=acting_role(frappe.get_roles()), reason=reason
		)
	except TransitionRefused as refused:
		_refuse(refused)
	if found.name != change:
		frappe.throw(_(messages.TRANSITION_REFUSALS["state_change_not_allowed"]))
	_apply(doc, reason.strip(), state=target)
	return doc.state


@frappe.whitelist(methods=["POST"])
def change_mode(rule: str, mode: str, reason: str = "") -> str:
	"""Change the mode of a version with a reason; to automatic only from shadow when the gate passes."""
	doc = _locked(rule)
	_only_acting_roles()
	try:
		target = from_stored(MODES, mode)
	except StoredValueError:
		frappe.throw(_(messages.CHANGE_UNKNOWN).format(escape_html(str(mode))))
	passed = target == Mode.AUTOMATIC and doc.docstatus == 1 and gate_verdict(doc).passed
	try:
		mode_transition(
			from_stored(STATES, doc.state),
			from_stored(MODES, doc.mode),
			target,
			role=acting_role(frappe.get_roles()),
			reason=reason,
			gate_passed=passed,
			fallback=is_fallback(doc.action),
		)
	except TransitionRefused as refused:
		_refuse(refused)
	_apply(doc, reason.strip(), mode=target)
	if doc.docstatus == 1 and doc.state == STATES[RuleState.RELEASED]:
		frappe.db.after_commit.add(partial(evaluate_again_later, doc.company))
	return doc.mode


def evaluate_again_later(company: str) -> None:
	"""Schedules the first pass of the evaluation again after a change of mode in the company, after the commit of
	the change; the sweep takes up whatever it does not reach, so a queue that cannot be reached loses nothing."""
	try:
		frappe.enqueue(
			EVALUATE_AFTER_MODE_CHANGE,
			queue="default",
			job_id=f"automatisierungsbote:mode_change:{company}",
			deduplicate=True,
			company=company,
		)
	except Exception as error:
		frappe.logger("automatisierungsbote").info(
			log_line("enqueue_failed", company=company, error=type(error).__name__)
		)


def gate_subject(doc) -> GateSubject:
	"""What the gate counts for a version: its key and hash, and for a model step the template and its version and the
	set of the models of the company as its calls are recorded: the first and the second, if there is one, each by
	title and model id. Another model behind the same title, a second model, or one less starts from zero; a company
	with one model is counted exactly as it was before it could name a second. Where the template has a follow-up,
	its version as the registry holds it counts too, so that a new version of the follow-up starts from zero."""
	if doc.prompt_template:
		models = model_set_identity(
			flow_adapter.identity(name) for name in (model_of(doc.company), second_model_of(doc.company))
		)
		return GateSubject(
			doc.content_hash,
			doc.prompt_template,
			doc.template_version,
			models or "-",
			rule_key=doc.rule_key,
			follow_up_version=_follow_up_version(doc.prompt_template),
		)
	return GateSubject(doc.content_hash, rule_key=doc.rule_key)


def _follow_up_version(template: str) -> int | None:
	"""The version of the follow-up of a template as the registry holds it; None without a follow-up, or for a template
	the registry does not know, whose rule the release refuses anyway."""
	try:
		then = site_registry.registry().prompt_template(template).then
	except RegistryError:
		return None
	return then.version if then is not None else None


def gate_verdict(doc) -> GateVerdict:
	return hit_rate_gate(gate_subject(doc), shadow_records(doc.content_hash))


@frappe.whitelist()
def gate(rule: str) -> dict:
	"""The verdict of the hit-rate gate for a version, with its counts and a reason for each condition not met."""
	doc = frappe.get_doc(RULE, rule)
	doc.check_permission("read")
	verdict = gate_verdict(doc)
	return {
		"passed": verdict.passed,
		"counted": verdict.counted,
		"agreed": verdict.agreed,
		"ignored": verdict.ignored,
		"first": verdict.first.isoformat() if verdict.first else None,
		"last": verdict.last.isoformat() if verdict.last else None,
		"summary": _(messages.GATE_PASSED)
		if verdict.passed
		else _(messages.GATE_COUNT_ONE if verdict.counted == 1 else messages.GATE_COUNTS).format(
			verdict.counted, verdict.agreed
		),
		"reasons": [
			{"code": reason.code, "text": _(messages.GATE_REASONS[reason.code])} for reason in verdict.reasons
		],
	}


@frappe.whitelist(methods=["POST"])
def amend(rule: str) -> str:
	"""A new version of the key as a draft, with the content of this version and the next version number; returns
	its name. The version amended stays as it is until the new one is released."""
	source = _locked(rule)
	frappe.has_permission(RULE, "create", throw=True)
	access.only_managers()
	if source.docstatus == 0:
		frappe.throw(_(messages.AMEND_DRAFT))
	versions = frappe.db.sql(
		"select version, docstatus from `tabAutomation Rule` where rule_key = %s for update",
		source.rule_key,
		as_dict=True,
	)
	for row in versions:
		if row.docstatus == 0:
			frappe.throw(_(messages.DRAFT_EXISTS).format(row.version))
	draft = frappe.copy_doc(source, ignore_no_copy=False)
	draft.docstatus = 0
	draft.version = next_version(row.version for row in versions)
	draft.state = STATES[RuleState.DRAFT]
	draft.mode = MODES[amended_mode(from_stored(MODES, source.mode))]
	draft.content_hash = source.content_hash
	with writing():
		draft.insert()
	return draft.name


def _titled(name: str, title: str | None) -> str:
	return _(title) if title else name


def _triggers() -> list[dict]:
	registry = site_registry.registry()
	formatter = Formatter(translate=_)
	return [
		{"value": name, "label": trigger_text(name, registry, formatter)}
		for name in registry.names(Kind.TRIGGER)
	]


def _actions() -> list[dict]:
	registry = site_registry.registry()
	found = []
	for name in registry.names(Kind.ACTION):
		action = registry.action(name)
		entry = {
			"value": name,
			"label": _titled(name, action.title),
			"description": _(action.summary) if action.summary else "",
		}
		if action.fallback:
			entry["fallback"] = True
		found.append(entry)
	return found


def _checks(entries) -> list[dict]:
	"""The checks of registry entries or declarations, each by its translated title or its name."""
	found = []
	for entry in entries:
		check = getattr(entry, "declaration", entry)
		found.append({"value": entry.name, "label": _titled(entry.name, getattr(check, "title", None))})
	return found


def _templates() -> list[dict]:
	registry = site_registry.registry()
	found = []
	followers = registry.follow_ups()
	for name in registry.names(Kind.PROMPT_TEMPLATE):
		if name in followers:
			continue
		template = registry.prompt_template(name)
		found.append({"value": name, "label": _titled(name, template.title), "version": template.version})
	return found


def _fact(fact, observes: bool = False) -> dict:
	"""A fact for the form: its key, label and type, the values it offers or the document type of its values,
	whether its values are chosen from the rows, and the comparisons the form offers for it."""
	found = {"value": fact.key, "label": _(fact.label), "type": str(fact.type)}
	if fact.choices:
		found["choices"] = [{"value": value, "label": _(label)} for value, label in fact.choices]
	if fact.document_type:
		found["document_type"] = fact.document_type
	found["operators"] = list(offered(fact.type, chosen=bool(fact.choices or fact.document_type)))
	if observes:
		found["observed"] = True
	return found


@frappe.whitelist()
def rule_options(
	trigger: str | None = None,
	action: str | None = None,
	company: str | None = None,
	template: str | None = None,
	answer_as: str | None = None,
) -> dict:
	"""What the form of a rule offers: the triggers in words, the actions, checks and prompt templates the packs
	declare by their translated titles, each action with what it produces and, for a fallback, the mark `fallback`, which
	Change Mode never offers Automatic for, and each template with its version,
	whether the company allows model steps, which a company whose rules the user may not read never does, the facts
	of the trigger with their translated labels, the values each offers or the document type of its values, and
	those the answer of the model step adds, the comparisons each type of fact allows, and which values each
	comparison takes."""
	frappe.has_permission(RULE, "read", throw=True)
	registry = site_registry.registry()
	facts = []
	if trigger and trigger in registry.names(Kind.TRIGGER):
		observing = registry.fact_providers_for(trigger)
		facts = [
			_fact(fact, any(provider.observes(fact.key) for provider in observing))
			for fact in registry.facts(trigger)
		]
		step = model_step_of(
			{
				"prompt_template": template,
				"template_version": _template_version(template),
				"answer_as": answer_as,
			}
		)
		facts += [
			{"value": key, "label": _(messages.ANSWER_FACT).format(key), "type": str(fact_type)}
			for key, fact_type in answer_facts(step, registry, trigger).items()
		]
	checks = _checks(registry.entries(Kind.CHECK))
	if action and action in registry.names(Kind.ACTION):
		checks = _checks(registry.checks_for(action))
	return {
		"triggers": _triggers(),
		"actions": _actions(),
		"checks": checks,
		"templates": _templates(),
		"model_steps": _rules_readable(company) and model_steps_allowed(company),
		"facts": facts,
		"operators": {
			str(fact_type): [label for operator, label in OPERATORS.items() if operator in ALLOWED[fact_type]]
			for fact_type in FactType
		},
		"shapes": dict(SHAPES),
	}


def _template_version(name: str | None) -> int | None:
	try:
		return site_registry.registry().prompt_template(name).version  # type: ignore[arg-type]
	except RegistryError:
		return None


def expected_name(doc) -> str:
	return rule_name(doc.rule_key, doc.version)


def _declared(action: str | None) -> tuple:
	try:
		return site_registry.registry().action(action).parameters  # type: ignore[arg-type]
	except RegistryError:
		return ()


def _parameter(item, company: str | None) -> dict:
	"""A declared parameter for the form; a link also with its document type and the filters of its control."""
	found = {
		"key": item.key,
		"type": str(item.type),
		"label": _(item.label),
		"help": _(item.help) if item.help else "",
		"placeholders": [f"{{{name}}}" for name in item.placeholders],
		"placeholder_help": [
			{"name": f"{{{name}}}", "label": _(said)} for name, said in item.placeholder_help
		],
	}
	if item.type in LINK_TYPES:
		found["document_type"] = item.document_type
		found["filters"] = parameter_links.dialog_filters(item, company)
		found["unreadable"] = parameter_links.unreadable(item)
	return found


@frappe.whitelist()
def parameter_form(
	action: str | None = None, parameters: str | None = None, company: str | None = None
) -> dict:
	"""The parameters the action declares, with their translated labels and help, the value of each for its
	control, the documents the link parameters name by title as the reader may see them, and the other parameters
	as JSON. A link comes with its document type and the filters of its control, the company of the rule put in.
	Parameters that do not read have no values, and a problem. It reads only the declarations of the action, what
	the caller sends and the documents the links name, no rule."""
	frappe.has_permission(RULE, "read", throw=True)
	declared = _declared(action)
	form: dict = {
		"parameters": [_parameter(item, company) for item in declared],
		"values": None,
		"texts": None,
		"other": None,
		"problem": None,
	}
	try:
		values, other = editor_values(declared, parameters)
	except StoredValueError:
		form["problem"] = _(messages.PARAMETERS_UNREADABLE)
		return form
	formatter = _formatter()
	form["values"] = values
	form["texts"] = {
		item.key: linked_text(item, values[item.key], formatter)
		for item in declared
		if item.type in LINK_TYPES
	}
	form["other"] = written_json(other) if other else ""
	return form


@frappe.whitelist(methods=["POST"])
def parameters_from_form(
	action: str | None, values: str | dict, other: str | None = None, company: str | None = None
) -> dict:
	"""The text of the field Parameters from the controls of the form and the other parameters, or the problems in
	the language of the user, among them a document a link names that does not exist, is disabled or does not fit
	for a rule of the company. The rule itself is not changed: the form sets the field, and saving validates it.
	Like `parameter_form` it reads no rule. For whoever may write rules or create drafts, of the company when one is
	named."""
	if not frappe.has_permission(RULE, "write"):
		frappe.has_permission(RULE, "create", throw=True)
	if company:
		_require_rules_of(company)
	declared = _declared(action)
	parsed = frappe.parse_json(values) if isinstance(values, str) else values
	if not isinstance(parsed, dict):
		return {"problems": [_(messages.PARAMETERS_UNREADABLE)]}
	try:
		built = build_parameters(declared, parsed, other)
	except InvalidParameters as error:
		return {"problems": [parameter_links.problem_text(declared, problem) for problem in error.problems]}
	found = parameter_links.problems(declared, built, company)
	if found:
		return {"problems": found}
	return {"parameters": parameters_text(built), "problems": []}


def _why(item) -> str:
	"""Why a value is suggested, in the language of the user, a date as the user writes dates."""
	return _(item.why).format(
		*(formatdate(value) if isinstance(value, date) else value for value in item.detail)
	)


@frappe.whitelist()
def parameter_suggestions(
	action: str | None, company: str | None, conditions: str | list | None = None
) -> dict:
	"""The values the action suggests for the link parameters of a rule of the company with these conditions, each
	with why in the language of the user, the strongest first; nothing for an action that suggests none. For whoever
	may write or create the company's rules; the pack reads only what the user may read, and nothing is saved."""
	_require_rules_of(company)
	try:
		declared = site_registry.registry().action(action)  # type: ignore[arg-type]
	except RegistryError:
		return {"suggestions": {}}
	if declared.suggest_parameters is None:
		return {"suggestions": {}}
	parsed = frappe.parse_json(conditions) if isinstance(conditions, str) else conditions
	rows = [row for row in parsed if isinstance(row, dict)] if isinstance(parsed, list) else []
	found = offered_suggestions(declared, declared.suggest_parameters(company, rows))
	return {
		"suggestions": {
			key: [{"value": item.value, "why": _why(item)} for item in items] for key, items in found.items()
		}
	}


OBSERVED_ROWS = 5000
"""The most documents of the company that "Choose from the rows" reads, the latest first; with `observed.MAX_CHOICES`
it bounds both what the server reads and what the browser receives."""


def _require_rules_of(company: object) -> str:
	"""Refuses, without saying why, a person who may neither write nor create a rule of the company: judged by a new
	rule of the company, so that the User Permissions on Company apply as when the form is saved."""
	if not isinstance(company, str) or not company.strip() or not frappe.db.exists("Company", company):
		raise frappe.PermissionError
	document = frappe.new_doc(RULE)
	document.company = company
	if not (
		frappe.has_permission(RULE, "write", doc=document)
		or frappe.has_permission(RULE, "create", doc=document)
	):
		raise frappe.PermissionError
	return company


def _rules_readable(company: object) -> bool:
	"""Whether the user may read a rule of the company: judged by a new rule of the company, so that the User
	Permissions on Company apply as Frappe applies them to a rule of that company; never for a company that does not
	exist."""
	if not isinstance(company, str) or not company.strip() or not frappe.db.exists("Company", company):
		return False
	document = frappe.new_doc(RULE)
	document.company = company
	return bool(frappe.has_permission(RULE, "read", doc=document))


def _observer(trigger: object, fact: object, company: str, operator: object):
	"""The fact provider that observes the fact for the trigger, once the person may read the trigger's documents of
	the company: judged by a new document of the company, as the User Permissions on Company apply to it."""
	registry = site_registry.registry()
	try:
		declared = registry.trigger(trigger)  # type: ignore[arg-type]
	except RegistryError:
		frappe.throw(_(messages.TRIGGER_UNKNOWN).format(escape_html(str(trigger))))
	probe = frappe.new_doc(declared.document_type)
	probe.set(declared.company_field, company)
	if not frappe.has_permission(declared.document_type, "read", doc=probe):
		raise frappe.PermissionError
	provider = next(
		(item for item in registry.fact_providers_for(declared.name) if item.observes(fact)),  # type: ignore[arg-type]
		None,
	)
	if provider is None:
		frappe.throw(_(messages.OBSERVED_NOT_OFFERED).format(escape_html(str(fact))))
	if SHAPES.get(operator) not in ("one", "lines"):  # type: ignore[arg-type]
		frappe.throw(_(messages.OBSERVED_COMPARISON).format(escape_html(_(str(operator)))))
	return provider, next(item for item in provider.facts if item.key == fact)


def _seen(provider, company: str, fact: str) -> list:
	return list(provider.observe(company, fact, OBSERVED_ROWS))


@frappe.whitelist()
def observed_values(
	trigger: str, fact: str, company: str | None, operator: str, value: str | None = None
) -> dict:
	"""The values of an observed fact on the latest submitted documents of the company that the trigger evaluates,
	the most frequent first, each with the number of its rows, the kinds of document seen, the date of its latest
	and the name a person recognises it by, and the values of the condition, which are chosen. Each is listed in
	full. For whoever may write or create the company's rules and read its documents of the trigger."""
	_require_rules_of(company)
	provider, _declared = _observer(trigger, fact, company, operator)
	found, limited = observed.choices(_seen(provider, company, fact), condition_values(operator, value))
	for item in found:
		item["kinds"] = [_(kind) for kind in item["kinds"]]
	return {"values": found, "limited": limited, "rows": OBSERVED_ROWS}


@frappe.whitelist(methods=["POST"])
def apply_observed(
	trigger: str, fact: str, company: str | None, operator: str, values: str | list, value: str | None = None
) -> dict:
	"""The value of the condition from the values chosen: the values offered again that are among them, one per
	line for is one of, keeping the lines of the condition that stay chosen as they were typed. A value of nothing
	offered names nothing. Nothing is saved."""
	_require_rules_of(company)
	provider, _declared = _observer(trigger, fact, company, operator)
	current = condition_values(operator, value)
	offered = [*(item.value for item in _seen(provider, company, fact)), *current]
	parsed = frappe.parse_json(values) if isinstance(values, str) else values
	chosen = observed.chosen(parsed, offered)
	if not chosen:
		frappe.throw(_(messages.OBSERVED_NONE_CHOSEN))
	written = chosen_value(operator, value, chosen)
	if written is None:
		frappe.throw(_(messages.OBSERVED_ONE_ONLY).format(escape_html(_(operator))))
	return {"value": written}
