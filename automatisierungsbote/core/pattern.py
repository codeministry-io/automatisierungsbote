"""A safe subset of regular expressions for conditions, matched in time linear in the length of the text.

Patterns come from rules that people write, and a pattern that backtracks without end would stop the evaluation of
every case. This module therefore does not hand patterns to a backtracking engine. It understands a small subset,
compiles it into a sequence of steps and runs all paths through the steps at once, one character at a time, so that
no pattern takes longer than (length of the text) x (number of steps).

The subset:

- a literal character; the characters `. ^ $ * + ? { } [ ] ( ) | \\` are escaped with `\\` to be literal;
- `.` for any character, `\\d \\D \\w \\W \\s \\S` as in Python, and a class such as `[a-z0-9_]` or `[^0-9]`;
- `*`, `+`, `?`, `{n}`, `{n,}` and `{n,m}` after a character, `.`, or a class, with n and m at most `MAX_REPEAT`;
- `^` at the start and `$` at the end of an alternative, and `|` between alternatives.

Groups, back references, look-arounds, lazy or possessive quantifiers and flags are refused when the pattern is
compiled, never silently read in another way. Matching is a search (the pattern may match anywhere unless it is
anchored) and ignores case.

`Pattern.numbers` finds the invoice numbers of a text by the procedure Bankbote's workbench uses for the same pattern
(`find_numbers`, the same code in Bankbote's `reconciliation/safe_pattern.py`): ignoring case, runs of whitespace read
as one blank, standing on their own, never inside an amount, the longest at each place; a text longer than
`MAX_SEARCHED` or needing more than `WORK` steps is not searched. Both repositories keep the same file of cases
(`tests/safe_pattern_cases.json`), which a test in each runs."""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass

MAX_PATTERN_LENGTH = 200
MAX_REPEAT = 50
MAX_STEPS = 400
# A text longer than this is not searched; the condition is then unknown, not false.
MAX_TEXT_LENGTH = 10_000

ESCAPABLE = frozenset(".^$*+?{}[]()|\\-/")
QUANTIFIERS = frozenset("*+?{")


