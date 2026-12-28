"""What a person does with a mail of the delivery pack whose end is not known: the connection broke after it was handed
over, or the worker died. Only the recipient can say whether it arrived, so a person asks there and settles it here: it
arrived, and counts as sent, or it did not, and is released. Releasing sends nothing; the proposal is confirmed as any
other, and that sends it once more. Who settled it, when and why is kept with the mark of the delivery
(`packs/delivery/delivery_site.py`) and as a comment on the decision."""

import frappe
from frappe import _
from frappe.utils import escape_html, format_datetime, now_datetime

from automatisierungsbote import access
from automatisierungsbote.packs.delivery import delivery_site, mailing
from automatisierungsbote.records.values import restore

DECISION = "Automation Decision"


def _decision(name: str):
	"""The decision, for a reviewer who may read it; one the reviewer may not read, such as one of a company the User
	Permissions exclude, is answered as one that does not exist."""
	if not frappe.db.exists(DECISION, name) or not frappe.has_permission(DECISION, "read", doc=name):
		frappe.throw(_("{0} {1} not found").format(_(DECISION), name), frappe.DoesNotExistError)
	return frappe.get_doc(DECISION, name)


def _preview(doc) -> dict:
	found = restore(frappe.parse_json(doc.preview or "{}"))
	return dict(found) if isinstance(found, dict) else {}


def _remember(decision: str, text: str) -> None:
	frappe.get_doc(DECISION, decision).add_comment("Info", escape_html(text))


@frappe.whitelist(methods=["GET"])
def unsettled(decision: str) -> dict | None:
	"""The mail of a decision whose end is not known and that can be settled now, or None. It names no address."""
	access.only_reviewers()
	doc = _decision(decision)
	preview = _preview(doc)
	key = None if doc.executed else delivery_site.key_of(preview)
	if key is None:
		return None
	with delivery_site._own_connection() as own:
		found = delivery_site.marked(own, key)
		own.rollback()
	if found is None or mailing.settle_problem(found[0], found[1], now_datetime()):
		return None
	return {"source": preview.get("source") or preview.get("file"), "since": format_datetime(found[1])}


@frappe.whitelist(methods=["POST"])
def settle(decision: str, arrived: int | str, reason: str) -> None:
	"""Records that the mail of a decision arrived, or releases it, with who, when and why. It never sends."""
	access.only_reviewers()
	doc = _decision(decision)
	why = reason.strip() if isinstance(reason, str) else ""
	if not why:
		frappe.throw(_(mailing.REASON_MISSING))
	did = frappe.utils.cint(arrived) == 1
	preview = _preview(doc)
	key = None if doc.executed else delivery_site.key_of(preview)
	now = now_datetime()
	with delivery_site._own_connection() as own:
		text, handed_over = (delivery_site.marked(own, key) if key else None) or (None, None)
		problem = mailing.settle_problem(text, handed_over, now)
		if problem:
			own.rollback()
			frappe.throw(_(mailing.SETTLE_PROBLEMS[problem]))
		settled = mailing.settle(text, did, by=frappe.session.user, at=str(now), reason=why)
		delivery_site.write_mark(own, key, settled, now)
		own.commit()
	shown = preview.get("source") or preview.get("file")
	_remember(doc.name, _(mailing.KEPT_AS_SENT if did else mailing.MAY_BE_SENT_AGAIN).format(shown, why))
