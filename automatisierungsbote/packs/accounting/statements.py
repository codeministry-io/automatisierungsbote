"""The trigger on a bank statement that the transport of the bank data files on the site, as values without Frappe.

The transport stores each statement of a bank as a document of its own, a Bank Statement with its file attached, and
inserts it once; the pack evaluates it on that insert. A Bank Statement has a company but no date of its own: its day
is the day it was created, which the site computes (`statements_site.date_of`). Nothing here asks whether the DocType
exists; a site without it has no such document, and the sweep skips a DocType it does not have.

The facts name the statement, its company, its Bank Account and the Bank of that account, the year and the number of
the statement where the transport knows them, the day it arrived and its File, so that a rule may send that file
somewhere (the delivery pack) with the facts in the path and the form fields."""

from collections.abc import Mapping
from datetime import date, datetime

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.registry import Fact

TRIGGER = "bank.statement_inserted"
PROVIDER = "bank.statement"
DOCTYPE = "Bank Statement"
FILE = "File"
FILE_FIELD = "file"
"""The field of a Bank Statement that holds the URL of its file, and to which the file is attached."""
FIELDS = (
	"name",
	"company",
	"bank_account",
	"statement_year",
	"statement_number",
	"file",
	"file_name",
	"creation",
)
"""The fields of a Bank Statement the facts are read from."""

FACTS = (
	Fact("bank_statement", FactType.CODE, "Bank Statement", document_type=DOCTYPE),
	Fact("statement_company", FactType.TEXT, "Company of the statement", document_type="Company"),
	Fact(
		"statement_bank_account", FactType.TEXT, "Bank Account of the statement", document_type="Bank Account"
	),
	Fact("statement_bank", FactType.TEXT, "Bank of the statement", document_type="Bank"),
	Fact("statement_year", FactType.NUMBER, "Year of the statement"),
	Fact("statement_number", FactType.NUMBER, "Number of the statement"),
	Fact("statement_date", FactType.DATE, "Day the statement arrived"),
	Fact("statement_file", FactType.TEXT, "File of the statement", document_type=FILE),
	Fact("statement_file_name", FactType.TEXT, "File name of the statement"),
)


def applies(document: object) -> bool:
	"""Whether a document is a Bank Statement; reads only the document."""
	return getattr(document, "doctype", None) == DOCTYPE


def _text(value: object) -> str | None:
	return value.strip() if isinstance(value, str) and value.strip() else None


def _positive(value: object) -> int | None:
	"""A year or a number of a statement: the transport writes 0 where it does not know it, so 0 is unknown."""
	return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def day_of(value: object) -> date | None:
	"""The day of a moment as the site gives it: a datetime, a date, or the ISO text of either."""
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	if isinstance(value, str):
		try:
			return datetime.fromisoformat(value.strip()).date()
		except ValueError:
			return None
	return None


def facts(values: Mapping[str, object], *, bank: object = None, file: object = None) -> dict[str, object]:
	"""The facts of a Bank Statement from its fields (`FIELDS`), the Bank of its Bank Account and the name of the File
	attached to it. A fact whose value is empty or cannot be read is left out, so it is unknown: a statement whose year
	or number the transport did not know, or whose file is not attached, has none."""
	found = {
		"bank_statement": _text(values.get("name")),
		"statement_company": _text(values.get("company")),
		"statement_bank_account": _text(values.get("bank_account")),
		"statement_bank": _text(bank),
		"statement_year": _positive(values.get("statement_year")),
		"statement_number": _positive(values.get("statement_number")),
		"statement_date": day_of(values.get("creation")),
		"statement_file": _text(file),
		"statement_file_name": _text(values.get("file_name")),
	}
	return {key: value for key, value in found.items() if value is not None}
