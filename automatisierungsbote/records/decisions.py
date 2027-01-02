"""The decision record of the core as the fields of the decision log (Automation Decision), and what is read back.

A decision is stored as it is: its facts, preview and reasons as canonical JSON, its checks as rows, its model call
as fields. The rule it rests on is named by key, version and hash when it rests on exactly one rule; a decision on
several rules (several match, or a candidate of several) names them in its reasons and links none.

The canonical JSON of the core and its digest are stored with the decision, and they hold every rule it rests on;
`verify_stored` checks the digest and that every field the decision was made with still says what the canonical
form says. What a person or the app did with the decision afterwards (executed, reviewed, undone, compared) is not
part of it.

A person who confirms or changes a proposal confirms it despite the checks that failed and bar only automation
(`Check.confirmation_only`), and may apply the remedy such a check offers. Both are recorded as what the person did,
in the reason of the review (`confirmation_record`): each check with its name, its reason and the sentence the person
read, and each document the remedy created.

What a person may still do with a decision follows from its fields alone: only an open proposal is confirmed,
changed or rejected, a candidate is only rejected, and only an executed decision that is not undone is undone.
A shadow decision that was not executed gets one comparison with what was done; another result later is refused
unless the document it was compared with is gone (cancelled or deleted). What may be done with a proposal also
depends on the other decisions about its document: only the latest evaluation is handled, and nothing more is
executed for a document while an executed decision about it stands.

A decision a person took by hand (origin Person) records the voucher a person posted or assigned for a document
outside the rules, with what the person was shown (`by_hand_preview`), as the next generation of the document. It is
stored as executed with that voucher as its result, so that nothing is executed or evaluated again for the document
while it stands, and so that it supersedes an open proposal of the document. It is not undone through the app: its
voucher is cancelled or unreconciled where it was posted, and the app records that it was undone (`by_hand_of` finds
the decision), with who, when and why, beside it as for any undo. A decision by hand that was undone no longer counts
as executed for its document: the document is open for the engine again.

A document is evaluated again in a new generation, one above the highest it has, and only while no executed
decision about it stands. The sweep evaluates it again by itself only while its latest decision is open: nothing was
ever executed for the document, apart from decisions by hand that were undone, no person handled the decision, it is
not certain, and it has no model step."""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.decision import Decision, Origin
from automatisierungsbote.core.drafts import DRAFT_CANCELLED, DRAFT_DELETED
from automatisierungsbote.core.gate import GateSubject, ShadowRecord
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.outcome import Outcome
from automatisierungsbote.core.results import Comparison
from automatisierungsbote.records.values import (
	AGREEMENTS,
	ANSWERS,
	MODES,
	ORIGINS,
	OUTCOMES,
	REVIEWS,
	Review,
	to_stored,
)

PROPOSAL = OUTCOMES[Outcome.PROPOSAL]
CANDIDATE = OUTCOMES[Outcome.CANDIDATE]
PROPOSAL_MODE = MODES[Mode.PROPOSAL]
PERSON = ORIGINS[Origin.PERSON]
RULE_ORIGIN = ORIGINS[Origin.RULE]
SHOWN_CANDIDATES = 50
"""The most candidates a decision by hand records as shown."""
SHOWN_REASONS = 20
"""The most reasons it records for one candidate."""
SHOWN_TEXT = 500
"""The most characters of one reason."""
SHOWN_DIGEST = 128
"""The most characters of the digest of the preview a person saw."""
SHOWN_KEYS = frozenset({"candidates", "chosen", "preview_digest"})
CANDIDATE_KEYS = frozenset({"rank", "kind", "reference", "reasons"})


