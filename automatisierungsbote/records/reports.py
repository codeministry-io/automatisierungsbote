"""What the reports of the app show, computed from plain records of the decision log and the rules.

The site reads the decisions, rules and their history into mappings with the fieldnames of the DocTypes and hands
them here; nothing here reads or writes the site. Every figure is defined by one function:

- `monthly` counts the decisions of a range per month of the document's date, rule key, version and currency:
  made, executed without a person, executed after a person confirmed or changed them, rejected, undone, the sum of
  the amounts of the executed ones without their sign, and for a rule with a model step the valid answers and how
  many of them agreed in shadow. A total per currency follows; nothing is ever added across currencies.
- `postings` lists every executed decision of the range, undone ones included, in a stable order.
- `shadow` counts the shadow decisions of each rule version as agreed, disagreed (also by the basis of the
  comparison) and pending, beside the verdict of the hit-rate gate; `disagreements` lists the disagreeing ones.
- `history` reads the changes of state and mode of a rule version from its Version log, `last_mode_change` the time
  of its latest change of mode, and `register` lists every rule version with who made and released it, how it was suspended or retired, and its decisions.

Amounts are the amounts of the documents as the trigger of their pack describes them (`presentation.document_amount`),
exactly, as `Decimal`. A date is the date of the document a decision is about, which the site gives as
`document_date`."""

import calendar
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from automatisierungsbote.core.display import Formatter
from automatisierungsbote.core.gate import GateVerdict
from automatisierungsbote.core.registry import Registry
from automatisierungsbote.messages import GATE_REASONS, REPORT_GATE_COUNTS, REPORT_GATE_PASSED
from automatisierungsbote.records.presentation import comparison_basis, document_amount, proposal_headline

NO_SINGLE_RULE = "No single rule"
TOTAL = "Total"
AUTOMATIC, CONFIRMED, CHANGED, REJECTED = "Automatic", "Confirmed", "Changed", "Rejected"
SHADOW, AGREED, DISAGREED, VALID = "Shadow", "Agreed", "Disagreed", "Valid"
SUSPENDED, RETIRED, RELEASED, DRAFT = "Suspended", "Retired", "Released", "Draft"
HASH_LENGTH = 12
"""How many characters of the content hash a list shows; the register shows all of it."""


def _column(fieldname: str, label: str, fieldtype: str, options: str | None = None, width: int = 120) -> dict:
	column: dict[str, object] = {
		"fieldname": fieldname,
		"label": label,
		"fieldtype": fieldtype,
		"width": width,
	}
	if options:
		column["options"] = options
	return column


