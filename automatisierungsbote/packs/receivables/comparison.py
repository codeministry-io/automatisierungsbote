"""What a person did with a case the rules only measured, without Frappe: the comparison of a shadow decision of the
receivables pack with the reminders of its invoice.

A reminder of the proposed level or a higher one for the case rows, which a person made, agrees with the decision. A
case settled before any such reminder disagrees: the rule would have reminded a customer whom the person did not
remind. Anything else waits."""

from collections.abc import Iterable, Mapping
from decimal import Decimal

from automatisierungsbote.core.display import Sentence
from automatisierungsbote.core.results import Agreement, Comparison, Reason
from automatisierungsbote.packs.receivables.facts import WHOLE_INVOICE, Reminder

SENTENCES = {
	"reminded": "A person sent a reminder of this level.",
	"settled_without_reminder": "The invoice was settled before a person sent a reminder of this level.",
	"not_reminded_yet": "Nobody has sent a reminder of this level yet.",
}
TEXTS = tuple(SENTENCES.values())


def explain(code: str) -> Sentence | None:
	"""The sentence of the reason of a comparison of the pack."""
	text = SENTENCES.get(code)
	return Sentence(text) if text else None


def judge(preview: Mapping[str, object], reminders: Iterable[Reminder], outstanding: Decimal) -> Comparison:
	"""The comparison of the preview of a reminder with the reminders of its invoice and what is still outstanding on
	the case rows."""
	level, invoice = preview.get("level"), preview.get("invoice")
	if not isinstance(level, int) or not isinstance(invoice, str):
		return Comparison(Agreement.PENDING, Reason("not_reminded_yet"))
	rows = set(preview.get("rows") or (WHOLE_INVOICE,))
	sent = sorted(
		(item for item in reminders if item.level >= level and rows & set(item.rows)),
		key=lambda item: (item.posting_date, item.creation, item.name),
	)
	if sent:
		return Comparison(Agreement.AGREED, Reason("reminded", sent[0].name), ("Dunning", sent[0].name))
	if outstanding <= 0:
		return Comparison(Agreement.DISAGREED, Reason("settled_without_reminder"), ("Sales Invoice", invoice))
	return Comparison(Agreement.PENDING, Reason("not_reminded_yet"))
