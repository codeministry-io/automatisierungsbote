"""What a person did with a case the rules only measured, without Frappe: the comparison of a shadow decision of the
receivables pack with the Dunnings of its invoice.

A Dunning of the proposed level or a higher one for the case rows, which a person made, agrees with the decision; the
level of a Dunning is the level of its Dunning Type in Forderungsbote. A case settled before any such Dunning
disagrees: the rule would have dunned a customer whom the person did not dun. Anything else waits."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.display import Sentence
from automatisierungsbote.core.results import Agreement, Comparison, Reason
from automatisierungsbote.packs.receivables.facts import WHOLE_INVOICE


@dataclass(frozen=True)
class Reminder:
	"""A submitted Dunning of the invoice: its name, its date, when it was made, the level of its Dunning Type and the
	rows of the payment schedule it names (`""` for an invoice without one)."""

	name: str
	posting_date: date
	creation: str
	level: int
	rows: tuple[str, ...] = (WHOLE_INVOICE,)


SENTENCES = {
	"reminded": "A person made a Dunning of this level.",
	"settled_without_reminder": "The invoice was settled before a person made a Dunning of this level.",
	"not_reminded_yet": "Nobody has made a Dunning of this level yet.",
}
TEXTS = tuple(SENTENCES.values())


def explain(code: str) -> Sentence | None:
	"""The sentence of the reason of a comparison of the pack."""
	text = SENTENCES.get(code)
	return Sentence(text) if text else None


def judge(preview: Mapping[str, object], reminders: Iterable[Reminder], outstanding: Decimal) -> Comparison:
	"""The comparison of the preview of a Dunning with the Dunnings of its invoice and what is still outstanding on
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
