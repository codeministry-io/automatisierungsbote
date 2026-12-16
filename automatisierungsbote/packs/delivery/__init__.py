"""The delivery pack: two actions that send a file of a case to a delivery target and post nothing in the books, one over
HTTP and one by mail, each with the check that what is sent where is known. It declares no trigger of its own; a rule
of any trigger whose facts name a File may use them. What the actions are without Frappe is `sending` and `mailing`;
what they do on a site is `delivery_site`, which imports Frappe inside its functions only."""

from automatisierungsbote.core.registry import Action, Check, Registry
from automatisierungsbote.packs.delivery import delivery_site, mailing, sending

NAME = "delivery"
TITLE = "Delivery"


def declarations() -> tuple[object, ...]:
	"""The actions and their checks."""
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
		Action(
			mailing.SEND_MAIL,
			mailing.build,
			delivery_site.send_mail,
			delivery_site.undo_mail,
			compared=False,
			parameters=mailing.PARAMETERS,
			describe=mailing.describe,
			summary=mailing.SUMMARY,
			title=mailing.TITLE,
			posts=False,
		),
		Check(
			mailing.COMPLETE,
			mailing.complete,
			(mailing.SEND_MAIL,),
			title=mailing.CHECK_TITLE,
			explain=mailing.explain,
		),
	)


def register(registry: Registry) -> None:
	for declaration in declarations():
		registry.declare(declaration, pack=NAME)