MONTHLY_COLUMNS = (
	_column("month", "Month", "Data", width=90),
	_column("rule_key", "Rule Key", "Data", width=200),
	_column("rule_version", "Version", "Int", width=80),
	_column("rule", "Rule", "Link", "Automation Rule", 160),
	_column("currency", "Currency", "Link", "Currency", 80),
	_column("decisions", "Decisions", "Int", width=100),
	_column("automatic", "Executed Automatically", "Int"),
	_column("confirmed", "Confirmed", "Int", width=100),
	_column("changed", "Changed", "Int", width=100),
	_column("rejected", "Rejected", "Int", width=100),
	_column("undone", "Undone", "Int", width=100),
	_column("executed_amount", "Executed Amount", "Currency", "currency", 140),
	_column("model_answers", "Model Answers", "Int"),
	_column("model_agreed", "Answers Agreed in Shadow", "Int", width=140),
)
POSTING_COLUMNS = (
	_column("posting_date", "Posting Date", "Date", width=100),
	_column("voucher_type", "Voucher Type", "Link", "DocType", 120),
	_column("voucher", "Voucher", "Dynamic Link", "voucher_type", 160),
	_column("subject_type", "Document Type", "Link", "DocType", 120),
	_column("subject", "Document", "Dynamic Link", "subject_type", 160),
	_column("amount", "Amount", "Currency", "currency"),
	_column("currency", "Currency", "Link", "Currency", 80),
	_column("rule_key", "Rule Key", "Data", width=200),
	_column("rule_version", "Version", "Int", width=80),
	_column("content_hash", "Content Hash", "Data", width=120),
	_column("execution", "Executed", "Data", width=110),
	_column("executed_by", "Executed By", "Link", "User", 180),
	_column("executed_at", "Executed At", "Datetime", width=160),
	_column("undone", "Undone", "Check", width=80),
	_column("undone_by", "Undone By", "Link", "User", 180),
	_column("undone_at", "Undone At", "Datetime", width=160),
	_column("undo_reason", "Reason for the Undo", "Data", width=200),
	_column("decision", "Decision", "Link", "Automation Decision", 140),
)
SHADOW_COLUMNS = (
	_column("rule_key", "Rule Key", "Data", width=200),
	_column("rule_version", "Version", "Int", width=80),
	_column("rule", "Rule", "Link", "Automation Rule", 220),
	_column("basis", "Basis of the Comparison", "Data", width=260),
	_column("shadow", "Shadow Decisions", "Int", width=200),
	_column("agreed", "Agreed", "Int", width=150),
	_column("disagreed", "Disagreed", "Int", width=110),
	_column("pending", "Pending", "Int", width=110),
	_column("gate", "Hit-Rate Gate", "Data", width=260),
	_column("gate_reasons", "Why Not", "Data", width=320),
)
DISAGREEMENT_COLUMNS = (
	_column("decided_at", "Decided At", "Datetime", width=160),
	_column("decision", "Decision", "Link", "Automation Decision", 140),
	_column("subject_type", "Document Type", "Link", "DocType", 120),
	_column("subject", "Document", "Dynamic Link", "subject_type", 160),
	_column("rule_key", "Rule Key", "Data", width=200),
	_column("rule_version", "Version", "Int", width=80),
	_column("proposed", "Proposed", "Data", width=320),
	_column("compared_type", "Compared Document Type", "Link", "DocType", 120),
	_column("compared_document", "Posted Instead", "Dynamic Link", "compared_type", 160),
	_column("difference", "First Difference", "Data", width=260),
	_column("compared_at", "Compared At", "Datetime", width=160),
)
REGISTER_COLUMNS = (
	_column("rule", "Rule", "Link", "Automation Rule", 160),
	_column("rule_key", "Rule Key", "Data", width=200),
	_column("rule_version", "Version", "Int", width=80),
	_column("title", "Title", "Data", width=200),
	_column("state", "Rule State", "Data", width=100),
	_column("mode", "Rule Mode", "Data", width=100),
	_column("trigger", "Trigger", "Data", width=180),
	_column("action", "Action", "Data", width=160),
	_column("content_hash", "Content Hash", "Data", width=200),
	_column("created_by", "Created By", "Link", "User", 180),
	_column("created_at", "Created At", "Datetime", width=160),
	_column("released_by", "Released By", "Link", "User", 180),
	_column("released_at", "Released At", "Datetime", width=160),
	_column("ended", "Suspended or Retired", "Data", width=120),
	_column("ended_at", "Suspended or Retired At", "Datetime", width=160),
	_column("ended_reason", "Reason", "Data", width=220),
	_column("decisions", "Decisions", "Int", width=100),
	_column("first_decision", "First Decision", "Date", width=110),
	_column("last_decision", "Last Decision", "Date", width=110),
	_column("held_for_models", "Held for Models", "Int", width=110),
)
TRANSIT_COLUMNS = (
	_column("line", "Line", "Data", width=240),
	_column("date", "Date", "Date", width=100),
	_column("bank_transaction", "Bank Transaction", "Link", "Bank Transaction", 160),
	_column("bank_account", "Bank Account", "Link", "Bank Account", 180),
	_column("direction", "Direction", "Data", width=100),
	_column("amount", "Amount", "Currency", "currency", 130),
	_column("currency", "Currency", "Link", "Currency", 80),
	_column("days_open", "Days Open", "Int", width=90),
	_column("voucher_type", "Voucher Type", "Link", "DocType", 120),
	_column("voucher", "Voucher", "Dynamic Link", "voucher_type", 160),
	_column("decision", "Decision", "Link", "Automation Decision", 140),
)
ALL_COLUMNS = (
	MONTHLY_COLUMNS,
	POSTING_COLUMNS,
	SHADOW_COLUMNS,
	DISAGREEMENT_COLUMNS,
	REGISTER_COLUMNS,
	TRANSIT_COLUMNS,
)