ENDS_EARLY = "pattern_ends_early"
EMPTY = "pattern_empty"
TOO_LONG = "pattern_too_long"
TOO_MANY_STEPS = "pattern_too_many_steps"
DOLLAR_NOT_AT_END = "pattern_dollar_not_at_end"
EMPTY_ALTERNATIVE = "pattern_empty_alternative"
GROUP = "pattern_group"
LOOK_AROUND = "pattern_look_around"
INLINE_FLAG = "pattern_inline_flag"
CLOSING_PARENTHESIS = "pattern_closing_parenthesis"
NOTHING_TO_REPEAT = "pattern_nothing_to_repeat"
CARET_NOT_AT_START = "pattern_caret_not_at_start"
MUST_BE_ESCAPED = "pattern_must_be_escaped"
WORD_BOUNDARY = "pattern_word_boundary"
ESCAPE_NOT_SUPPORTED = "pattern_escape_not_supported"
BRACKET_IN_CLASS = "pattern_bracket_in_class"
RANGE_END = "pattern_range_end"
RANGE_BACKWARDS = "pattern_range_backwards"
EMPTY_CLASS = "pattern_empty_class"
QUANTIFIER_AFTER_QUANTIFIER = "pattern_quantifier_after_quantifier"
BRACE_WITHOUT_REPETITION = "pattern_brace_without_repetition"
REPETITION_NOT_CLOSED = "pattern_repetition_not_closed"
REPETITION_TOO_LARGE = "pattern_repetition_too_large"
REPETITION_BACKWARDS = "pattern_repetition_backwards"
# Why a pattern is refused, by code, in English with its placeholders; an app words a refusal from the code and its
# parameters through its translation, so that a sentence never mixes languages.
MESSAGES = {
	ENDS_EARLY: "the pattern ends too early",
	EMPTY: "the pattern is empty",
	TOO_LONG: "a pattern has at most {limit} characters",
	TOO_MANY_STEPS: "the pattern repeats too much; it may have at most {limit} steps",
	DOLLAR_NOT_AT_END: "'$' may only end an alternative; escape it as '\\$' to match a dollar sign",
	EMPTY_ALTERNATIVE: "an empty alternative would match every text",
	GROUP: "groups are not supported: write whole alternatives without a group, such as RE-\\d+|AR-\\d+",
	LOOK_AROUND: "look-arounds such as (?=...) are not supported: write the number itself",
	INLINE_FLAG: "inline flags such as (?i) are not needed: the match ignores case",
	CLOSING_PARENTHESIS: "')' must be escaped as '\\)' to match it",
	NOTHING_TO_REPEAT: "'{char}' must follow something to repeat; escape it to match it",
	CARET_NOT_AT_START: "'^' may only start an alternative; escape it as '\\^' to match it",
	MUST_BE_ESCAPED: "'{char}' must be escaped",
	WORD_BOUNDARY: "'\\{char}' is not needed: a number is found only where it stands on its own, not inside a longer word",
	ESCAPE_NOT_SUPPORTED: "'\\{char}' is not supported",
	BRACKET_IN_CLASS: "'[' must be escaped inside a class",
	RANGE_END: "a range ends with a single character",
	RANGE_BACKWARDS: "the range {low}-{high} runs backwards",
	EMPTY_CLASS: "an empty class matches nothing",
	QUANTIFIER_AFTER_QUANTIFIER: "a quantifier may not follow a quantifier",
	BRACE_WITHOUT_REPETITION: "'{{' starts a repetition such as {{2}} or {{1,3}}; escape it to match it",
	REPETITION_NOT_CLOSED: "a repetition such as {{1,3}} is not closed",
	REPETITION_TOO_LARGE: "a repetition is at most {limit}",
	REPETITION_BACKWARDS: "the repetition {{{minimum},{maximum}}} runs backwards",
}
TEXTS = tuple(MESSAGES.values())
"""Every English text of a refusal, which the user interface translates."""


class PatternError(ValueError):
	"""A pattern outside the safe subset, or not well formed: `code` is a key of MESSAGES, `params` fill its
	placeholders; the text of the error is the English sentence."""

	def __init__(self, code: str, **params: str) -> None:
		super().__init__(MESSAGES[code].format(**params))
		self.code = code
		self.params = params


def refusal_detail(error: PatternError) -> str:
	"""A refusal as the text a stored problem holds: its code and parameters, which `worded` turns into a sentence."""
	return json.dumps([error.code, error.params], ensure_ascii=False, sort_keys=True)


def read_refusal(detail: object) -> tuple[str, dict[str, str]] | None:
	"""The code and parameters of a refusal from its stored text, or None where it does not read as one."""
	try:
		code, params = json.loads(detail) if isinstance(detail, str) else (None, None)
		MESSAGES[code].format(**params)
	except ValueError, TypeError, KeyError, IndexError:
		return None
	return code, dict(params)


def worded(detail: str, translate: Callable[[str], str]) -> str:
	"""The sentence of a stored refusal in the language `translate` gives, its parameters filled in; the stored text
	as it is where it does not read as a refusal."""
	found = read_refusal(detail)
	if found is None:
		return detail
	code, params = found
	return translate(MESSAGES[code]).format(**params)


def _variants(char: str) -> tuple[str, ...]:
	return (char, char.lower(), char.upper())


@dataclass(frozen=True)
class Literal:
	char: str

	def matches(self, char: str) -> bool:
		return char.casefold() == self.char.casefold()


@dataclass(frozen=True)
class AnyChar:
	def matches(self, char: str) -> bool:
		return True


@dataclass(frozen=True)
class Named:
	"""One of `\\d \\w \\s`, or its complement when negated."""

	letter: str
	negated: bool = False

	def matches(self, char: str) -> bool:
		if self.letter == "d":
			inside = char.isdecimal()
		elif self.letter == "w":
			inside = char.isalnum() or char == "_"
		else:
			inside = char.isspace()
		return inside != self.negated


