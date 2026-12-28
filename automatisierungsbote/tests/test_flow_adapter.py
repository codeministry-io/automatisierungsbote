"""The model adapter on a site. The contract test checks that what the adapter relies on of Frappe's Flow module
and of the model library the app declares still exists in the Frappe the CI installs, so that a change upstream
fails here. The other tests put a local stub transport in place of the call of the model: no test reaches a model
or any other service."""

import inspect
import logging
import os
import sys
import time
import types
from types import SimpleNamespace
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote import flow_adapter
from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.questions import Field, Image, Many, Question, QuestionKind, RawAnswer
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import make_flow_model, user

setUpModule, tearDownModule = helpers.site_guard()

# The library loads its table of models from the network on its first import unless told to use its own copy.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

INVENTED_DESCRIPTION = "Kontofuehrung Quorvex Musterbank"
INVENTED_ANSWER = '{"answer": "fee", "why": "Quorvex"}'


def question(**changes) -> Question:
	values = {
		"template": "transaction.kind",
		"template_version": 1,
		"kind": QuestionKind.CLASSIFICATION,
		"facts_sent": {"transaction.description": INVENTED_DESCRIPTION},
		"prompt": f"What kind of bank transaction is this? {INVENTED_DESCRIPTION}",
		"allowed": ("fee", "other"),
	}
	return Question(**(values | changes))


def record_question(**changes) -> Question:
	values = {
		"kind": QuestionKind.RECORD,
		"allowed": (),
		"fields": (
			Field("number", FactType.CODE),
			Many("lines", (Field("net", FactType.NUMBER, required=False),)),
		),
	}
	return question(**(values | changes))


class StubTransport:
	"""Stands in for the call of the model: records each request and answers with the text, or raises."""

	def __init__(
		self, text: str = '{"answer": "fee"}', error: Exception | None = None, tokens: tuple = (None, None)
	):
		self.text, self.error, self.tokens = text, error, tokens
		self.requests: list[dict] = []

	def __call__(self, kwargs):
		self.requests.append(dict(kwargs))
		if self.error is not None:
			raise self.error
		return flow_adapter.Completion(self.text, *self.tokens)


class Rejected(Exception):
	"""What the fake service raises for a request it refuses."""


class FakeService:
	"""Stands in for the library's call of a model, behind the adapter's own `completion`: records each request and
	answers as a service does, with the text of the first choice and its finish reason, after a delay, or refuses a
	request that sets a temperature, as some models and API versions do."""

	def __init__(
		self,
		text: str | None = '{"answer": "fee"}',
		finish_reason: str = "stop",
		delay: float = 0,
		rejects_temperature: bool = False,
		usage: object = None,
	):
		self.text, self.finish_reason = text, finish_reason
		self.delay, self.rejects_temperature = delay, rejects_temperature
		self.usage = usage
		self.requests: list[dict] = []

	def __call__(self, **kwargs):
		self.requests.append(kwargs)
		if self.rejects_temperature and "temperature" in kwargs:
			raise Rejected("this model does not take the temperature")
		if self.delay:
			time.sleep(self.delay)
		message = SimpleNamespace(content=self.text)
		return SimpleNamespace(
			choices=[SimpleNamespace(message=message, finish_reason=self.finish_reason)], usage=self.usage
		)


class Captured(logging.Handler):
	def __init__(self):
		super().__init__(logging.DEBUG)
		self.lines: list[str] = []

	def emit(self, record):
		self.lines.append(record.getMessage())


def flow_present() -> bool:
	return bool(frappe.db.exists("DocType", flow_adapter.FLOW_MODEL))


GATEWAY = "https://gateway.example.com/v1"
SITE_GATEWAY = "https://site-gateway.example.com"