TEXTS = tuple(
	dict.fromkeys(
		(
			*(column["label"] for columns in ALL_COLUMNS for column in columns),
			NO_SINGLE_RULE,
			TOTAL,
			AUTOMATIC,
			CONFIRMED,
			CHANGED,
			SUSPENDED,
			RETIRED,
		)
	)
)
"""Every English text of the reports, for the test of the translations."""


def columns(spec: Iterable[Mapping[str, object]], translate: Callable[[str], str]) -> list[dict[str, object]]:
	"""The columns of a report with their labels in the language of the user."""
	return [dict(column) | {"label": translate(str(column["label"]))} for column in spec]


def month_range(start: date | None, end: date | None, today: date) -> tuple[date, date]:
	"""The whole months from the month of `start` to the month of `end`: the first day of the one and the last day
	of the other. Without `start`, the previous month of `today`; without `end`, the month of `today`."""
	if start is None:
		start = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
	end = end or today
	last = end.replace(day=calendar.monthrange(end.year, end.month)[1])
	return start.replace(day=1), last


def month_ends(first: date, last: date) -> tuple[date, ...]:
	"""The last day of each month from the month of `first` to the month of `last`."""
	found = []
	day = first.replace(day=1)
	while day <= last:
		found.append(day.replace(day=calendar.monthrange(day.year, day.month)[1]))
		day = found[-1] + timedelta(days=1)
	return tuple(found)


def execution(fields: Mapping[str, object]) -> str | None:
	"""How an executed decision was executed: without a person, or after a person confirmed or changed it."""
	if not fields.get("executed"):
		return None
	review = fields.get("review")
	return review if review in (CONFIRMED, CHANGED) else AUTOMATIC  # type: ignore[return-value]


def _month(fields: Mapping[str, object]) -> str:
	day = fields.get("document_date")
	return day.strftime("%Y-%m") if isinstance(day, date) else ""


def _version(fields: Mapping[str, object]) -> int | None:
	version = fields.get("rule_version")
	return version if isinstance(version, int) and not isinstance(version, bool) and version else None


@dataclass
class _Counts:
	decisions: int = 0
	automatic: int = 0
	confirmed: int = 0
	changed: int = 0
	rejected: int = 0
	undone: int = 0
	executed_amount: Decimal | None = None
	model_answers: int | None = None
	model_agreed: int | None = None

	def add(self, fields: Mapping[str, object], amount: Decimal | None) -> None:
		self.decisions += 1
		how = execution(fields)
		if how is not None:
			self.automatic += how == AUTOMATIC
			self.confirmed += how == CONFIRMED
			self.changed += how == CHANGED
			self.undone += bool(fields.get("undone_at"))
			if amount is not None:
				self.executed_amount = (self.executed_amount or Decimal(0)) + abs(amount)
		self.rejected += fields.get("review") == REJECTED
		if fields.get("prompt_template"):
			valid = fields.get("model_answer") == VALID
			agreed = valid and fields.get("mode") == SHADOW and fields.get("shadow_agreement") == AGREED
			self.model_answers = (self.model_answers or 0) + valid
			self.model_agreed = (self.model_agreed or 0) + agreed

	def merge(self, other: _Counts) -> None:
		for name in ("decisions", "automatic", "confirmed", "changed", "rejected", "undone"):
			setattr(self, name, getattr(self, name) + getattr(other, name))
		for name in ("executed_amount", "model_answers", "model_agreed"):
			value = getattr(other, name)
			if value is not None:
				setattr(self, name, (getattr(self, name) or 0) + value)

	def row(self) -> dict[str, object]:
		return dict(vars(self))


