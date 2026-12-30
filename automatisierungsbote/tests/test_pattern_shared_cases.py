"""The cases of the safe subset of patterns that Bankbote keeps too (`safe_pattern_cases.json`, the same file in both
repositories): the patterns the subset takes, those it refuses, and where a pattern is found in a text, ignoring case.
Bankbote's settings refuse a pattern outside the subset, and its workbench matches with a matcher of its own; a case
that one of them reads differently fails the test of that repository."""

import json
from pathlib import Path
from unittest import TestCase

from automatisierungsbote.core.pattern import PatternError, compile_pattern

CASES = json.loads(Path(__file__).with_name("safe_pattern_cases.json").read_text(encoding="utf-8"))


class SharedCasesTest(TestCase):
	def test_what_the_subset_allows(self):
		for source in CASES["allowed"]:
			with self.subTest(pattern=source):
				compile_pattern(source)

	def test_what_the_subset_refuses(self):
		for source in CASES["refused"]:
			with self.subTest(pattern=source), self.assertRaises(PatternError):
				compile_pattern(source)

	def test_where_a_pattern_is_found_ignoring_case(self):
		for source, text, expected in CASES["search"]:
			with self.subTest(pattern=source, text=text):
				self.assertIs(compile_pattern(source).search(text), expected)