def make_flow_provider(*, api: str | None = None, base_url: str | None = None) -> str:
	"""A Flow Provider of the site's own with an invented name, written without its controller, which would ask
	Flow's list of providers; the API is set only where this Frappe's Flow Provider has the field."""
	provider = f"examplegw{frappe.generate_hash(length=6)}"
	values = {"doctype": "Flow Provider", "provider": provider, "enabled": 1, "base_url": base_url}
	if api and frappe.get_meta("Flow Provider").get_field("api"):
		values["api"] = api
	row = frappe.get_doc(values)
	row.name = provider
	row.db_insert()
	return provider


def configured(**config):
	"""Puts `config` in place of what Flow's `model_config` gives for any Flow Model."""
	return mock.patch("frappe.flow.lib.model.model_config", return_value=config)


class ContractTest(IntegrationTestCase):
	"""What the adapter relies on of the Frappe the CI installs."""

	def setUp(self):
		if not flow_present():
			self.skipTest("this Frappe has no Flow module")

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def test_the_doctypes_of_flow_have_the_fields_the_adapter_reads(self):
		model = frappe.get_meta("Flow Model")
		for fieldname, fieldtype in (
			("title", "Data"),
			("enabled", "Check"),
			("embedding", "Check"),
			("model_id", "Autocomplete"),
			("provider", "Link"),
			("api_key", "Password"),
			("base_url", "Data"),
			("extra_params", "JSON"),
			("roles", "Table MultiSelect"),
		):
			with self.subTest(field=fieldname):
				self.assertEqual(model.get_field(fieldname).fieldtype, fieldtype)
		self.assertEqual(model.get_field("roles").options, "Has Role")
		self.assertEqual(model.autoname, "field:title")
		provider = frappe.get_meta("Flow Provider")
		for fieldname in ("provider", "enabled", "api_key", "base_url"):
			with self.subTest(field=fieldname):
				self.assertIsNotNone(provider.get_field(fieldname))

	def test_the_helpers_of_flow_take_what_the_adapter_passes(self):
		from frappe.flow.lib import model

		self.assertIn("check_permission", inspect.signature(model.model_config).parameters)
		name = make_flow_model()
		config = model.model_config(name, check_permission=False)
		self.assertEqual(config["model"], "custom/example-model-1")
		self.assertTrue({"model", "api_key", "api_base"} <= set(config))
		self.assertIsNone(config.get("api"))

	def test_a_provider_of_the_sites_own_gives_the_api_its_server_speaks_where_flow_has_one(self):
		# Frappe 16.68 and later have the API of a provider of the site's own; earlier versions give none.
		provider = make_flow_provider(api="chat_completions", base_url=GATEWAY)
		from frappe.flow.lib import model

		name = make_flow_model(model_id=f"{provider}/example-model-1")
		config = model.model_config(name, check_permission=False)
		self.assertEqual(config["model"], f"{provider}/example-model-1")
		if frappe.get_meta("Flow Provider").get_field("api"):
			self.assertEqual((config["api_base"], config.get("api")), (GATEWAY, "chat_completions"))
		else:
			self.assertIsNone(config.get("api"))

	def test_the_library_offers_what_the_adapter_calls(self):
		import litellm

		for name in ("completion", "supports_response_schema", "get_supported_openai_params"):
			with self.subTest(name=name):
				self.assertTrue(callable(getattr(litellm, name)))
		self.assertTrue(issubclass(litellm.Timeout, Exception))
		parameters = inspect.signature(litellm.completion).parameters
		for name in (
			"model",
			"messages",
			"timeout",
			"temperature",
			"max_tokens",
			"response_format",
			"api_key",
		):
			with self.subTest(parameter=name):
				self.assertIn(name, parameters)
		self.assertIn("drop_params", inspect.getsource(litellm.completion))
		self.assertIsInstance(litellm.supports_response_schema(model="custom/example-model-1"), bool)
		self.assertIsInstance(flow_adapter._temperature_accepted("custom/example-model-1"), bool)
		self.assertIn("model", inspect.signature(litellm.get_model_info).parameters)
		self.assertEqual(flow_adapter.CUT, "length")

	def test_the_call_reads_the_text_of_an_answer_without_reaching_a_model(self):
		# The library answers itself with the mock response and sends nothing.
		text = flow_adapter.completion(
			{
				"model": "custom/example-model-1",
				"messages": question().messages(),
				"mock_response": '{"answer": "other"}',
			}
		)
		self.assertEqual(text.text, '{"answer": "other"}')
		with self.assertRaises(flow_adapter.ModelTimeout):
			flow_adapter.completion(
				{
					"model": "custom/example-model-1",
					"messages": question().messages(),
					"mock_timeout": True,
					"timeout": 1,
				}
			)

	def test_an_answer_the_library_reports_as_cut_at_the_length_limit_is_truncated(self):
		# A service reports a cut answer by the finish reason of the choice; the library maps each service's own
		# name for it, such as max_tokens or MAX_TOKENS, to "length".
		for reason in ("length", "max_tokens", "MAX_TOKENS"):
			with self.subTest(reason=reason), self.assertRaises(flow_adapter.AnswerTruncated) as raised:
				flow_adapter.completion(
					{
						"model": "custom/example-model-1",
						"messages": question().messages(),
						"mock_response": {
							"choices": [
								{
									"index": 0,
									"message": {"role": "assistant", "content": '{"answer": "ot'},
									"finish_reason": reason,
								}
							]
						},
					}
				)
			self.assertEqual(raised.exception.text, '{"answer": "ot')

	def test_an_answer_the_library_returns_after_the_timeout_is_a_timeout(self):
		with self.assertRaises(flow_adapter.ModelTimeout) as raised:
			flow_adapter.completion(
				{
					"model": "custom/example-model-1",
					"messages": question().messages(),
					"mock_response": '{"answer": "other"}',
					"mock_delay": 1.2,
					"timeout": 1,
				}
			)
		self.assertEqual(raised.exception.text, '{"answer": "other"}')

	def test_the_adapter_finds_the_flow_module(self):
		self.assertTrue(flow_adapter.available())


class AdapterTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def setUp(self):
		if not flow_present():
			self.skipTest("this Frappe has no Flow module")
		self.transport = self.stub(StubTransport())
		self.log = Captured()
		logger = logging.getLogger(f"automatisierungsbote.adapter.{id(self)}")
		logger.addHandler(self.log)
		logger.setLevel(logging.DEBUG)
		logger.propagate = False
		patcher = mock.patch.object(flow_adapter, "_logger", return_value=logger)
		patcher.start()
		self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def stub(self, transport: StubTransport) -> StubTransport:
		patcher = mock.patch.object(flow_adapter, "completion", side_effect=transport)
		patcher.start()
		self.addCleanup(patcher.stop)
		return transport

	def ask(self, model, asked=None) -> RawAnswer:
		return flow_adapter.ask(model, user("acting"), asked or question())

	def test_the_line_of_a_call_counts_its_tokens(self):
		self.stub(StubTransport(tokens=(1200, 80)))
		raw = self.ask(make_flow_model())
		self.assertEqual((raw.tokens_in, raw.tokens_out), (1200, 80))
		self.assertIn("tokens_in=1200 tokens_out=80", self.log.lines[-1])

	def test_an_enabled_model_is_asked_once_with_a_bounded_request(self):
		name = make_flow_model()
		raw = self.ask(name)
		self.assertEqual(
			(raw.text, raw.model, raw.failure), ('{"answer": "fee"}', f"{name} (custom/example-model-1)", "")
		)
		self.assertGreaterEqual(raw.duration_ms, 0)
		(request,) = self.transport.requests
		self.assertEqual(request["model"], "custom/example-model-1")
		self.assertEqual(request["messages"], question().messages())
		self.assertEqual(
			(request["max_tokens"], request["timeout"], request["num_retries"], request["drop_params"]),
			(512, 30, 0, True),
		)
		self.assertNotIn("temperature", request)
		self.assertNotIn("api_key", request)
		self.assertEqual(flow_adapter.identity(name), f"{name} (custom/example-model-1)")
		self.assertEqual(flow_adapter.identity(""), "")

	def test_a_structured_output_as_a_schema_where_the_model_takes_one_and_otherwise_as_an_object(self):
		name = make_flow_model()
		for schema, expected in ((True, "json_schema"), (False, "json_object")):
			with (
				self.subTest(schema=schema),
				mock.patch.object(flow_adapter, "_schema_supported", return_value=schema),
			):
				self.ask(name)
				request = self.transport.requests[-1]
				self.assertEqual(request["response_format"]["type"], expected)
				self.assertTrue(request["drop_params"])
				self.assertNotIn("temperature", request)
		self.assertEqual(
			self.transport.requests[-2]["response_format"]["json_schema"],
			{"name": "answer", "schema": question().json_schema(), "strict": True},
		)

	def test_a_record_is_never_asked_as_a_schema_but_as_an_object_described_in_the_instructions(self):
		name = make_flow_model()
		with mock.patch.object(flow_adapter, "_schema_supported", return_value=True):
			self.ask(name, record_question())
		request = self.transport.requests[-1]
		self.assertEqual(request["response_format"], {"type": "json_object"})
		self.assertEqual(request["messages"], record_question().messages())
		self.assertIn('"lines[].net"', request["messages"][0]["content"])

	def test_a_call_may_take_the_highest_limits_of_a_template(self):
		name = make_flow_model(extra_params='{"max_tokens": 99999, "timeout": 5}')
		self.ask(name, record_question(max_tokens=64000, timeout_seconds=900))
		request = self.transport.requests[-1]
		self.assertEqual((request["max_tokens"], request["timeout"]), (64000, 900))

	def test_a_temperature_of_the_model_is_sent_only_where_the_model_takes_one(self):
		name = make_flow_model(extra_params='{"temperature": 0, "top_p": 0.5}')
		for accepted, expected in ((True, True), (False, False)):
			with (
				self.subTest(accepted=accepted),
				mock.patch.object(flow_adapter, "_temperature_accepted", return_value=accepted),
			):
				self.ask(name)
				request = self.transport.requests[-1]
				self.assertEqual("temperature" in request, expected)
				self.assertEqual(request["top_p"], 0.5)

	def test_the_library_decides_what_a_model_takes_and_an_unknown_model_gets_what_the_operator_set(self):
		import litellm

		with mock.patch.object(
			litellm, "get_supported_openai_params", return_value=["temperature", "max_tokens"]
		):
			self.assertTrue(flow_adapter._temperature_accepted("example/known-model"))
		with mock.patch.object(litellm, "get_supported_openai_params", return_value=["max_tokens"]):
			self.assertFalse(flow_adapter._temperature_accepted("example/reasoning-model"))
		for unknown in (None, RuntimeError("unknown model")):
			with mock.patch.object(
				litellm,
				"get_supported_openai_params",
				side_effect=unknown if isinstance(unknown, Exception) else None,
				return_value=unknown if not isinstance(unknown, Exception) else None,
			):
				self.assertTrue(flow_adapter._temperature_accepted("example/unknown-model"))

	def test_images_go_into_the_message_of_a_model_that_takes_them(self):
		name = make_flow_model()
		page = Image(1, "image/png", b"\x89PNG invented page")
		asked = question(images=(page,))
		with mock.patch.object(flow_adapter, "_vision_accepted", return_value=True):
			raw = self.ask(name, asked)
		self.assertEqual(raw.failure, "")
		(request,) = self.transport.requests
		self.assertEqual(request["messages"], asked.messages())
		self.assertEqual(request["messages"][1]["content"][1]["image_url"]["url"], page.data_url())

	def test_a_model_that_cannot_take_images_gives_a_reason_and_is_not_called(self):
		name = make_flow_model()
		asked = question(images=(Image(1, "image/png", b"\x89PNG invented page"),))
		with mock.patch.object(flow_adapter, "_vision_accepted", return_value=False):
			raw = self.ask(name, asked)
		self.assertEqual((raw.text, raw.failure), ("", "model_images_unsupported"))
		self.assertEqual(raw.model, f"{name} (custom/example-model-1)")
		self.assertEqual(self.transport.requests, [])
		self.assertIn("reason=model_images_unsupported", self.log.lines[0])
		self.assertNotIn("invented", self.log.lines[0])

	def test_a_question_without_images_never_asks_whether_the_model_takes_them(self):
		name = make_flow_model()
		with mock.patch.object(flow_adapter, "_vision_accepted", side_effect=AssertionError):
			self.assertEqual(self.ask(name).failure, "")

	def test_the_library_decides_what_takes_images_and_an_unknown_model_is_tried(self):
		import litellm

		for info, accepted in (
			({"supports_vision": True}, True),
			({"supports_vision": False}, False),
			({"supports_vision": None}, True),
			({}, True),
			(RuntimeError("unknown model"), True),
		):
			with (
				self.subTest(info=info),
				mock.patch.object(
					litellm,
					"get_model_info",
					side_effect=info if isinstance(info, Exception) else None,
					return_value=None if isinstance(info, Exception) else info,
				),
			):
				self.assertEqual(flow_adapter._vision_accepted("example/some-model"), accepted)

	def test_a_model_the_library_has_no_entry_for_is_sent_the_images(self):
		# The real library: it says "no images" for a model it does not know, which is not knowing that it takes none.
		self.assertTrue(flow_adapter._vision_accepted("example/unknown-model-that-no-table-lists"))
		name = make_flow_model(model_id="example/unknown-model-that-no-table-lists")
		page = Image(1, "image/png", b"\x89PNG invented page")
		raw = self.ask(name, question(images=(page,)))
		self.assertEqual(raw.failure, "")
		(request,) = self.transport.requests
		self.assertEqual(request["messages"][1]["content"][1]["image_url"]["url"], page.data_url())

	def test_the_extra_params_of_a_model_apply_but_never_to_what_bounds_the_call(self):
		name = make_flow_model(
			extra_params='{"temperature": 1, "top_p": 0.5, "max_tokens": 99999, "timeout": 600, "stream": true}'
		)
		self.ask(name)
		request = self.transport.requests[-1]
		self.assertEqual((request["temperature"], request["top_p"]), (1, 0.5))
		self.assertEqual((request["max_tokens"], request["timeout"]), (512, 30))
		self.assertNotIn("stream", request)

	def test_the_request_takes_the_limits_the_template_declares(self):
		name = make_flow_model(extra_params='{"max_tokens": 99999, "timeout": 600}')
		self.ask(name, question(max_tokens=4096, timeout_seconds=90))
		request = self.transport.requests[-1]
		self.assertEqual((request["max_tokens"], request["timeout"]), (4096, 90))

	def test_a_model_that_cannot_be_asked_is_no_answer_with_the_reason(self):
		disabled = make_flow_model(enabled=0)
		embedding = make_flow_model(embedding=1)
		closed = make_flow_model(roles=("Accounts Manager",))
		for model, failure in (
			(None, "model_not_configured"),
			("", "model_not_configured"),
			("No Such Model", "model_not_configured"),
			(disabled, "model_disabled"),
			(embedding, "model_not_configured"),
			(closed, "model_not_permitted"),
		):
			with self.subTest(model=model):
				raw = self.ask(model)
				self.assertEqual((raw.text, raw.failure), ("", failure))
		self.assertEqual(self.ask(disabled).model, f"{disabled} (custom/example-model-1)")
		self.assertEqual(self.ask(None).model, "none")
		self.assertEqual(self.transport.requests, [])

	def test_a_model_with_roles_is_asked_for_a_user_holding_one(self):
		name = make_flow_model(roles=("Accounts Manager", "Automatisierungsbote"))
		self.assertEqual(self.ask(name).failure, "")
		self.assertEqual(len(self.transport.requests), 1)

	def test_the_call_takes_the_route_the_app_derives_from_the_configuration_of_flow(self):
		name = make_flow_model()
		for config, expected in (
			({"model": "anthropic/example-model-1", "api_base": None}, ("anthropic/example-model-1", None)),
			({"model": "openai/example-model-1", "api_base": GATEWAY}, ("openai/example-model-1", GATEWAY)),
			(
				{"model": "custom_openai/example-model-1", "api_base": GATEWAY},
				("custom_openai/example-model-1", GATEWAY),
			),
			(
				{"model": "examplegw/example-model-1", "api_base": GATEWAY, "api": "chat_completions"},
				("custom_openai/example-model-1", GATEWAY),
			),
			(
				{"model": "examplegw/example-model-1", "api_base": GATEWAY, "api": "anthropic_messages"},
				("anthropic/example-model-1", GATEWAY),
			),
			(
				{"model": "grove/claude-example-1", "api_base": SITE_GATEWAY},
				("anthropic/claude-example-1", f"{SITE_GATEWAY}/anthropic"),
			),
			(
				{"model": "grove/vendor/example-model-1", "api_base": SITE_GATEWAY},
				("openai/vendor/example-model-1", f"{SITE_GATEWAY}/openai/v1"),
			),
		):
			with (
				self.subTest(config=config),
				configured(**config, api_key="example-key-1", model_params={"top_p": 0.5}),
			):
				raw = self.ask(name)
				self.assertEqual(raw.failure, "")
				request = self.transport.requests[-1]
				self.assertEqual((request["model"], request.get("api_base")), expected)
				self.assertEqual((request["api_key"], request["top_p"]), ("example-key-1", 0.5))

	def test_a_model_of_a_provider_of_the_sites_own_is_called_by_the_api_its_server_speaks(self):
		if not frappe.get_meta("Flow Provider").get_field("api"):
			self.skipTest("this Frappe's Flow Provider has no API")
		provider = make_flow_provider(api="chat_completions", base_url=GATEWAY)
		raw = self.ask(make_flow_model(model_id=f"{provider}/example-model-1"))
		self.assertEqual(raw.failure, "")
		(request,) = self.transport.requests
		self.assertEqual((request["model"], request["api_base"]), ("custom_openai/example-model-1", GATEWAY))
		self.assertNotIn("api_key", request)

	def test_a_provider_whose_api_the_app_does_not_call_is_refused_and_not_called(self):
		name = make_flow_model()
		for api in ("responses", "gemini"):
			with (
				self.subTest(api=api),
				configured(model="examplegw/example-model-1", api_key=None, api_base=GATEWAY, api=api),
			):
				raw = self.ask(name)
				self.assertEqual((raw.text, raw.failure), ("", "model_not_configured"))
				self.assertEqual(raw.model, f"{name} (custom/example-model-1)")
		with configured(
			model="examplegw/example-model-1", api_key=None, api_base=None, api="chat_completions"
		):
			self.assertEqual(self.ask(name).failure, "model_not_configured")
		self.assertEqual(self.transport.requests, [])
		self.assertIn("reason=model_not_configured", self.log.lines[-1])

	def test_the_adapter_asks_on_a_flow_without_the_route_helper_of_frappe_16_67(self):
		from frappe.flow.lib import model

		stand_in = types.ModuleType(model.__name__)
		stand_in.__spec__ = model.__spec__
		stand_in.model_config = model.model_config
		name = make_flow_model()
		with mock.patch.dict(sys.modules, {model.__name__: stand_in}):
			raw = self.ask(name)
		self.assertFalse(hasattr(stand_in, "litellm_route"))
		self.assertEqual(raw.failure, "")
		self.assertEqual(self.transport.requests[-1]["model"], "custom/example-model-1")

	def test_without_the_flow_module_nothing_is_asked(self):
		name = make_flow_model()
		with mock.patch.object(flow_adapter, "available", return_value=False):
			raw = self.ask(name)
			self.assertEqual(flow_adapter.identity(name), name)
		self.assertEqual((raw.text, raw.failure, raw.model), ("", "flow_missing", name))
		self.assertEqual(self.transport.requests, [])

	def test_a_timeout_or_an_error_of_the_provider_is_no_answer_and_never_raises(self):
		name = make_flow_model()
		for error, failure in (
			(flow_adapter.ModelTimeout(), "model_timeout"),
			(RuntimeError(f"the provider refused {INVENTED_DESCRIPTION}"), "model_provider_error"),
			(TypeError("the model answered without text"), "model_provider_error"),
		):
			with self.subTest(failure=failure):
				self.stub(StubTransport(error=error))
				raw = self.ask(name)
				self.assertEqual((raw.text, raw.failure), ("", failure))
		before = len(frappe.local.message_log or [])
		with mock.patch(
			"frappe.flow.lib.model.model_config", side_effect=lambda *args, **kwargs: frappe.throw("refused")
		):
			self.assertEqual(self.ask(name).failure, "model_not_configured")
		self.assertEqual(len(frappe.local.message_log or []), before)

	def test_an_answer_cut_at_the_length_limit_is_no_answer_and_keeps_what_came_back(self):
		name = make_flow_model()
		self.stub(StubTransport(error=flow_adapter.AnswerTruncated('{"answer": "fe')))
		raw = self.ask(name)
		self.assertEqual((raw.text, raw.failure), ('{"answer": "fe', "model_answer_truncated"))
		self.stub(StubTransport(error=flow_adapter.AnswerTruncated(None)))
		self.assertEqual((self.ask(name).text, self.ask(name).failure), ("", "model_answer_truncated"))
		self.assertIn("reason=model_answer_truncated", self.log.lines[-1])
		self.assertIn("max_tokens=512 timeout_seconds=30", self.log.lines[-1])

	def test_the_log_holds_no_prompt_fact_or_answer(self):
		name = make_flow_model(f"Example Model Log {frappe.generate_hash(length=4)}".replace("fee", "x"))
		self.stub(StubTransport(INVENTED_ANSWER))
		self.ask(name)
		self.stub(StubTransport(error=RuntimeError(INVENTED_ANSWER)))
		self.ask(name)
		self.assertEqual(len(self.log.lines), 2)
		for line in self.log.lines:
			with self.subTest(line=line):
				self.assertTrue(
					line.startswith("automatisierungsbote event=model_asked model_step=transaction.kind@1")
				)
				for value in (INVENTED_DESCRIPTION, "Quorvex", "fee", "What kind"):
					self.assertNotIn(value, line)
		self.assertIn("reason=model_provider_error", self.log.lines[1])
		self.assertIn("error=RuntimeError", self.log.lines[1])
		self.assertIn("duration_ms=", self.log.lines[0])
		self.assertIn("max_tokens=512 timeout_seconds=30", self.log.lines[0])


