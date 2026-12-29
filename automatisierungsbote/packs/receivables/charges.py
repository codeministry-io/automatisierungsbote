"""The charges of a reminder the pack makes, without Frappe: from which day the Dunning carries default interest, and
how much of the flat sum of its Dunning Type it claims. The Dunning Type sets the amounts and the rate; the pack only
decides the start of the interest and that the flat sum is claimed once for an invoice.

**Interest.** ERPNext lets the interest of each row of a Dunning run from the due date of the invoice, or from the
date of an earlier Dunning whose charges were paid. A reminder sent after the due date is what puts the customer in
default where the due date was not agreed by contract, so the pack lets the interest run from the day after the first
reminder of the invoice (`interest_start`); a rule whose due dates are agreed by contract lets it run from the due date
as ERPNext does. Interest never starts before the day ERPNext computed: interest up to a paid Dunning is not charged
twice.

**Flat sum.** ERPNext takes the fee of the Dunning Type for every new Dunning. A later reminder of an invoice repeats
what the earlier one claimed and is still unpaid, so that paying the latest settles the earlier ones (ERPNext marks
an earlier Dunning as superseded by a paid later one that claims at least as much). The flat sum is therefore claimed
once: the first reminder with a fee claims the fee of its type; a later one claims what is left unpaid of the flat sum
claimed before, at most the fee of its own type, and nothing once it has been paid (`flat_sum`). A payment of the
charges of an earlier Dunning counts towards its flat sum first."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal


def interest_start(first_reminder: date | None, *, from_due_date: bool) -> date | None:
	"""The first day of interest the pack sets, or None to leave the day ERPNext computed: from the due date, or for
	an invoice that has had no reminder yet."""
	if from_due_date or first_reminder is None:
		return None
	return first_reminder + timedelta(days=1)


def interest_from(computed: date, start: date | None) -> date:
	"""The first day of interest of a row: the later of the day ERPNext computed and the day the pack sets."""
	return computed if start is None or computed >= start else start


def interest_days(start: date, posting_date: date) -> int:
	"""The days of interest of a row up to the date of the Dunning; none before it starts."""
	return max((posting_date - start).days, 0)


@dataclass(frozen=True)
class EarlierCharge:
	"""A submitted Dunning of the invoice before the new one: its flat sum and what was paid of its charges, both in
	the currency of the company."""

	fee: Decimal
	paid: Decimal


def flat_sum(type_fee: Decimal, earlier: Iterable[EarlierCharge]) -> Decimal:
	"""The flat sum the new Dunning claims, in the currency of the company: the fee of its type when no earlier Dunning
	of the invoice claimed one; otherwise what is left unpaid of the flat sum claimed before, at most the fee of its
	type."""
	charged = [item for item in earlier if item.fee > 0]
	if not charged:
		return max(type_fee, Decimal(0))
	claimed = max(item.fee for item in charged)
	paid = sum((max(item.paid, Decimal(0)) for item in charged), Decimal(0))
	return max(min(type_fee, claimed - paid), Decimal(0))