def decision_fields(decision: Decision) -> dict[str, object]:
	"""The fields of the decision log for a decision, without its company and its link to the rule document."""
	single = decision.rules[0] if len(decision.rules) == 1 else None
	call = decision.model_call
	return {
		"origin": to_stored(ORIGINS, decision.origin),
		"subject_type": decision.subject.document_type,
		"subject": decision.subject.name,
		"generation": decision.generation,
		"outcome": to_stored(OUTCOMES, decision.outcome),
		"mode": to_stored(MODES, decision.mode),
		"executed": int(decision.execute),
		"rule_key": single.key if single else None,
		"rule_version": single.version if single else None,
		"rule_hash": single.hash if single else None,
		"facts": canonical_json(decision.facts),
		"preview": None if decision.preview is None else canonical_json(decision.preview),
		"reasons": canonical_json(
			[{"code": reason.code, "detail": reason.detail} for reason in decision.reasons]
		),
		"prompt_template": call.template if call else None,
		"template_version": call.template_version if call else None,
		"model": call.model if call else None,
		"model_answer": to_stored(ANSWERS, call.answer) if call else None,
		"duration_ms": call.duration_ms if call else None,
		"facts_sent": canonical_json(call.facts_sent) if call else None,
		"raw_answer": call.raw_answer if call else None,
		"canonical_json": decision.canonical_json(),
		"digest": decision.digest(),
	}


def check_rows(decision: Decision) -> list[dict[str, object]]:
	"""One row of Automation Decision Check per check result, in the order of the decision."""
	return [
		{
			"check_name": result.check,
			"passed": int(result.passed),
			"reason_code": result.reason.code,
			"detail": result.reason.detail,
		}
		for result in decision.checks
	]


def document_reference(value: object) -> tuple[str, str]:
	"""The document type and name of what an action created, from the mapping {"doctype", "name"} or a pair that
	`execute` returns; raises ValueError for anything else."""
	if isinstance(value, Mapping):
		value = (value.get("doctype"), value.get("name"))
	if (
		isinstance(value, tuple)
		and len(value) == 2
		and all(isinstance(part, str) and part.strip() for part in value)
	):
		return value[0], value[1]
	raise ValueError("reference_invalid")


def _counted(value: object, minimum: int) -> bool:
	return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _short(value: object, limit: int) -> bool:
	return isinstance(value, str) and bool(value.strip()) and len(value.strip()) <= limit


def _index(value: object, found: list) -> bool:
	return _counted(value, 0) and value < len(found)  # type: ignore[operator]


def _candidate(item: object) -> dict[str, object]:
	if not isinstance(item, Mapping) or set(item) != CANDIDATE_KEYS:
		raise ValueError("candidates")
	reference, reasons = item["reference"], item["reasons"]
	if (
		not _counted(item["rank"], 1)
		or not is_name(item["kind"])
		or not isinstance(reasons, list | tuple)
		or len(reasons) > SHOWN_REASONS
		or not all(_short(reason, SHOWN_TEXT) for reason in reasons)
	):
		raise ValueError("candidates")
	try:
		linked = None if reference is None else document_reference(reference)
	except ValueError:
		raise ValueError("candidates") from None
	return {
		"rank": item["rank"],
		"kind": item["kind"],
		"reference": None if linked is None else {"doctype": linked[0], "name": linked[1]},
		"reasons": [reason.strip() for reason in reasons],
	}


def shown_record(shown: object) -> dict[str, object]:
	"""What a person was shown before posting or assigning a voucher by hand, in the form a decision by hand stores:
	the candidates, each with its rank from 1, its kind as a plain name, the document it names or None and its reasons
	as the person read them; the index of the chosen candidate, a list of the distinct indexes of several chosen
	candidates, such as the invoices one payment pays, or None; and the digest of the preview the person saw. Raises
	ValueError with the part that is wrong ("shown", "candidates", "chosen", "preview_digest")."""
	if not isinstance(shown, Mapping) or set(shown) != SHOWN_KEYS:
		raise ValueError("shown")
	candidates = shown["candidates"]
	if not isinstance(candidates, list | tuple) or len(candidates) > SHOWN_CANDIDATES:
		raise ValueError("candidates")
	found = [_candidate(item) for item in candidates]
	chosen = shown["chosen"]
	if isinstance(chosen, list | tuple):
		if not chosen or len(set(chosen)) != len(chosen) or not all(_index(item, found) for item in chosen):
			raise ValueError("chosen")
		chosen = list(chosen)
	elif chosen is not None and not _index(chosen, found):
		raise ValueError("chosen")
	digest = shown["preview_digest"]
	if not _short(digest, SHOWN_DIGEST):
		raise ValueError("preview_digest")
	return {"candidates": found, "chosen": chosen, "preview_digest": digest.strip()}  # type: ignore[union-attr]