class ServiceTest(IntegrationTestCase):
	"""The adapter against a fake model service in place of the library's call: what the service reports of an
	answer decides whether it is read."""

	def serve(self, service: FakeService) -> FakeService:
		patcher = mock.patch("litellm.completion", side_effect=service)
		patcher.start()
		self.addCleanup(patcher.stop)
		return service

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def setUp(self):
		if not flow_present():
			self.skipTest("this Frappe has no Flow module")
		self.name = make_flow_model()

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def ask(self, model, asked=None) -> RawAnswer:
		return flow_adapter.ask(model, user("acting"), asked or question())

	def test_a_complete_answer_is_the_text_of_the_first_choice(self):
		service = self.serve(FakeService())
		raw = self.ask(self.name)
		self.assertEqual((raw.text, raw.failure), ('{"answer": "fee"}', ""))
		(request,) = service.requests
		self.assertEqual((request["max_tokens"], request["timeout"]), (512, 30))

	def test_the_tokens_the_service_reports_are_kept_and_none_are_made_up(self):
		self.serve(FakeService(usage=SimpleNamespace(prompt_tokens=1200, completion_tokens=80)))
		raw = self.ask(self.name)
		self.assertEqual((raw.tokens_in, raw.tokens_out), (1200, 80))
		for usage in (
			None,
			SimpleNamespace(prompt_tokens=None, completion_tokens=None),
			{"prompt_tokens": "x"},
		):
			with self.subTest(usage=usage):
				self.serve(FakeService(usage=usage))
				raw = self.ask(self.name)
				self.assertEqual((raw.tokens_in, raw.tokens_out), (None, None))

	def test_an_answer_cut_at_the_length_limit_is_truncated_even_when_it_reads_as_json(self):
		for text in ('{"answer": "fee"}', '{"answer": "fe', None):
			with self.subTest(text=text):
				self.serve(FakeService(text, finish_reason="length"))
				raw = self.ask(self.name)
				self.assertEqual((raw.text, raw.failure), (text or "", "model_answer_truncated"))

	def test_an_answer_that_comes_after_the_timeout_is_no_answer(self):
		self.serve(FakeService(delay=1.1))
		raw = self.ask(self.name, question(timeout_seconds=1))
		self.assertEqual((raw.text, raw.failure), ('{"answer": "fee"}', "model_timeout"))
		self.assertGreaterEqual(raw.duration_ms, 1000)

	def test_a_service_that_rejects_the_temperature_is_asked_without_one(self):
		service = self.serve(FakeService(rejects_temperature=True))
		raw = self.ask(self.name)
		self.assertEqual((raw.text, raw.failure), ('{"answer": "fee"}', ""))
		self.assertNotIn("temperature", service.requests[-1])
		# A temperature the operator sets in the extra params of the model is sent; a service that refuses it
		# gives no answer rather than one asked otherwise than the operator set.
		chosen = make_flow_model(extra_params='{"temperature": 0}')
		raw = self.ask(chosen)
		self.assertEqual((raw.text, raw.failure), ("", "model_provider_error"))
		self.assertEqual(service.requests[-1]["temperature"], 0)


