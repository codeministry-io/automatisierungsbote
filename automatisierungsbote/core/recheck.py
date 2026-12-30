"""What the sweep does with an open decision once it has evaluated its document again without writing: whether the
new result differs in substance from the stored decision, and the reason a decision the sweep records names.

The substance of a decision is the part of its canonical content a person acts on:

- the outcome, the effective mode and whether it is executed;
- the rules it rests on, each with key, version and hash;
- the preview of the action as a whole, so the voucher with its accounts, amounts, sides, party, invoice and date,
  and whatever else the pack proposes, apart from what it computes only for the day of the evaluation and keeps
  under `OF_THE_DAY`, such as interest that grows by the day, so that a case that stays the same gets no new
  generation every day;
- every check with its name, whether it passed, its reason code and detail;
- the reasons with code and detail, without the reason of the sweep itself and without `fallback_yields`;
- for a model step, the template, its version, whether the answer was valid and the facts it added.

Not part of it: the format, the document, the generation, the facts, and of a model step the model, the facts sent,
the question, the raw answer and the duration. So facts that change without changing the result, a stored
decision the sweep recorded, and the same amount written otherwise (`7.50` and `7.5`) are no change. Nor is a
fallback rule that yields where it did not before: what a person acts on is unchanged, and a fallback rule that
matches most documents would otherwise give every open decision a new generation the day it is released.

Both sides are compared in their canonical JSON, so that what is stored and what was just evaluated are read the
same way."""

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from automatisierungsbote.core.decision import Decision
from automatisierungsbote.core.results import Reason

SWEEP_REASON = "sweep_result_changed"
"""The reason a decision names when the sweep recorded it because the result of its document changed."""
NOT_SUBSTANCE = frozenset({SWEEP_REASON, "fallback_yields"})
"""The reasons that are no part of the substance of a decision."""
OF_THE_DAY = "of_the_day"
"""The key of a preview that holds what an action computes only for the day of the evaluation; no part of the
substance."""


def _lasting(preview: object) -> object:
	if isinstance(preview, dict):
		return {key: value for key, value in preview.items() if key != OF_THE_DAY}
	return preview


def substance(content: Mapping[str, Any]) -> dict[str, object]:
	"""The substance of the canonical content of a decision, read as JSON; raises KeyError or TypeError for a
	content that is not of that form."""
	call = content["model_call"]
	return {
		"outcome": content["outcome"],
		"mode": content["mode"],
		"execute": content["execute"],
		"rules": [
			{"key": ref["key"], "version": ref["version"], "hash": ref["hash"]} for ref in content["rules"]
		],
		"preview": _lasting(content["preview"]),
		"checks": [
			{"check": item["check"], "passed": item["passed"], "code": item["code"], "detail": item["detail"]}
			for item in content["checks"]
		],
		"reasons": [
			{"code": item["code"], "detail": item["detail"]}
			for item in content["reasons"]
			if item["code"] not in NOT_SUBSTANCE
		],
		"model_step": None
		if call is None
		else {
			"template": call["template"],
			"template_version": call["template_version"],
			"answer": call["answer"],
			"answer_facts": call["answer_facts"],
		},
	}


def differs(stored: object, fresh: Decision) -> bool | None:
	"""Whether a fresh evaluation differs in substance from the stored decision, given as its canonical JSON; None
	when the stored form cannot be read, which leaves the decision as it is for a person."""
	try:
		before = substance(json.loads(stored))  # type: ignore[arg-type]
	except TypeError, ValueError, KeyError:
		return None
	return before != substance(json.loads(fresh.canonical_json()))


def rechecked(decision: Decision) -> Decision:
	"""The decision as the sweep records it: the same, with the reason that the sweep evaluated it again because
	the result changed."""
	if any(reason.code == SWEEP_REASON for reason in decision.reasons):
		return decision
	return replace(decision, reasons=(*decision.reasons, Reason("sweep_result_changed")))
