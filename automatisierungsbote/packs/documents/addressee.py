"""The further names of a company as documents print them, pure: whether the buyer a document prints is the company by
one of the names its settings declare (`Entity.further_names`), such as the name of the owner of a sole proprietorship.

The comparison is strict, because a document booked in the wrong company is worse than one that is held:

- The **whole** name must be a declared one. Case, accents, umlauts written out, punctuation and a salutation before the
  name do not count; every other word does, legal forms included, so that a company or another person whose name only
  contains the words is never taken for it. A trade or profession after the name is a name of its own to declare.
- The **order of the words** counts. The only other order is the surname first with a comma ("Surname, First name").
  A name whose first word stands before a comma is read that way and no other.
- **Every reading** must say so: each name of the buyer and of the addressee that any reading gives is a declared one,
  since the consensus takes a name that contains the other for the same.
- A **VAT ID** printed for the buyer must be the company's own; one that does not read or that cannot be compared,
  because the company has none, is another.
- The name of **another company of the group**, word for word, is that company's."""

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from automatisierungsbote.core.readings import Given
from automatisierungsbote.packs.documents import consensus, fixed_rules, supplier

MIN_WORDS = 2
"""A declared name has at least two words: one word alone, such as a surname, names too many others."""
SALUTATION = re.compile(r"^\s*(?:herrn?|frau|mr|mrs|ms)\b\.?\s+(?=\S+\W+\w)", re.IGNORECASE)
KIND_FACT = f"{consensus.ANSWER_AS}.addressee.kind"
SETTLED_BY_NAME = ("", "person")
"""What a reading may say of the addressee where the declared name settles that it is the company: nothing, or that it
is a person. Any other kind says that the reading saw something else on the document, and stays."""


def declared_names(text: object) -> tuple[str, ...]:
	"""The names a setting declares, one per line."""
	return tuple(line.strip() for line in str(text or "").splitlines() if line.strip())


def name_words(name: object) -> tuple[str, ...]:
	"""Every word of a name, lower case, umlauts written out, accents and punctuation dropped."""
	composed = unicodedata.normalize("NFKC", str(name or "")).casefold().translate(supplier.TRANSLITERATION)
	text = "".join(
		character
		for character in unicodedata.normalize("NFKD", composed)
		if not unicodedata.combining(character)
	)
	return tuple(re.findall(r"[^\W_]+", text))


def too_short(name: object) -> bool:
	"""Whether a name has too few words to be declared."""
	return len(name_words(name)) < MIN_WORDS


def same_words(one: object, other: object) -> bool:
	"""Whether two names are the same word for word."""
	words = name_words(one)
	return bool(words) and words == name_words(other)


def printed_as(printed: object, name: str) -> bool:
	"""Whether a printed name is the declared one (see the module)."""
	if too_short(name):
		return False
	shown, name = SALUTATION.sub("", str(printed or "")), SALUTATION.sub("", name)
	wanted = name_words(name)
	surname_first = shown.count(",") == 1 and "," not in name
	head, _, tail = shown.partition(",")
	first, rest = name_words(head), name_words(tail)
	if name_words(shown) == wanted:
		return not (surname_first and len(first) == 1 and rest)
	return surname_first and bool(first) and (*rest, *first) == wanted


def _values(structures: Iterable[Mapping[str, object]], section: str, name: str) -> list[str]:
	found = (fixed_rules.text(fixed_rules.section(structure, section), name) for structure in structures)
	return [value for value in found if value]


def names_company(
	structures: Sequence[Mapping[str, object]],
	names: Sequence[str],
	others: Sequence[str] = (),
) -> bool:
	"""Whether every structure that names a buyer or an addressee names it by one of `names`, at least one names a
	buyer, and none by the name of `others`, the other companies of the group."""
	buyers = _values(structures, "buyer", "name")
	printed = [*buyers, *_values(structures, "addressee", "name_as_printed")]
	return (
		bool(buyers)
		and all(any(printed_as(shown, name) for name in names) for shown in printed)
		and not any(same_words(shown, other) for shown in printed for other in others)
	)


def other_vat_id(structures: Sequence[Mapping[str, object]], vat_id: object) -> bool:
	"""Whether a structure prints a VAT ID of the buyer that is not the one given."""
	own = supplier.normalise_vat_id(vat_id)
	return any(
		own is None or supplier.normalise_vat_id(printed) != own
		for printed in _values(structures, "buyer", "vat_id")
	)


def structures_of(given: Sequence[Given]) -> list[dict[str, object]]:
	"""What each reading gave, as structures."""
	return [consensus.structure_of(item.facts) for item in given]


def as_company(given: Sequence[Given]) -> list[Given]:
	"""The readings with the company as their addressee, where they say nothing or a person (`SETTLED_BY_NAME`)."""
	return [
		replace(item, facts={**item.facts, KIND_FACT: fixed_rules.COMPANY})
		if str(item.facts.get(KIND_FACT) or "").strip() in SETTLED_BY_NAME
		else item
		for item in given
	]
