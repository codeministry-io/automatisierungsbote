"""The hit-rate gate: whether a rule version may go from `shadow` to `automatic`.

The gate reads plain records of shadow decisions: for whom they were made (the rule key and hash, and for a model
step the template, its version, the version of its follow-up and the model), when, whether the checks passed, and whether what the rule would have done
agreed with what a person finally did (`None` while nobody has handled the case). It counts only the records of
exactly the subject asked about, whose checks passed and which a person has handled; any change of the rule, the
template or the model is another subject, so it starts from zero. Two rules with the same content, such as the same
rule in two companies, have the same hash but different keys, so each needs its own evidence.

The gate passes when all of these hold:

- at least `minimum_decisions` counted decisions;
- the counted decisions span at least `minimum_months` calendar months, from the first to the last;
- the share of agreeing decisions is at least `minimum_agreement`;
- none of the last `clean_tail` counted decisions disagrees.

The defaults: for a deterministic rule 15 decisions over at least one month with full agreement; for a rule with a
model step 50 decisions over at least one month, 98 % agreement and no disagreement among the last 50. The verdict
explains itself with a reason for each condition that is not met."""

import calendar
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal

from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.results import Reason


class GateInputError(ValueError):
	"""Input the gate cannot judge: a malformed subject, record or parameter."""


@dataclass(frozen=True)
class GateSubject:
	"""What a count belongs to: the rule key and hash, and for a model step the template, its version and the model,
	and the version of the follow-up of the template where it has one (`follow_up_version`). The key is given by name,
	`rule_key=...`. A record of a decision whose follow-up was not asked, such as a document filed away, names no
	version of the follow-up and counts for any (`same_subject`)."""

	rule_hash: str
	template: str | None = None
	template_version: int | None = None
	model: str | None = None
	rule_key: str = field(kw_only=True)
	follow_up_version: int | None = field(default=None, kw_only=True)

	def __post_init__(self) -> None:
		if not isinstance(self.rule_hash, str) or len(self.rule_hash) != 64:
			raise GateInputError("a gate subject names the SHA-256 of the rule")
		if not is_name(self.rule_key):
			raise GateInputError("a gate subject names the key of the rule")
		step = (self.template, self.template_version, self.model)
		if any(part is not None for part in step) and not (
			is_name(self.template)
			and isinstance(self.template_version, int)
			and not isinstance(self.template_version, bool)
			and self.template_version >= 1
			and isinstance(self.model, str)
			and self.model.strip()
		):
			raise GateInputError(
				"a model step names its template, the template's version and the model, all three"
			)
		follow = self.follow_up_version
		if follow is not None and (
			self.template is None or isinstance(follow, bool) or not isinstance(follow, int) or follow < 1
		):
			raise GateInputError("the version of a follow-up is a number from 1, and only of a model step")

	@property
	def has_model_step(self) -> bool:
		return self.template is not None


@dataclass(frozen=True)
class ShadowRecord:
	subject: GateSubject
	decided_at: datetime
	checks_passed: bool
	agreed: bool | None


@dataclass(frozen=True)
class GateParameters:
	minimum_decisions: int
	minimum_months: int
	minimum_agreement: Decimal
	clean_tail: int

	def __post_init__(self) -> None:
		for label in ("minimum_decisions", "minimum_months", "clean_tail"):
			value = getattr(self, label)
			if not isinstance(value, int) or isinstance(value, bool) or value < 0:
				raise GateInputError(f"{label} is a whole number from 0 up")
		if self.minimum_decisions < 1:
			raise GateInputError("the gate needs at least one decision")
		if not isinstance(self.minimum_agreement, Decimal) or not Decimal(
			0
		) < self.minimum_agreement <= Decimal(1):
			raise GateInputError("the minimum agreement is a Decimal above 0 and at most 1")


DETERMINISTIC = GateParameters(
	minimum_decisions=15, minimum_months=1, minimum_agreement=Decimal(1), clean_tail=0
)
MODEL_STEP = GateParameters(
	minimum_decisions=50, minimum_months=1, minimum_agreement=Decimal("0.98"), clean_tail=50
)


@dataclass(frozen=True)
class GateVerdict:
	"""Whether the gate passed, the counts it rests on, and a reason for each condition not met."""

	passed: bool
	counted: int
	agreed: int
	ignored: int
	first: datetime | None
	last: datetime | None
	reasons: tuple[Reason, ...]


def same_subject(recorded: GateSubject, judged: GateSubject) -> bool:
	"""Whether a record counts for the subject judged: the same subject, where a record without a version of the
	follow-up, because its follow-up was not asked, stands for every version of it."""
	if recorded.follow_up_version is None:
		recorded = replace(recorded, follow_up_version=judged.follow_up_version)
	return recorded == judged


def add_months(moment: datetime, months: int) -> datetime:
	"""The same time a number of calendar months later; a day the month lacks becomes its last day."""
	index = moment.month - 1 + months
	year, month = moment.year + index // 12, index % 12 + 1
	day = min(moment.day, calendar.monthrange(year, month)[1])
	return moment.replace(year=year, month=month, day=day)


def _record_problem(record: object) -> str | None:
	if not isinstance(record, ShadowRecord) or not isinstance(record.subject, GateSubject):
		return "a shadow record is not a record of a gate subject"
	if not isinstance(record.decided_at, datetime) or record.decided_at.utcoffset() is None:
		return "a shadow record needs the time of its decision with a timezone"
	if not isinstance(record.checks_passed, bool) or record.agreed not in (True, False, None):
		return "a shadow record says whether its checks passed and whether the person agreed"
	return None


def hit_rate_gate(
	subject: GateSubject, records: Iterable[ShadowRecord], parameters: GateParameters | None = None
) -> GateVerdict:
	"""Judges the shadow decisions of one subject; the parameters default by whether it has a model step."""
	if not isinstance(subject, GateSubject):
		raise GateInputError("the gate judges a gate subject")
	if parameters is None:
		parameters = MODEL_STEP if subject.has_model_step else DETERMINISTIC
	if not isinstance(parameters, GateParameters):
		raise GateInputError("the parameters of the gate are not gate parameters")
	records = list(records)
	for record in records:
		problem = _record_problem(record)
		if problem is not None:
			raise GateInputError(problem)
	counted = sorted(
		(
			record
			for record in records
			if same_subject(record.subject, subject) and record.checks_passed and record.agreed is not None
		),
		key=lambda record: record.decided_at,
	)
	ignored = sum(1 for record in records if not same_subject(record.subject, subject))
	agreed = sum(1 for record in counted if record.agreed)
	first = counted[0].decided_at if counted else None
	last = counted[-1].decided_at if counted else None
	reasons = []
	if len(counted) < parameters.minimum_decisions:
		reasons.append(Reason("too_few_decisions", f"{len(counted)} of {parameters.minimum_decisions}"))
	if first is None or last is None or last < add_months(first, parameters.minimum_months):
		reasons.append(Reason("period_too_short", f"at least {parameters.minimum_months} calendar months"))
	if not counted or Decimal(agreed) < parameters.minimum_agreement * len(counted):
		reasons.append(Reason("agreement_too_low", f"{agreed} of {len(counted)} agreed"))
	tail = counted[-parameters.clean_tail :] if parameters.clean_tail else []
	if any(not record.agreed for record in tail):
		reasons.append(Reason("disagreement_in_last_decisions", f"among the last {parameters.clean_tail}"))
	return GateVerdict(
		passed=not reasons,
		counted=len(counted),
		agreed=agreed,
		ignored=ignored,
		first=first,
		last=last,
		reasons=tuple(reasons),
	)
