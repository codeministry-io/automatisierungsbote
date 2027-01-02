"""The verbs of the requests the front end sends against the verbs the server allows.

A method declared `@frappe.whitelist(methods=["GET"])` that a form calls with `frappe.call`, which sends POST unless
told otherwise, is refused by Frappe with "Not permitted"; no test that calls the Python function sees it. This test
reads both sides from the sources: the methods and their allowed verbs from the Python modules, and every call of the
scripts with the verb it sends (`frappe.call` and `frappe.xcall`: POST unless `type` or the third argument says
otherwise; `fetch` with its `method`). Every call must name a method that exists and use a verb it allows; the
methods that change something allow POST only; and the calls that only inform, such as a note above a list, are
silent when they fail and read with GET. A call whose method is built at run time is listed by name and sends the
default verb."""

import ast
import re
from pathlib import Path
from unittest import TestCase

APP = Path(__file__).resolve().parents[1]
ALL = frozenset({"GET", "POST", "PUT", "DELETE"})
WRITES = {
	"rules.change_state",
	"rules.change_mode",
	"rules.amend",
	"rules.apply_observed",
	"rules.parameters_from_form",
	"model_setup.apply",
	"model_setup.try_latest",
	"engine.reevaluate",
	"engine.run_sweep",
	"engine.retry_model_provider",
	"decisions.confirm",
	"decisions.change",
	"decisions.reject",
	"decisions.undo",
	"documents_upload.upload_documents",
}
"""The methods that change something or take a body: they allow POST only, which is also what keeps a request of a
foreign page from changing anything, for Frappe checks the CSRF token of a POST only."""
INFORMATIONAL = {
	("automation_decision_list.js", "model_setup.recent_changes"),
	("automation_rule_list.js", "model_setup.recent_changes"),
	("automation_decision_list.js", "decisions.summaries"),
	("automation_rule_list.js", "rules.rule_options"),
	("automation_company_settings.js", "model_setup.trial_result"),
	("automation_decision.js", "decisions.later_decision"),
	("automation_rule.js", "engine.evaluated_again"),
	("purchase_invoice.js", "documents_upload.queue_prefill"),
	("purchase_invoice.js", "documents_upload.draft_doubts"),
}
"""The calls that only inform: a note, a count, a poll. When one fails the person sees nothing (`silent`), and a read
is sent as GET where the call sets it."""
READ_AS_GET = {
	("automation_decision_list.js", "model_setup.recent_changes"),
	("automation_rule_list.js", "model_setup.recent_changes"),
	("automation_company_settings.js", "model_setup.trial_result"),
	("automation_decision.js", "decisions.later_decision"),
	("automation_rule.js", "engine.evaluated_again"),
	("purchase_invoice.js", "documents_upload.queue_prefill"),
	("purchase_invoice.js", "documents_upload.draft_doubts"),
}
FROM_OUTSIDE = {"automatisierungsbote.arrivals.arrived"}
"""The reads no page of the app calls: a job outside the site asks them with its API key, by GET. They allow GET only,
and no script of the app may call them otherwise."""
DYNAMIC = {"automation_decision.js": 1, "bank_posting_settings.js": 1}
"""The scripts that call a method whose name they build at run time, and how many such calls each has."""

CALL = re.compile(r"frappe\s*\.\s*(x?call)\(")
FETCH = re.compile(r'fetch\(\s*"/api/method/"\s*\+\s*(\w+)\s*,\s*\{\s*method:\s*"(\w+)"')
CONSTANT = re.compile(r'const\s+([A-Z_]+)\s*=\s*"([^"]*)"\s*;')


def dotted(path: Path) -> str:
	return ".".join(path.relative_to(APP.parent).with_suffix("").parts)


def server_methods() -> dict[str, frozenset[str]]:
	"""Every whitelisted function of the app, by its dotted path, with the verbs it allows."""
	found = {}
	for path in sorted(APP.rglob("*.py")):
		if "tests" in path.parts:
			continue
		for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
			if not isinstance(node, ast.FunctionDef):
				continue
			for decorator in node.decorator_list:
				call = decorator if isinstance(decorator, ast.Call) else None
				target = call.func if call else decorator
				if not (isinstance(target, ast.Attribute) and target.attr == "whitelist"):
					continue
				verbs = ALL
				for keyword in call.keywords if call else ():
					if keyword.arg == "methods":
						verbs = frozenset(ast.literal_eval(keyword.value))
				found[f"{dotted(path)}.{node.name}"] = verbs
	return found


def balanced(text: str, start: int) -> str:
	"""The text of the arguments of the call whose opening bracket is at `start`."""
	depth, quote = 0, None
	for index in range(start, len(text)):
		char = text[index]
		if quote:
			if char == quote and text[index - 1] != "\\":
				quote = None
		elif char in "\"'`":
			quote = char
		elif char in "([{":
			depth += 1
		elif char in ")]}":
			depth -= 1
			if depth == 0:
				return text[start + 1 : index]
	raise ValueError("the call is not closed")


def split_arguments(arguments: str) -> list[str]:
	parts, depth, quote, current = [], 0, None, ""
	for char in arguments:
		if quote:
			if char == quote:
				quote = None
		elif char in "\"'`":
			quote = char
		elif char in "([{":
			depth += 1
		elif char in ")]}":
			depth -= 1
		if char == "," and depth == 0 and not quote:
			parts.append(current)
			current = ""
		else:
			current += char
	return [*parts, current] if current.strip() else parts


