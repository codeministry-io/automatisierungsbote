"""The route of a model call, pure: the model and the base URL the model library is called with for a Flow Model,
derived from the configuration Flow gives for it (`model_config` of `frappe.flow.lib.model`): its `model`, its
`api_base` and, from Frappe 16.68 on, the `api` of a provider of the site's own.

- A model of a provider Flow knows, named `<provider>/<model>`, goes to the library as it is named, at the base URL of
  the model or of its provider where one is set. So do the library's own names for a server of one's own,
  `custom_openai` and `litellm_proxy`, which Frappe 16.67 offers and Frappe 16.68 keeps for the models saved under
  them.
- A model of a provider of the site's own (Frappe 16.68 and later), named `<name>/<model>`, for which Flow gives the
  API the provider's server speaks, goes to the library's provider for that API (`LIBRARY_PROVIDERS`) at the
  server's base URL: `chat_completions` as an OpenAI-compatible endpoint, as `custom_openai` is called on Frappe
  16.67, and `anthropic_messages` as `anthropic`. Another API, or no base URL, is refused (`NoRoute`), because the
  library would send the call elsewhere than to the operator's server.
- A model of the site provider `grove/<model>`, whose key and gateway Flow reads from the configuration of the site,
  goes to the gateway as Flow routes it on both versions: to the API under `/anthropic` as `anthropic/<model>` when
  the last part of its name starts with `claude`, otherwise to the API under `/openai/v1` as `openai/<model>`.
  Without a gateway it is refused."""

from collections.abc import Mapping
from typing import NamedTuple

SITE_PROVIDER = "grove"
"""The provider Flow names a model of the gateway of the site's configuration with."""
LIBRARY_PROVIDERS = {"chat_completions": "custom_openai", "anthropic_messages": "anthropic"}
"""The provider of the library each API of a provider of the site's own is called through; any other API is
refused."""


class NoRoute(ValueError):
	"""The model cannot be called through the library: its configuration is incomplete or names an API of a
	provider that the app does not call."""


class Route(NamedTuple):
	"""The model and the base URL of the call; None where the library takes the provider's own address."""

	model: str
	api_base: str | None


def route(config: Mapping[str, object]) -> Route:
	"""The route of a call for the configuration Flow gives for a Flow Model; raises `NoRoute`."""
	model, api_base, api = config.get("model"), config.get("api_base"), config.get("api")
	if not isinstance(model, str) or not model:
		raise NoRoute("the configuration names no model")
	if model.startswith(f"{SITE_PROVIDER}/"):
		return _site_route(model, api_base)
	if api:
		return _own_route(model, api_base, api)
	return Route(model, api_base or None)


def _site_route(model: str, api_base: object) -> Route:
	name = model.partition("/")[2]
	if not name or not isinstance(api_base, str) or not api_base:
		raise NoRoute("a model of the site provider needs a name and the gateway of the site")
	base = api_base.rstrip("/")
	if name.rpartition("/")[2].startswith("claude"):
		return Route(f"anthropic/{name}", f"{base}/anthropic")
	return Route(f"openai/{name}", f"{base}/openai/v1")


def _own_route(model: str, api_base: object, api: object) -> Route:
	library = LIBRARY_PROVIDERS.get(api) if isinstance(api, str) else None
	if library is None:
		raise NoRoute(f"the app does not call a provider of the API {api!r}")
	name = model.partition("/")[2]
	if not name or not isinstance(api_base, str) or not api_base:
		raise NoRoute("a provider of the site's own needs a model and a base URL")
	return Route(f"{library}/{name}", api_base)
