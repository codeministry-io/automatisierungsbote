"""The cases of the safe subset of patterns that Bankbote keeps too (`safe_pattern_cases.json`, the same file in both
repositories): the patterns the subset takes, those it refuses, where a pattern is found in a text, ignoring case, and
the numbers a pattern finds in a text, as the rules find invoice numbers and the workbench finds them too.
Bankbote's settings refuse a pattern outside the subset, and its workbench matches with a matcher of its own; a case
that one of them reads differently fails the test of that repository."""

import hashlib
import json
import time
from pathlib import Path
from unittest import TestCase

from automatisierungsbote.core.pattern import (
	MAX_SEARCHED,
	MESSAGES,
	TEXTS,
	PatternError,
	compile_pattern,
	read_refusal,
	refusal_detail,
	worded,
)

SHARED = Path(__file__).with_name("safe_pattern_cases.json")
SOURCE = json.loads(Path(__file__).with_name("safe_pattern_cases.source.json").read_text(encoding="utf-8"))
CASES = json.loads(SHARED.read_text(encoding="utf-8"))


class SameFileTest(TestCase):
	def test_the_file_is_the_one_bankbote_keeps(self):
		self.assertEqual(
			hashlib.sha256(SHARED.read_bytes()).hexdigest(),
			SOURCE["sha256"],
			"safe_pattern_cases.json is the shared file of the app family and changes only as Bankbote's copy does: "
			f"copy {SOURCE['path']} of {SOURCE['repository']} unchanged from the commit that changed it, then write "
			"that commit and the file's SHA-256 (sha256sum) into safe_pattern_cases.source.json; a case that is "
			"needed here goes into Bankbote's copy first.",
		)
		self.assertEqual(
			(SOURCE["repository"], SOURCE["path"]),
			("encircle360-oss/bankbote", "bankbote/tests/safe_pattern_cases.json"),
		)
		self.assertRegex(SOURCE["commit"], "^[0-9a-f]{40}$")


class SharedCasesTest(TestCase):
	def test_what_the_subset_allows(self):
		for source in CASES["allowed"]:
			with self.subTest(pattern=source):
				compile_pattern(source)

	def test_what_the_subset_refuses(self):
		for source in CASES["refused"]:
			with self.subTest(pattern=source), self.assertRaises(PatternError):
				compile_pattern(source)

	def test_each_refusal_has_its_code(self):
		for source, code in CASES["refusal_codes"]:
			with self.subTest(pattern=source), self.assertRaises(PatternError) as refused:
				compile_pattern(source)
			self.assertEqual(refused.exception.code, code)
			self.assertIn(code, MESSAGES)

	def test_where_a_pattern_is_found_ignoring_case(self):
		for source, text, expected in CASES["search"]:
			with self.subTest(pattern=source, text=text):
				self.assertIs(compile_pattern(source).search(text), expected)

	def test_the_numbers_a_pattern_finds_in_a_text(self):
		for source, text, expected in CASES["numbers"]:
			with self.subTest(pattern=source, text=text):
				self.assertEqual(compile_pattern(source).numbers(text), expected)


class BoundTest(TestCase):
	def test_a_pattern_written_to_the_limits_is_bounded_and_a_long_text_not_searched(self):
		pattern = compile_pattern("[a ]{0,50}" * 7 + "[a ]{0,49}x")
		for length in (1_000, MAX_SEARCHED, 10_000):
			with self.subTest(length=length):
				started = time.monotonic()
				self.assertIsNone(pattern.numbers(("a " * length)[:length]))
				self.assertLess(time.monotonic() - started, 10.0)
		self.assertIsNone(compile_pattern("a").numbers("a " * MAX_SEARCHED))


class RefusalTest(TestCase):
	def test_a_refusal_is_its_english_sentence_with_its_parameters(self):
		with self.assertRaises(PatternError) as refused:
			compile_pattern("[z-a]")
		error = refused.exception
		self.assertEqual(
			(error.code, error.params, str(error)),
			("pattern_range_backwards", {"low": "z", "high": "a"}, "the range z-a runs backwards"),
		)
		self.assertEqual(TEXTS, tuple(MESSAGES.values()))

	def test_a_refusal_is_worded_through_the_translation_from_its_detail(self):
		with self.assertRaises(PatternError) as refused:
			compile_pattern("a{3,2}")
		detail = refusal_detail(refused.exception)
		self.assertEqual(
			read_refusal(detail), ("pattern_repetition_backwards", {"minimum": "3", "maximum": "2"})
		)
		german = {
			MESSAGES[
				"pattern_repetition_backwards"
			]: "die Wiederholung {{{minimum},{maximum}}} läuft rückwärts"
		}
		self.assertEqual(
			worded(detail, lambda text: german.get(text, text)), "die Wiederholung {3,2} läuft rückwärts"
		)
		for unreadable in (
			"",
			"not json",
			"[]",
			'["unknown", {}]',
			'["pattern_empty", []]',
			'["pattern_range_backwards", {}]',
		):
			with self.subTest(detail=unreadable):
				self.assertIsNone(read_refusal(unreadable))
				self.assertEqual(worded(unreadable, str), unreadable)