def by_hand_preview(result: object, shown: object) -> dict[str, object]:
	"""The preview of a decision by hand: the voucher the person posted or assigned, and what the person was shown;
	raises ValueError for a result that names no document or what `shown_record` refuses."""
	doctype, name = document_reference(result)
	return {"result": {"doctype": doctype, "name": name}, "shown": shown_record(shown)}


def by_hand_of(rows: Iterable[Mapping[str, object]], result: tuple[str, str]) -> tuple[str | None, bool]:
	"""The decision by hand among the decisions about a document that records this voucher, and whether it stands:
	the one that stands, else the latest one that was undone; (None, False) when none records the voucher."""
	found = [
		row
		for row in rows
		if row.get("origin") == PERSON and (row.get("result_type"), row.get("result_document")) == result
	]
	standing = [row for row in found if _standing(row)]
	if standing:
		return str(standing[0]["name"]), True
	if found:
		return str(max(found, key=lambda row: int(row.get("generation") or 0))["name"]), False  # type: ignore[call-overload]
	return None, False


def recorded_by_hand(rows: Iterable[Mapping[str, object]], result: tuple[str, str]) -> str | None:
	"""The decision by hand among the decisions about a document that records this voucher and stands, or None."""
	name, standing = by_hand_of(rows, result)
	return name if standing else None


DESPITE_KEYS = frozenset({"check", "code", "detail", "text"})
REMEDIED_KEYS = frozenset({"check", "doctype", "name"})


def confirmation_record(
	despite: Sequence[Mapping[str, str]], remedied: Sequence[Mapping[str, str]]
) -> str | None:
	"""What a person confirmed a proposal despite and what the confirmation recorded beside the booking, as the reason
	of the review stores it: canonical JSON of `{"despite": [{"check", "code", "detail", "text"}], "remedied":
	[{"check", "doctype", "name"}]}`, the text being the sentence the person read. None when there is neither."""
	if not despite and not remedied:
		return None
	return _dump({"despite": [dict(item) for item in despite], "remedied": [dict(item) for item in remedied]})


def _entries(value: object, keys: frozenset[str]) -> list[dict[str, str]] | None:
	if not isinstance(value, list) or not all(
		isinstance(item, dict) and set(item) == keys and all(isinstance(part, str) for part in item.values())
		for item in value
	):
		return None
	return value


def read_confirmation(value: object) -> dict[str, list[dict[str, str]]] | None:
	"""The record `confirmation_record` wrote, read back; None for any other reason of a review, such as the text of a
	rejection."""
	try:
		found = json.loads(value) if isinstance(value, str) else None
	except ValueError:
		return None
	if not isinstance(found, dict) or set(found) != {"despite", "remedied"}:
		return None
	despite, remedied = _entries(found["despite"], DESPITE_KEYS), _entries(found["remedied"], REMEDIED_KEYS)
	if despite is None or remedied is None:
		return None
	return {"despite": despite, "remedied": remedied}


def preview_digest(fields: Mapping[str, object]) -> str | None:
	"""The SHA-256 of the stored preview of a decision, which a person confirms as it was shown; None without one."""
	preview = fields.get("preview")
	if not isinstance(preview, str) or not preview:
		return None
	return hashlib.sha256(preview.encode("utf-8")).hexdigest()


def _version(value: object) -> int | None:
	if isinstance(value, str) and value.strip().isdigit():
		value = int(value)
	return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else None


