"""Reasons, check results and comparisons: the small values in which the core explains what it decided.

A reason has a code and a detail. The code is a plain name and may be logged; the detail is text for the person who
reviews a case, may name what the case is about, and is stored with the decision but never logged."""

from dataclasses import dataclass, field
from enum import StrEnum

from automatisierungsbote.core.names import is_name


class InvalidResult(ValueError):
	"""A reason or check result that is not well formed."""


class CaseChanged(Exception):
	"""An execution an action refuses because its case is no longer as the decision saw it, such as an amount paid
	since or a preview computed for another day, with a plain code. The engine records the decision again as a
	proposal with the reason `case_changed`, which the sweep looks at again like any open decision, and a person's
	confirmation has the case evaluated again instead of executing it."""

	def __init__(self, code: str, detail: str = "") -> None:
		super().__init__(detail or code)
		self.code = code


@dataclass(frozen=True)
class Reason:
	"""Why something was decided: a plain code for logs and statistics, and a detail for the reviewer."""

	code: str
	detail: str = field(default="", repr=False)

	def __post_init__(self) -> None:
		if not is_name(self.code):
			raise InvalidResult(f"the reason code {self.code!r} is not a valid name")
		if not isinstance(self.detail, str):
			raise InvalidResult(f"the detail of the reason {self.code!r} is not a string")


@dataclass(frozen=True)
class CheckResult:
	"""The result of one check: its name, whether it passed, and the reason it gives either way."""

	check: str
	passed: bool
	reason: Reason

	def __post_init__(self) -> None:
		if not is_name(self.check):
			raise InvalidResult(f"the check name {self.check!r} is not a valid name")
		if not isinstance(self.passed, bool):
			raise InvalidResult(f"the check {self.check!r} did not say passed or failed")
		if not isinstance(self.reason, Reason):
			raise InvalidResult(f"the check {self.check!r} gave no reason")


class Agreement(StrEnum):
	"""Whether what a rule would have done in shadow agrees with what was done since, or cannot be told yet."""

	AGREED = "agreed"
	DISAGREED = "disagreed"
	PENDING = "pending"


def _is_reference(value: object) -> bool:
	return (
		isinstance(value, tuple)
		and len(value) == 2
		and all(isinstance(part, str) and part.strip() for part in value)
		and ":" not in value[0]
	)


@dataclass(frozen=True)
class FieldDifference:
	"""One field in which what a person submitted differs from what a rule proposed: the field as the person reads
	it, and both values as text; a value that is not there is the empty text."""

	field: str
	proposed: str
	submitted: str

	def __post_init__(self) -> None:
		if not isinstance(self.field, str) or not self.field.strip():
			raise InvalidResult("a field difference names the field")
		if not isinstance(self.proposed, str) or not isinstance(self.submitted, str):
			raise InvalidResult(f"the values of the field difference {self.field!r} are not text")


@dataclass(frozen=True)
class Comparison:
	"""What a pack's comparer says about a subject with a shadow decision: agreed, disagreed or pending, the reason
	either way, and the document it compared with, as (document type, name), which it names exactly when it agrees
	or disagrees. A disagreement may name, in `differences`, the fields in which the two documents differ."""

	agreement: Agreement
	reason: Reason
	compared_with: tuple[str, str] | None = None
	differences: tuple[FieldDifference, ...] = ()

	def __post_init__(self) -> None:
		try:
			object.__setattr__(self, "agreement", Agreement(self.agreement))
		except ValueError:
			raise InvalidResult(f"{self.agreement!r} is not agreed, disagreed or pending") from None
		if not isinstance(self.reason, Reason):
			raise InvalidResult("a comparison gives a reason")
		if self.agreement == Agreement.PENDING:
			if self.compared_with is not None:
				raise InvalidResult("a pending comparison names no document")
		elif not _is_reference(self.compared_with):
			raise InvalidResult("an agreed or disagreed comparison names the document it compared with")
		if not isinstance(self.differences, tuple) or not all(
			isinstance(item, FieldDifference) for item in self.differences
		):
			raise InvalidResult("the differences of a comparison are a tuple of field differences")
		if self.differences and self.agreement != Agreement.DISAGREED:
			raise InvalidResult("only a disagreement names the fields that differ")

	@property
	def agreed(self) -> bool | None:
		"""True or False once it can be told, None while it is pending."""
		return None if self.agreement == Agreement.PENDING else self.agreement == Agreement.AGREED
