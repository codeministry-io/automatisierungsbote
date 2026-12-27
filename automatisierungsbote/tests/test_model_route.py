"""The route of a model call: the model and the base URL the model library is called with, from what Flow's
`model_config` gives for a Flow Model in the shape of Frappe 16.67 and earlier and in that of Frappe 16.68 and
later, which adds the API of a provider of the site's own. All names, keys and addresses are invented."""

import ast
import tomllib
from importlib import metadata
from pathlib import Path
from unittest import TestCase

from automatisierungsbote.core import model_route
from automatisierungsbote.core.model_route import NoRoute, Route

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://gateway.example.com/v1"
SITE_GATEWAY = "https://site-gateway.example.com"


def before(model: str, api_base: str | None = None, **params) -> dict:
	"""`model_config` of Frappe 16.67 and earlier: model, key and base, and the extra params where set."""
	config = {"model": model, "api_key": "example-key-1", "api_base": api_base}
	if params:
		config["model_params"] = params
	return config


def after(model: str, api_base: str | None = None, api: str | None = None, **params) -> dict:
	"""`model_config` of Frappe 16.68 and later: the same, and the API of a provider of the site's own."""
	config = before(model, api_base, **params)
	if api:
		config["api"] = api
	return config


class KnownProviderTest(TestCase):
	"""A model of a provider Flow knows goes to the library as it is named, on every version."""

	def test_a_model_of_a_known_provider_is_called_as_it_is_named(self):
		for model in (
			"anthropic/example-model-1",
			"openai/example-model-1",
			"openrouter/vendor/example-model-1",
		):
			for shape in (before, after):
				with self.subTest(model=model, shape=shape.__name__):
					self.assertEqual(model_route.route(shape(model)), Route(model, None))

	def test_the_base_url_of_the_model_or_its_provider_goes_with_it_unchanged(self):
		for shape in (before, after):
			with self.subTest(shape=shape.__name__):
				self.assertEqual(
					model_route.route(shape("openai/example-model-1", BASE)),
					Route("openai/example-model-1", BASE),
				)
				self.assertEqual(
					model_route.route(shape("openai/example-model-1", f"{BASE}/")),
					Route("openai/example-model-1", f"{BASE}/"),
				)

	def test_an_empty_base_url_is_none(self):
		self.assertEqual(model_route.route(before("anthropic/example-model-1", "")).api_base, None)

	def test_the_extra_params_and_the_key_do_not_change_the_route(self):
		self.assertEqual(
			model_route.route(after("anthropic/example-model-1", temperature=0)),
			Route("anthropic/example-model-1", None),
		)


class OwnProviderTest(TestCase):
	"""A provider of the site's own: on Frappe 16.67 and earlier it is one of the library's names for a server of
	one's own, which Frappe 16.68 keeps for the models saved under them; from Frappe 16.68 on it has a name of its
	own and the API its server speaks."""

	def test_a_server_of_ones_own_under_the_librarys_names_is_called_as_it_is_named(self):
		for model in (
			"custom_openai/example-model-1",
			"litellm_proxy/example-model-1",
			"custom/example-model-1",
		):
			for shape in (before, after):
				with self.subTest(model=model, shape=shape.__name__):
					self.assertEqual(model_route.route(shape(model, BASE)), Route(model, BASE))

	def test_a_provider_that_speaks_chat_completions_is_called_as_an_openai_compatible_endpoint(self):
		self.assertEqual(
			model_route.route(after("examplegw/example-model-1", BASE, "chat_completions")),
			Route("custom_openai/example-model-1", BASE),
		)
		self.assertEqual(
			model_route.route(after("examplegw/vendor/example-model-1", BASE, "chat_completions")),
			Route("custom_openai/vendor/example-model-1", BASE),
		)

	def test_the_same_server_is_called_alike_under_its_old_and_its_new_name(self):
		old = model_route.route(before("custom_openai/example-model-1", BASE))
		new = model_route.route(after("examplegw/example-model-1", BASE, "chat_completions"))
		self.assertEqual(old, new)

	def test_a_provider_that_speaks_anthropic_messages_is_called_by_that_api(self):
		self.assertEqual(
			model_route.route(after("examplegw/example-model-1", BASE, "anthropic_messages")),
			Route("anthropic/example-model-1", BASE),
		)

	def test_an_api_the_app_does_not_call_is_refused(self):
		for api in ("responses", "gemini", "example_api", 1):
			with self.subTest(api=api), self.assertRaises(NoRoute):
				model_route.route(after("examplegw/example-model-1", BASE) | {"api": api})

	def test_a_provider_of_ones_own_without_a_base_url_or_a_model_is_refused(self):
		for config in (
			after("examplegw/example-model-1", None, "chat_completions"),
			after("examplegw/example-model-1", "", "anthropic_messages"),
			after("examplegw/", BASE, "chat_completions"),
			after("examplegw", BASE, "chat_completions"),
		):
			with self.subTest(config=config), self.assertRaises(NoRoute):
				model_route.route(config)

	def test_an_empty_api_is_no_api(self):
		self.assertEqual(
			model_route.route(after("custom_openai/example-model-1", BASE) | {"api": ""}),
			Route("custom_openai/example-model-1", BASE),
		)

	def test_the_supported_apis_are_named(self):
		self.assertEqual(
			model_route.LIBRARY_PROVIDERS,
			{"chat_completions": "custom_openai", "anthropic_messages": "anthropic"},
		)


