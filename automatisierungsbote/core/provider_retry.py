"""A model provider that cannot be reached for a while, pure: which failures of a model step pass by themselves, the
attempt a case is at, when it is due again, and the reason its decision names while it waits and once the attempts
are spent.

A failure passes by itself when the provider could not be reached, was busy or rate limited, or did not answer in
time (`TRANSIENT`); a refusal of the request, an answer that is no answer and every other reason do not, and are left
to a person as before. A case whose model step failed so waits (`WAITING`, with its attempt and when it is tried
again) and the sweep evaluates it again once it is due, after a wait that doubles from 15 minutes; after `ATTEMPTS`
attempts it waits no more and is held for a person (`EXHAUSTED`). The first attempt and the five that follow it end
about eight hours after the first, within the day after which the engine takes up a failed evaluation again."""

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from automatisierungsbote.core.results import Reason

TRANSIENT = frozenset({"model_provider_unavailable", "model_timeout"})
"""The reasons of a model step that may pass by themselves."""
PROVIDER_FAILURES = frozenset({*TRANSIENT, "model_provider_error"})
"""The reasons of a model step that name a failure of the provider, which the health of the engine shows."""
OPTIONAL_FAILED = "model_optional_failed"
"""The reason of a decision whose optional question gave no answer (`PromptTemplate.optional`): the case went on
without it, and the detail is the reason the question would have had, `<code>: <detail>`. It never waits for the
provider, because the case did not need the answer."""
WAITING = "model_provider_waiting"
EXHAUSTED = "model_provider_exhausted"
BACKOFF_MINUTES = (15, 30, 60, 120, 240)
"""The wait after each attempt but the last, in minutes."""
ATTEMPTS = len(BACKOFF_MINUTES) + 1
MOMENT = "%Y-%m-%d %H:%M"


def transient(reasons: Iterable[Reason]) -> Reason | None:
	"""The first reason of a decision that may pass by itself, or None."""
	return next((reason for reason in reasons if reason.code in TRANSIENT), None)


def provider_failure(reasons: Iterable[Reason]) -> Reason | None:
	"""The first failure of a provider a decision names: that of its model step, or that of an optional question inside
	`OPTIONAL_FAILED`; None where it names none."""
	for reason in reasons:
		if reason.code in PROVIDER_FAILURES:
			return reason
		if reason.code == OPTIONAL_FAILED:
			code, _, detail = reason.detail.partition(": ")
			if code in PROVIDER_FAILURES:
				return Reason(code, detail)
	return None


def attempt_of(earlier: Sequence[Sequence[str]]) -> int:
	"""The attempt an evaluation is, from the reason codes of the earlier decisions about the document, the latest
	first: one more than those that waited for the provider one after the other."""
	count = 0
	for codes in earlier:
		if WAITING not in codes:
			break
		count += 1
	return count + 1


def due(attempt: int, at: datetime) -> datetime | None:
	"""When a case whose attempt `attempt` was made at `at` is tried again; None after the last attempt."""
	if not 1 <= attempt < ATTEMPTS:
		return None
	return at + timedelta(minutes=BACKOFF_MINUTES[attempt - 1])


def verdict(reasons: Iterable[Reason], attempt: int, at: datetime) -> Reason | None:
	"""The reason a decision made at `at` adds when its model step failed in a way that may pass: that it waits, with
	its attempt and when it is tried again, or, after the last attempt, that it waits no more. None otherwise."""
	failed = transient(reasons)
	if failed is None:
		return None
	again = due(attempt, at)
	if again is None:
		return Reason(EXHAUSTED, f"{attempt} attempts, the last at {at.strftime(MOMENT)} ({failed.code})")
	return Reason(WAITING, f"attempt {attempt} of {ATTEMPTS}, next at {again.strftime(MOMENT)}")
