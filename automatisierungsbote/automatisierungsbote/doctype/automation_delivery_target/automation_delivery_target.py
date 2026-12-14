"""Lieferziel: a place the app may send files to, with the header and the secret it sends there. It holds for the
whole site, without a company. It is named by hash, so that a new title keeps the name a link to it holds, and it is
taken out of use by Disabled rather than deleted: the check of the documents a link parameter names refuses a
disabled one. The secret is a Password field, which Frappe keeps encrypted outside the table; only the server reads
it back. The checks of the form are in records/delivery.py."""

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

		base_url: DF.Data
		disabled: DF.Check
		header_name: DF.Data | None
		secret: DF.Password | None
		title: DF.Data
	# end: auto-generated types

	def validate(self) -> None:
		problem = target_problem(self.base_url or "", self.header_name or "", bool(self.secret))
		if problem:
			frappe.throw(_(messages.DELIVERY_TARGET_PROBLEMS[problem]))
