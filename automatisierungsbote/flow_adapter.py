"""The model adapter: the one module that touches Frappe's Flow module and the model library, `litellm`, which the
app declares as its own dependency.

- `available()` says whether the site has the Flow module and that library;
- `identity(name)` is how a call of a Flow Model is recorded: its title and the model id it calls;
- `ask(model, user, question)` resolves the Flow Model of the company, asks it the question once and returns the raw
  answer. It never raises: every failure is a raw answer without text and with a reason code.

The model is called in-process, so it needs neither Flow's daemon nor a web worker: it runs inside the background job
of the engine. Flow gives the model, the key, the base URL, the extra params and, from Frappe 16.68 on, the API of a
provider of the site's own; the model and the base URL the library is called with are derived from them by
`core/model_route.py`, the same on Frappe 16.67 and earlier and on Frappe 16.68 and later; a provider whose API the
app does not call through the library is not asked, with the reason `model_not_configured`. The request takes the
messages of the question, the output tokens and the timeout its template declares (`Question.max_tokens`,
`Question.timeout_seconds`), no retry, and a structured output: a JSON schema where the model takes one, otherwise a
JSON object. A record is always asked as a JSON object, because the provider refuses a schema of its size as a
grammar; the instructions describe it and the core checks it strictly. The adapter sets no temperature: the service's default applies unless
the operator set one in the model's extra params, and that one is sent only where the library says the model takes
a temperature (and where it does not know, as the operator set it). The library drops what else a model does not
take; the answer is read strictly by the core either way.

A question with images sends them in the user message after the prompt, as the library takes images; a model the
library knows to take none is not called and gives the reason `model_images_unsupported`, and one it does not know is
tried.

An answer the service reports as cut at the length limit (the finish reason `length` of its choice, to which the
library maps each service's own name for it) is no answer with the reason `model_answer_truncated`, and one that
comes after the timeout is no answer with the reason `model_timeout`; both keep the text that came back for the
record, and neither is read.

What this module relies on of Frappe, which `tests/test_flow_adapter.py` checks against the Frappe the CI installs:
the DocType Flow Model with its fields title, enabled, embedding, model_id and roles, and `model_config(model,
check_permission=...)` of `frappe.flow.lib.model`, which Frappe 16.67 and 16.68 both have; and of the library
`completion` with its option `drop_params`, `Timeout`, `supports_response_schema`, `get_supported_openai_params`,
`get_model_info` and the finish reason of a choice.

The log gets one line per call with the template and its version, the model, the duration, the limits of the call and
the reason and the class of a failure; never the prompt, the facts or the answer, which the decision holds."""

import importlib.util
import logging
import time
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import NamedTuple

import frappe

from automatisierungsbote.core import model_route
from automatisierungsbote.core.evaluation import log_line
from automatisierungsbote.core.questions import Question, RawAnswer
from automatisierungsbote.records.settings import model_identity, model_open_to

FLOW_MODEL = "Flow Model"
FLOW_LIBRARY = "frappe.flow.lib.model"
MODEL_LIBRARY = "litellm"
CUT = "length"
"""The finish reason of a choice whose text stopped at the length limit, as the library reports it."""
FIXED = frozenset(
	{
		"model",
		"messages",
		"max_tokens",
		"max_completion_tokens",
		"timeout",
		"num_retries",
		"max_retries",
		"api_key",
		"api_base",
		"base_url",
		"response_format",
		"drop_params",
		"stream",
		"n",
		"tools",
		"tool_choice",
		"functions",
		"mock_response",
	}
)
"""The keys of a request that the extra params of a Flow Model cannot set: they bound the call or decide what it
answers."""


class _Unavailable(Exception):
	"""The model cannot be asked: the reason code and the identity of the model as far as it is known."""

	def __init__(self, code: str, identity: str = "") -> None:
		super().__init__(code)
		self.code = code
		self.identity = identity


class ModelTimeout(Exception):
	"""The model did not answer within the timeout; `text` is what came back after it, if anything."""

	def __init__(self, text: str | None = None) -> None:
		super().__init__("the model did not answer within the timeout")
		self.text = text if isinstance(text, str) else ""


class AnswerTruncated(Exception):
	"""The service reports that the answer stopped at the length limit; `text` is what came back of it."""

	def __init__(self, text: str | None) -> None:
		super().__init__("the answer stopped at the length limit")
		self.text = text if isinstance(text, str) else ""


