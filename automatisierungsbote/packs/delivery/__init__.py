"""The delivery pack: two actions that send a file of a case to a delivery target and post nothing in the books, one over
HTTP and one by mail, each with the check that what is sent where is known. A rule of any trigger whose facts name a
File may use them. Its own trigger is a file placed in the folder of the outgoing documents (`outgoing`), so that a
document that is also booked has a case of its own for the delivery. What the actions are without Frappe is `sending`
and `mailing`; what they do on a site is `delivery_site`, which imports Frappe inside its functions only."""

from automatisierungsbote.core.registry import Action, Check, FactProvider, Registry, Trigger
from automatisierungsbote.packs.delivery import archive, delivery_site, mailing, outgoing, sending

NAME = "delivery"
TITLE = "Delivery"


def declarations() -> tuple[object, ...]:
	"""The actions and their checks, and the trigger of the folder with its facts."""
	return (
		Trigger(
			outgoing.TRIGGER,
			outgoing.FILE,
			"after_insert",
			delivery_site.applies,
			company_of=delivery_site.company_of,
			date_of=delivery_site.date_of,
			missed=delivery_site.missed,
		),
		FactProvider(outgoing.PROVIDER, (outgoing.TRIGGER,), outgoing.FACTS, delivery_site.provide_file),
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
			fresh_facts=True,
		),
		Check(
			mailing.COMPLETE,
			mailing.complete,
			(mailing.SEND_MAIL,),
			title=mailing.CHECK_TITLE,
			explain=mailing.explain,
			final=("kind_not_sent",),
		),
		Check(
			mailing.STARTED,
			delivery_site.started,
			(mailing.SEND_MAIL,),
			title=mailing.STARTED_TITLE,
			explain=mailing.explain,
			waits="not_yet",
		),
		Check(
			mailing.READY,
			delivery_site.ready,
			(mailing.SEND_MAIL,),
			title=mailing.READY_TITLE,
			explain=mailing.explain,
			final=("sent_before", "unsettled"),
		),
		Check(
			archive.CHECK,
			delivery_site.archived,
			(mailing.SEND_MAIL,),
			title=archive.CHECK_TITLE,
			explain=archive.explain,
			final=archive.FINAL,
		),
	)


def register(registry: Registry) -> None:
	for declaration in declarations():
		registry.declare(declaration, pack=NAME)