@dataclass(frozen=True)
class CharClass:
	"""A class `[...]`: ranges of characters and named classes, or their complement when negated."""

	ranges: tuple[tuple[str, str], ...]
	named: tuple[Named, ...]
	negated: bool

	def matches(self, char: str) -> bool:
		inside = any(
			any(low <= variant <= high for low, high in self.ranges)
			or any(item.matches(variant) for item in self.named)
			for variant in _variants(char)
		)
		return inside != self.negated


type Atom = Literal | AnyChar | Named | CharClass


@dataclass(frozen=True)
class Step:
	"""One position of the compiled pattern: an atom, whether it may be skipped and whether it may repeat."""

	atom: Atom
	optional: bool = False
	repeats: bool = False


@dataclass(frozen=True)
class Alternative:
	steps: tuple[Step, ...]
	anchored_start: bool
	anchored_end: bool

	def _closure(self, states: Iterable[int]) -> frozenset[int]:
		reached = set(states)
		pending = list(reached)
		while pending:
			index = pending.pop()
			if index < len(self.steps) and self.steps[index].optional and index + 1 not in reached:
				reached.add(index + 1)
				pending.append(index + 1)
		return frozenset(reached)

	def search(self, text: str) -> bool:
		final = len(self.steps)
		states = self._closure((0,))
		for char in text:
			if final in states and not self.anchored_end:
				return True
			following = {
				index if self.steps[index].repeats else index + 1
				for index in states
				if index < final and self.steps[index].atom.matches(char)
			}
			if not self.anchored_start:
				following.add(0)
			states = self._closure(following)
		return final in states


MAX_NUMBER = 100
"""The longest part of a text that is taken as one number."""
MAX_SEARCHED = 2_000
"""The most characters of one text, after its runs of whitespace are reduced to one blank, that are searched for
numbers. A purpose text of SEPA has at most 140 characters; a statement line that joins several texts stays far below
this. A longer text is not searched at all: its numbers are unknown."""
WORK = 1_000_000
"""The most steps of the matcher the search for the numbers of one text may take; a text that needs more is not
searched either, so that no pattern and no text can hold up the reader."""


class _TooMuchWork(Exception):
	"""The search for the numbers of a text has used up its steps."""


def _ends(alternative: Alternative, text: str, start: int, limit: int, budget: list[int]) -> list[int]:
	"""The positions after ``start`` up to ``start + limit`` at which the alternative, begun at ``start``, has
	matched completely; every step is taken from ``budget``."""
	final = len(alternative.steps)
	states = alternative._closure((0,))
	found = [start] if final in states else []
	for position in range(start, min(len(text), start + limit)):
		budget[0] -= len(states)
		if budget[0] < 0:
			raise _TooMuchWork
		char = text[position]
		states = alternative._closure(
			{
				index if alternative.steps[index].repeats else index + 1
				for index in states
				if index < final and alternative.steps[index].atom.matches(char)
			}
		)
		if not states:
			break
		if final in states:
			found.append(position + 1)
	return found


def collapsed(text: str) -> str:
	"""The text with every run of whitespace reduced to one blank and none at either end."""
	return " ".join(text.split())


def _after_amount(text: str, start: int) -> bool:
	return start >= 2 and text[start - 1] in ".," and text[start - 2].isdigit()


def _before_amount(text: str, end: int) -> bool:
	return end + 1 < len(text) and text[end] in ".," and text[end + 1].isdigit()