def follow_up_of(row: Mapping[str, object]) -> tuple[bool, int | None]:
	"""Whether the canonical form of a decision can be read, and the version of the follow-up question its model call
	records; None for a readable form whose call has no follow-up, because it was not asked. The database may have read
	it already (`follow_up_valid`, `follow_up_then`, `follow_up_version`, as MariaDB's JSON functions give them);
	otherwise it is read from the form the same way. A form that is no JSON, or a follow-up without a version, is
	unreadable."""
	if "follow_up_valid" in row:
		if not row.get("follow_up_valid"):
			return False, None
		if not row.get("follow_up_then"):
			return True, None
		version = _version(row.get("follow_up_version"))
		return version is not None, version
	try:
		form = json.loads(row.get("canonical_json"))  # type: ignore[arg-type]
	except TypeError, ValueError:
		return False, None
	call = form.get("model_call") if isinstance(form, dict) else None
	if not isinstance(call, dict) or "then" not in call:
		return True, None
	then = call["then"]
	version = _version(then.get("template_version")) if isinstance(then, dict) else None
	return version is not None, version


def shadow_record(
	row: Mapping[str, object], *, checks_passed: bool, timezone: str, agreed: bool | None = None
) -> ShadowRecord:
	"""The record the hit-rate gate reads of a shadow decision: the rule key and hash and the model step it rests on,
	with the version of the follow-up its canonical form records (`follow_up_of`), and the time of its creation,
	which the site keeps in its own timezone. A model step whose form cannot be read is no evidence: it counts as
	checks that did not pass, not as a decision whose follow-up was not asked."""
	template = row.get("prompt_template") or None
	readable, follow_up = follow_up_of(row) if template else (True, None)
	subject = GateSubject(
		rule_key=row["rule_key"],  # type: ignore[arg-type]
		rule_hash=row["rule_hash"],  # type: ignore[arg-type]
		template=template,  # type: ignore[arg-type]
		template_version=row.get("template_version") if template else None,  # type: ignore[arg-type]
		model=row.get("model") if template else None,  # type: ignore[arg-type]
		follow_up_version=follow_up if template else None,
	)
	created: datetime = row["creation"]  # type: ignore[assignment]
	if agreed is None:
		agreed = {stored: value for value, stored in AGREEMENTS.items()}.get(row.get("shadow_agreement"))  # type: ignore[arg-type]
	return ShadowRecord(
		subject,
		created.replace(tzinfo=ZoneInfo(timezone)),
		checks_passed=checks_passed and readable,
		agreed=agreed,
	)


def _open_problem(fields: Mapping[str, object], outcomes: tuple[str, ...]) -> str | None:
	if fields.get("outcome") not in outcomes or fields.get("mode") != PROPOSAL_MODE:
		return "not_a_proposal"
	if fields.get("review"):
		return "already_reviewed"
	if fields.get("executed"):
		return "already_executed"
	return None


def confirm_problem(fields: Mapping[str, object]) -> str | None:
	"""Why a person may not confirm or change a decision, or None: it must be an open proposal of exactly one rule
	with a preview of its action. A decision on several rules has no preview either; it is named by its rules."""
	problem = _open_problem(fields, (PROPOSAL,))
	if problem:
		return problem
	if not fields.get("rule"):
		return "no_single_rule"
	if not fields.get("preview"):
		return "no_preview"
	return None


def reject_problem(fields: Mapping[str, object]) -> str | None:
	"""Why a person may not reject a decision, or None: it must be an open proposal or candidate."""
	return _open_problem(fields, (PROPOSAL, CANDIDATE))


def undo_problem(fields: Mapping[str, object]) -> str | None:
	"""Why a decision cannot be undone, or None: it must be executed, name what it created, and not be undone; a
	decision by hand is undone where its voucher was posted, not through the app."""
	if fields.get("origin") == PERSON:
		return "done_by_hand"
	if not fields.get("executed"):
		return "not_executed"
	if not fields.get("result_document"):
		return "no_result"
	if fields.get("undone_at"):
		return "already_undone"
	return None


def _standing(row: Mapping[str, object]) -> bool:
	"""Whether a decision was executed and not undone."""
	return bool(row.get("executed")) and not row.get("undone_at")


