"""What a pack declares: triggers, fact providers with typed facts, actions, checks and prompt templates; each is
validated when it is declared, found by name and kind, and the registry refuses declarations that do not fit
together."""

from dataclasses import replace
from types import ModuleType
from unittest import TestCase

from automatisierungsbote.core.display import Formatter, Found, InvalidView, Reference, text
from automatisierungsbote.core.questions import (
	MAX_TOKENS,
	MAX_TOKENS_LIMIT,
	TIMEOUT_LIMIT,
	TIMEOUT_SECONDS,
	Choice,
	Classification,
	Evidence,
	Extraction,
	Field,
	Image,
	Many,
	Record,
)
from automatisierungsbote.core.registry import (
	MAX_READINGS,
	RULE_COMPANY,
	Action,
	Check,
	Comparer,
	DuplicateName,
	Entry,
	Fact,
	FactProvider,
	FactType,
	Identity,
	InvalidEntry,
	Kind,
	LinkFilter,
	Parameter,
	ParameterSuggestion,
	ParameterType,
	PromptTemplate,
	Reading,
	Registry,
	Remedy,
	Trigger,
	UnknownName,
	build,
	offered_suggestions,
)
from automatisierungsbote.core.results import Agreement, CheckResult, Comparison, InvalidResult, Reason


def applies(document):
	return True


def provide(document):
	return {}


def build_preview(facts, parameters):
	return {}


def execute(preview):
	return "reference"


def undo(reference, reason):
	return None


def evaluate(facts, preview):
	return CheckResult("amount_matches", True, Reason("amount_matches"))


def render(facts):
	return "prompt"


def offer(facts, preview):
	return {"label": "Remember the IBAN"}


def apply(facts, preview, values):
	return {"doctype": "Bank Account", "name": "Party One"}


TRIGGER = Trigger("bank_transaction.submitted", "Bank Transaction", "on_submit", applies)
FACTS = (
	Fact("amount", FactType.NUMBER, "Amount"),
	Fact("counterparty_iban", FactType.CODE, "Counterparty IBAN"),
	Fact("description", "text", "Description"),
)
PROVIDER = FactProvider("bank_transaction", ("bank_transaction.submitted",), FACTS, provide)
ACTION = Action("journal_entry", build_preview, execute, undo)
CHECK = Check("amount_matches", evaluate, ("journal_entry",))
TEMPLATE = PromptTemplate("counterparty_kind", 2, ("description",), render)


def declared() -> Registry:
	registry = Registry()
	for declaration in (TEMPLATE, CHECK, ACTION, PROVIDER, TRIGGER):
		registry.declare(declaration, pack="accounting")
	return registry


class DeclareTest(TestCase):
	def test_each_declaration_is_an_entry_of_its_kind_with_its_main_function_as_target(self):
		registry = declared()
		self.assertEqual(
			[(entry.kind, entry.name, entry.target) for entry in registry.entries()],
			[
				(Kind.TRIGGER, "bank_transaction.submitted", applies),
				(Kind.FACT_PROVIDER, "bank_transaction", provide),
				(Kind.ACTION, "journal_entry", build_preview),
				(Kind.CHECK, "amount_matches", evaluate),
				(Kind.PROMPT_TEMPLATE, "counterparty_kind", render),
			],
		)
		self.assertEqual(
			registry.get(Kind.ACTION, "journal_entry"),
			Entry(Kind.ACTION, "journal_entry", "accounting", build_preview, ACTION),
		)

	def test_declarations_are_found_by_name(self):
		registry = declared()
		self.assertIs(registry.trigger("bank_transaction.submitted"), TRIGGER)
		self.assertIs(registry.fact_provider("bank_transaction"), PROVIDER)
		self.assertIs(registry.action("journal_entry"), ACTION)
		self.assertIs(registry.check("amount_matches"), CHECK)
		self.assertIs(registry.prompt_template("counterparty_kind"), TEMPLATE)
		with self.assertRaises(UnknownName):
			registry.action("payment_entry")

	def test_a_bare_entry_has_no_declaration(self):
		registry = Registry()
		registry.register(Kind.ACTION, "journal_entry", build_preview, pack="accounting")
		with self.assertRaises(InvalidEntry) as raised:
			registry.action("journal_entry")
		self.assertIn("without a declaration", str(raised.exception))
		self.assertEqual(registry.checks_for("journal_entry"), ())

	def test_something_that_is_not_a_declaration_is_refused(self):
		with self.assertRaises(InvalidEntry):
			Registry().declare(FACTS[0], pack="accounting")  # type: ignore[arg-type]

	def test_a_name_its_kind_holds_is_refused(self):
		registry = declared()
		with self.assertRaises(DuplicateName):
			registry.declare(Action("journal_entry", build_preview, execute, undo), pack="other_pack")

	def test_a_fact_key_another_provider_declares_is_refused_and_nothing_is_added(self):
		registry = declared()
		other = FactProvider(
			"card_transaction",
			("bank_transaction.submitted",),
			(
				Fact("card_event_code", FactType.CODE, "Card event code"),
				Fact("amount", FactType.NUMBER, "Amount"),
			),
			provide,
		)
		with self.assertRaises(DuplicateName) as raised:
			registry.declare(other, pack="other_pack")
		self.assertIn("'bank_transaction'", str(raised.exception))
		self.assertEqual(registry.names(Kind.FACT_PROVIDER), ("bank_transaction",))
		self.assertNotIn("card_event_code", [fact.key for fact in registry.facts()])


class LookupTest(TestCase):
	def test_triggers_by_document_type_and_event(self):
		registry = declared()
		later = Trigger("bank_transaction.updated", "Bank Transaction", "on_update_after_submit", applies)
		registry.declare(later, pack="accounting")
		self.assertEqual(registry.triggers_for("Bank Transaction", "on_submit"), (TRIGGER,))
		self.assertEqual(registry.triggers_for("Bank Transaction", "on_cancel"), ())
		self.assertEqual(registry.triggers_for("Journal Entry", "on_submit"), ())

	def test_facts_and_their_types_by_trigger(self):
		registry = declared()
		self.assertEqual(
			[fact.key for fact in registry.facts()], ["amount", "counterparty_iban", "description"]
		)
		self.assertEqual(registry.fact_providers_for("bank_transaction.submitted"), (PROVIDER,))
		self.assertEqual(
			registry.fact_types("bank_transaction.submitted"),
			{"amount": FactType.NUMBER, "counterparty_iban": FactType.CODE, "description": FactType.TEXT},
		)
		self.assertEqual(registry.fact_types("other.trigger"), {})

	def test_checks_by_action(self):
		registry = declared()
		every = Check("not_handled", evaluate)
		registry.declare(every, pack="accounting")
		self.assertEqual(registry.checks_for("journal_entry"), (CHECK, every))
		self.assertEqual(registry.checks_for("payment_entry"), (every,))
		self.assertTrue(every.applies_to("anything"))
		self.assertFalse(CHECK.applies_to("payment_entry"))

	def test_the_checks_that_only_decide_whether_a_person_confirms(self):
		registry = declared()
		capped = Check("amount_capped", evaluate, confirmation_only=True)
		registry.declare(capped, pack="accounting")
		self.assertFalse(CHECK.confirmation_only)
		self.assertEqual(registry.confirmation_checks(), frozenset({"amount_capped"}))
		self.assertEqual(declared().confirmation_checks(), frozenset())
		for value in ("yes", 1, None):
			with self.subTest(value=value), self.assertRaises(InvalidEntry):
				Check("amount_capped", evaluate, confirmation_only=value)


