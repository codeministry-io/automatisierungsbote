"""Normalisation of what a bank delivers: IBANs, amounts, currencies, references, invoice numbers and periods.

Every function here takes any value and never raises: what it cannot read is `None` or "not found". A blank string
is the same as `None`, an unknown value."""

import re
from datetime import date, datetime
from decimal import Decimal

from automatisierungsbote.core.pattern import MAX_SEARCHED, PatternError, compile_pattern
from automatisierungsbote.packs.accounting.records import BankRow
from automatisierungsbote.packs.accounting.results import (
	Code,
	Reason,
	Result,
	certain,
	not_certain,
	reason,
)

IBAN = re.compile(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}")
CURRENCY = re.compile(r"[A-Z]{3}")
PLAIN_AMOUNT = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")
# Characters that end a token in the texts banks deliver. "-" and "." are not among them, because invoice numbers
# and references contain them; a "." ends a token only before a blank or at the end of the text.
SEPARATORS = " \t\n\r\f\v/,;:+()\\[\\]{}<>\"'|*#!?=&"
BEFORE = rf"(?:^|(?<=[{SEPARATORS}]))"
AFTER = rf"(?=$|[{SEPARATORS}]|\.(?:$|\s))"
WHITESPACE = re.compile(r"\s+")
# An invoice number stands as a run of its own tokens: before and after it the start or end of the text or a character
# that is no letter or digit, such as a hyphen that glues it to a prefix. A decimal point or comma between digits does
# not end it, so that a number is never found inside an amount.
NUMBER_BEFORE = r"(?<![^\W_])(?<!\d[.,])"
NUMBER_AFTER = r"(?![^\W_])(?![.,]\d)"
# Payers write a blank between the letters and the digits of an invoice number, such as `RE 2600123`; a blank inside a
# run of digits could join two numbers and is no part of one.
LETTERS_DIGITS = re.compile(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])")
# A period quoted in a text: a month as MM/YYYY, MM.YYYY, MM-YYYY or YYYY-MM, a quarter as Qn/YYYY or YYYY-Qn.
# The look-behinds keep the month and year of a full date such as 01/11/2026 from counting as a period.
NOT_IN_A_DATE = r"(?<!\d/)(?<!\d\.)(?<!\d-)"
MONTH_YEAR = re.compile(rf"{BEFORE}{NOT_IN_A_DATE}(0?[1-9]|1[0-2])[./-]((?:19|20)[0-9]{{2}}){AFTER}")
YEAR_MONTH = re.compile(rf"{BEFORE}((?:19|20)[0-9]{{2}})[./-](0[1-9]|1[0-2]){AFTER}")
QUARTER_YEAR = re.compile(rf"{BEFORE}Q([1-4])[ ./-]?((?:19|20)[0-9]{{2}}){AFTER}", re.IGNORECASE)
YEAR_QUARTER = re.compile(rf"{BEFORE}((?:19|20)[0-9]{{2}})[ ./-]?Q([1-4]){AFTER}", re.IGNORECASE)
PERIOD = re.compile(r"(?:19|20)[0-9]{2}-(?:0[1-9]|1[0-2]|Q[1-4])")
MONTHS = {
	name: number
	for number, names in enumerate(
		(
			("januar", "january", "jan"),
			("februar", "february", "feb"),
			("märz", "maerz", "march", "mär", "mar"),
			("april", "apr"),
			("mai", "may"),
			("juni", "june", "jun"),
			("juli", "july", "jul"),
			("august", "aug"),
			("september", "sept", "sep"),
			("oktober", "october", "okt", "oct"),
			("november", "nov"),
			("dezember", "december", "dez", "dec"),
		),
		start=1,
	)
	for name in names
}
"""The names of the months in German and English, with their usual abbreviations."""
MONTH_NAME_YEAR = re.compile(
	BEFORE + r"(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.? ((?:19|20)[0-9]{2})" + AFTER,
	re.IGNORECASE,
)
# A fund names the months a contribution is for as MMYY - MMYY after the word Beitrag.
CONTRIBUTION = re.compile(
	rf"{BEFORE}beitrag (0[1-9]|1[0-2])([0-9]{{2}}) ?- ?(0[1-9]|1[0-2])([0-9]{{2}}){AFTER}", re.IGNORECASE
)
CURRENT_MONTH_PHRASES = (
	"aktuellen Monat",
	"aktuellen Kalendermonat",
	"aktueller Monat",
	"aktueller Kalendermonat",
	"laufenden Monat",
	"laufenden Kalendermonat",
	"laufender Monat",
	"laufender Kalendermonat",
	"lfd. Monat",
	"current month",
	"this month",
)
LAST_MONTH_PHRASES = (
	"letzten Monat",
	"letzten Kalendermonat",
	"letzter Monat",
	"letzter Kalendermonat",
	"vergangenen Monat",
	"vergangenen Kalendermonat",
	"vergangener Monat",
	"vergangener Kalendermonat",
	"Vormonat",
	"last month",
	"previous month",
)
"""The phrases that name a month by the date of the payment: the month of the date or the month before it."""