def find_numbers(alternatives: Iterable[Alternative], text: str) -> list[str] | None:
	"""The parts of a text that match one of the alternatives completely and stand on their own, ignoring case: the
	text is read with its runs of whitespace reduced to one blank; a part has no letter or digit right before or after
	it and is no part of an amount such as 4711.50 or 12345,00 (no digit with a point or comma right before it, no
	point or comma with a digit right after it); from left to right, the longest at each place, each at most
	MAX_NUMBER characters. None for a text that is not searched: longer than MAX_SEARCHED or needing more than WORK
	steps."""
	alternatives = tuple(alternatives)
	text = collapsed(text)
	if len(text) > MAX_SEARCHED:
		return None
	budget = [WORK]
	found: list[str] = []
	start = 0
	try:
		while start < len(text):
			if (start and text[start - 1].isalnum()) or _after_amount(text, start):
				start += 1
				continue
			ends = [
				end
				for alternative in alternatives
				if start == 0 or not alternative.anchored_start
				for end in _ends(alternative, text, start, MAX_NUMBER, budget)
				if end > start
				and (
					end == len(text)
					or (
						not text[end].isalnum()
						and not alternative.anchored_end
						and not _before_amount(text, end)
					)
				)
			]
			if ends:
				end = max(ends)
				found.append(text[start:end])
				start = end
			else:
				start += 1
	except _TooMuchWork:
		return None
	return found


@dataclass(frozen=True)
class Pattern:
	"""A compiled pattern; `search(text)` says whether it matches anywhere in the text."""

	source: str
	alternatives: tuple[Alternative, ...]

	def search(self, text: str) -> bool | None:
		"""True or False, or None for a text longer than `MAX_TEXT_LENGTH`, which is not searched."""
		if len(text) > MAX_TEXT_LENGTH:
			return None
		return any(alternative.search(text) for alternative in self.alternatives)

	def numbers(self, text: str) -> list[str] | None:
		"""The numbers of the text (find_numbers), or None for a text that is not searched."""
		return find_numbers(self.alternatives, text)


class _Reader:
	def __init__(self, source: str) -> None:
		self.source = source
		self.index = 0

	def peek(self) -> str | None:
		return self.source[self.index] if self.index < len(self.source) else None

	def take(self) -> str:
		char = self.peek()
		if char is None:
			raise PatternError(ENDS_EARLY)
		self.index += 1
		return char


def compile_pattern(source: object) -> Pattern:
	"""Compiles a pattern of the safe subset; anything outside it raises `PatternError`."""
	if not isinstance(source, str) or not source:
		raise PatternError(EMPTY)
	if len(source) > MAX_PATTERN_LENGTH:
		raise PatternError(TOO_LONG, limit=str(MAX_PATTERN_LENGTH))
	reader = _Reader(source)
	alternatives = [_alternative(reader)]
	while reader.peek() == "|":
		reader.take()
		alternatives.append(_alternative(reader))
	if sum(len(alternative.steps) for alternative in alternatives) > MAX_STEPS:
		raise PatternError(TOO_MANY_STEPS, limit=str(MAX_STEPS))
	return Pattern(source, tuple(alternatives))


def _alternative(reader: _Reader) -> Alternative:
	anchored_start = reader.peek() == "^"
	if anchored_start:
		reader.take()
	steps: list[Step] = []
	anchored_end = False
	while (char := reader.peek()) is not None and char != "|":
		if char == "$":
			reader.take()
			if reader.peek() not in (None, "|"):
				raise PatternError(DOLLAR_NOT_AT_END)
			anchored_end = True
			break
		atom = _atom(reader)
		minimum, maximum = _quantifier(reader)
		steps += [Step(atom)] * minimum
		if maximum is None:
			steps.append(Step(atom, optional=True, repeats=True))
		else:
			steps += [Step(atom, optional=True)] * (maximum - minimum)
		if len(steps) > MAX_STEPS:
			raise PatternError(TOO_MANY_STEPS, limit=str(MAX_STEPS))
	if not steps:
		raise PatternError(EMPTY_ALTERNATIVE)
	return Alternative(tuple(steps), anchored_start, anchored_end)


