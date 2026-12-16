"""The facts of a document as they are now, asked once more right before an action that cannot be taken back is carried
out (`Action.fresh_facts`). A proposal may have waited for days, and what it rests on may be gone: the invoice is
cancelled, its PDF is another one. The document is read locked, so that a cancellation that runs at the same time is
seen or waits."""

import frappe

from automatisierungsbote.core.canonical import CanonicalError, canonical_json

GONE, NO_CASE, CHANGED = "gone", "no_case", "changed"


def _same(before: object, now: object) -> bool:
	try:
		return canonical_json({"value": before}) == canonical_json({"value": now})
	except CanonicalError, TypeError, ValueError:
		return False


def problem(registry, subject_type: str, subject: str, trigger: str, facts) -> tuple[str, str] | None:
	"""Why the facts a decision rests on no longer hold, with the names of those that changed, or None: the document is
	gone, its trigger no longer takes it, or a fact its providers give is another one now."""
	try:
		document = frappe.get_doc(subject_type, subject, for_update=True)
	except frappe.DoesNotExistError:
		return GONE, ""
	if registry.trigger(trigger).applies(document) is not True:
		return NO_CASE, ""
	changed = []
	for provider in registry.fact_providers_for(trigger):
		now = provider.provide(document)
		changed += [fact.key for fact in provider.facts if not _same(facts.get(fact.key), now.get(fact.key))]
	return (CHANGED, ", ".join(sorted(changed))) if changed else None