class EvidenceTest(TestCase):
	"""A check that only bars automation may say that its failure also keeps a decision out of the evidence of the
	hit-rate gate, because the result itself is in doubt."""

	def test_only_the_checks_of_confirmation_that_count_as_evidence_leave_a_failed_decision_evidence(self):
		registry = declared()
		capped = Check("amount_capped", evaluate, confirmation_only=True)
		doubtful = Check("account_doubtful", evaluate, confirmation_only=True, counts_as_evidence=False)
		registry.declare(capped, pack="accounting")
		registry.declare(doubtful, pack="accounting")
		self.assertTrue(CHECK.counts_as_evidence)
		self.assertEqual(registry.confirmation_checks(), frozenset({"amount_capped", "account_doubtful"}))
		self.assertEqual(registry.evidence_checks(), frozenset({"amount_capped"}))
		self.assertEqual(declared().evidence_checks(), frozenset())

	def test_the_property_is_a_yes_or_no_of_a_check_that_only_decides_a_confirmation(self):
		for value in ("no", 0, None):
			with self.subTest(value=value), self.assertRaises(InvalidEntry):
				Check("account_doubtful", evaluate, confirmation_only=True, counts_as_evidence=value)
		with self.assertRaises(InvalidEntry):
			Check("account_doubtful", evaluate, counts_as_evidence=False)


class RemedyTest(TestCase):
	"""A check that bars only automation may offer a person a remedy while confirming despite it, so that the next such
	case passes the check; a check that protects the books has nothing a person could remedy by confirming."""

	def test_a_check_that_bars_only_automation_offers_a_remedy(self):
		remedy = Remedy(offer, apply)
		check = Check("party_known", evaluate, confirmation_only=True, remedy=remedy)
		self.assertIs(check.remedy, remedy)
		self.assertEqual(check.remedy.offer({}, {}), {"label": "Remember the IBAN"})
		self.assertEqual(check.remedy.apply({}, {}, {})["doctype"], "Bank Account")
		self.assertIsNone(CHECK.remedy)

	def test_a_remedy_is_two_functions(self):
		for arguments in (("offer", apply), (offer, None)):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidEntry):
				Remedy(*arguments)

	def test_only_a_remedy_of_a_check_that_bars_only_automation(self):
		with self.assertRaisesRegex(InvalidEntry, "is not a remedy"):
			Check("party_known", evaluate, confirmation_only=True, remedy=offer)
		with self.assertRaisesRegex(InvalidEntry, "only decides a confirmation"):
			Check("party_known", evaluate, remedy=Remedy(offer, apply))


class ProblemsTest(TestCase):
	def test_declarations_that_fit_together_have_no_problems(self):
		self.assertEqual(declared().problems(), ())

	def test_what_a_declaration_names_must_be_declared(self):
		registry = Registry()
		for declaration in (PROVIDER, CHECK, TEMPLATE):
			registry.declare(declaration, pack="accounting")
		registry.declare(PromptTemplate("other", 1, ("missing_fact",), render), pack="accounting")
		self.assertEqual(
			registry.problems(),
			(
				"the fact provider 'bank_transaction' names the unknown trigger 'bank_transaction.submitted'",
				"the check 'amount_matches' names the unknown action 'journal_entry'",
				"the prompt template 'other' names the unknown fact 'missing_fact'",
			),
		)

	def test_build_refuses_declarations_that_do_not_fit_together(self):
		pack = ModuleType("broken")
		pack.register = lambda registry: registry.declare(CHECK, pack="broken")
		with self.assertRaises(InvalidEntry) as raised:
			build([pack])
		self.assertIn("unknown action 'journal_entry'", str(raised.exception))

	def test_build_accepts_declarations_that_fit_together(self):
		pack = ModuleType("whole")

		def register(registry):
			for declaration in (TRIGGER, PROVIDER, ACTION, CHECK, TEMPLATE):
				registry.declare(declaration, pack="whole")

		pack.register = register
		self.assertEqual(len(build([pack]).entries()), 5)


