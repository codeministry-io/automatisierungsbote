"""The starter rules of the receivables pack, as data that a manager loads into a company as drafts in the mode
Shadow (`receivables_rules.load_starter_rules`). They say only what is a decision; when a level is due, what it claims,
its deadline and whether its letter goes out automatically or by confirmation are the levels of Forderungsbote.

- **Payment reminder** (level 1) for the rows of an invoice that Forderungsbote finds due for the first level;
  **Payment reminder of an invoice without payment schedule** for an opening invoice without one. A case overdue for
  more than 60 days is only proposed (`max_automatic_days`).
- **First dunning letter** (level 2) and **second dunning letter** (level 3) for the latest Dunning of rows that
  Forderungsbote finds due for that level, the business and the consumer variant alike.

Every rule reads more than 4.99 outstanding on the case, so that an invoice left a few cents short is not dunned. The
number of the level and the amount are the values of the conditions, which the form of a rule edits; the limit of
automatic sending is a parameter. In which mode each level runs is set on the rule as for any rule: a level whose
action Forderungsbote marks "By Confirmation" is never executed by a rule on its own, whatever its mode.

A rule that has a version of its key on the site, in any state, is left as it is."""

from collections.abc import Mapping
from dataclasses import dataclass

from automatisierungsbote.core.names import key_suffix as key_suffix
from automatisierungsbote.packs.receivables import facts
from automatisierungsbote.packs.receivables.plans import SEND_REMINDER

EQUALS, GREATER_THAN = "equals", "greater than"
REMINDER, INVOICE_REMINDER = "reminder", "invoice_reminder"
FIRST_DUNNING, SECOND_DUNNING = "first_dunning", "second_dunning"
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
FIRST_PARAMETERS = {"max_automatic_days": MOST_DAYS_AUTOMATIC}
ENOUGH = Condition(facts.OUTSTANDING, GREATER_THAN, LEAST_OUTSTANDING)


def _level(number: int) -> tuple[Condition, ...]:
	return (Condition(facts.NEXT_LEVEL, EQUALS, str(number)), ENOUGH)


def starter_rules() -> tuple[StarterRule, ...]:
	"""The starter rules, in the order they are loaded."""
	return (
		StarterRule(REMINDER, TITLES[REMINDER], facts.ROW_TRIGGER, FIRST_PARAMETERS, _level(1)),
		StarterRule(
			INVOICE_REMINDER, TITLES[INVOICE_REMINDER], facts.INVOICE_TRIGGER, FIRST_PARAMETERS, _level(1)
		),
		StarterRule(FIRST_DUNNING, TITLES[FIRST_DUNNING], facts.REMINDER_TRIGGER, {}, _level(2)),
		StarterRule(SECOND_DUNNING, TITLES[SECOND_DUNNING], facts.REMINDER_TRIGGER, {}, _level(3)),
	)


TEXTS = tuple(TITLES.values())
"""The English texts of the starter rules, which the desk translates as it loads them."""