def _executed_for(row: Mapping[str, object]) -> bool:
	"""Whether a decision counts as executed for its document: executed, unless it is a decision by hand whose voucher
	was undone, which hands the document back to the engine."""
	return bool(row.get("executed")) and not (row.get("origin") == PERSON and row.get("undone_at"))


def next_generation(rows: Iterable[Mapping[str, object]]) -> int:
	"""The generation of the next evaluation of a document: one above the highest of its decisions, 1 for the
	first."""
	return max((int(row["generation"]) for row in rows), default=0) + 1  # type: ignore[call-overload]


def reevaluation_problem(rows: Iterable[Mapping[str, object]]) -> str | None:
	"""Why a document may not be evaluated again, or None: an executed decision about it that is not undone."""
	return "executed_not_undone" if any(_standing(row) for row in rows) else None


def recheck_problem(fields: Mapping[str, object], rows: Iterable[Mapping[str, object]]) -> str | None:
	"""Why the sweep does not evaluate the document of a decision again, or None when the decision is open: the
	latest of its document (`rows`, which may hold the decision itself), nothing executed for the document, also
	nothing undone since except a decision by hand, not handled by a person, not certain, without a model step, and not a proposal left by an
	execution that failed, which is never tried again."""
	others = [row for row in rows if row.get("name") != fields.get("name")]
	if any(int(row["generation"]) > int(fields["generation"]) for row in others):  # type: ignore[call-overload]
		return "superseded"
	if fields.get("executed") or any(_executed_for(row) for row in others):
		return "subject_executed"
	if fields.get("review"):
		return "reviewed"
	if fields.get("outcome") == OUTCOMES[Outcome.CERTAIN]:
		return "certain"
	if fields.get("prompt_template"):
		return "model_step"
	if "execution_failed" in _reason_codes(fields.get("reasons")):
		return "execution_failed"
	return None


def _reason_codes(value: object) -> set[str]:
	"""The codes of the reasons of a decision as the log stores them; none for a value of another form."""
	try:
		items = json.loads(value) if isinstance(value, str) else None
	except ValueError:
		return set()
	if not isinstance(items, list):
		return set()
	return {item.get("code") for item in items if isinstance(item, Mapping)}  # type: ignore[misc]


def subject_problem(fields: Mapping[str, object], rows: Iterable[Mapping[str, object]]) -> str | None:
	"""Why a proposal may not be executed on account of the other decisions about its document (`rows`, which may
	hold the proposal itself), or None: a later evaluation supersedes it, or another decision was executed and is
	not undone."""
	others = [row for row in rows if row.get("name") != fields.get("name")]
	if any(int(row["generation"]) > int(fields["generation"]) for row in others):  # type: ignore[call-overload]
		return "superseded"
	if any(_standing(row) for row in others):
		return "subject_handled"
	return None


@dataclass(frozen=True)
class IntegrityProblem:
	"""What does not hold of a stored decision: a code the desk translates and the field it is about."""

	code: str
	field: str = ""


# The fields a decision is made with, in the order they are checked; what happens to it later is not among them.
MADE_WITH = (
	"origin",
	"subject_type",
	"subject",
	"generation",
	"outcome",
	"mode",
	"rule_key",
	"rule_version",
	"rule_hash",
	"facts",
	"preview",
	"reasons",
	"prompt_template",
	"template_version",
	"model",
	"model_answer",
	"duration_ms",
	"facts_sent",
	"raw_answer",
)