class ValidationTest(TestCase):
	def assertRefused(self, factory, *arguments, **keywords):
		with self.assertRaises(InvalidEntry):
			factory(*arguments, **keywords)

	def test_a_fact_has_a_plain_key_a_known_type_and_a_label(self):
		self.assertEqual(Fact("amount", "number", "Amount").type, FactType.NUMBER)
		self.assertRefused(Fact, "Amount", FactType.NUMBER, "Amount")
		self.assertRefused(Fact, "amount", "money", "Amount")
		self.assertRefused(Fact, "amount", FactType.NUMBER, " ")
		self.assertRefused(Fact, "amount", FactType.NUMBER, None)

	def test_a_fact_may_offer_its_values_with_labels_or_name_the_document_type_of_its_value(self):
		"""A form offers such a fact's values as a choice or as a link; the label of a value is English, as every
		label of the registry, and the user interface translates it."""
		plain = Fact("amount", FactType.NUMBER, "Amount")
		self.assertEqual((plain.choices, plain.document_type), ((), None))
		direction = Fact(
			"direction",
			FactType.CODE,
			"Direction",
			choices=[("deposit", "Deposit"), ("withdrawal", "Withdrawal")],
		)
		self.assertEqual(direction.choices, (("deposit", "Deposit"), ("withdrawal", "Withdrawal")))
		self.assertEqual(direction.choice_label("withdrawal"), "Withdrawal")
		self.assertIsNone(direction.choice_label("refund"))
		self.assertEqual(hash(direction), hash(replace(direction)))
		account = Fact("bank_account", FactType.TEXT, "Bank Account", document_type="Bank Account")
		self.assertEqual(account.document_type, "Bank Account")
		self.assertIsNone(account.choice_label("Main"))
		for choices in (
			"deposit",
			None,
			("deposit",),
			(("deposit",),),
			(("deposit", "Deposit"), ("deposit", "Deposit again")),
			(("", "Empty"),),
			((" deposit", "Deposit"),),
			(("deposit", " "),),
			(("deposit", None),),
			((1, "One"),),
		):
			with self.subTest(choices=choices):
				self.assertRefused(Fact, "direction", FactType.CODE, "Direction", choices=choices)
		for document_type in ("", " ", "Bank:Account", 1):
			with self.subTest(document_type=document_type):
				self.assertRefused(
					Fact, "bank_account", FactType.TEXT, "Bank Account", document_type=document_type
				)
		for fact_type in (FactType.NUMBER, FactType.DATE, FactType.BOOLEAN):
			with self.subTest(fact_type=fact_type):
				self.assertRefused(Fact, "fact", fact_type, "Fact", choices=(("a", "A"),))
				self.assertRefused(Fact, "fact", fact_type, "Fact", document_type="Company")
		self.assertRefused(
			Fact, "fact", FactType.CODE, "Fact", choices=(("a", "A"),), document_type="Company"
		)

	def test_an_action_and_a_prompt_template_may_have_a_title(self):
		"""The title is what a person picks the entry by; without one the name is shown."""
		self.assertIsNone(ACTION.title)
		self.assertIsNone(TEMPLATE.title)
		action = Action("fee", build_preview, execute, undo, title="Bank fee")
		template = PromptTemplate("kind", 1, (), render, title="Kind of a row")
		self.assertEqual((action.title, template.title), ("Bank fee", "Kind of a row"))
		for title in ("", " ", 1):
			with self.subTest(title=title):
				self.assertRefused(Action, "fee", build_preview, execute, undo, title=title)
				self.assertRefused(PromptTemplate, "kind", 1, (), render, title=title)

	def test_a_trigger_may_say_from_fields_of_its_document_whether_it_still_waits_for_a_person(self):
		"""A proposal about a document that no longer waits, such as a bank row reconciled by other means, is no
		longer open; the trigger says so from the fields it names, read from the document."""
		self.assertEqual((TRIGGER.pending, TRIGGER.pending_fields), (None, ()))

		def waits(values):
			return values.get("docstatus") == 1

		trigger = Trigger(
			"submitted", "Bank Transaction", "on_submit", applies, pending=waits, pending_fields=["docstatus"]
		)
		self.assertEqual(trigger.pending_fields, ("docstatus",))
		self.assertTrue(trigger.pending({"docstatus": 1}))
		for keywords in (
			{"pending": waits},
			{"pending_fields": ("docstatus",)},
			{"pending": "waits", "pending_fields": ("docstatus",)},
			{"pending": waits, "pending_fields": ("Doc Status",)},
			{"pending": waits, "pending_fields": "docstatus"},
		):
			with self.subTest(keywords=keywords):
				self.assertRefused(Trigger, "submitted", "Bank Transaction", "on_submit", applies, **keywords)

	def test_a_trigger_has_a_document_type_an_event_and_a_filter(self):
		self.assertRefused(Trigger, "Bad Name", "Bank Transaction", "on_submit", applies)
		for document_type in ("", " ", None, "Bank:Transaction"):
			with self.subTest(document_type=document_type):
				self.assertRefused(Trigger, "submitted", document_type, "on_submit", applies)
		self.assertRefused(Trigger, "submitted", "Bank Transaction", "On Submit", applies)
		self.assertRefused(Trigger, "submitted", "Bank Transaction", "on_submit", "applies")

	def test_a_fact_provider_has_triggers_facts_and_a_provide_function(self):
		fact = FACTS[0]
		self.assertEqual(FactProvider("bank", ["trigger"], [fact], provide).facts, (fact,))
		for triggers in ((), "trigger", None, ("Bad",), ("a", "a")):
			with self.subTest(triggers=triggers):
				self.assertRefused(FactProvider, "bank", triggers, (fact,), provide)
		for facts in ((), "amount", None, ("amount",), (fact, fact)):
			with self.subTest(facts=facts):
				self.assertRefused(FactProvider, "bank", ("trigger",), facts, provide)
		self.assertRefused(FactProvider, "bank", ("trigger",), (fact,), None)

	def test_an_action_has_three_callables(self):
		for arguments in ((None, execute, undo), (build_preview, None, undo), (build_preview, execute, None)):
			with self.subTest(arguments=arguments):
				self.assertRefused(Action, "journal_entry", *arguments)
		self.assertRefused(Action, "Journal Entry", build_preview, execute, undo)

	def test_an_action_says_whether_its_shadow_decisions_are_compared(self):
		self.assertTrue(ACTION.compared)
		self.assertFalse(Action("label", build_preview, execute, undo, compared=False).compared)
		self.assertRefused(Action, "label", build_preview, execute, undo, compared=0)

	def test_an_action_declares_its_parameters_and_none_by_default(self):
		self.assertEqual(ACTION.parameters, ())
		parameters = [
			Parameter("max_amount", "number", "Largest amount", "The most a row may be."),
			Parameter("phrases", ParameterType.LINES, "Phrases"),
			Parameter("accept_unknown", ParameterType.CHECK, "Accept an unknown counterparty"),
			Parameter("remark", ParameterType.TEXT, "Remark", placeholders=["rule_key", "amount"]),
		]
		action = Action("fee", build_preview, execute, undo, parameters=parameters)
		self.assertEqual(action.parameters, tuple(parameters))
		self.assertEqual(
			[(item.key, item.type, item.help, item.placeholders) for item in action.parameters],
			[
				("max_amount", ParameterType.NUMBER, "The most a row may be.", ()),
				("phrases", ParameterType.LINES, "", ()),
				("accept_unknown", ParameterType.CHECK, "", ()),
				("remark", ParameterType.TEXT, "", ("rule_key", "amount")),
			],
		)
		self.assertEqual(action.parameter("phrases"), parameters[1])
		self.assertIsNone(action.parameter("codes"))
		self.assertEqual(
			[item.value for item in ParameterType], ["check", "number", "lines", "text", "link", "links"]
		)

	def test_a_parameter_has_a_plain_key_a_known_type_a_label_and_placeholders_only_for_a_text(self):
		self.assertRefused(Parameter, "Max Amount", "number", "Largest amount")
		self.assertRefused(Parameter, "max_amount", "money", "Largest amount")
		self.assertRefused(Parameter, "max_amount", "number", " ")
		self.assertRefused(Parameter, "max_amount", "number", None)
		self.assertRefused(Parameter, "max_amount", "number", "Largest amount", None)
		self.assertRefused(Parameter, "max_amount", "number", "Largest amount", placeholders=("amount",))
		self.assertRefused(Parameter, "remark", "text", "Remark", placeholders="amount")
		self.assertRefused(Parameter, "remark", "text", "Remark", placeholders=("Amount",))
		self.assertRefused(Parameter, "remark", "text", "Remark", placeholders=("amount", "amount"))

	def test_a_link_names_its_document_type_and_may_declare_filters(self):
		group = LinkFilter("is_group", "=", False, "accounts that are no group")
		types = LinkFilter(
			"account_type", "not in", ["Bank", "Cash"], "accounts that are no bank and no cash"
		)
		account = Parameter("account", "link", "Account", document_type="Account", filters=[group, types])
		suppliers = Parameter("suppliers", ParameterType.LINKS, "Suppliers", document_type="Supplier")
		self.assertEqual(
			(account.type, account.document_type, account.filters), ("link", "Account", (group, types))
		)
		self.assertEqual((suppliers.type, suppliers.filters), (ParameterType.LINKS, ()))
		self.assertEqual((group.value, types.value), (0, ("Bank", "Cash")))
		for kind in ("link", "links"):
			with self.subTest(kind=kind):
				self.assertRefused(Parameter, "account", kind, "Account")
				self.assertRefused(Parameter, "account", kind, "Account", document_type=" ")
				self.assertRefused(Parameter, "account", kind, "Account", document_type="Account:1")
				self.assertRefused(Parameter, "account", kind, "Account", document_type=1)
				self.assertRefused(
					Parameter, "account", kind, "Account", document_type="Account", filters=group
				)
				self.assertRefused(
					Parameter, "account", kind, "Account", document_type="Account", filters=("is_group",)
				)
				self.assertRefused(
					Parameter, "account", kind, "Account", document_type="Account", placeholders=("amount",)
				)
		for kind in ("check", "number", "lines", "text"):
			with self.subTest(kind=kind):
				self.assertRefused(Parameter, "account", kind, "Account", document_type="Account")
				self.assertRefused(Parameter, "account", kind, "Account", filters=(group,))

	def test_a_filter_of_a_link_has_a_field_a_comparison_a_value_and_says_what_it_requires(self):
		self.assertEqual(LinkFilter("company", "=", RULE_COMPANY, "of the company").value, RULE_COMPANY)
		self.assertEqual(LinkFilter("status", "!=", "Left", "employees who have not left").value, "Left")
		self.assertEqual(LinkFilter("lft", "!=", 3, "not the third").value, 3)
		self.assertEqual(repr(RULE_COMPANY), "RULE_COMPANY")
		self.assertRefused(LinkFilter, "Company", "=", "A", "of the company")
		self.assertRefused(LinkFilter, None, "=", "A", "of the company")
		self.assertRefused(LinkFilter, "company", "like", "A%", "of the company")
		self.assertRefused(LinkFilter, "company", "=", None, "of the company")
		self.assertRefused(LinkFilter, "company", "=", ["A"], "of the company")
		self.assertRefused(LinkFilter, "company", "=", "A", " ")
		self.assertRefused(LinkFilter, "company", "=", "A", None)
		for operator in ("in", "not in"):
			with self.subTest(operator=operator):
				self.assertRefused(LinkFilter, "account_type", operator, "Bank", "no bank")
				self.assertRefused(LinkFilter, "account_type", operator, [], "no bank")
				self.assertRefused(LinkFilter, "account_type", operator, ["Bank", 1], "no bank")
				self.assertRefused(LinkFilter, "account_type", operator, 1, "no bank")
				self.assertRefused(LinkFilter, "account_type", operator, [RULE_COMPANY], "no bank")

	def test_a_filter_holds_for_the_value_of_the_field_of_a_document(self):
		company = LinkFilter("company", "=", RULE_COMPANY, "of the company")
		self.assertTrue(company.holds("Example GmbH", "Example GmbH"))
		self.assertFalse(company.holds("Other GmbH", "Example GmbH"))
		self.assertFalse(company.holds("Example GmbH", None))
		self.assertFalse(LinkFilter("company", "!=", RULE_COMPANY, "of another company").holds("A", None))
		self.assertTrue(LinkFilter("company", "!=", RULE_COMPANY, "of another company").holds("A", "B"))
		group = LinkFilter("is_group", "=", 0, "no group")
		self.assertTrue(group.holds(0, None))
		self.assertTrue(group.holds(False, None))
		self.assertFalse(group.holds(1, None))
		self.assertFalse(group.holds(None, None))
		self.assertTrue(LinkFilter("is_group", "=", True, "a group").holds(1, None))
		self.assertFalse(LinkFilter("status", "!=", "Left", "not left").holds("Left", None))
		self.assertTrue(LinkFilter("status", "!=", "Left", "not left").holds(None, None))
		banks = ("Bank", "Cash")
		self.assertTrue(LinkFilter("account_type", "in", banks, "a bank").holds("Cash", None))
		self.assertFalse(LinkFilter("account_type", "in", banks, "a bank").holds(None, None))
		self.assertTrue(LinkFilter("account_type", "not in", banks, "no bank").holds(None, None))
		self.assertTrue(LinkFilter("account_type", "not in", banks, "no bank").holds("Expense Account", None))
		self.assertFalse(LinkFilter("account_type", "not in", banks, "no bank").holds("Bank", None))

	def test_a_document_a_link_names_reads_with_its_title_and_links_to_it(self):
		employee = Parameter("employee", "link", "Employee", document_type="Employee")
		reference = employee.reference("HR-EMP-00001")
		self.assertEqual(reference, Reference("HR-EMP-00001", (("Employee", "name"),), titled=True))
		formatter = Formatter(find=lambda found: Found("Employee", found.value, found.value, "Erika Example"))
		self.assertEqual(text(reference, formatter), "Erika Example (HR-EMP-00001)")
		self.assertEqual(text(reference, Formatter()), "HR-EMP-00001")
		with self.assertRaises(InvalidView):
			Parameter("remark", "text", "Remark").reference("HR-EMP-00001")

	def test_a_placeholder_of_a_text_may_say_in_words_what_it_stands_for(self):
		remark = Parameter(
			"remark",
			"text",
			"Remark",
			placeholders=("amount", "rule_key"),
			placeholder_help=[("amount", "The amount of the row")],
		)
		self.assertEqual(remark.placeholder_help, (("amount", "The amount of the row"),))
		self.assertEqual(Parameter("remark", "text", "Remark", placeholders=("amount",)).placeholder_help, ())
		for help_ in ((("currency", "The currency"),), (("amount", " "),), "amount", (("amount",),)):
			with self.subTest(help=help_):
				self.assertRefused(
					Parameter, "remark", "text", "Remark", placeholders=("amount",), placeholder_help=help_
				)

	def test_the_engine_reserves_the_parameter_rule(self):
		"""The engine passes the rule an action runs for under `rule`, so no action declares a parameter of that name."""
		self.assertRefused(Parameter, "rule", "text", "Rule")

	def test_an_action_may_suggest_values_for_its_parameters(self):
		"""A pack may suggest values for the parameters of a rule, such as the accounts a chart of accounts or earlier
		bookings point to; the person sees each with why it is suggested and confirms it."""
		self.assertIsNone(ACTION.suggest_parameters)

		def suggest(company, conditions):
			return {}

		self.assertIs(
			Action("fee", build_preview, execute, undo, suggest_parameters=suggest).suggest_parameters,
			suggest,
		)
		self.assertRefused(Action, "fee", build_preview, execute, undo, suggest_parameters="suggest")
		suggestion = ParameterSuggestion("1780 - VAT prepayment", "Its number is {0}.", ("1780",))
		self.assertEqual(
			(suggestion.value, suggestion.why, suggestion.detail),
			("1780 - VAT prepayment", "Its number is {0}.", ("1780",)),
		)
		self.assertEqual(ParameterSuggestion("A", "Why.").detail, ())
		for value, why in (("", "Why."), (" ", "Why."), (None, "Why."), ("A", ""), ("A", None)):
			with self.subTest(value=value, why=why):
				self.assertRefused(ParameterSuggestion, value, why)
		self.assertRefused(ParameterSuggestion, "A", "Why.", ["1780"])

	def test_only_suggestions_for_the_declared_links_are_offered_each_value_once(self):
		account = Parameter("account", ParameterType.LINK, "Account", document_type="Account")
		accounts = Parameter("accounts", ParameterType.LINKS, "Accounts", document_type="Account")
		phrases = Parameter("phrases", ParameterType.LINES, "Phrases")
		action = Action("posting", build_preview, execute, undo, parameters=(account, accounts, phrases))
		first, second = ParameterSuggestion("A", "First."), ParameterSuggestion("B", "Second.")
		found = {
			"account": [first, ParameterSuggestion("A", "Again."), "C", second],
			"accounts": (second,),
			"phrases": [first],
			"other": [first],
			"empty": [],
		}
		self.assertEqual(
			offered_suggestions(action, found), {"account": [first, second], "accounts": [second]}
		)
		for nothing in (None, [], "account", {"account": first}, {"account": "A"}, {"account": ["A"]}):
			with self.subTest(found=nothing):
				self.assertEqual(offered_suggestions(action, nothing), {})

	def test_the_parameters_of_an_action_are_parameters_with_distinct_keys(self):
		phrases = Parameter("phrases", "lines", "Phrases")
		for parameters in ("phrases", None, ("phrases",), (phrases, phrases)):
			with self.subTest(parameters=parameters):
				self.assertRefused(Action, "fee", build_preview, execute, undo, parameters=parameters)

	def test_a_check_has_an_evaluate_function_and_action_names(self):
		self.assertEqual(Check("check", evaluate, ["journal_entry"]).actions, ("journal_entry",))
		self.assertRefused(Check, "check", None)
		self.assertRefused(Check, "check", evaluate, "journal_entry")
		self.assertRefused(Check, "check", evaluate, ("Journal Entry",))

	def test_a_prompt_template_has_a_version_from_1_and_fact_names(self):
		for version in (0, -1, True, "1", 1.0):
			with self.subTest(version=version):
				self.assertRefused(PromptTemplate, "template", version, (), render)
		self.assertRefused(PromptTemplate, "template", 1, ("Description",), render)
		self.assertRefused(PromptTemplate, "template", 1, (), None)

	def test_a_prompt_template_declares_its_answer_its_required_facts_and_a_redaction(self):
		def redact(facts):
			return {"description": "masked"}

		template = PromptTemplate(
			"row_kind",
			1,
			["description", "counterparty_iban"],
			render,
			answer=Classification(("fee", "other")),
			required=["description"],
			redact=redact,
		)
		self.assertEqual((template.required, template.redact), (("description",), redact))
		self.assertIsNone(PromptTemplate("plain", 1, (), render).answer)
		self.assertEqual(PromptTemplate("plain", 1, (), render).required, ())
		for answer in (
			Choice(fact="description"),
			Choice(parameter="accounts"),
			Extraction((Field("number", FactType.CODE),)),
			Record((Field("number", FactType.CODE), Many("lines", (Field("net", FactType.NUMBER),)))),
		):
			with self.subTest(answer=answer):
				self.assertIs(PromptTemplate("t", 1, ("description",), render, answer=answer).answer, answer)
		wrong = (
			{"answer": "classification"},
			{"answer": ("fee", "other")},
			{"required": ("amount",)},
			{"required": "description"},
			{"redact": "mask"},
			{"answer": Choice(fact="amount")},
		)
		for changes in wrong:
			with self.subTest(changes=changes):
				self.assertRefused(PromptTemplate, "t", 1, ("description",), render, **changes)

	def test_a_prompt_template_declares_the_limits_of_its_call_within_the_bounds_of_the_core(self):
		plain = PromptTemplate("plain", 1, (), render)
		self.assertEqual((plain.max_tokens, plain.timeout_seconds), (MAX_TOKENS, TIMEOUT_SECONDS))
		declared = PromptTemplate(
			"t", 1, (), render, max_tokens=MAX_TOKENS_LIMIT, timeout_seconds=TIMEOUT_LIMIT
		)
		self.assertEqual((declared.max_tokens, declared.timeout_seconds), (MAX_TOKENS_LIMIT, TIMEOUT_LIMIT))
		self.assertEqual((MAX_TOKENS_LIMIT, TIMEOUT_LIMIT), (64000, 900))
		for changes in (
			{"max_tokens": 0},
			{"max_tokens": MAX_TOKENS_LIMIT + 1},
			{"max_tokens": True},
			{"max_tokens": "4096"},
			{"timeout_seconds": 0},
			{"timeout_seconds": TIMEOUT_LIMIT + 1},
			{"timeout_seconds": 30.0},
			{"timeout_seconds": None},
		):
			with self.subTest(changes=changes):
				self.assertRefused(PromptTemplate, "t", 1, (), render, **changes)

	def test_a_prompt_template_without_readings_has_one_text_reading(self):
		plain = PromptTemplate("plain", 1, (), render)
		self.assertEqual(plain.readings, ())
		self.assertEqual(plain.effective_readings(), (Reading("text"),))
		self.assertIsNone(plain.core_fields)

	def test_a_prompt_template_declares_its_readings_as_named_variants_of_its_request(self):
		def render_image(facts):
			return "prompt of the pages"

		image = Reading("image", render_image)
		declared = PromptTemplate("t", 1, (), render, readings=[Reading("text"), image])
		self.assertEqual(declared.readings, (Reading("text"), image))
		self.assertEqual(declared.effective_readings(), declared.readings)
		self.assertIsNone(Reading("text").render)
		self.assertIs(image.render, render_image)
		self.assertEqual(MAX_READINGS, 4)

	def test_the_readings_of_a_template_are_distinct_plain_names_and_few(self):
		names = ("a", "b", "c", "d", "e")
		for readings in (
			[Reading("text"), Reading("text")],
			["text"],
			"text",
			42,
			[Reading(name) for name in names[: MAX_READINGS + 1]],
		):
			with self.subTest(readings=readings):
				self.assertRefused(PromptTemplate, "t", 1, (), render, readings=readings)
		self.assertEqual(
			len(
				PromptTemplate(
					"t", 1, (), render, readings=[Reading(name) for name in names[:MAX_READINGS]]
				).readings
			),
			MAX_READINGS,
		)
		for name in ("Text", "", None, "text image"):
			with self.subTest(name=name):
				self.assertRefused(Reading, name)
		self.assertRefused(Reading, "text", "not callable")

	def test_a_reading_carries_the_images_of_its_template_when_it_says_so(self):
		def pages(facts):
			return []

		self.assertFalse(Reading("text").images)
		plain = PromptTemplate("t", 1, (), render, images=pages)
		self.assertEqual(plain.effective_readings(), (Reading("text", images=True),))
		self.assertEqual(PromptTemplate("t", 1, (), render).effective_readings(), (Reading("text"),))
		declared = PromptTemplate(
			"t", 1, (), render, images=pages, readings=(Reading("text"), Reading("image", images=True))
		)
		self.assertEqual([item.images for item in declared.readings], [False, True])
		self.assertRefused(PromptTemplate, "t", 1, (), render, readings=(Reading("image", images=True),))
		self.assertRefused(Reading, "image", images="yes")

	def test_a_reading_may_render_images_of_its_own(self):
		def pages(facts):
			return []

		own = Reading("again", images=pages)
		self.assertIs(own.images, pages)
		declared = PromptTemplate("t", 1, (), render, readings=(Reading("text"), own))
		self.assertEqual(declared.readings, (Reading("text"), own))
		self.assertRefused(Reading, "again", images=42)

	def test_a_reading_may_say_when_it_is_asked(self):
		def alone(facts, models):
			return models == 1 and not facts.get("text")

		text = Reading("text", when=lambda facts, models: bool(facts.get("text")))
		again = Reading("again", when=alone)
		declared = PromptTemplate("t", 1, ("text",), render, readings=(text, Reading("other"), again))
		self.assertEqual(declared.readings_for({"text": "x"}, 1), (text, Reading("other")))
		self.assertEqual(declared.readings_for({}, 1), (Reading("other"), again))
		self.assertEqual(declared.readings_for({}, 2), (Reading("other"),))
		self.assertEqual(declared.effective_readings(), (text, Reading("other"), again))
		plain = PromptTemplate("plain", 1, (), render)
		self.assertEqual(plain.readings_for({}, 2), (Reading("text"),))
		self.assertIsNone(Reading("text").when)
		self.assertRefused(Reading, "text", when="always")

	def test_a_template_names_the_fields_that_count_for_the_agreement_of_its_readings(self):
		record = Record((Field("number", FactType.CODE), Many("lines", (Field("net", FactType.NUMBER),))))
		declared = PromptTemplate("t", 1, (), render, answer=record, core_fields=["number", "lines"])
		self.assertEqual(declared.core_fields, ("number", "lines"))
		extraction = Extraction((Field("number", FactType.CODE),))
		self.assertEqual(
			PromptTemplate("t", 1, (), render, answer=extraction, core_fields=("number",)).core_fields,
			("number",),
		)
		for changes in (
			{"answer": Classification(("a", "b")), "core_fields": ("number",)},
			{"answer": Choice(parameter="accounts"), "core_fields": ("number",)},
			{"answer": None, "core_fields": ("number",)},
			{"answer": record, "core_fields": "number"},
			{"answer": record, "core_fields": ("Number",)},
			{"answer": record, "core_fields": ()},
			{"answer": record, "core_fields": ("number", "number")},
		):
			with self.subTest(changes=changes):
				self.assertRefused(PromptTemplate, "t", 1, (), render, **changes)


