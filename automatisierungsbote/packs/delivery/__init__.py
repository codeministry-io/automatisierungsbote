"""The delivery pack: one action that sends a file of a case to a delivery target over HTTP and posts nothing in the
books, with the check that what is sent where is known. It declares no trigger of its own; a rule of any trigger whose
facts name a File may use it. What the action is without Frappe is `sending`; what it does on a site is
`delivery_site`, which imports Frappe inside its functions only."""

from automatisierungsbote.core.registry import Action, Check, Registry
from automatisierungsbote.packs.delivery import delivery_site, sending

NAME = "delivery"
TITLE = "Delivery"


def declarations() -> tuple[object, ...]:
	"""The action and its check."""
	return (
		Action(
			sending.SEND_FILE,
			sending.build,
			delivery_site.send_file,
			delivery_site.undo,
			compared=False,
			parameters=sending.PARAMETERS,
			describe=sending.describe,
			summary=sending.SUMMARY,
			title=sending.TITLE,
			posts=False,
		),
		Check(
			sending.COMPLETE,
			sending.complete,
			(sending.SEND_FILE,),
			title=sending.CHECK_TITLE,
			explain=sending.explain,
		),
	)


def register(registry: Registry) -> None:
	for declaration in declarations():
		registry.declare(declaration, pack=NAME)