def _dump(value: object) -> str:
	return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _expected(content: Mapping) -> tuple[dict[str, object], list[dict[str, object]]]:
	"""The fields and check rows a decision with this canonical content is stored with."""
	rules = content["rules"]
	single = rules[0] if len(rules) == 1 else None
	call = content["model_call"]
	fields = {
		"origin": to_stored(ORIGINS, content.get("origin", Origin.RULE)),
		"subject_type": content["subject"]["document_type"],
		"subject": content["subject"]["name"],
		"generation": content["generation"],
		"outcome": to_stored(OUTCOMES, content["outcome"]),
		"mode": to_stored(MODES, content["mode"]),
		"rule_key": single["key"] if single else None,
		"rule_version": single["version"] if single else None,
		"rule_hash": single["hash"] if single else None,
		"facts": _dump(content["facts"]),
		"preview": None if content["preview"] is None else _dump(content["preview"]),
		"reasons": _dump(content["reasons"]),
		"prompt_template": call["template"] if call else None,
		"template_version": call["template_version"] if call else None,
		"model": call["model"] if call else None,
		"model_answer": to_stored(ANSWERS, call["answer"]) if call else None,
		"duration_ms": call["duration_ms"] if call else None,
		"facts_sent": _dump(call["facts_sent"]) if call else None,
		"raw_answer": call["raw_answer"] if call else None,
	}
	rows = [
		{
			"check_name": item["check"],
			"passed": int(item["passed"]),
			"reason_code": item["code"],
			"detail": item["detail"],
		}
		for item in content["checks"]
	]
	return fields, rows


def _same(stored: object, expected: object) -> bool:
	"""An empty field reads back as nothing, a number field without a value as 0."""
	if expected is None:
		return stored in (None, "", 0)
	return stored == expected


def verify_stored(
	fields: Mapping[str, object], rows: Sequence[Mapping[str, object]]
) -> tuple[IntegrityProblem, ...]:
	"""Whether a stored decision is as it was made: its digest is the SHA-256 of its canonical JSON, and every field
	and check row it was made with says what the canonical form says. Empty when it holds."""
	text, digest = fields.get("canonical_json"), fields.get("digest")
	if not isinstance(text, str) or not text or not isinstance(digest, str) or not digest:
		return (IntegrityProblem("canonical_missing"),)
	problems = []
	if hashlib.sha256(text.encode("utf-8")).hexdigest() != digest:
		problems.append(IntegrityProblem("digest_mismatch"))
	try:
		expected, expected_rows = _expected(json.loads(text))
	except ValueError, TypeError, KeyError, IndexError:
		return (*problems, IntegrityProblem("canonical_invalid"))
	# A decision without a stored origin is one of a rule.
	fields = {**fields, "origin": fields.get("origin") or RULE_ORIGIN}
	problems += [
		IntegrityProblem("field_differs", name)
		for name in MADE_WITH
		if not _same(fields.get(name), expected[name])
	]
	found_rows = [
		{key: row.get(key) for key in ("check_name", "passed", "reason_code", "detail")} for row in rows
	]
	if [{key: row[key] or "" for key in row} for row in found_rows] != [
		{key: row[key] or "" for key in row} for row in expected_rows
	]:
		problems.append(IntegrityProblem("field_differs", "checks"))
	return tuple(problems)


def draft_of(fields: Mapping[str, object]) -> tuple[str, str] | None:
	"""The draft a decision still waits for, as (document type, name): a proposal in the mode Proposal that is not
	executed, reviewed or compared and names a document in its compared fields, which a decision of a draft action
	uses for the draft from the moment it is made until a person submits, deletes or cancels it; None otherwise."""
	if (
		fields.get("mode") != PROPOSAL_MODE
		or fields.get("executed")
		or fields.get("review")
		or fields.get("shadow_agreement") not in (None, "", AGREEMENTS[None])
	):
		return None
	doctype, name = fields.get("compared_type"), fields.get("compared_document")
	return (str(doctype), str(name)) if doctype and name else None


