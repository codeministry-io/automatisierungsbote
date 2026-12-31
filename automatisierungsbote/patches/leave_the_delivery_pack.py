"""Takes the rules of the former delivery pack out of use on a site that had it (`former_delivery.py`) and says in the
migrate output and the Error Log what is left of it: nothing is sent by this app any more, and nothing it sent is
forgotten. A site that never had the pack gets nothing."""

import frappe

from automatisierungsbote import former_delivery

TITLE = "Automatisierungsbote: the delivery pack is gone"


def execute():
	suspended = former_delivery.suspend_rules()
	marks, waiting = former_delivery.marks(), former_delivery.open_decisions()
	if not (suspended or marks or waiting):
		return
	line = (
		f"This app sends no files any more. Rules suspended: {', '.join(suspended) or 'none'}. "
		f"Marks of mails sent, kept as comments on {former_delivery.TARGET}: {marks}. "
		f"Open decisions about sending, which a person rejects or leaves: {waiting}. "
		f"Files placed in {former_delivery.FOLDER} from now on are not sent."
	)
	frappe.log_error(title=TITLE, message=line)
	print(line)  # noqa: T201 -- the migrate output says what the one-time step did
