"""The registry of the core: packs register named fact providers, actions and checks; a name is unique within its
kind, and the listing does not depend on the order of registration."""

from types import ModuleType
from unittest import TestCase

from automatisierungsbote.core.registry import (
	Action,
	Check,
	DuplicateName,
	Entry,
	InvalidEntry,
	Kind,
	Parameter,
	Registry,
	RegistryError,
	Trigger,
	UnknownName,
	build,
)


def provider():
	return None


def other():
	return None


class RegisterTest(TestCase):
	def setUp(self):
		self.registry = Registry()

	def test_an_entry_is_found_by_its_kind_and_name(self):
		entry = self.registry.register(Kind.FACT_PROVIDER, "open_invoices", provider, pack="accounting")
		self.assertEqual(entry, Entry(Kind.FACT_PROVIDER, "open_invoices", "accounting", provider))
		self.assertIs(self.registry.get(Kind.FACT_PROVIDER, "open_invoices"), entry)
		self.assertIs(self.registry.get("fact provider", "open_invoices"), entry)

	def test_a_name_its_kind_already_holds_is_refused_and_the_first_entry_stays(self):
		self.registry.register(Kind.CHECK, "amount_matches", provider, pack="accounting")
		for pack in ("accounting", "other_pack"):
			with self.subTest(pack=pack), self.assertRaises(DuplicateName) as raised:
				self.registry.register(Kind.CHECK, "amount_matches", other, pack=pack)
			self.assertIn("'accounting'", str(raised.exception))
		self.assertIs(self.registry.get(Kind.CHECK, "amount_matches").target, provider)
		self.assertEqual(len(self.registry.entries()), 1)

	def test_each_kind_has_its_own_names(self):
		for kind in Kind:
			self.registry.register(kind, "same_name", provider, pack="accounting")
		self.assertEqual([entry.kind for entry in self.registry.entries()], list(Kind))

	def test_an_unknown_name_is_an_error(self):
		self.registry.register(Kind.ACTION, "post_payment", provider, pack="accounting")
		with self.assertRaises(UnknownName) as raised:
			self.registry.get(Kind.CHECK, "post_payment")
		self.assertIsInstance(raised.exception, LookupError)
		self.assertIn("no check is registered as 'post_payment'", str(raised.exception))

	def test_an_unknown_kind_is_an_error(self):
		with self.assertRaises(ValueError):
			self.registry.register("rule", "something", provider, pack="accounting")

	def test_names_and_packs_are_plain_lower_case_names(self):
		for name in ("fees", "bank.fees", "own_account.transfer", "vat_2026"):
			with self.subTest(name=name):
				self.registry.register(Kind.ACTION, name, provider, pack="accounting")
		for wrong in ("", "Fees", "fees ", "1fees", "fees.", ".fees", "fees__x", "fees-x", "_fees", None, 1):
			with self.subTest(name=wrong), self.assertRaises(InvalidEntry):
				self.registry.register(Kind.ACTION, wrong, provider, pack="accounting")
			with self.subTest(pack=wrong), self.assertRaises(InvalidEntry):
				self.registry.register(Kind.ACTION, "valid_name", provider, pack=wrong)
		self.assertNotIn("valid_name", self.registry.names(Kind.ACTION))

	def test_a_target_must_be_callable(self):
		with self.assertRaises(InvalidEntry) as raised:
			self.registry.register(Kind.ACTION, "post_payment", "not callable", pack="accounting")
		self.assertIn("not callable", str(raised.exception))
		self.assertEqual(self.registry.entries(), ())

	def test_every_error_is_a_registry_error(self):
		for error in (DuplicateName, UnknownName, InvalidEntry):
			with self.subTest(error=error.__name__):
				self.assertTrue(issubclass(error, RegistryError))


