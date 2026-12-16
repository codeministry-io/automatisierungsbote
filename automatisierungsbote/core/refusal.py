"""How an action says that it did nothing: in words a person acts on, and, where what it needs cannot be reached for a
while, as something that may be tried again. A person who confirms reads the words as a message; the engine keeps them
as the reason of the proposal it records, and tries again only what did not begin (`core/provider_retry.py`)."""


class ActionRefused(Exception):
	"""An action that did nothing, with the reason in the language of the person."""


class ActionUnavailable(ActionRefused):
	"""An action that did nothing because what it needs cannot be reached now, such as a server that is down. Raised
	only before anything left the site, so that trying again does nothing twice."""