class IgnoredFieldsDeclarationTest(TestCase):
	def assertRefused(self, factory, *arguments, **keywords):
		with self.assertRaises(InvalidEntry):
			factory(*arguments, **keywords)

	def test_a_template_names_the_fields_below_its_lists_that_do_not_count(self):
		record = Record(
			(
				Field("reason", FactType.TEXT),
				Many("lines", (Field("net", FactType.NUMBER), Field("reason", FactType.TEXT))),
			)
		)
		declared = PromptTemplate(
			"t", 1, (), render, answer=record, ignored_fields=["reason", "lines.*.reason"]
		)
		self.assertEqual(declared.ignored_fields, ("reason", "lines.*.reason"))
		self.assertEqual(PromptTemplate("t", 1, (), render, answer=record).ignored_fields, ())
		for changes in (
			{"answer": Classification(("a", "b")), "ignored_fields": ("reason",)},
			{"answer": None, "ignored_fields": ("reason",)},
			{"answer": record, "ignored_fields": "reason"},
			{"answer": record, "ignored_fields": ("Reason",)},
			{"answer": record, "ignored_fields": ("*",)},
			{"answer": record, "ignored_fields": ("lines.**.reason",)},
			{"answer": record, "ignored_fields": ("lines..reason",)},
			{"answer": record, "ignored_fields": ("reason", "reason")},
			{"answer": record, "ignored_fields": (1,)},
		):
			with self.subTest(changes=changes):
				self.assertRefused(PromptTemplate, "t", 1, (), render, **changes)