@dataclass(frozen=True)
class _Resolved:
	identity: str
	route: str
	api_key: str | None
	api_base: str | None
	params: Mapping[str, object]


class Completion(NamedTuple):
	"""What a call gave: the text of the answer and the tokens of the request and of the answer as the provider
	reported them, None where it reported none."""

	text: str
	tokens_in: int | None = None
	tokens_out: int | None = None


def logger() -> logging.Logger:
	"""The log of the app. Frappe gives its loggers the level of warnings on a development server and of errors
	otherwise, which would drop every line of the engine; the lines are information, so the app's logger takes them."""
	found = frappe.logger("automatisierungsbote")
	found.setLevel(logging.INFO)
	return found


def _logger():
	return logger()


def _log(event: str, **fields: object) -> None:
	with suppress(Exception):
		_logger().info(log_line(event, **fields))


def available() -> bool:
	"""Whether the site has Flow's DocType Flow Model, its module of model credentials and the model library; nothing
	is imported to tell."""
	try:
		found = all(importlib.util.find_spec(name) is not None for name in (FLOW_LIBRARY, MODEL_LIBRARY))
	except ImportError, ValueError:
		return False
	return found and bool(frappe.db.exists("DocType", FLOW_MODEL))


def identity(name: str | None) -> str:
	"""How a call of a Flow Model is recorded: `<title> (<model id>)`, the title alone when the site has no such
	model, and empty without a name."""
	if not name:
		return ""
	model_id = frappe.db.get_value(FLOW_MODEL, name, "model_id") if available() else None
	return model_identity(name, model_id)


def _resolve(name: str | None, user: str) -> _Resolved:
	if not available():
		raise _Unavailable("flow_missing")
	if not name:
		raise _Unavailable("model_not_configured")
	row = frappe.db.get_value(FLOW_MODEL, name, ["name", "enabled", "embedding", "model_id"], as_dict=True)
	if not row:
		raise _Unavailable("model_not_configured")
	known = model_identity(row.name, row.model_id)
	if not row.enabled:
		raise _Unavailable("model_disabled", known)
	if row.embedding or not row.model_id:
		raise _Unavailable("model_not_configured", known)
	roles = frappe.get_all("Has Role", filters={"parenttype": FLOW_MODEL, "parent": row.name}, pluck="role")
	if not model_open_to(roles, frappe.get_roles(user)):
		raise _Unavailable("model_not_permitted", known)
	from frappe.flow.lib.model import model_config

	try:
		config = model_config(row.name, check_permission=False)
		route, api_base = model_route.route(config)
	except Exception:
		raise _Unavailable("model_not_configured", known) from None
	return _Resolved(known, route, config.get("api_key"), api_base, dict(config.get("model_params") or {}))


def _schema_supported(route: str) -> bool:
	import litellm

	try:
		return bool(litellm.supports_response_schema(model=route))
	except Exception:
		return False


def _temperature_accepted(route: str) -> bool:
	"""Whether the model takes a temperature: no where the library lists the parameters of the model and the
	temperature is not among them, as for a model that reasons; yes where it lists it, and where it does not know
	the model, so that what the operator set is sent."""
	import litellm

	try:
		supported = litellm.get_supported_openai_params(model=route)
	except Exception:
		return True
	return supported is None or "temperature" in supported


def _vision_accepted(route: str) -> bool:
	"""Whether the model takes images: no only where the library has an entry for the model that says it does not; a
	model it has no entry for, or whose entry does not say, is tried, as the operator who set it up expects it to take
	what the question sends. The library's own `supports_vision` says no for a model it does not know, so the entry is
	read instead."""
	import litellm

	try:
		info = litellm.get_model_info(model=route)
	except Exception:
		return True
	return (info.get("supports_vision") if isinstance(info, Mapping) else None) is not False


def request(resolved: _Resolved, question: Question) -> dict[str, object]:
	"""The keyword arguments of the call: the extra params of the Flow Model, then what bounds the call."""
	if question.images and not _vision_accepted(resolved.route):
		raise _Unavailable("model_images_unsupported", resolved.identity)
	kwargs: dict[str, object] = {key: value for key, value in resolved.params.items() if key not in FIXED}
	if "temperature" in kwargs and not _temperature_accepted(resolved.route):
		del kwargs["temperature"]
	kwargs |= {
		"model": resolved.route,
		"messages": question.messages(),
		"max_tokens": question.max_tokens,
		"timeout": question.timeout_seconds,
		"num_retries": 0,
		"drop_params": True,
	}
	if resolved.api_key:
		kwargs["api_key"] = resolved.api_key
	if resolved.api_base:
		kwargs["api_base"] = resolved.api_base
	kwargs["response_format"] = (
		{
			"type": "json_schema",
			"json_schema": {"name": "answer", "schema": question.json_schema(), "strict": True},
		}
		if question.grammar and _schema_supported(resolved.route)
		else {"type": "json_object"}
	)
	return kwargs