class ListingTest(TestCase):
	REGISTRATIONS = (
		(Kind.CHECK, "zeta"),
		(Kind.ACTION, "beta"),
		(Kind.FACT_PROVIDER, "gamma"),
		(Kind.CHECK, "alpha"),
		(Kind.FACT_PROVIDER, "alpha"),
		(Kind.ACTION, "alpha"),
	)

	def registry(self, registrations) -> Registry:
		registry = Registry()
		for kind, name in registrations:
			registry.register(kind, name, provider, pack="accounting")
		return registry

	def test_lists_by_kind_and_then_by_name(self):
		listed = [(entry.kind, entry.name) for entry in self.registry(self.REGISTRATIONS).entries()]
		self.assertEqual(
			listed,
			[
				(Kind.FACT_PROVIDER, "alpha"),
				(Kind.FACT_PROVIDER, "gamma"),
				(Kind.ACTION, "alpha"),
				(Kind.ACTION, "beta"),
				(Kind.CHECK, "alpha"),
				(Kind.CHECK, "zeta"),
			],
		)

	def test_the_listing_does_not_depend_on_the_order_of_registration(self):
		forward = self.registry(self.REGISTRATIONS)
		backward = self.registry(reversed(self.REGISTRATIONS))
		self.assertEqual(forward.entries(), backward.entries())
		for kind in Kind:
			with self.subTest(kind=kind):
				self.assertEqual(forward.names(kind), backward.names(kind))

	def test_lists_one_kind(self):
		registry = self.registry(self.REGISTRATIONS)
		self.assertEqual(registry.names(Kind.ACTION), ("alpha", "beta"))
		self.assertEqual([entry.kind for entry in registry.entries("check")], [Kind.CHECK, Kind.CHECK])

	def test_an_empty_registry_lists_nothing(self):
		registry = Registry()
		self.assertEqual(registry.entries(), ())
		self.assertEqual(registry.names(Kind.CHECK), ())


class BuildTest(TestCase):
	@staticmethod
	def pack(name: str, *registrations: tuple[Kind, str]) -> ModuleType:
		module = ModuleType(name)

		def register(registry: Registry) -> None:
			for kind, entry_name in registrations:
				registry.register(kind, entry_name, provider, pack=name)

		module.register = register
		return module

	def test_each_pack_registers_into_one_registry(self):
		registry = build([self.pack("first", (Kind.CHECK, "one")), self.pack("second", (Kind.ACTION, "two"))])
		self.assertEqual(
			[(entry.pack, entry.kind, entry.name) for entry in registry.entries()],
			[("second", Kind.ACTION, "two"), ("first", Kind.CHECK, "one")],
		)

	def test_two_packs_with_the_same_name_of_a_kind_are_refused(self):
		with self.assertRaises(DuplicateName):
			build([self.pack("first", (Kind.CHECK, "one")), self.pack("second", (Kind.CHECK, "one"))])

	def test_a_pack_without_a_register_function_is_refused(self):
		not_callable = ModuleType("not_callable")
		not_callable.register = "register"
		for module in (ModuleType("without"), not_callable):
			with self.subTest(pack=module.__name__), self.assertRaises(InvalidEntry) as raised:
				build([module])
			self.assertIn(f"the pack {module.__name__} has no register function", str(raised.exception))

	def test_no_pack_gives_an_empty_registry(self):
		self.assertEqual(build([]).entries(), ())


class WhatADeclarationSaysTest(TestCase):
	"""What a trigger, a parameter, an action and a check say of themselves beyond what they do."""

	@staticmethod
	def nothing(*_given):
		return None

	def test_a_switch_is_true_or_false(self):
		for wrong in (
			lambda: Trigger("a.b", "File", "after_insert", self.nothing, only_with_rule=1),
			lambda: Parameter("a", "text", "A", rule_only=1),
			lambda: Parameter("a", "text", "A", untested=None),
			lambda: Action("a.b", self.nothing, self.nothing, self.nothing, fresh_facts=1),
		):
			with self.subTest(), self.assertRaises(InvalidEntry):
				wrong()

	def test_only_a_fact_a_parameter_names_can_be_kept_from_being_tested(self):
		with self.assertRaises(InvalidEntry):
			Parameter("a", "text", "A", untested=True)
		self.assertTrue(Parameter("a", "text", "A", fact_document_type="File", untested=True).untested)

	def test_the_reasons_after_which_nothing_changes_and_the_one_that_waits_for_a_day(self):
		for changes in (
			{"final": "x"},
			{"final": ("A b",)},
			{"waits": "A b"},
			{"final": ("x",), "waits": "x"},
		):
			with self.subTest(changes=changes), self.assertRaises(InvalidEntry):
				Check("a.b", self.nothing, **changes)
		registry = Registry()
		registry.declare(Check("a.plain", self.nothing), pack="a")
		registry.declare(Check("a.both", self.nothing, final=["old"], waits="not_yet"), pack="a")
		self.assertEqual(registry.final_reasons(), {"a.both": ("old",)})
		self.assertEqual(registry.waiting_reasons(), {"a.both": "not_yet"})