def same(one: object, other: object) -> bool:
	"""Whether two names, such as account keys or companies, are the same: both strings and equal. A value of any
	other type names nothing, so it never matches."""
	return isinstance(one, str) and isinstance(other, str) and one == other


def is_unknown(value: object) -> bool:
	"""`None` and a blank string are unknown; anything else is a value, valid or not."""
	return value is None or (isinstance(value, str) and not value.strip())


def iban_is_valid(value: object) -> bool:
	return normalise_iban(value) is not None


def normalise_iban(value: object) -> str | None:
	"""The IBAN without blanks and in upper case, if its check digits are right (ISO 13616, modulo 97)."""
	if not isinstance(value, str):
		return None
	iban = WHITESPACE.sub("", value).upper()
	if not IBAN.fullmatch(iban):
		return None
	digits = "".join(str(int(character, 36)) for character in iban[4:] + iban[:4])
	return iban if int(digits) % 97 == 1 else None


def normalise_currency(value: object) -> str | None:
	"""A currency code of three letters, in upper case."""
	if not isinstance(value, str):
		return None
	code = value.strip().upper()
	return code if CURRENCY.fullmatch(code) else None


def normalise_amount(value: object) -> Decimal | None:
	"""A finite `Decimal`, unchanged; an `int`; or a plain decimal string such as `-12.30`. A float is refused,
	because it is not exact, and so is everything else."""
	if isinstance(value, bool):
		return None
	if isinstance(value, Decimal):
		return value if value.is_finite() else None
	if isinstance(value, int):
		return Decimal(value)
	if isinstance(value, str) and PLAIN_AMOUNT.fullmatch(value.strip()):
		return Decimal(value.strip())
	return None


def normalise_identifier(value: object) -> str | None:
	"""A creditor id, a code or an account number: without blanks, in upper case."""
	if not isinstance(value, str):
		return None
	identifier = WHITESPACE.sub("", value).upper()
	return identifier or None


def normalise_text(value: object) -> str | None:
	"""A text with its runs of blanks reduced to one blank, or `None`."""
	if not isinstance(value, str):
		return None
	return WHITESPACE.sub(" ", value).strip() or None


def normalise_date(value: object) -> date | None:
	"""A date; a datetime is refused, because its day depends on a time zone."""
	if isinstance(value, datetime) or not isinstance(value, date):
		return None
	return value


def reference_appears(reference: object, text: object) -> bool:
	"""Whether the reference appears in the text as a whole token or a run of whole tokens, ignoring case and runs
	of blanks. A reference inside a longer token, such as `2026-001` in `RE-2026-0015`, does not appear."""
	needle, haystack = normalise_text(reference), normalise_text(text)
	if needle is None or haystack is None:
		return False
	return re.search(BEFORE + re.escape(needle) + AFTER, haystack, re.IGNORECASE) is not None


def number_appears(number: object, text: object) -> bool:
	"""Whether an invoice number appears in the text as a run of its own tokens, ignoring case and runs of blanks:
	bounded by the start or end of the text or by a character that is no letter or digit (`NUMBER_BEFORE`,
	`NUMBER_AFTER`), with or without a blank where its letters meet its digits. So `RE2600123` appears in
	`ABC-RE2600123` and `RNR-RE 2600123` but not in `ABCRE2600123`, `RE26001234` or `RE26 00123`, and `4711` not in
	`4711.50`."""
	needle, haystack = normalise_text(number), normalise_text(text)
	if needle is None or haystack is None:
		return False
	written = " ?".join(re.escape(part) for part in LETTERS_DIGITS.split(needle))
	return re.search(NUMBER_BEFORE + written + NUMBER_AFTER, haystack, re.IGNORECASE) is not None


def invoice_numbers(pattern: object, *texts: object) -> Result[tuple[str, ...]]:
	"""The distinct invoice numbers the texts name, in the order found and in lower case: found by the pattern of the
	family's safe subset as Bankbote's workbench finds them (`core.pattern.find_numbers`): ignoring case, runs of
	whitespace read as one blank, standing on their own, never inside an amount, the longest at each place. Not
	certain for a pattern outside the subset and for a text too long to search."""
	if not isinstance(pattern, str) or not pattern:
		return not_certain(reason(Code.SETTING_INVALID, setting="invoice_pattern"))
	try:
		compiled = compile_pattern(pattern)
	except PatternError:
		return not_certain(reason(Code.SETTING_INVALID, setting="invoice_pattern"))
	found: list[str] = []
	for value in texts:
		if not isinstance(value, str):
			continue
		numbers = compiled.numbers(value)
		if numbers is None:
			return not_certain(reason(Code.TEXT_NOT_SEARCHED, limit=MAX_SEARCHED))
		for number in numbers:
			if number.casefold() not in found:
				found.append(number.casefold())
	return certain(tuple(found), reason(Code.INVOICE_NUMBER_FOUND, numbers=tuple(found)))


