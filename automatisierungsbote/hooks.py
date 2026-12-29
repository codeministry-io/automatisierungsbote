app_name = "automatisierungsbote"
app_title = "Automatisierungsbote"
app_publisher = "encircle360 GmbH"
app_description = (
	"Rule-based automation of business transactions in ERPNext, with fixed checks, a review queue and a "
	"decision log"
)
app_email = "oss@encircle360.com"
app_license = "AGPL-3.0-or-later"

required_apps = ["frappe/erpnext"]

# The icon of the module on the rail of ERPNext (dock/automatisierungsbote) and in the header of its sidebar.
app_include_icons = ["/assets/automatisierungsbote/icons/module-icons.svg"]

# The block Über Automatisierungsbote at the bottom of the workspace is a Custom HTML Block, which has no module;
# bench migrate imports it anew each time, and removing the app removes it (install.after_uninstall).
fixtures = [{"dt": "Custom HTML Block", "filters": [["name", "=", "Über Automatisierungsbote"]]}]

# The roles Automatisierungsbote Manager, Automatisierungsbote Reviewer and Automatisierungsbote exist after every
# install and migrate; removing the app takes them away with what else it made (install.py).
after_install = ["automatisierungsbote.install.after_install"]
after_migrate = ["automatisierungsbote.install.after_migrate"]
after_uninstall = ["automatisierungsbote.install.after_uninstall"]

# Document events: the engine's one wildcard hook on the events it evaluates (core.evaluation.ENGINE_EVENTS), which
# only looks up whether a trigger of a pack applies and schedules the evaluation for after the commit; and the link of
# a voucher of the accounting pack to the decision that records it as its result (packs/accounting/site.py); and the
# charges of a Dunning the receivables pack makes, which leaves every other Dunning alone (packs/receivables/site.py).
doc_events = {
	"*": {
		"on_submit": "automatisierungsbote.engine.on_document_event",
		"after_insert": "automatisierungsbote.engine.on_document_event",
	},
	"File": {"after_insert": ["automatisierungsbote.packs.documents.intake_site.on_file_inserted"]},
	"Attachment Queue": {
		"on_change": ["automatisierungsbote.packs.documents.intake_site.on_entry_saved"],
		"on_trash": ["automatisierungsbote.packs.documents.intake_site.release_entry_file"],
	},
	"Purchase Invoice": {"on_trash": ["automatisierungsbote.packs.documents.actions_site.release_files"]},
	"Dunning": {"validate": ["automatisierungsbote.packs.receivables.site.charge_from_reminder"]},
	"Automation Decision": {
		"after_insert": [
			"automatisierungsbote.packs.accounting.site.link_decision",
			"automatisierungsbote.packs.documents.actions_site.link_decision",
			"automatisierungsbote.packs.documents.intake_site.note_on_entry",
		],
		"on_update": [
			"automatisierungsbote.packs.accounting.site.link_decision",
			"automatisierungsbote.packs.documents.actions_site.link_decision",
		],
	},
}
# The list of Purchase Invoices gets the action Upload Documents (documents_upload.py), and a File inserted into the
# incoming folder whose company is not known moves to To Clarify (packs/documents/intake_site.py).
doctype_list_js = {"Purchase Invoice": "public/js/purchase_invoice_list.js"}
# The form of a new Purchase Invoice that the framework's review opens beside an uploaded file is filled from what the
# documents pack read of that file (public/js/purchase_invoice.js, documents_upload.queue_prefill).
doctype_js = {"Purchase Invoice": "public/js/purchase_invoice.js"}

# The engine's sweep every 15 minutes, for what the hook missed and for the comparison of shadow decisions.
scheduler_events = {"cron": {"*/15 * * * *": ["automatisierungsbote.engine.sweep"]}}

# The provider of interface 1 for the reconciliation workbench of Bankbote (integrations/bankbote.py). Bankbote reads
# this hook when it is installed; without Bankbote nobody reads it, and nothing of Bankbote is imported.
bankbote_reconciliation_providers = ["automatisierungsbote.integrations.bankbote.PROVIDER"]