def draft_submission(
	comparison: Comparison | None,
	draft: tuple[str, str],
	*,
	by: str,
	at: datetime,
	now: datetime,
) -> dict[str, object]:
	"""The fields a decision gets when a person submitted its draft (`by`, `at`): executed, with the submitted document
	as its result; reviewed as confirmed when the comparer says the draft agrees with the proposal or cannot judge it,
	and as changed, with the fields that differ as the own values, when it disagrees; and the comparison, when a comparer
	made one, which the hit-rate gate reads."""
	values: dict[str, object] = {
		"executed": 1,
		"result_type": draft[0],
		"result_document": draft[1],
		"review": REVIEWS[Review.CONFIRMED],
		"reviewed_by": by,
		"reviewed_at": at,
	}
	if comparison is None:
		return values
	values |= {
		"shadow_agreement": AGREEMENTS[comparison.agreed],
		"comparison_basis": comparison.reason.code,
		"compared_type": comparison.compared_with[0],  # type: ignore[index]
		"compared_document": comparison.compared_with[1],  # type: ignore[index]
		"compared_at": now,
	}
	if comparison.agreed is False:
		values["review"] = REVIEWS[Review.CHANGED]
		if comparison.differences:
			values["review_values"] = canonical_json(
				{
					"differences": [
						{"field": item.field, "proposed": item.proposed, "submitted": item.submitted}
						for item in comparison.differences
					]
				}
			)
	return values


DRAFT_REJECTIONS = {
	DRAFT_DELETED: "The draft {doctype} {name} was deleted.",
	DRAFT_CANCELLED: "The draft {doctype} {name} was cancelled.",
}
"""What a decision says when its draft was deleted or cancelled, which counts as a rejection."""


def draft_rejection(code: str, draft: tuple[str, str], *, by: str, at: datetime) -> dict[str, object]:
	"""The fields a decision gets when its draft was deleted or cancelled instead of submitted: rejected, by the user
	the engine acted as, with the fact as the reason, and disagreeing for the hit-rate gate, with the code as the
	basis. The draft is no longer named; a code that is no rejection raises ValueError."""
	if code not in DRAFT_REJECTIONS:
		raise ValueError("draft_rejection_unknown")
	return {
		"review": REVIEWS[Review.REJECTED],
		"reviewed_by": by,
		"reviewed_at": at,
		"review_reason": DRAFT_REJECTIONS[code].format(doctype=draft[0], name=draft[1]),
		"shadow_agreement": AGREEMENTS[False],
		"comparison_basis": code,
		"compared_type": None,
		"compared_document": None,
		"compared_at": at,
	}


def comparison_problem(
	fields: Mapping[str, object],
	agreed: bool,
	basis: str,
	compared: tuple[str, str] | None,
	*,
	previous_gone: bool = False,
) -> str | None:
	"""Why a shadow comparison cannot be recorded on a decision, "unchanged" when it is the one recorded already, or
	None. A decision is compared when it was made in shadow and not executed, once: another result is refused unless
	the document it was compared with is gone (`previous_gone`)."""
	if fields.get("mode") != MODES[Mode.SHADOW]:
		return "not_in_shadow"
	if fields.get("executed"):
		return "already_executed"
	current = fields.get("shadow_agreement")
	if current in (None, "", AGREEMENTS[None]):
		return None
	recorded = (
		current,
		fields.get("comparison_basis"),
		fields.get("compared_type"),
		fields.get("compared_document"),
	)
	asked = (AGREEMENTS[agreed], basis, *(compared or (None, None)))
	if recorded == asked:
		return "unchanged"
	return None if previous_gone else "already_compared"


def withdrawal_problem(fields: Mapping[str, object], *, previous_gone: bool) -> str | None:
	"""Why the comparison of a shadow decision cannot be withdrawn, "unchanged" when it has none, or None. It is
	withdrawn, so that the decision is compared again, only once the document it was compared with is gone."""
	if fields.get("mode") != MODES[Mode.SHADOW]:
		return "not_in_shadow"
	if fields.get("executed"):
		return "already_executed"
	if fields.get("shadow_agreement") in (None, "", AGREEMENTS[None]):
		return "unchanged"
	return None if previous_gone else "already_compared"


def latest_after(rows: Iterable[Mapping[str, object]], generation: int) -> str | None:
	"""The name of the latest evaluation of a document after the given one, or None while there is none."""
	later = [
		row
		for row in rows
		if isinstance(row.get("generation"), int) and row["generation"] > generation  # type: ignore[operator]
	]
	return str(max(later, key=lambda row: row["generation"])["name"]) if later else None  # type: ignore[arg-type,return-value]