def resolve(expression: str, constants: dict[str, str]) -> str | None:
	"""The text of a method name from a string, a template or a sum of those and constants; None where it is built
	from anything else."""
	text = ""
	for piece in re.finditer(r'"([^"]*)"|`([^`]*)`|(\w+)|(\+)|(\s+)', expression.strip()):
		quoted, template, name = piece.group(1), piece.group(2), piece.group(3)
		if quoted is not None:
			text += quoted
		elif template is not None:
			for part in re.split(r"(\$\{\w+\})", template):
				if part.startswith("${"):
					value = constants.get(part[2:-1])
					if value is None:
						return None
					text += value
				else:
					text += part
		elif name:
			if name not in constants:
				return None
			text += constants[name]
	return text


def option(options: str, key: str) -> str | None:
	"""The value of a key of an object literal, at its top level."""
	for part in split_arguments(options.strip()[1:-1]):
		name, _, value = part.partition(":")
		if name.strip() == key:
			return value.strip()
	return None


def front_end_calls() -> tuple[list[dict], dict[str, int]]:
	"""Every call of the scripts: its file, method, verb and whether it is silent; and the calls whose method is built
	at run time, by file."""
	calls, dynamic = [], {}
	for path in sorted(APP.rglob("*.js")):
		if "tests" in path.parts or "node_modules" in path.parts:
			continue
		source = path.read_text(encoding="utf-8")
		constants = dict(CONSTANT.findall(source))
		for found in CALL.finditer(source):
			arguments = split_arguments(balanced(source, found.end() - 1))
			first = arguments[0].strip()
			if first.startswith("{"):
				method = option(first, "method")
				method = resolve(method, constants) if method else None
				verb = (option(first, "type") or "POST").strip('"').upper()
				silent = option(first, "silent") == "true"
			else:
				method = resolve(first, constants)
				verb = (
					arguments[2].strip().strip('"')
					if found.group(1) == "xcall" and len(arguments) > 2
					else "POST"
				).upper()
				silent = False
			if method is None:
				dynamic[path.name] = dynamic.get(path.name, 0) + 1
				continue
			calls.append({"file": path.name, "method": method, "verb": verb, "silent": silent})
		for found in FETCH.finditer(source):
			calls.append(
				{
					"file": path.name,
					"method": constants[found.group(1)],
					"verb": found.group(2),
					"silent": False,
				}
			)
	return calls, dynamic


def short(method: str) -> str:
	"""A method as `module.function`, without the path of the package."""
	parts = method.split(".")
	return ".".join(parts[-2:])


class VerbsTest(TestCase):
	def setUp(self):
		self.methods = server_methods()
		self.calls, self.dynamic = front_end_calls()

	def test_the_sources_are_read(self):
		self.assertGreater(len(self.methods), 40)
		self.assertGreater(len(self.calls), 30)
		self.assertEqual(self.methods["automatisierungsbote.model_setup.try_latest"], frozenset({"POST"}))
		self.assertEqual(self.methods["automatisierungsbote.model_setup.recent_changes"], ALL)

	def test_every_call_names_a_method_the_server_has_and_uses_a_verb_it_allows(self):
		for call in self.calls:
			with self.subTest(file=call["file"], method=call["method"], verb=call["verb"]):
				self.assertIn(call["method"], self.methods)
				self.assertIn(call["verb"], self.methods[call["method"]])

	def test_the_calls_whose_method_is_built_at_run_time_are_the_known_ones(self):
		self.assertEqual(self.dynamic, DYNAMIC)

	def test_what_changes_something_allows_post_only(self):
		for name in sorted(WRITES):
			with self.subTest(method=name):
				self.assertEqual(self.methods[f"automatisierungsbote.{name}"], frozenset({"POST"}))

	def test_no_method_allows_get_only_unless_every_caller_reads_with_get(self):
		for name, verbs in self.methods.items():
			if "POST" in verbs:
				continue
			with self.subTest(method=name):
				callers = [call for call in self.calls if call["method"] == name]
				if name in FROM_OUTSIDE:
					self.assertEqual(verbs, frozenset({"GET"}))
					self.assertEqual({call["verb"] for call in callers} - {"GET"}, set())
					continue
				self.assertTrue(callers)
				self.assertEqual({call["verb"] for call in callers}, {"GET"})

	def test_a_call_that_only_informs_is_silent_when_it_fails(self):
		for file, name in sorted(INFORMATIONAL):
			found = [call for call in self.calls if call["file"] == file and short(call["method"]) == name]
			with self.subTest(file=file, method=name):
				self.assertTrue(found)
				self.assertTrue(all(call["silent"] for call in found))

	def test_a_read_that_informs_is_sent_as_get(self):
		for file, name in sorted(READ_AS_GET):
			found = [call for call in self.calls if call["file"] == file and short(call["method"]) == name]
			with self.subTest(file=file, method=name):
				self.assertEqual({call["verb"] for call in found}, {"GET"})

	def test_the_settings_of_a_company_offer_the_sweep_of_the_company(self):
		script = (
			APP
			/ "automatisierungsbote"
			/ "doctype"
			/ "automation_company_settings"
			/ "automation_company_settings.js"
		).read_text(encoding="utf-8")
		self.assertIn('__("Sweep Now")', script)
		self.assertIn('method: "automatisierungsbote.engine.run_sweep"', script)