def monthly(
	decisions: Iterable[Mapping[str, object]], registry: Registry, translate: Callable[[str], str]
) -> list[dict[str, object]]:
	"""The counts per month, rule key, version and currency, and a total per currency."""
	groups: dict[tuple, _Counts] = {}
	for fields in decisions:
		money = document_amount(fields, registry)
		currency = (money.currency or "") if money is not None else ""
		key = (
			_month(fields),
			str(fields.get("rule_key") or ""),
			_version(fields),
			fields.get("rule") or None,
		)
		groups.setdefault((*key, currency), _Counts()).add(fields, money.amount if money else None)
	rows, totals = [], {}
	for (month, key, version, rule, currency), counts in sorted(
		groups.items(), key=lambda item: (item[0][0], not item[0][1], item[0][1], item[0][2] or 0, item[0][4])
	):
		rows.append(
			{
				"month": month,
				"rule_key": key or translate(NO_SINGLE_RULE),
				"rule_version": version,
				"rule": rule,
				"currency": currency,
			}
			| counts.row()
		)
		totals.setdefault(currency, _Counts()).merge(counts)
	for currency, counts in sorted(totals.items()):
		rows.append(
			{
				"month": "",
				"rule_key": translate(TOTAL),
				"rule_version": None,
				"rule": None,
				"currency": currency,
			}
			| counts.row()
		)
	return rows


def _text(value: object) -> str | None:
	return value if isinstance(value, str) and value else None


def _moment(value: object) -> datetime | None:
	return value if isinstance(value, datetime) else None


def postings(
	decisions: Iterable[Mapping[str, object]],
	vouchers: Mapping[tuple[str, str], Mapping[str, object]],
	registry: Registry,
	translate: Callable[[str], str],
) -> list[dict[str, object]]:
	"""Every executed decision with its voucher, its document, its amount, its rule and how, by whom and when it was
	executed and undone, by posting date, time of execution and name. The posting date is that of the voucher, or the
	document's date where the voucher has none; for a decision a person executed, the person and the time of the
	review, otherwise the user and the time that created the voucher."""
	rows = []
	for fields in decisions:
		how = execution(fields)
		if how is None:
			continue
		voucher_type, voucher = str(fields.get("result_type") or ""), str(fields.get("result_document") or "")
		made = vouchers.get((voucher_type, voucher), {})
		posting_date = made.get("posting_date") or fields.get("document_date")
		money = document_amount(fields, registry)
		person = how != AUTOMATIC
		rows.append(
			{
				"posting_date": posting_date if isinstance(posting_date, date) else None,
				"voucher_type": voucher_type or None,
				"voucher": voucher or None,
				"subject_type": fields.get("subject_type"),
				"subject": fields.get("subject"),
				"amount": money.amount if money else None,
				"currency": (money.currency or None) if money else None,
				"rule_key": fields.get("rule_key") or None,
				"rule_version": _version(fields),
				"content_hash": str(fields.get("rule_hash") or "")[:HASH_LENGTH] or None,
				"execution": translate(how),
				"executed_by": fields.get("reviewed_by") if person else made.get("owner"),
				"executed_at": _moment(fields.get("reviewed_at") if person else made.get("creation")),
				"undone": 1 if fields.get("undone_at") else 0,
				"undone_by": fields.get("undone_by") or None,
				"undone_at": _moment(fields.get("undone_at")),
				"undo_reason": fields.get("undo_reason") or None,
				"decision": fields.get("name"),
			}
		)

	def order(row: Mapping[str, object]) -> tuple:
		day, moment = row["posting_date"], row["executed_at"]
		return (day is None, day or date.min, moment is None, moment or datetime.min, str(row["decision"]))

	return sorted(rows, key=order)