class TransientTest(IntegrationTestCase):
	"""Which failures of a provider pass by themselves: it cannot be reached, it is busy or rate limited, it timed out;
	not a refusal of the request."""

	def test_the_provider_cannot_be_reached_or_is_busy(self):
		import litellm

		class Status(Exception):
			def __init__(self, status_code):
				super().__init__("status")
				self.status_code = status_code

		for error in (
			Status(503),
			Status(502),
			Status(500),
			Status(429),
			Status(408),
			TimeoutError(),
			ConnectionError(),
		):
			with self.subTest(error=error):
				self.assertTrue(flow_adapter.transient(error))
		connection = litellm.APIConnectionError(message="x", llm_provider="custom", model="example-model-1")
		self.assertTrue(flow_adapter.transient(connection))
		for error in (
			Status(400),
			Status(401),
			Status(404),
			RuntimeError("refused"),
			ValueError(),
			Status("503"),
		):
			with self.subTest(error=error):
				self.assertFalse(flow_adapter.transient(error))


class LogWrittenTest(IntegrationTestCase):
	"""The lines of the engine and the adapter are information, and the logger of the app writes them whatever the
	level Frappe gives its loggers by default."""

	def test_the_logger_of_the_app_writes_information(self):
		from automatisierungsbote import engine

		for logger in (engine._logger(), flow_adapter._logger()):
			self.assertTrue(logger.isEnabledFor(logging.INFO))
