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
- The name of **another company of the group**, word for word, is that company's.
- A **further line** of the buyer that names a company (`names_another`) is the addressee, and the person above it only
  works there: a legal form, or the name of another company of the group or the site, in the street, the second line
  of the address, the city or the line the reading rests on. A person after "c/o", a floor or a building is not."""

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
FURTHER_LINES = (
	("buyer", "street"),
	("buyer", "address_line_2"),
	("buyer", "city"),
	("addressee", "evidence"),
)
"""The fields besides the names that can hold the name of a company, where a reading puts a line of the address into
the wrong one."""
CARE_OF = re.compile(r"\bc\s*/\s*o\b")
LINE_ENDS = re.compile(r"[,;:|()\[\]\n]")
LEGAL_FORMS = frozenset(
	[
		"gmbh",
		"mbh",
		"ohg",
		"gbr",
		"kgaa",
		"partg",
		"partmbb",
		"partgmbb",
		"ekfm",
		"ekfr",
		"haftungsbeschraenkt",
		"genossenschaft",
		"stiftung",
		"verein",
		"ltd",
		"limited",
		"llc",
		"llp",
		"plc",
		"inc",
		"incorporated",
		"corp",
		"corporation",
		"sarl",
		"srl",
		"sasu",
		"eurl",
		"sro",
		"kft",
	]
)
"""The words that name a legal form wherever they stand; so does a word that ends in one of `LEGAL_ENDINGS`."""
LEGAL_ENDINGS = ("gmbh", "gesellschaft")
SHORT_FORMS = frozenset(("ug", "kg", "ag", "se", "ek", "ev", "sa", "sas", "spa", "nv", "bv", "oy"))
"""The legal forms that are initials or a floor as well: one only after a word that can be a name."""
DOTTED_FORMS = SHORT_FORMS | {"eg", "eu", "as", "zoo"}
"""The same where each letter is written by itself ("e.G.", "z o.o."), which tells them from a floor or a word."""
FLOORS = ("ug", "kg")
"""The forms that are a floor too (Untergeschoss, Kellergeschoss), which a part of a building stands before."""
NO_NAMES = frozenset(("frau", "herr", "herrn", "mr", "mrs", "ms", "dr", "prof", "im"))
BUILDING = frozenset(
	[
		"haus",
		"hinterhaus",
		"vorderhaus",
		"gebaeude",
		"bau",
		"block",
		"fluegel",
		"seitenfluegel",
		"hof",
		"str",
		"strasse",
		"wohnung",
		"whg",
		"eingang",
		"aufgang",
		"treppe",
		"links",
		"rechts",
		"mitte",
	]
)
STREET_ENDINGS = ("strasse", "str")
AND_COMPANY = frozenset(("&", "+", "und", "and", "et"))
BY_NAME_FACT = "addressee_by_name_alone"
"""The fact that a further name alone makes the addressee the company, which a person confirms."""
SETTLED_BY_NAME = ("", "person")
"""What a reading may say of the addressee where the declared name settles that it is the company: nothing, or that it
is a person. Any other kind says that the reading saw something else on the document, and stays."""


def declared_names(text: object) -> tuple[str, ...]:
	"""The names a setting declares, one per line."""
	return tuple(line.strip() for line in str(text or "").splitlines() if line.strip())


def _plain(text: object) -> str:
	"""A text in lower case, umlauts written out and accents dropped."""
	composed = unicodedata.normalize("NFKC", str(text or "")).casefold().translate(supplier.TRANSLITERATION)
	return "".join(
		character
		for character in unicodedata.normalize("NFKD", composed)
		if not unicodedata.combining(character)
	)


def name_words(name: object) -> tuple[str, ...]:
	"""Every word of a name, lower case, umlauts written out, accents and punctuation dropped."""
	return tuple(re.findall(r"[^\W_]+", _plain(name)))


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


def _tokens(part: str) -> list[tuple[str, bool]]:
	"""The words of a part of a line, and whether each was written letter by letter ("e.K.", "G.m.b.H.")."""
	found: list[tuple[str, bool]] = []
	letters: list[str] = []
	for word in (*re.findall(r"[^\W_]+|[&+]", part), ""):
		if len(word) == 1 and word.isalpha():
			letters.append(word)
			continue
		if letters:
			found.append(("".join(letters), len(letters) > 1))
			letters = []
		if word:
			found.append((word, False))
	return found


def _without_own(tokens: list[tuple[str, bool]], own: Sequence[tuple[str, ...]]) -> list[tuple[str, bool]]:
	"""The words of a part without the names of the company at its beginning, which leave one word in their place."""
	rest, before = tokens, len(tokens) + 1
	while len(rest) < before:
		before = len(rest)
		words = tuple(word for word, _dotted in rest)
		rest = next((rest[len(name) :] for name in own if words[: len(name)] == name), rest)
	return rest if len(rest) == len(tokens) else [("name", False), *rest]


def _is_legal_form(word: str, dotted: bool, before: str) -> bool:
	if word in LEGAL_FORMS or word.endswith(LEGAL_ENDINGS):
		return True
	if word in ("co", "cie"):
		return before in AND_COMPANY
	if word not in (DOTTED_FORMS if dotted else SHORT_FORMS):
		return False
	if len(before) < 2 or not before.isalpha() or before in NO_NAMES:
		return False
	return word not in FLOORS or not (before in BUILDING or before.endswith(STREET_ENDINGS))


def names_legal_form(line: object, own: Sequence[str] = ()) -> bool:
	"""Whether a line of an address has the legal form of a company, the names of `own` at its beginning aside."""
	names = sorted((tuple(word for word, _ in _tokens(_plain(name))) for name in own), key=len, reverse=True)
	for part in LINE_ENDS.split(CARE_OF.sub("\n", _plain(line))):
		tokens = _without_own(_tokens(part), [name for name in names if name])
		before = ""
		for word, dotted in tokens:
			if _is_legal_form(word, dotted, before):
				return True
			before = word
	return False


def _contains(words: tuple[str, ...], wanted: tuple[str, ...]) -> bool:
	size = len(wanted)
	return bool(wanted) and any(words[at : at + size] == wanted for at in range(len(words) - size + 1))


def _without_form(words: tuple[str, ...]) -> tuple[str, ...]:
	"""The words of a company's name without the legal form at its end."""
	while words and (words[-1] in LEGAL_FORMS | SHORT_FORMS | AND_COMPANY | {"co"}):
		words = words[:-1]
	return words