def gate_texts(verdict: GateVerdict | None, translate: Callable[[str], str]) -> tuple[str, str]:
	"""The verdict of the hit-rate gate in short words that fit the column of the report, and the reasons it does not
	pass, which the rule's own dialog says in sentences."""
	if verdict is None:
		return "", ""
	if verdict.passed:
		return translate(REPORT_GATE_PASSED), ""
	reasons = "; ".join(translate(GATE_REASONS.get(reason.code, reason.code)) for reason in verdict.reasons)
	return translate(REPORT_GATE_COUNTS).format(verdict.counted, verdict.agreed), reasons


def _shadow_decisions(decisions: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
	return [fields for fields in decisions if fields.get("mode") == SHADOW and fields.get("rule_key")]


def shadow(
	decisions: Iterable[Mapping[str, object]],
	verdicts: Mapping[str, GateVerdict | None],
	registry: Registry,
	formatter: Formatter,
) -> list[dict[str, object]]:
	"""Per rule key and version: the shadow decisions, how many agreed, disagreed and are pending, the verdict of the
	gate; below each, one row per basis of the disagreeing ones with its sentence and count, the most frequent
	first."""
	groups: dict[tuple, dict] = {}
	for fields in _shadow_decisions(decisions):
		key = (str(fields["rule_key"]), _version(fields), fields.get("rule") or None)
		group = groups.setdefault(
			key, {"counts": dict.fromkeys(("agreed", "disagreed", "pending"), 0), "bases": {}}
		)
		agreement = fields.get("shadow_agreement")
		bucket = "agreed" if agreement == AGREED else "disagreed" if agreement == DISAGREED else "pending"
		group["counts"][bucket] += 1
		if bucket == "disagreed":
			code = str(fields.get("comparison_basis") or "")
			count, text = group["bases"].get(code, (0, comparison_basis(fields, registry, formatter)))
			group["bases"][code] = (count + 1, text)
	rows = []
	for (key, version, rule), group in sorted(groups.items(), key=lambda item: (item[0][0], item[0][1] or 0)):
		counts = group["counts"]
		gate, why = gate_texts(verdicts.get(rule) if rule else None, formatter.translate)
		rows.append(
			{
				"rule_key": key,
				"rule_version": version,
				"rule": rule,
				"basis": None,
				"shadow": sum(counts.values()),
				**counts,
				"gate": gate,
				"gate_reasons": why,
				"indent": 0,
			}
		)
		for code, (count, text) in sorted(group["bases"].items(), key=lambda item: (-item[1][0], item[0])):
			rows.append(
				{
					"rule_key": key,
					"rule_version": version,
					"rule": rule,
					"basis": text or code or None,
					"disagreed": count,
					"indent": 1,
				}
			)
	return rows


def disagreements(
	decisions: Iterable[Mapping[str, object]], registry: Registry, formatter: Formatter
) -> list[dict[str, object]]:
	"""Every shadow decision that disagreed: what was proposed, the document posted instead and the first difference
	in words, by the time of the decision and its name. The site may give the action of the rule as `action`."""
	rows = [
		{
			"decided_at": _moment(fields.get("creation")),
			"decision": fields.get("name"),
			"subject_type": fields.get("subject_type"),
			"subject": fields.get("subject"),
			"rule_key": fields.get("rule_key"),
			"rule_version": _version(fields),
			"proposed": proposal_headline(fields, registry, formatter, _text(fields.get("action"))) or None,
			"compared_type": fields.get("compared_type") or None,
			"compared_document": fields.get("compared_document") or None,
			"difference": comparison_basis(fields, registry, formatter) or None,
			"compared_at": _moment(fields.get("compared_at")),
		}
		for fields in _shadow_decisions(decisions)
		if fields.get("shadow_agreement") == DISAGREED
	]
	return sorted(rows, key=lambda row: (row["decided_at"] or datetime.min, str(row["decision"])))


@dataclass(frozen=True)
class Event:
	"""A change of a rule version as its Version log records it: the release, a change of state or of mode, with
	who made it, when, the reason in force, and the state or mode before and after as stored."""

	kind: str
	at: datetime | None
	by: str | None
	reason: str | None = None
	before: str | None = None
	after: str | None = None


RELEASE, SUSPEND, RESUME, RETIRE, DISCARD, STATE, MODE = (
	"released",
	"suspended",
	"resumed",
	"retired",
	"discarded",
	"state",
	"mode",
)


def _changes(data: object) -> dict[str, tuple[object, object]]:
	try:
		changed = json.loads(data).get("changed") if isinstance(data, str) else None
	except ValueError, AttributeError:
		return {}
	if not isinstance(changed, list):
		return {}
	return {
		item[0]: (item[1], item[2])
		for item in changed
		if isinstance(item, list | tuple) and len(item) >= 3 and isinstance(item[0], str)
	}


def _state_kind(before: object, after: object) -> str:
	if after == SUSPENDED:
		return SUSPEND
	if after == RELEASED and before == SUSPENDED:
		return RESUME
	if after == RETIRED:
		return DISCARD if before == DRAFT else RETIRE
	return STATE


def _word(readings: Mapping[str, str], value: object) -> str | None:
	if not isinstance(value, str) or not value:
		return None
	return readings.get(value, value)


def history(versions: Sequence[Mapping[str, object]], readings: Mapping[str, str]) -> tuple[Event, ...]:
	"""The release and the changes of state and mode of a rule version from its Version log, oldest first.

	The log writes a state or mode in the language of whoever changed it; `readings` maps each such word back to the
	stored option, and a word it does not know is kept as written. A change of state or mode carries the reason in
	force, which is the last value of the field Reason for the Last Change: the log records that field only when it
	changes."""
	reason: str | None = None
	events = []
	for version in versions:
		changes = _changes(version.get("data"))
		at, by = _moment(version.get("creation")), version.get("owner")
		by = by if isinstance(by, str) else None
		if "change_reason" in changes:
			value = changes["change_reason"][1]
			reason = value if isinstance(value, str) and value else None
		docstatus = changes.get("docstatus")
		if docstatus is not None and docstatus[1] == 1:
			events.append(Event(RELEASE, at, by, None, DRAFT, RELEASED))
		elif "state" in changes:
			before, after = (_word(readings, value) for value in changes["state"])
			events.append(Event(_state_kind(before, after), at, by, reason, before, after))
		if "mode" in changes:
			before, after = (_word(readings, value) for value in changes["mode"])
			events.append(Event(MODE, at, by, reason, before, after))
	return tuple(events)


def last_mode_change(versions: Sequence[Mapping[str, object]]) -> datetime | None:
	"""The time of the latest change of mode in the Version log of a rule version, whatever the order of the log;
	None when the log records none with a time."""
	return max(
		(event.at for event in history(versions, {}) if event.kind == MODE and event.at is not None),
		default=None,
	)


def _day(value: object) -> date | None:
	if isinstance(value, datetime):
		return value.date()
	return value if isinstance(value, date) else None


def register(
	rules: Iterable[Mapping[str, object]],
	histories: Mapping[str, Sequence[Event]],
	stats: Mapping[str, Mapping[str, object]],
	translate: Callable[[str], str],
	labels: Mapping[str, str] | None = None,
) -> list[dict[str, object]]:
	"""Every rule version by key and version: what it is, who made and released it, the change that suspended or
	retired it with its reason, and how many decisions rest on it with the days of the first and the last, and how many of them were held because the models of the company had no record for the gate (`gate_not_met_for_models`). The
	trigger and the action read by `labels`, by their names, as the form of a rule offers them."""
	labels = labels or {}
	rows = []
	for rule in sorted(rules, key=lambda item: (str(item.get("rule_key") or ""), item.get("version") or 0)):
		name = str(rule.get("name") or "")
		events = histories.get(name, ())
		released = next((event for event in reversed(events) if event.kind == RELEASE), None)
		state = rule.get("state")
		ended = None
		if state in (SUSPENDED, RETIRED):
			ended = next(
				(
					event
					for event in reversed(events)
					if event.kind in (SUSPEND, RETIRE, DISCARD) and event.after == state
				),
				None,
			)
		counted = stats.get(name, {})
		rows.append(
			{
				"rule": name,
				"rule_key": rule.get("rule_key"),
				"rule_version": rule.get("version"),
				"title": rule.get("title"),
				"state": translate(str(state)) if state else None,
				"mode": translate(str(rule.get("mode"))) if rule.get("mode") else None,
				"trigger": labels.get(str(rule.get("rule_trigger")), rule.get("rule_trigger")),
				"action": labels.get(str(rule.get("action")), rule.get("action")),
				"content_hash": rule.get("content_hash"),
				"created_by": rule.get("owner"),
				"created_at": _moment(rule.get("creation")),
				"released_by": released.by if released else None,
				"released_at": released.at if released else None,
				"ended": translate(str(state)) if ended else None,
				"ended_at": ended.at if ended else None,
				"ended_reason": ended.reason if ended else None,
				"decisions": counted.get("count") or 0,
				"first_decision": _day(counted.get("first")),
				"last_decision": _day(counted.get("last")),
				"held_for_models": counted.get("held") or 0,
			}
		)
	return rows


def _calls(content: object) -> list[Mapping[str, object]]:
	"""The readings a decision asked of a model, of its model step and of the question that follows it."""
	if not isinstance(content, Mapping) or not isinstance(content.get("model_call"), Mapping):
		return []
	call = content["model_call"]
	follow = call.get("then") if isinstance(call.get("then"), Mapping) else {}  # type: ignore[union-attr]
	return [
		item
		for item in [*(call.get("readings") or []), *(follow.get("readings") or [])]  # type: ignore[union-attr]
		if isinstance(item, Mapping) and not item.get("reused")
	]


def model_use(decisions: Iterable[Mapping[str, object]]) -> list[dict[str, object]]:
	"""The use of the models per day the decision was made, rule key, version and model, from the readings each
	decision recorded: how many decisions asked, how many requests, how many of them reported no tokens, how many gave
	no valid answer (whether or not the case needed it), the tokens of
	the requests and the answers as the providers reported them (None where none reported any), and the seconds the
	requests took. A reading read again from an earlier call asked no model and is not counted. Each decision is a
	mapping with `creation`, `rule_key`, `rule_version` and `canonical_json`."""
	groups: dict[tuple, dict[str, object]] = {}
	for decision in decisions:
		try:
			content = json.loads(str(decision.get("canonical_json") or ""))
		except ValueError:
			continue
		seen: set[tuple] = set()
		for item in _calls(content):
			key = (
				_day(decision.get("creation")),
				decision.get("rule_key") or NO_SINGLE_RULE,
				decision.get("rule_version") if decision.get("rule_key") else None,
				str(item.get("model") or ""),
			)
			row = groups.setdefault(
				key,
				{
					"day": key[0],
					"rule_key": key[1],
					"rule_version": key[2],
					"model": key[3],
					"decisions": 0,
					"requests": 0,
					"requests_without_tokens": 0,
					"requests_failed": 0,
					"tokens_in": None,
					"tokens_out": None,
					"seconds": Decimal(0),
				},
			)
			if key not in seen:
				seen.add(key)
				row["decisions"] += 1  # type: ignore[operator]
			row["requests"] += 1  # type: ignore[operator]
			reported = False
			for name in ("tokens_in", "tokens_out"):
				value = item.get(name)
				if isinstance(value, int) and not isinstance(value, bool):
					row[name] = (row[name] or 0) + value  # type: ignore[operator]
					reported = True
			row["requests_without_tokens"] += 0 if reported else 1  # type: ignore[operator]
			row["requests_failed"] += 0 if item.get("answer") == "valid" else 1  # type: ignore[operator]
			row["seconds"] += Decimal(int(item.get("duration_ms") or 0)) / 1000  # type: ignore[operator]
	return sorted(
		groups.values(),
		key=lambda row: (row["day"], str(row["rule_key"]), row["rule_version"] or 0, row["model"]),
	)