def _atom(reader: _Reader) -> Atom:
	char = reader.take()
	if char == ".":
		return AnyChar()
	if char == "\\":
		return _escape(reader)
	if char == "[":
		return _class(reader)
	if char == "(":
		raise PatternError(_group_refusal(reader))
	if char == ")":
		raise PatternError(CLOSING_PARENTHESIS)
	if char in QUANTIFIERS:
		raise PatternError(NOTHING_TO_REPEAT, char=char)
	if char == "^":
		raise PatternError(CARET_NOT_AT_START)
	if char in "]}":
		raise PatternError(MUST_BE_ESCAPED, char=char)
	return Literal(char)


def _escape(reader: _Reader) -> Literal | Named:
	char = reader.take()
	if char in "dws":
		return Named(char)
	if char in "DWS":
		return Named(char.lower(), negated=True)
	if char in ESCAPABLE:
		return Literal(char)
	if char in "bB":
		raise PatternError(WORD_BOUNDARY, char=char)
	raise PatternError(ESCAPE_NOT_SUPPORTED, char=char)


def _class(reader: _Reader) -> CharClass:
	negated = reader.peek() == "^"
	if negated:
		reader.take()
	ranges: list[tuple[str, str]] = []
	named: list[Named] = []
	while (char := reader.take()) != "]":
		if char == "[":
			raise PatternError(BRACKET_IN_CLASS)
		item = _escape(reader) if char == "\\" else Literal(char)
		if isinstance(item, Named):
			named.append(item)
			continue
		low = item.char
		if reader.peek() == "-" and reader.source[reader.index + 1 : reader.index + 2] not in ("", "]"):
			reader.take()
			end = reader.take()
			high = _escape(reader) if end == "\\" else Literal(end)
			if not isinstance(high, Literal):
				raise PatternError(RANGE_END)
			if high.char < low:
				raise PatternError(RANGE_BACKWARDS, low=low, high=high.char)
			ranges.append((low, high.char))
		else:
			ranges.append((low, low))
	if not ranges and not named:
		raise PatternError(EMPTY_CLASS)
	return CharClass(tuple(ranges), tuple(named), negated)


def _number(reader: _Reader) -> int | None:
	digits = ""
	while (char := reader.peek()) is not None and char.isascii() and char.isdigit():
		digits += reader.take()
	return int(digits) if digits else None


def _quantifier(reader: _Reader) -> tuple[int, int | None]:
	"""The bounds of the quantifier after an atom: (1, 1) without one, None as the maximum for no bound."""
	char = reader.peek()
	if char is None or char not in QUANTIFIERS:
		return 1, 1
	reader.take()
	if char == "*":
		bounds: tuple[int, int | None] = (0, None)
	elif char == "+":
		bounds = (1, None)
	elif char == "?":
		bounds = (0, 1)
	else:
		bounds = _braces(reader)
	following = reader.peek()
	if following is not None and following in QUANTIFIERS:
		raise PatternError(QUANTIFIER_AFTER_QUANTIFIER)
	return bounds


def _braces(reader: _Reader) -> tuple[int, int | None]:
	minimum = _number(reader)
	if minimum is None:
		raise PatternError(BRACE_WITHOUT_REPETITION)
	maximum: int | None = minimum
	if reader.peek() == ",":
		reader.take()
		maximum = _number(reader)
	if reader.take() != "}":
		raise PatternError(REPETITION_NOT_CLOSED)
	if minimum > MAX_REPEAT or (maximum is not None and maximum > MAX_REPEAT):
		raise PatternError(REPETITION_TOO_LARGE, limit=str(MAX_REPEAT))
	if maximum is not None and maximum < minimum:
		raise PatternError(REPETITION_BACKWARDS, minimum=str(minimum), maximum=str(maximum))
	return minimum, maximum


def _group_refusal(reader: _Reader) -> str:
	"""Why a group is refused, as a code with the rewrite: a flag such as (?i) is not needed, a look-around is not
	supported, and alternatives are written without a group."""
	rest = reader.source[reader.index : reader.index + 2]
	if rest[:1] == "?" and rest[1:2] in ("=", "!", "<"):
		return LOOK_AROUND
	if rest[:1] == "?":
		return INLINE_FLAG
	return GROUP
