// The review of an uploaded file, which the framework opens as a new Purchase Invoice beside the file, carries the entry
// in the route (`attachment_queue`, the same parameter the framework reads). What the documents rules read of the file
// fills the fields that are still empty; nothing the person typed is replaced, and nothing is filled where the rules
// have not read the file.
// A draft a decision made whose account of a line is in doubt says so at the top of its form, with the lines and a
// link to the decision, until it is submitted; nothing is blocked.
(function () {
	const METHOD = "automatisierungsbote.documents_upload.queue_prefill";
	const DOUBTS = "automatisierungsbote.documents_upload.draft_doubts";
	const FIELDS = ["supplier", "bill_no", "bill_date"];

	const NOTE = __(
		"Supplier, number and date were filled in from what the rules read of the file. Check them against the file."
	);

	// The form clears its intro when it refreshes, so the note is put back after each refresh of the new invoice.
	function show_note(frm) {
		if (frm.is_new() && frm.automatisierungsbote_note) {
			frm.set_intro(frm.automatisierungsbote_note, "blue");
		}
	}

	function entry_of_route() {
		const options = frappe.route_options && frappe.route_options.attachment_queue;
		return options || new URLSearchParams(window.location.search).get("attachment_queue");
	}

	function show_doubts(frm) {
		if (frm.is_new() || frm.doc.docstatus !== 0 || !frm.doc.automation_decision) {
			return;
		}
		const name = frm.docname;
		frappe.call({ method: DOUBTS, args: { invoice: name }, type: "GET", quiet: true, silent: true }).then(({ message }) => {
			if (!message || !message.lines || frm.docname !== name || frm.doc.docstatus !== 0) {
				return;
			}
			const escape = frappe.utils.escape_html;
			const items = message.lines.map((line) => `<li>${escape(line)}</li>`).join("");
			const link = `<a href="${frappe.utils.get_form_link("Automation Decision", message.decision)}">${escape(__("Open the decision"))}</a>`;
			frm.set_intro(`${escape(message.title)}<ul>${items}</ul>${link}`, "orange");
		});
	}

	frappe.ui.form.on("Purchase Invoice", {
		refresh(frm) {
			show_note(frm);
			show_doubts(frm);
		},
		onload(frm) {
			const entry = frm.is_new() ? entry_of_route() : null;
			if (!entry || frm.automatisierungsbote_prefilled === frm.docname) {
				return;
			}
			frm.automatisierungsbote_prefilled = frm.docname;
			frappe.call({ method: METHOD, args: { entry: entry }, type: "GET", quiet: true, silent: true }).then(({ message }) => {
				let filled = 0;
				FIELDS.forEach((field) => {
					if (message && message[field] && !frm.doc[field]) {
						frm.set_value(field, message[field]);
						filled += 1;
					}
				});
				if (filled) {
					frm.automatisierungsbote_note = NOTE;
					show_note(frm);
				}
			});
		},
	});
})();