class ComparableDeclarationTest(TestCase):
	def test_a_template_may_bring_its_readings_to_a_comparable_form(self):
		def form(given, sent):
			return given

		record = Record((Field("number", FactType.CODE),))
		self.assertIs(PromptTemplate("t", 1, (), render, answer=record, comparable=form).comparable, form)
		self.assertIsNone(PromptTemplate("t", 1, (), render, answer=record).comparable)
		with self.assertRaises(InvalidEntry):
			PromptTemplate("t", 1, (), render, answer=record, comparable="lower")


class TemplateEvidenceAndImagesTest(TestCase):
	def test_a_template_may_declare_images_and_evidence_for_facts_it_sends(self):
		def pages(facts):
			return [Image(1, "image/png", b"\x89PNG invented")]

		template = PromptTemplate(
			"t",
			1,
			("row_text", "options"),
			render,
			answer=Choice(fact="options", evidence=Evidence(("row_text",), none=("none",))),
			images=pages,
		)
		self.assertIs(template.images, pages)
		self.assertIsNone(PromptTemplate("plain", 1, (), render).images)

	def test_evidence_may_only_be_taken_from_facts_the_template_sends(self):
		with self.assertRaises(InvalidEntry):
			PromptTemplate(
				"t",
				1,
				("options",),
				render,
				answer=Choice(fact="options", evidence=Evidence(("row_text",))),
			)

	def test_the_images_of_a_template_are_a_function(self):
		for images in ("pages", 3, [Image(1, "image/png", b"x")]):
			with self.subTest(images=images), self.assertRaises(InvalidEntry):
				PromptTemplate("t", 1, (), render, images=images)