def numbered_periods(*texts: object) -> frozenset[str]:
	"""The periods the texts quote by numbers, as `YYYY-MM` or `YYYY-Qn`: a month by its number and year, a quarter by
	its number and year."""
	found: set[str] = set()
	for value in texts:
		haystack = normalise_text(value) or ""
		found |= {f"{year}-{int(month):02d}" for month, year in MONTH_YEAR.findall(haystack)}
		found |= {f"{year}-{month}" for year, month in YEAR_MONTH.findall(haystack)}
		found |= {f"{year}-Q{quarter}" for quarter, year in QUARTER_YEAR.findall(haystack)}
		found |= {f"{year}-Q{quarter}" for year, quarter in YEAR_QUARTER.findall(haystack)}
	return frozenset(found)


def months_by_name(*texts: object) -> frozenset[str]:
	"""The months the texts quote by their name and year (`Oktober 2026`, `Okt. 2026`), as `YYYY-MM`."""
	found: set[str] = set()
	for value in texts:
		haystack = normalise_text(value) or ""
		found |= {f"{year}-{MONTHS[name.casefold()]:02d}" for name, year in MONTH_NAME_YEAR.findall(haystack)}
	return frozenset(found)


def contribution_months(*texts: object) -> frozenset[str]:
	"""The months of a fund's contribution period of one month (`Beitrag 1026 - 1026`), as `YYYY-MM`; a period of
	several months names none."""
	found: set[str] = set()
	for value in texts:
		haystack = normalise_text(value) or ""
		found |= {
			f"20{year}-{month}"
			for month, year, last, last_year in CONTRIBUTION.findall(haystack)
			if (month, year) == (last, last_year)
		}
	return frozenset(found)


def periods(*texts: object) -> frozenset[str]:
	"""The periods the texts quote, as `YYYY-MM` or `YYYY-Qn`: those quoted by numbers (`numbered_periods`) and, only
	where the texts quote none so, the months they name by name and year or as a fund's contribution period. A text
	that quotes a period by numbers keeps the meaning it had before months were read by name."""
	return numbered_periods(*texts) or months_by_name(*texts) | contribution_months(*texts)


def months_of_phrases(day: date, *texts: object) -> frozenset[str]:
	"""The months that phrases of the texts name by the date of the payment, as `YYYY-MM`: the month of `day` for a
	phrase of the current month, the month before for one of the last month."""
	haystacks = [normalise_text(value) or "" for value in texts]
	found = set()
	if any(reference_appears(phrase, text) for phrase in CURRENT_MONTH_PHRASES for text in haystacks):
		found.add(f"{day.year}-{day.month:02d}")
	if any(reference_appears(phrase, text) for phrase in LAST_MONTH_PHRASES for text in haystacks):
		last = date(day.year - (day.month == 1), (day.month - 2) % 12 + 1, 1)
		found.add(f"{last.year}-{last.month:02d}")
	return frozenset(found)


def normalise_period(value: object) -> str | None:
	if not isinstance(value, str):
		return None
	period = value.strip().upper()
	return period if PERIOD.fullmatch(period) else None


def signed_amount(row: BankRow) -> Result[Decimal]:
	"""The amount of a row, positive for a deposit and negative for a withdrawal.

	It comes from `amount` or from `deposit` and `withdrawal`; when both are known they must agree, and a row with a
	deposit and a withdrawal at once, a negative deposit or withdrawal, or an amount of zero is not certain."""
	amount = _amount_field(row, "amount")
	deposit = _amount_field(row, "deposit")
	withdrawal = _amount_field(row, "withdrawal")
	for value in (amount, deposit, withdrawal):
		if isinstance(value, Reason):
			return not_certain(value)
	derived = None
	if deposit is not None or withdrawal is not None:
		deposit, withdrawal = deposit or Decimal(0), withdrawal or Decimal(0)
		if deposit < 0 or withdrawal < 0 or (deposit and withdrawal):
			return not_certain(reason(Code.FIELD_INVALID, field="deposit_withdrawal"))
		derived = deposit - withdrawal
	if amount is None and derived is None:
		return not_certain(reason(Code.FIELD_UNKNOWN, field="amount"))
	if amount is not None and derived is not None and amount != derived:
		return not_certain(reason(Code.AMOUNT_CONFLICT, amount=amount, deposit_withdrawal=derived))
	value = amount if amount is not None else derived
	if not value:
		return not_certain(reason(Code.AMOUNT_ZERO))
	return certain(value, reason(Code.AMOUNT_KNOWN, amount=value))


def _amount_field(row: BankRow, name: str) -> Decimal | Reason | None:
	value = getattr(row, name, None)
	if is_unknown(value):
		return None
	amount = normalise_amount(value)
	return amount if amount is not None else reason(Code.FIELD_INVALID, field=name)
