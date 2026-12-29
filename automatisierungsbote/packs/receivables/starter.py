"""The starter rules of the receivables pack, as data that a manager loads into a company as drafts in the mode
Shadow (`receivables_rules.load_starter_rules`). There are three levels, the first in two rules:

- **Payment reminder** (level 1) for a row of the payment schedule that is overdue for more than 4 days, that is from
  the fifth day after its due date, and has had no reminder yet; **Payment reminder of an invoice without payment
  schedule** for an invoice without one, such as an opening invoice. Neither claims a fee or interest: their Dunning
  Type must be one without charges. A case overdue for more than 60 days is only proposed (`max_automatic_days`).
- **First dunning letter** (level 2) for a reminder of level 1 that is unresolved after more than 13 days, that is from
  the fourteenth day after it was sent. Its Dunning Type claims the flat sum and the default interest, which runs from
  the day after the first reminder of each row.
- **Second dunning letter** (level 3) for a reminder of level 2 that is unresolved after more than 13 days. The flat
  sum is claimed once for an invoice (`charges.flat_sum`), interest keeps running.

Every rule reads an open invoice with more than 4.99 outstanding on the case, so that an invoice left a few cents short
is not reminded. The days and the amount are the values of the conditions, which the form of a rule edits; the payment
deadline each letter names (14 days) and the limit of automatic sending are parameters of the rule. The Dunning Type of
each rule is left empty, so that a manager picks the type without charges for the first level and the type with fee
and rate for the others before releasing them.

A rule that has a version of its key on the site, in any state, is left as it is."""

from collections.abc import Mapping
from dataclasses import dataclass

from automatisierungsbote.core.names import key_suffix as key_suffix
from automatisierungsbote.packs.receivables import facts
from automatisierungsbote.packs.receivables.plans import DEFAULT_PAYMENT_DAYS, SEND_REMINDER

EQUALS, GREATER_THAN = "equals", "greater than"
REMINDER, INVOICE_REMINDER = "reminder", "invoice_reminder"
FIRST_DUNNING, SECOND_DUNNING = "first_dunning", "second_dunning"
FIRST_REMINDER_AFTER_DAYS = 4
NEXT_LEVEL_AFTER_DAYS = 13
LEAST_OUTSTANDING = "4.99"
MOST_DAYS_AUTOMATIC = 60


@dataclass(frozen=True)
class Condition:
	"""A row of the condition table: the fact, the comparison as the table names it, the value as text."""

	fact: str
	operator: str
	value: str
	group: int = 1


@dataclass(frozen=True)
class StarterRule:
	case: str
	title: str
	trigger: str
	parameters: Mapping[str, object]
	conditions: tuple[Condition, ...]
	action: str = SEND_REMINDER

	def key(self, suffix: str) -> str:
		return f"receivables.{self.case}.{suffix}"


TITLES = {
	REMINDER: "Receivables: payment reminder",
	INVOICE_REMINDER: "Receivables: payment reminder of an invoice without payment schedule",
	FIRST_DUNNING: "Receivables: first dunning letter",
	SECOND_DUNNING: "Receivables: second dunning letter",
}
"""The English titles of the starter rules, which the desk translates when it loads them."""
PARAMETERS = {"payment_days": DEFAULT_PAYMENT_DAYS, "attach_invoice": True}
FIRST_PARAMETERS = {**PARAMETERS, "max_automatic_days": MOST_DAYS_AUTOMATIC}
OPEN = Condition(facts.STATE, EQUALS, facts.OPEN)
ENOUGH = Condition(facts.OUTSTANDING, GREATER_THAN, LEAST_OUTSTANDING)
FIRST = (
	OPEN,
	ENOUGH,
	Condition(facts.LEVEL, EQUALS, "0"),
	Condition(facts.DAYS_OVERDUE, GREATER_THAN, str(FIRST_REMINDER_AFTER_DAYS)),
)


def starter_rules() -> tuple[StarterRule, ...]:
	"""The starter rules, in the order they are loaded."""
	return (
		StarterRule(REMINDER, TITLES[REMINDER], facts.ROW_TRIGGER, FIRST_PARAMETERS, FIRST),
		StarterRule(
			INVOICE_REMINDER, TITLES[INVOICE_REMINDER], facts.INVOICE_TRIGGER, FIRST_PARAMETERS, FIRST
		),
		*(
			StarterRule(
				case,
				TITLES[case],
				facts.REMINDER_TRIGGER,
				PARAMETERS,
				(
					OPEN,
					ENOUGH,
					Condition(facts.LEVEL, EQUALS, str(level)),
					Condition(facts.DAYS_SINCE_REMINDER, GREATER_THAN, str(NEXT_LEVEL_AFTER_DAYS)),
				),
			)
			for case, level in ((FIRST_DUNNING, 1), (SECOND_DUNNING, 2))
		),
	)


TEXTS = tuple(TITLES.values())
"""The English texts of the starter rules, which the desk translates as it loads them."""