class ResultTest(TestCase):
	def test_a_reason_has_a_plain_code_and_a_text_detail(self):
		self.assertEqual(Reason("check_failed", "detail").detail, "detail")
		self.assertNotIn("detail", repr(Reason("check_failed", "secret detail")))
		for code, detail in (("Check Failed", ""), ("check_failed", None)):
			with self.subTest(code=code), self.assertRaises(InvalidResult):
				Reason(code, detail)

	def test_a_check_result_names_its_check_says_passed_or_failed_and_gives_a_reason(self):
		reason = Reason("amount_matches")
		self.assertFalse(CheckResult("amount_matches", False, reason).passed)
		for arguments in (("Amount", True, reason), ("amount", 1, reason), ("amount", True, "reason")):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidResult):
				CheckResult(*arguments)


def compare(document, preview):
	return Comparison(Agreement.PENDING, Reason("nothing_done_yet"))


COMPARER = Comparer("bank_transaction.compared", "bank_transaction.submitted", compare)


class ComparerTest(TestCase):
	def test_a_comparer_is_an_entry_of_its_kind_found_by_its_trigger(self):
		registry = declared()
		entry = registry.declare(COMPARER, pack="accounting")
		self.assertEqual(entry, Entry(Kind.COMPARER, COMPARER.name, "accounting", compare, COMPARER))
		self.assertIs(registry.comparer(COMPARER.name), COMPARER)
		self.assertIs(registry.comparer_for("bank_transaction.submitted"), COMPARER)
		self.assertIsNone(registry.comparer_for("other.trigger"))
		self.assertEqual(registry.problems(), ())

	def test_a_comparer_has_a_plain_name_a_trigger_and_a_compare_function(self):
		for arguments in (
			("Compared", "bank_transaction.submitted", compare),
			("compared", "Bank Transaction", compare),
			("compared", "bank_transaction.submitted", None),
		):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidEntry):
				Comparer(*arguments)

	def test_a_comparer_of_an_unknown_trigger_and_a_second_comparer_of_a_trigger_are_problems(self):
		registry = declared()
		registry.declare(COMPARER, pack="accounting")
		registry.declare(Comparer("second", "bank_transaction.submitted", compare), pack="other_pack")
		registry.declare(Comparer("lost", "card.settled", compare), pack="other_pack")
		self.assertEqual(
			registry.problems(),
			(
				"the comparer 'lost' names the unknown trigger 'card.settled'",
				"the trigger 'bank_transaction.submitted' has more than one comparer: "
				"'bank_transaction.compared', 'second'",
			),
		)
		with self.assertRaises(InvalidEntry):
			registry.comparer_for("bank_transaction.submitted")


