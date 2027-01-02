"""Which supplier the reading of a document belongs to, pure: from the VAT ID, the account number and the name the
document prints for its seller, compared with the master data of the site's suppliers.

The evidence is weighed, never summed up. A VAT ID or an account number that exactly one supplier carries finds that
supplier; the name, written as it is printed, confirms it or, where several suppliers carry the identifier, decides
between them. A name alone finds a supplier only when exactly one supplier has that name. Anything else is no
supplier, with the reason and the candidates, so that a person decides:

- `ambiguous`: several suppliers remain, as for two legal entities of one VAT ID;
- `conflict`: the identifiers name different suppliers, or the name names another supplier than the identifier;
- `not_found`: the document prints nothing a supplier carries.

A disabled supplier is never found, because nothing is booked on it. The suppliers are read-only values: the pack
never creates or changes a party."""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum

VAT_ID = re.compile(r"[A-Z]{2}[A-Z0-9]{2,12}")
SEPARATORS = re.compile(r"[\s.\-]+")
NOT_LETTERS = re.compile(r"[^a-z0-9]+")
TRANSLITERATION = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
LEGAL_FORMS = frozenset(
	{
		"gmbh",
		"mbh",
		"ag",
		"kg",
		"ug",
		"ohg",
		"gbr",
		"ev",
		"se",
		"co",
		"und",
		"and",
		"aktiengesellschaft",
		"ltd",
		"limited",
		"llc",
		"inc",
		"plc",
		"corp",
		"bv",
		"nv",
		"sarl",
		"srl",
	}
)
"""The words of a name that only say what kind of company it is; they are left out when names are compared."""


class MatchReason(StrEnum):
	"""What decided the match, or why there is none. For a match it is the strongest evidence, in the order VAT ID,
	account number, name."""

	VAT_ID = "vat_id"
	ACCOUNT_NUMBER = "account_number"
	NAME = "name"
	AMBIGUOUS = "ambiguous"
	CONFLICT = "conflict"
	NOT_FOUND = "not_found"


EVIDENCE = (MatchReason.VAT_ID, MatchReason.ACCOUNT_NUMBER, MatchReason.NAME)


@dataclass(frozen=True)
class SupplierRecord:
	"""A supplier as the master data hold it: its name (the document name), its title, its VAT ID, the IBANs and
	account numbers of its Bank Accounts, whether it is disabled, and its Tax Category, empty where it has none."""

	name: str
	supplier_name: str
	vat_id: str | None
	account_numbers: tuple[str, ...]
	disabled: bool = False
	tax_category: str = ""


@dataclass(frozen=True)
class SupplierReading:
	"""What the reading of a document prints about its seller: the name, the VAT IDs and the account numbers (IBANs
	or plain numbers). Each may be missing."""

	name: str | None = None
	vat_ids: tuple[str, ...] = ()
	account_numbers: tuple[str, ...] = ()


@dataclass(frozen=True)
class SupplierMatch:
	"""The supplier of a reading, None where there is none: the reason, the suppliers that come into question
	(sorted; the supplier itself for a match, none for `not_found`), and the evidence that agrees, strongest first."""

	supplier: str | None
	reason: MatchReason
	candidates: tuple[str, ...] = ()
	evidence: tuple[MatchReason, ...] = ()


def normalise_vat_id(value: object) -> str | None:
	"""A VAT ID without blanks, dots and hyphens, in upper case: a country prefix of two letters and 2 to 12 letters
	or digits; None for anything else."""
	if not isinstance(value, str):
		return None
	cleaned = SEPARATORS.sub("", value).upper()
	return cleaned if VAT_ID.fullmatch(cleaned) else None


def normalise_account_number(value: object) -> str | None:
	"""An IBAN or an account number without blanks, in upper case; None for anything that is no text or is blank."""
	if not isinstance(value, str):
		return None
	return re.sub(r"\s+", "", value).upper() or None


def normalise_name(value: object) -> tuple[str, ...]:
	"""The significant words of a name: lower case, umlauts written out, accents and punctuation dropped, and
	without the words of a legal form; empty for anything that is no text or has no such word."""
	if not isinstance(value, str):
		return ()
	text = unicodedata.normalize("NFKD", value.casefold().translate(TRANSLITERATION))
	text = "".join(character for character in text if not unicodedata.combining(character))
	return tuple(word for word in NOT_LETTERS.split(text) if word and word not in LEGAL_FORMS)


def _printed(values: Iterable[object], normalise) -> frozenset[str]:
	return frozenset(found for value in values if (found := normalise(value)) is not None)


def _carriers(suppliers: Sequence[SupplierRecord], keys: frozenset[str], of) -> frozenset[str]:
	return frozenset(supplier.name for supplier in suppliers if keys & of(supplier))


def match_supplier(reading: SupplierReading, suppliers: Sequence[SupplierRecord]) -> SupplierMatch:
	"""The supplier of the reading among the suppliers, or why there is none (see the module)."""
	enabled = [supplier for supplier in suppliers if not supplier.disabled]
	by_vat = _carriers(
		enabled,
		_printed(reading.vat_ids, normalise_vat_id),
		lambda supplier: _printed([supplier.vat_id], normalise_vat_id),
	)
	by_account = _carriers(
		enabled,
		_printed(reading.account_numbers, normalise_account_number),
		lambda supplier: _printed(supplier.account_numbers, normalise_account_number),
	)
	words = normalise_name(reading.name)
	by_name = frozenset(
		supplier.name
		for supplier in enabled
		if words and words in (normalise_name(supplier.supplier_name), normalise_name(supplier.name))
	)
	strong = [carriers for carriers in (by_vat, by_account) if carriers]
	if len(strong) == 2 and not by_vat & by_account:
		return SupplierMatch(None, MatchReason.CONFLICT, tuple(sorted(by_vat | by_account)))
	narrowed = frozenset.intersection(*strong) if strong else by_name
	if strong and by_name:
		if narrowed & by_name:
			narrowed = narrowed & by_name
		elif len(narrowed) == 1:
			return SupplierMatch(None, MatchReason.CONFLICT, tuple(sorted(narrowed | by_name)))
	evidence = tuple(
		reason
		for reason, carriers in zip(EVIDENCE, (by_vat, by_account, by_name), strict=True)
		if carriers & narrowed
	)
	candidates = tuple(sorted(narrowed))
	if not candidates:
		return SupplierMatch(None, MatchReason.NOT_FOUND)
	if len(candidates) > 1:
		return SupplierMatch(None, MatchReason.AMBIGUOUS, candidates)
	return SupplierMatch(candidates[0], evidence[0], candidates, evidence)
