"""The charges of a reminder the pack makes, without Frappe: from which day each row of the Dunning carries default
interest, and how much of the flat sum of its Dunning Type it claims. The Dunning Type sets the amounts and the rate;
the pack only decides the start of the interest and that the flat sum is claimed once for an invoice.

**Interest.** ERPNext names in `interest_from` of a row of a Dunning the last day without interest: the days of
interest are the date of the Dunning less that day. ERPNext takes the due date of the row, or the date of an earlier
Dunning whose charges were paid. A reminder sent after the due date is what puts the customer in default where the due
date was not agreed by contract; the first day of default is the day after the reminder (§ 286 Abs. 1 and § 187 Abs. 1
BGB). So the pack sets `interest_from` of each row to the date of its own first reminder (`interest_start`): a row that
has had no reminder yet, because this Dunning is its first, carries no interest. A rule whose due dates are agreed by
contract keeps the day ERPNext computed. Interest never starts before the day ERPNext computed, so interest up to a
paid Dunning is not charged twice.

**Flat sum.** ERPNext takes the fee of the Dunning Type for every new Dunning. A later reminder of the same rows
repeats what the earlier one claimed and is still unpaid, so that paying the latest is meant to settle the earlier ones
(ERPNext marks an earlier Dunning as superseded by a paid later one that claims at least as much for the same rows).
The pack therefore claims the flat sum once for an invoice (`flat_sum`): the first reminder with a fee claims the fee
of its type; a later reminder of the same rows only what is left unpaid of the flat sum claimed for them, at most the
fee of its own type, and nothing once it has been paid; and a reminder of other rows of an invoice that has had a
flat sum claimed claims none. A payment of the charges of an earlier Dunning counts towards its flat sum first."""

from datetime import date
from decimal import Decimal


def interest_start(first_reminder: date | None, posting_date: date, *, from_due_date: bool) -> date | None:
	"""The last day without interest of a row, or None to leave the day ERPNext computed: the date of the row's first
	reminder, or the date of this Dunning for a row that has had none."""
	if from_due_date:
		return None
	return first_reminder or posting_date


def interest_from(computed: date, start: date | None) -> date:
	"""The last day without interest of a row: the later of the day ERPNext computed and the day the pack sets."""
	return computed if start is None or computed >= start else start


def interest_days(start: date, posting_date: date) -> int:
	"""The days of interest of a row up to the date of the Dunning, counted as ERPNext counts them."""
	return max((posting_date - start).days, 0)


def flat_sum(type_fee: Decimal, claimed: Decimal, paid: Decimal, other_rows: Decimal) -> Decimal:
	"""The flat sum a new Dunning claims, in the currency of the company: `claimed` and `paid` are the flat sum claimed
	before for the same rows and what was paid of those charges, `other_rows` the flat sum claimed before for other
	rows of the invoice."""
	if claimed > 0:
		return max(min(type_fee, claimed - max(paid, Decimal(0))), Decimal(0))
	if other_rows > 0:
		return Decimal(0)
	return max(type_fee, Decimal(0))