class TriggerScopeTest(TestCase):
	def test_a_trigger_names_the_fields_of_its_company_and_its_date(self):
		self.assertEqual((TRIGGER.company_field, TRIGGER.date_field), ("company", "posting_date"))
		dated = Trigger("bank.booked", "Bank Transaction", "on_submit", applies, date_field="date")
		self.assertEqual(dated.date_field, "date")

	def test_the_fields_are_plain_field_names(self):
		for field in ("", "Date", "date; drop", "1date", None, "posting-date"):
			with self.subTest(field=field):
				with self.assertRaises(InvalidEntry):
					Trigger("bank.booked", "Bank Transaction", "on_submit", applies, date_field=field)
				with self.assertRaises(InvalidEntry):
					Trigger("bank.booked", "Bank Transaction", "on_submit", applies, company_field=field)


class TriggerComputedScopeTest(TestCase):
	"""A document type without a company or a date field: the trigger computes them, and the sweep asks the query of
	its pack."""

	@staticmethod
	def inserted(**changes) -> Trigger:
		def company_of(document):
			return document.get("owner_company")

		def date_of(document):
			return document.get("received_on")

		def missed(company, start):
			return ("query", company, start)

		values = {"company_of": company_of, "date_of": date_of, "missed": missed}
		return Trigger("file.inserted", "File", "after_insert", applies, **(values | changes))

	def test_a_trigger_reads_company_and_date_from_the_fields_it_names(self):
		document = _Document({"company": "Muster GmbH", "posting_date": "2026-03-01"})
		self.assertEqual(TRIGGER.company_in(document), "Muster GmbH")
		self.assertEqual(TRIGGER.date_in(document), "2026-03-01")

	def test_a_trigger_computes_company_and_date_when_the_document_type_has_no_such_fields(self):
		trigger = self.inserted()
		document = _Document({"owner_company": "Muster GmbH", "received_on": "2026-03-02"})
		self.assertEqual(trigger.company_in(document), "Muster GmbH")
		self.assertEqual(trigger.date_in(document), "2026-03-02")
		self.assertEqual(trigger.missed("Muster GmbH", "2026-01-01"), ("query", "Muster GmbH", "2026-01-01"))

	def test_a_trigger_may_route_a_document_to_a_company_by_a_function_only(self):
		routed = self.inserted(reroute=lambda facts: facts.get("routed_company"))
		self.assertEqual(routed.reroute({"routed_company": "B"}), "B")
		self.assertIsNone(self.inserted().reroute)
		with self.assertRaises(InvalidEntry):
			self.inserted(reroute="B")

	def test_the_company_alone_or_the_date_alone_may_be_computed(self):
		document = _Document(
			{"owner_company": "Muster GmbH", "received_on": "2026-03-02", "company": "Other"}
		)
		only_company = self.inserted(date_of=None, date_field="received_on")
		self.assertEqual(only_company.company_in(document), "Muster GmbH")
		self.assertEqual(only_company.date_in(document), "2026-03-02")
		only_date = self.inserted(company_of=None)
		self.assertEqual(only_date.company_in(document), "Other")
		self.assertEqual(only_date.date_in(document), "2026-03-02")

	def test_a_computed_scope_needs_the_query_of_the_sweep(self):
		for changes in ({"company_of": None}, {"date_of": None}):
			with self.subTest(changes=changes), self.assertRaises(InvalidEntry) as raised:
				self.inserted(missed=None, **changes)
			self.assertEqual(
				str(raised.exception),
				"the trigger 'file.inserted' computes its company or its date and names no query of its sweep",
			)

	def test_the_functions_of_a_trigger_are_callable(self):
		for label, wording in (
			("company_of", "computation of the company"),
			("date_of", "computation of the date"),
			("missed", "query of the sweep"),
		):
			with self.subTest(label=label), self.assertRaises(InvalidEntry) as raised:
				self.inserted(**{label: "text"})
			self.assertEqual(
				str(raised.exception), f"the {wording} of the trigger 'file.inserted' is not callable"
			)

	def test_a_query_of_the_sweep_may_stand_without_a_computed_scope(self):
		trigger = Trigger(
			"file.inserted", "File", "after_insert", applies, missed=lambda company, start: None
		)
		self.assertEqual(trigger.company_in(_Document({"company": "Muster GmbH"})), "Muster GmbH")


class TriggerDueTest(TestCase):
	"""A trigger whose documents become due for an evaluation because time passes names them for each company and
	day."""

	def test_a_trigger_names_its_due_documents_by_a_function(self):
		trigger = Trigger(
			"invoice.overdue",
			"Sales Invoice",
			"on_submit",
			applies,
			due=lambda company, day: ("query", company, day),
		)
		self.assertEqual(trigger.due("Muster GmbH", "2027-02-01"), ("query", "Muster GmbH", "2027-02-01"))
		self.assertIsNone(TRIGGER.due)

	def test_the_function_of_due_documents_is_callable(self):
		with self.assertRaises(InvalidEntry) as raised:
			Trigger("invoice.overdue", "Sales Invoice", "on_submit", applies, due="text")
		self.assertEqual(
			str(raised.exception),
			"the query of the due documents of the trigger 'invoice.overdue' is not callable",
		)


class _Document:
	def __init__(self, values):
		self.values = values

	def get(self, key):
		return self.values.get(key)