class SiteProviderTest(TestCase):
	"""The site provider whose key and gateway Flow reads from the configuration of the site: a model whose name ends
	in one starting with `claude` goes to the gateway's API under `/anthropic`, every other one to its API under
	`/openai/v1`, as Flow routes them, on every version."""

	def test_a_model_starting_with_claude_goes_to_the_anthropic_api_of_the_gateway(self):
		for shape in (before, after):
			with self.subTest(shape=shape.__name__):
				self.assertEqual(
					model_route.route(shape("grove/claude-example-1", SITE_GATEWAY)),
					Route("anthropic/claude-example-1", f"{SITE_GATEWAY}/anthropic"),
				)
		self.assertEqual(
			model_route.route(before("grove/vendor/claude-example-1", f"{SITE_GATEWAY}/")),
			Route("anthropic/vendor/claude-example-1", f"{SITE_GATEWAY}/anthropic"),
		)

	def test_every_other_model_goes_to_the_openai_api_of_the_gateway(self):
		for shape in (before, after):
			with self.subTest(shape=shape.__name__):
				self.assertEqual(
					model_route.route(shape("grove/vendor/example-model-1", f"{SITE_GATEWAY}/")),
					Route("openai/vendor/example-model-1", f"{SITE_GATEWAY}/openai/v1"),
				)

	def test_the_site_provider_is_routed_as_flow_routes_it_whatever_api_is_given(self):
		self.assertEqual(
			model_route.route(after("grove/example-model-1", SITE_GATEWAY, "chat_completions")),
			Route("openai/example-model-1", f"{SITE_GATEWAY}/openai/v1"),
		)

	def test_a_site_model_without_a_gateway_or_a_name_is_refused(self):
		for config in (
			before("grove/claude-example-1", None),
			before("grove/claude-example-1", ""),
			before("grove/", SITE_GATEWAY),
			{"model": "grove/example-model-1", "api_base": 5},
		):
			with self.subTest(config=config), self.assertRaises(NoRoute):
				model_route.route(config)


class IncompleteTest(TestCase):
	def test_a_configuration_without_a_model_is_refused(self):
		for config in ({}, {"model": None}, {"model": ""}, {"model": 5}):
			with self.subTest(config=config), self.assertRaises(NoRoute):
				model_route.route(config)

	def test_a_refusal_is_a_value_error(self):
		self.assertTrue(issubclass(NoRoute, ValueError))


def imported_from_flow(source: str) -> set[str]:
	return {
		alias.name
		for node in ast.walk(ast.parse(source))
		if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("frappe.flow")
		for alias in node.names
	}


class AdapterImportsTest(TestCase):
	"""The adapter imports nothing of Frappe's Flow module but what Frappe 16.67 and 16.68 both have, and derives the
	route itself, so it imports and asks on a Frappe without the route helper of Frappe 16.67."""

	def test_the_adapter_imports_only_the_configuration_of_a_model_from_flow(self):
		source = (ROOT / "automatisierungsbote" / "flow_adapter.py").read_text(encoding="utf-8")
		self.assertEqual(imported_from_flow(source), {"model_config"})
		self.assertNotIn("litellm_route", source)
		self.assertIn("model_route.route(", source)

	def test_the_check_of_imports_sees_an_import_from_flow(self):
		self.assertEqual(
			imported_from_flow(
				"from frappe.flow.lib.model import a, b\nfrom frappe import c\nimport frappe.flow"
			),
			{"a", "b"},
		)


class DeclarationTest(TestCase):
	"""The app declares the model library itself, at the version Frappe 16.67 pinned, equal in pyproject.toml and
	requirements-dev.txt, where the check of the dependencies reads it."""

	def test_the_library_is_declared_with_the_exact_version_the_tests_use(self):
		declared = [
			line
			for line in tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
				"dependencies"
			]
			if line.startswith("litellm")
		]
		pinned = [
			line.strip()
			for line in (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
			if line.startswith("litellm")
		]
		self.assertEqual(declared, ["litellm==1.103.2"])
		self.assertEqual(pinned, declared)
		self.assertEqual(metadata.version("litellm"), "1.103.2")