def names_another(
	structures: Sequence[Mapping[str, object]], names: Sequence[str], others: Sequence[str] = ()
) -> bool:
	"""Whether a further line of a structure (`FURTHER_LINES`) names a company that is not the one of `names`: by a
	legal form, or by the name of one of `others`, with or without its legal form. A name that is part of one of
	`names` tells nothing and does not count."""
	own = [name_words(name) for name in names]
	wanted = {form for other in others for form in (name_words(other), _without_form(name_words(other)))}
	wanted = {form for form in wanted if not any(_contains(name, form) for name in own)}
	lines = [line for section, name in FURTHER_LINES for line in _values(structures, section, name)]
	return any(
		names_legal_form(line, names) or any(_contains(name_words(line), form) for form in wanted)
		for line in lines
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


def kinds(structures: Iterable[Mapping[str, object]]) -> list[str]:
	"""Who each structure says the document is addressed to, where it says so."""
	return _values(structures, "addressee", "kind")


def as_company(given: Sequence[Given]) -> list[Given]:
	"""The readings with the company as their addressee, where they say nothing or a person (`SETTLED_BY_NAME`) and
	print a name, which is a declared one (`names_company`). A reading that prints none confirms nothing."""
	return [
		replace(item, facts={**item.facts, KIND_FACT: fixed_rules.COMPANY})
		if str(item.facts.get(KIND_FACT) or "").strip() in SETTLED_BY_NAME and _prints_a_name(item)
		else item
		for item in given
	]


def _prints_a_name(item: Given) -> bool:
	structure = consensus.structure_of(item.facts)
	return bool(_values([structure], "buyer", "name") or _values([structure], "addressee", "name_as_printed"))