class ComparisonTest(TestCase):
	def test_agreed_and_disagreed_name_the_document_compared_with(self):
		agreed = Comparison("agreed", Reason("same_account"), ("Journal Entry", "JV-0001"))
		self.assertEqual((agreed.agreement, agreed.agreed), (Agreement.AGREED, True))
		disagreed = Comparison(Agreement.DISAGREED, Reason("other_account"), ("Journal Entry", "JV-0002"))
		self.assertIs(disagreed.agreed, False)
		pending = Comparison(Agreement.PENDING, Reason("nothing_done_yet"))
		self.assertIsNone(pending.agreed)
		self.assertNotIn("JV-0001", repr(Reason("same_account", "JV-0001")))

	def test_a_comparison_that_is_not_well_formed_is_refused(self):
		for arguments in (
			("maybe", Reason("unknown")),
			(Agreement.AGREED, "reason", ("Journal Entry", "JV-0001")),
			(Agreement.AGREED, Reason("same")),
			(Agreement.AGREED, Reason("same"), ("Journal Entry",)),
			(Agreement.DISAGREED, Reason("other"), ("Journal Entry", " ")),
			(Agreement.DISAGREED, Reason("other"), ("Journal:Entry", "JV-1")),
			(Agreement.DISAGREED, Reason("other"), ["Journal Entry", "JV-1"]),
			(Agreement.PENDING, Reason("later"), ("Journal Entry", "JV-0001")),
		):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidResult):
				Comparison(*arguments)


def describe(value):
	return None


def explain(*arguments):
	return None


class PresentationTest(TestCase):
	"""What a pack may declare so that a person reads a decision: how its document and its proposal are described,
	the plain title of a check and the sentence of each reason."""

	def test_none_of_it_is_needed(self):
		self.assertIsNone(TRIGGER.describe)
		self.assertIsNone(ACTION.describe)
		self.assertIsNone(ACTION.summary)
		self.assertEqual((CHECK.title, CHECK.explain), (None, None))
		self.assertIsNone(COMPARER.explain)

	def test_a_pack_describes_its_document_its_proposal_and_its_reasons(self):
		trigger = Trigger("bank.booked", "Bank Transaction", "on_submit", applies, describe=describe)
		action = Action(
			"journal_entry",
			build_preview,
			execute,
			undo,
			describe=describe,
			summary="A Journal Entry on the date of the row.",
		)
		check = Check("amount_matches", evaluate, title="The amount matches", explain=explain)
		comparer = Comparer("compared", "bank.booked", compare, explain=explain)
		self.assertIs(trigger.describe, describe)
		self.assertIs(action.describe, describe)
		self.assertEqual(action.summary, "A Journal Entry on the date of the row.")
		self.assertEqual((check.title, check.explain), ("The amount matches", explain))
		self.assertIs(comparer.explain, explain)

	def test_what_is_given_must_fit(self):
		for make in (
			lambda: Trigger("bank.booked", "Bank Transaction", "on_submit", applies, describe="text"),
			lambda: Action("journal_entry", build_preview, execute, undo, describe=1),
			lambda: Action("journal_entry", build_preview, execute, undo, summary=" "),
			lambda: Action("journal_entry", build_preview, execute, undo, summary=["text"]),
			lambda: Check("amount_matches", evaluate, title=" "),
			lambda: Check("amount_matches", evaluate, title=3),
			lambda: Check("amount_matches", evaluate, explain="sentence"),
			lambda: Comparer("compared", "bank.booked", compare, explain=[]),
		):
			with self.assertRaises(InvalidEntry):
				make()

	def test_the_triggers_of_a_document_type(self):
		registry = declared()
		later = Trigger("bank_transaction.updated", "Bank Transaction", "on_update_after_submit", applies)
		registry.declare(later, pack="accounting")
		self.assertEqual(registry.triggers_of("Bank Transaction"), (TRIGGER, later))
		self.assertEqual(registry.triggers_of("Journal Entry"), ())


class IdentityTest(TestCase):
	"""Which facts identify a case of a trigger, for a rule made from a decision."""

	def test_a_trigger_declares_which_facts_identify_a_case(self):
		identity = Identity(
			always=("direction",), first_of=("counterparty_iban", "creditor_id"), suggested=("description",)
		)
		trigger = Trigger("bank.booked", "Bank Transaction", "on_submit", applies, identity=identity)
		self.assertEqual(trigger.identity.first_of, ("counterparty_iban", "creditor_id"))
		self.assertIsNone(TRIGGER.identity)
		self.assertEqual(Identity().always, ())

	def test_an_identity_names_distinct_plain_facts(self):
		for arguments in (
			{"always": ("Direction",)},
			{"first_of": ("iban", "iban")},
			{"suggested": "description"},
		):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidEntry):
				Identity(**arguments)
		with self.assertRaises(InvalidEntry):
			Trigger("bank.booked", "Bank Transaction", "on_submit", applies, identity=("direction",))

	def test_a_fact_the_identity_names_must_be_a_fact_of_the_trigger(self):
		registry = Registry()
		identity = Identity(
			always=("amount",), first_of=("counterparty_iban", "creditor_id"), suggested=("memo",)
		)
		registry.declare(replace(TRIGGER, identity=identity), pack="accounting")
		registry.declare(PROVIDER, pack="accounting")
		self.assertEqual(
			registry.problems(),
			(
				"the trigger 'bank_transaction.submitted' identifies a case by the unknown fact 'creditor_id'",
				"the trigger 'bank_transaction.submitted' identifies a case by the unknown fact 'memo'",
			),
		)


class ComparerReadsTest(TestCase):
	"""What a comparer may also tell of the document a person posted: how it reads, and which action it suggests."""

	def test_a_comparer_may_describe_and_suggest(self):
		def describe(doctype, name):
			return None

		def suggest(document):
			return None

		comparer = Comparer("compared", "bank.booked", compare, describe=describe, suggest=suggest)
		self.assertIs(comparer.describe, describe)
		self.assertIs(comparer.suggest, suggest)
		self.assertIsNone(COMPARER.describe)
		self.assertIsNone(COMPARER.suggest)
		for arguments in ({"describe": "x"}, {"suggest": 1}):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidEntry):
				Comparer("compared", "bank.booked", compare, **arguments)


class CrossCheckDeclarationTest(TestCase):
	"""What a pack gives a cross-check: facts that take the proposal of the rules, and a comparer that tells whether
	two previews book the same."""

	def test_a_fact_provider_may_give_its_facts_for_a_case_with_a_proposal(self):
		def with_proposal(document, proposed):
			return {}

		provider = FactProvider(
			"bank_transaction", ("bank_transaction.submitted",), FACTS, provide, with_proposal=with_proposal
		)
		self.assertIs(provider.with_proposal, with_proposal)
		self.assertIsNone(PROVIDER.with_proposal)
		with self.assertRaises(InvalidEntry):
			FactProvider(
				"bank_transaction", ("bank_transaction.submitted",), FACTS, provide, with_proposal="x"
			)

	def test_a_comparer_may_tell_whether_two_previews_book_the_same(self):
		def same(proposed, other):
			return True

		comparer = Comparer("compared", "bank.booked", compare, same_booking=same)
		self.assertIs(comparer.same_booking, same)
		self.assertIsNone(COMPARER.same_booking)
		with self.assertRaises(InvalidEntry):
			Comparer("compared", "bank.booked", compare, same_booking=1)

	def test_an_action_declares_no_parameter_that_is_the_engines(self):
		for key in ("rule", "cross_check"):
			with self.subTest(key=key), self.assertRaises(InvalidEntry):
				Parameter(key, ParameterType.TEXT, "Title")
