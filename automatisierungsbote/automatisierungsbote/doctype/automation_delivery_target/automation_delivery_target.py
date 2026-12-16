"""Lieferziel: a place the app may send files to, with the header and the secret it sends there over HTTP, or the
outgoing email account and the recipient address it sends to by mail. It holds for the whole site, without a company.
It is named by hash, so that a new title keeps the name a link to it holds, and it is taken out of use by Disabled
rather than deleted: the check of the documents a link parameter names refuses a disabled one. The secret and the
recipient are Password fields, which Frappe keeps encrypted outside the table; only the server reads them back. The
checks of the form are in records/delivery.py."""

import frappe
from frappe import _
from frappe.model.document import Document

from automatisierungsbote import messages
from automatisierungsbote.records.delivery import target_problem


class AutomationDeliveryTarget(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		base_url: DF.Data | None
		disabled: DF.Check
		email_account: DF.Link | None
		header_name: DF.Data | None
		recipient: DF.Password | None
		secret: DF.Password | None
		title: DF.Data
		transport: DF.Literal["HTTP", "Mail"]
	# end: auto-generated types

	def validate(self) -> None:
		# A stored Password reads back as its mask: it is there, but its address is not checked again.
		recipient = self.recipient or ""
		problem = target_problem(
			self.base_url or "",
			self.header_name or "",
			bool(self.secret),
			transport=self.transport or "HTTP",
			email_account=self.email_account or "",
			recipient=None if not recipient or set(recipient) == {"*"} else recipient,
			has_recipient=bool(recipient),
		)
		if problem:
			frappe.throw(_(messages.DELIVERY_TARGET_PROBLEMS[problem]))