def _tokens(usage: object, name: str) -> int | None:
	value = usage.get(name) if isinstance(usage, Mapping) else getattr(usage, name, None)
	return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def completion(kwargs: Mapping[str, object]) -> Completion:
	"""The text the model answers and the tokens the provider reports: the one place that calls the library. Tests put
	a stub transport in its place.

	It raises `AnswerTruncated` for an answer the service reports as cut at the length limit, and `ModelTimeout`
	for one that comes after the timeout, also where the service or the library does not stop the call itself."""
	import litellm

	started = time.monotonic()
	try:
		response = litellm.completion(**kwargs)
	except litellm.Timeout:
		raise ModelTimeout from None
	choice = response.choices[0]
	text = choice.message.content
	if getattr(choice, "finish_reason", None) == CUT:
		raise AnswerTruncated(text)
	limit = kwargs.get("timeout")
	if isinstance(limit, int | float) and time.monotonic() - started > limit:
		raise ModelTimeout(text)
	if not isinstance(text, str):
		raise TypeError("the model answered without text")
	usage = getattr(response, "usage", None)
	return Completion(text, _tokens(usage, "prompt_tokens"), _tokens(usage, "completion_tokens"))


TRANSIENT_ERRORS = (
	"APIConnectionError",
	"BadGatewayError",
	"InternalServerError",
	"RateLimitError",
	"ServiceUnavailableError",
	"Timeout",
)
"""The errors of the library for a provider that cannot be reached or is busy, which pass by themselves."""
TRANSIENT_STATUS = frozenset({408, 425, 429})
"""The status codes below 500 that say the provider is busy, not that the request is refused."""


def transient(error: BaseException) -> bool:
	"""Whether a failed call may succeed later without any change: the provider could not be reached, timed out, was
	busy or rate limited, or failed itself (a status of 500 or above, such as a 503 for no available accounts). A
	refusal of the request (another status of 400 to 499) or any other error is no such failure."""
	if isinstance(error, TimeoutError | ConnectionError):
		return True
	with suppress(ImportError):
		import litellm

		classes = tuple(getattr(litellm, name) for name in TRANSIENT_ERRORS if hasattr(litellm, name))
		if isinstance(error, classes):
			return True
	status = getattr(error, "status_code", None)
	if not isinstance(status, int) or isinstance(status, bool):
		return False
	return status >= 500 or status in TRANSIENT_STATUS


def _message_count() -> int:
	return len(getattr(frappe.local, "message_log", None) or [])


def ask(model: str | None, user: str, question: Question) -> RawAnswer:
	"""Asks the Flow Model `model` the question once, as `user` may; never raises."""
	started = time.monotonic()
	known = model or "none"
	failure, text, error = "", "", None
	tokens: tuple[int | None, int | None] = (None, None)
	count = _message_count()
	try:
		resolved = _resolve(model, user)
		known = resolved.identity
		answered = completion(request(resolved, question))
		text, tokens = answered.text, (answered.tokens_in, answered.tokens_out)
	except _Unavailable as refused:
		failure, known = refused.code, refused.identity or known
	except AnswerTruncated as cut:
		failure, text = "model_answer_truncated", cut.text
	except ModelTimeout as late:
		failure, text = "model_timeout", late.text
	except Exception as raised:
		error = type(raised).__name__
		failure = "model_provider_unavailable" if transient(raised) else "model_provider_error"
	finally:
		log = getattr(frappe.local, "message_log", None)
		if log is not None:
			del log[count:]
	duration = int((time.monotonic() - started) * 1000)
	_log(
		"model_asked",
		model_step=f"{question.template}@{question.template_version}",
		model=known,
		duration_ms=duration,
		tokens_in=tokens[0],
		tokens_out=tokens[1],
		max_tokens=question.max_tokens,
		timeout_seconds=question.timeout_seconds,
		reason=failure or None,
		error=error,
	)
	return RawAnswer(text, known, duration, failure, *tokens)
