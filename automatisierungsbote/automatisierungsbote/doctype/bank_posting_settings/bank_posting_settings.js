// The manager loads the starter rules of the accounting pack into the company as drafts in the mode Shadow, and takes a
// newer starter version of a rule as the next version of its key. A dialog first offers the optional rules, each
// unchosen, with its warning and the documents it asks for.
//
// The two JSON fields, the own banks and the liabilities, show a summary and an editor in place of the code editor,
// which stays reachable with Show as JSON. The server reads, writes and checks the values; applying an editor only
// sets its field, and saving the settings validates them as always.
//
// The event codes and the IBANs of the payment service show what they hold, with Choose Event Codes and Suggest IBANs,
// which offer what the Bank Transactions show; the text stays reachable with Show as Text. The IBANs a suggestion
// offers come in full with a search, and the server writes the chosen ones into the value it returns. The liabilities
// offer the other IBANs of the tax office in the same way, which the server adds to the payee of the wage tax.
const SETTINGS = "automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings.bank_posting_settings";
const EDITED = ["own_banks", "liabilities"];
const html = (text) => frappe.utils.escape_html(text == null ? "" : String(text));
const period_label = (period) => ({ month: __("Month"), quarter: __("Quarter") })[period] || period;

frappe.ui.form.on("Bank Posting Settings", {
	refresh(frm) {
		show_summaries(frm);
		if (frm.is_new() || !frappe.user.has_role("Automatisierungsbote Manager")) {
			return;
		}
		frm.add_custom_button(__("Load Starter Rules"), () => choose_starter_rules(frm));
	},
	own_banks(frm) {
		show_summaries_later(frm);
	},
	liabilities(frm) {
		show_summaries_later(frm);
	},
	service_event_codes(frm) {
		show_summaries_later(frm);
	},
	service_counterparty_ibans(frm) {
		show_summaries_later(frm);
	},
});

function choose_starter_rules(frm) {
	frappe
		.call(`${SETTINGS}.optional_starter_rules`, { company: frm.doc.company })
		.then(({ message }) => {
			const optional = message || [];
			const fields = [
				{
					fieldtype: "HTML",
					fieldname: "intro",
					options: `<p>${html(
						__(
							"Every starter rule the settings allow is loaded as a draft in the mode Shadow. The rules below are loaded only when you choose them."
						)
					)}</p>`,
				},
			];
			optional.forEach((rule) => {
				const chosen = `choose_${rule.case}`;
				fields.push({ fieldtype: "Section Break", label: rule.title });
				fields.push({ fieldtype: "Check", fieldname: chosen, label: __("Also load: {0}", [rule.title]) });
				fields.push({
					fieldtype: "HTML",
					fieldname: `warning_${rule.case}`,
					options: `<p class="text-warning">${html(rule.warning)}</p>`,
				});
				rule.asks.forEach((asked) => {
					fields.push({
						fieldtype: "Link",
						fieldname: `${rule.case}__${asked.key}`,
						label: asked.label,
						options: asked.doctype,
						description: asked.unreadable || asked.help,
						depends_on: `eval:doc.${chosen}`,
						mandatory_depends_on: `eval:doc.${chosen}`,
						get_query: () => ({ filters: asked.filters }),
					});
				});
			});
			const dialog = new frappe.ui.Dialog({
				title: __("Load Starter Rules"),
				fields,
				primary_action_label: __("Load"),
				primary_action(values) {
					const chosen = {};
					optional.forEach((rule) => {
						if (values[`choose_${rule.case}`]) {
							chosen[rule.case] = {};
							rule.asks.forEach((asked) => {
								chosen[rule.case][asked.key] = values[`${rule.case}__${asked.key}`] || null;
							});
						}
					});
					dialog.hide();
					frappe
						.call({
							method: `${SETTINGS}.load_starter_rules`,
							args: { company: frm.doc.company, optional: JSON.stringify(chosen) },
							freeze: true,
						})
						.then((response) => show_starter_rules(frm, response.message));
				},
			});
			dialog.show();
		});
}

// The answer names each starter rule: loaded, unchanged, with a newer starter version, or left because another company
// has its key; a newer starter version offers to become the next version of its key as a draft, unless a draft of the
// key is open. The rules not loaded follow with the settings they need, and those another starter rule takes over.
function show_starter_rules(frm, result) {
	const e = frappe.utils.escape_html;
	const said = {
		loaded: () => __("Loaded as a draft in the mode Shadow."),
		unchanged: () => __("Unchanged: a version of the rule has the content the app ships."),
		taken: () => __("Left as it is: its key belongs to a rule of another company."),
	};
	const newer_html = (item) => {
		const text = __("A newer starter version is available; the rule has version {0}, which stays as it is.", [item.version]);
		const action_html = item.draft
			? e(__("Version {0} is an open draft: change it, or discard it and load the starter rules again.", [item.draft]))
			: `<button class="btn btn-xs btn-default" data-starter-key="${e(item.key)}">${e(__("Create the New Version as a Draft"))}</button>`;
		return `${e(text)}<br>${action_html}`;
	};
	const rows = result.rules.map(
		(item) =>
			`<li><strong>${e(item.title)}</strong> (<code>${e(item.key)}</code>): ${
				item.standing === "newer" ? newer_html(item) : e(said[item.standing]())
			}</li>`
	);
	const parts = rows.length ? [`<ul>${rows.join("")}</ul>`] : [];
	const superseded = result.superseded || [];
	if (superseded.length) {
		const taken_over = superseded.map((item) => `<li>${e(item.message)}</li>`);
		parts.push(`<p>${e(__("Taken over by another starter rule:"))}</p><ul>${taken_over.join("")}</ul>`);
	}
	if (result.missing.length) {
		const missing = result.missing.map((item) => `<li>${e(__("{0} needs {1}", [item.title, item.settings]))}</li>`);
		parts.push(`<p>${e(__("Not loaded, because a setting is missing:"))}</p><ul>${missing.join("")}</ul>`);
	}
	if (result.newer.length) {
		parts.push(`<p>${e(__("A new version is only an offer: own changes of a rule differ from the starter rule as well. Nothing is changed, released or retired by itself; releasing the new version retires the one before."))}</p>`);
	}
	const dialog = new frappe.ui.Dialog({
		title: __("Starter Rules"),
		fields: [{ fieldname: "result", fieldtype: "HTML", options: parts.join("") }],
	});
	dialog.$wrapper.on("click", "[data-starter-key]", (event) => {
		const button = $(event.currentTarget);
		button.prop("disabled", true);
		frappe
			.call({
				method: `${SETTINGS}.create_starter_version`,
				args: { company: frm.doc.company, key: button.attr("data-starter-key") },
				freeze: true,
			})
			.then(({ message }) => {
				button.replaceWith(
					`<a href="/app/automation-rule/${encodeURIComponent(message)}">${e(__("Draft {0} made; open it to review and release it.", [message]))}</a>`
				);
			}, () => button.prop("disabled", false));
	});
	dialog.show();
}

function show_summaries_later(frm) {
	clearTimeout(frm.automation_summary_timer);
	frm.automation_summary_timer = setTimeout(() => show_summaries(frm), 400);
}

function show_summaries(frm) {
	frappe
		.call(`${SETTINGS}.editor_summary`, {
			own_banks: frm.doc.own_banks || null,
			liabilities: frm.doc.liabilities || null,
			service_event_codes: frm.doc.service_event_codes || null,
			service_counterparty_ibans: frm.doc.service_counterparty_ibans || null,
		})
		.then(({ message }) => {
			render_area(frm, "own_banks", message.own_banks, own_banks_lines, edit_own_banks);
			render_area(frm, "liabilities", message.liabilities, liability_lines, edit_liabilities);
			add_tax_office_button(frm, message.liabilities);
			render_picker_area(
				frm,
				"service_event_codes",
				event_code_lines(message.service_event_codes),
				__("Choose Event Codes"),
				choose_event_codes
			);
			render_picker_area(
				frm,
				"service_counterparty_ibans",
				service_iban_lines(message.service_counterparty_ibans),
				__("Suggest IBANs"),
				suggest_ibans
			);
		});
}

// The area above the code editor of a field: the summary, the button of the editor and Show as JSON.
function render_area(frm, fieldname, summary, lines, edit) {
	const field = frm.fields_dict[fieldname];
	if (!field || !field.$wrapper) {
		return;
	}
	let area = field.$wrapper.find(".automation-editor-area");
	if (!area.length) {
		area = $('<div class="automation-editor-area"></div>');
		field.$wrapper.find(".control-input-wrapper").before(area);
	}
	const readable = summary !== null && summary !== undefined;
	const content = readable
		? lines(summary)
		: [
				`<span class="text-danger">${html(
					__("{0} does not have the documented form; correct it as JSON.", [__(field.df.label)])
				)}</span>`,
		  ];
	area.html(`
		<div class="automation-summary" style="margin-bottom: var(--margin-sm); color: var(--text-color);">
			${content.map((line) => `<div>${line}</div>`).join("")}
		</div>
		<div class="automation-buttons" style="margin-bottom: var(--margin-sm);"></div>
	`);
	const buttons = area.find(".automation-buttons");
	const editable = frm.has_perm("write") && readable;
	if (editable) {
		$(`<button type="button" class="btn btn-xs btn-default">${html(__("Edit"))}</button>`)
			.on("click", () => edit(frm))
			.appendTo(buttons);
	}
	const raw = field.$wrapper.find(".control-input-wrapper");
	const shown = !readable || Boolean(field.automation_json_shown);
	raw.toggle(shown);
	$(
		`<button type="button" class="btn btn-xs btn-link" aria-expanded="${shown}">${html(
			shown ? __("Hide JSON") : __("Show as JSON")
		)}</button>`
	)
		.on("click", () => {
			field.automation_json_shown = !shown;
			render_area(frm, fieldname, summary, lines, edit);
			field.editor?.resize?.();
		})
		.appendTo(buttons)
		.toggle(readable);
}

// The area above the text of a field of the payment service: what it holds, the button of its picker and Show as
// Text; a value the summary cannot read shows the text.
function render_picker_area(frm, fieldname, content, label, choose) {
	const field = frm.fields_dict[fieldname];
	if (!field || !field.$wrapper) {
		return;
	}
	let area = field.$wrapper.find(".automation-editor-area");
	if (!area.length) {
		area = $('<div class="automation-editor-area"></div>');
		field.$wrapper.find(".control-input-wrapper").before(area);
	}
	const readable = content !== null;
	const lines = readable
		? content
		: [
				`<span class="text-danger">${html(
					__("{0} holds an entry that is not a valid IBAN; correct it as text.", [__(field.df.label)])
				)}</span>`,
		  ];
	area.html(`
		<div class="automation-summary" style="margin-bottom: var(--margin-sm); color: var(--text-color);">
			${lines.map((line) => `<div>${line}</div>`).join("")}
		</div>
		<div class="automation-buttons" style="margin-bottom: var(--margin-sm);"></div>
	`);
	const buttons = area.find(".automation-buttons");
	if (frm.has_perm("write") && frm.doc.company) {
		$(`<button type="button" class="btn btn-xs btn-default">${html(label)}</button>`)
			.on("click", () => choose(frm))
			.appendTo(buttons);
	}
	const raw = field.$wrapper.find(".control-input-wrapper");
	const shown = !readable || Boolean(field.automation_text_shown);
	raw.toggle(shown);
	$(
		`<button type="button" class="btn btn-xs btn-link" aria-expanded="${shown}">${html(
			shown ? __("Hide Text") : __("Show as Text")
		)}</button>`
	)
		.on("click", () => {
			field.automation_text_shown = !shown;
			render_picker_area(frm, fieldname, content, label, choose);
		})
		.appendTo(buttons)
		.toggle(readable);
}

function event_code_lines(summary) {
	if (!summary.length) {
		return [`<span class="text-muted">${html(__("No event code is set."))}</span>`];
	}
	return summary.map((item) =>
		item.meaning ? `<strong>${html(item.code)}</strong>: ${html(item.meaning)}` : `<strong>${html(item.code)}</strong>`
	);
}

function service_iban_lines(summary) {
	if (summary === null) {
		return null;
	}
	if (!summary.length) {
		return [`<span class="text-muted">${html(__("No IBAN is set."))}</span>`];
	}
	return [summary.map(html).join(" · ")];
}

function service_account_named(frm) {
	if (frm.doc.service_bank_account) {
		return true;
	}
	frappe.msgprint(__("Choose the Bank Account of the Payment Service first."));
	return false;
}

// One line of the dialog of the event codes: the code with its meaning where one is known, then what the rows of the
// payment service show of it, or that they do not show it.
function event_code_label(item) {
	const parts = [item.meaning ? `${item.code} – ${item.meaning}` : item.code];
	if (item.seen) {
		const directions = { deposit: __("Deposit"), withdrawal: __("Withdrawal") };
		parts.push(item.rows === 1 ? __("1 row") : __("{0} rows", [item.rows]));
		parts.push(item.directions.map((direction) => directions[direction] || direction).join(", "));
		if (item.latest) {
			parts.push(__("latest {0}", [frappe.datetime.str_to_user(item.latest)]));
		}
	} else {
		parts.push(__("not seen in the data"));
	}
	return parts.filter(Boolean).join(" · ");
}

function choose_event_codes(frm) {
	if (!service_account_named(frm)) {
		return;
	}
	const account = frm.doc.service_bank_account;
	frappe
		.call(`${SETTINGS}.event_code_choices`, {
			company: frm.doc.company,
			service_bank_account: account,
			service_event_codes: frm.doc.service_event_codes || null,
		})
		.then(({ message }) => {
			const codes = message.codes;
			const intro = codes.some((item) => item.seen)
				? __(
						"The event codes on the Bank Transactions of {0}. Tick the codes of the transfers between the payment service and the bank.",
						[account]
				  )
				: __("No Bank Transaction of {0} carries an event code yet.", [account]);
			const dialog = new frappe.ui.Dialog({
				title: __("Choose Event Codes"),
				size: "large",
				fields: [
					{ fieldtype: "HTML", options: `<p class="text-muted">${html(intro)}</p>` },
					{
						fieldtype: "MultiCheck",
						fieldname: "codes",
						label: __("Event Codes of Transfers"),
						columns: 1,
						// The value of a box is its place in the list, because a code comes from the bank's data.
						options: codes.map((item, index) => ({
							label: html(event_code_label(item)),
							value: String(index),
							checked: item.chosen,
						})),
					},
				],
				primary_action_label: __("Apply"),
				primary_action(values) {
					frappe
						.call({
							method: `${SETTINGS}.apply_event_codes`,
							args: {
								company: frm.doc.company,
								service_event_codes: frm.doc.service_event_codes || null,
								codes: JSON.stringify((values.codes || []).map((index) => codes[Number(index)].code)),
							},
							freeze: true,
						})
						.then(({ message }) => {
							frm.set_value("service_event_codes", message.value || null);
							dialog.hide();
						});
				},
			});
			dialog.show();
		});
}

// One line of the dialog of the IBANs: the IBAN, and how many rows of the bank carry a bank reference of the
// payment service with it, or that only the field holds it.
function service_iban_label(item) {
	const count = item.seen
		? item.rows === 1
			? __("1 paired row")
			: __("{0} paired rows", [item.rows])
		: __("in the field, not seen in the data");
	return `${item.iban} · ${count}`;
}

// A search above the boxes of a field of a dialog: only the lines that carry the text typed, in any part, stay.
function add_search(dialog, fieldname) {
	const wrapper = dialog.get_field(fieldname).$wrapper;
	const search = $('<input type="search" class="form-control input-sm">').attr("placeholder", __("Search"));
	$('<div class="form-group"></div>').append(search).insertBefore(wrapper);
	search.on("input", () => {
		const wanted = String(search.val() || "").trim().toLowerCase();
		wrapper.find(".checkbox").each((index, entry) => {
			$(entry).toggle(!wanted || $(entry).text().toLowerCase().includes(wanted));
		});
	});
}

function suggest_ibans(frm) {
	if (!service_account_named(frm)) {
		return;
	}
	const account = frm.doc.service_bank_account;
	const args = {
		company: frm.doc.company,
		service_bank_account: account,
		service_counterparty_ibans: frm.doc.service_counterparty_ibans || null,
	};
	frappe.call(`${SETTINGS}.service_iban_choices`, args).then(({ message }) => {
		const ibans = message.ibans;
		const intro = ibans.some((item) => item.seen)
			? __(
					"The IBANs on the rows of the company's other Bank Accounts whose text carries the bank reference of a row of {0}, within the transfer window. Tick the IBANs under which the payment service appears on the bank's rows.",
					[account]
			  )
			: __(
					"No row of the company's other Bank Accounts carries the bank reference of a row of {0} with an IBAN yet.",
					[account]
			  );
		const dialog = new frappe.ui.Dialog({
			title: __("Suggest IBANs"),
			size: "large",
			fields: [
				{ fieldtype: "HTML", options: `<p class="text-muted">${html(intro)}</p>` },
				{
					fieldtype: "MultiCheck",
					fieldname: "ibans",
					label: __("IBANs of the Payment Service"),
					columns: 1,
					options: ibans.map((item) => ({
						label: html(service_iban_label(item)),
						value: item.iban,
						checked: item.chosen,
					})),
				},
			],
			primary_action_label: __("Apply"),
			primary_action(values) {
				frappe
					.call({
						method: `${SETTINGS}.apply_service_ibans`,
						args: { ...args, ibans: JSON.stringify(values.ibans || []) },
						freeze: true,
					})
					.then(({ message }) => {
						frm.set_value("service_counterparty_ibans", message.value || null);
						dialog.hide();
					});
			},
		});
		add_search(dialog, "ibans");
		dialog.show();
	});
}

// Suggest IBANs of the Tax Office beside Edit of the liabilities, while the form can write a value the editor reads.
function add_tax_office_button(frm, summary) {
	const field = frm.fields_dict.liabilities;
	if (!field || !field.$wrapper || summary == null || !frm.doc.company || !frm.has_perm("write")) {
		return;
	}
	const buttons = field.$wrapper.find(".automation-editor-area .automation-buttons");
	const edit = buttons.find(".btn-default").first();
	const button = $(
		`<button type="button" class="btn btn-xs btn-default" style="margin-left: var(--margin-xs);">${html(
			__("Suggest IBANs of the Tax Office")
		)}</button>`
	).on("click", () => suggest_tax_office_ibans(frm));
	if (edit.length) {
		button.insertAfter(edit);
	} else {
		button.prependTo(buttons);
	}
}

// One line of the dialog of the tax office's IBANs: the IBAN, its rows by direction and the date of the latest.
function tax_office_iban_label(item) {
	const parts = [
		item.iban,
		item.rows === 1 ? __("1 row") : __("{0} rows", [item.rows]),
		__("{0} deposits, {1} withdrawals", [item.deposits, item.withdrawals]),
	];
	if (item.latest) {
		parts.push(__("latest {0}", [frappe.datetime.str_to_user(item.latest)]));
	}
	return parts.join(" · ");
}

function suggest_tax_office_ibans(frm) {
	const args = { company: frm.doc.company, liabilities: frm.doc.liabilities || null };
	frappe.call(`${SETTINGS}.tax_office_iban_choices`, args).then(({ message }) => {
		const ibans = message.ibans;
		if (!ibans.length) {
			frappe.msgprint(
				__(
					"No row of the company reads as a text of the tax office from an IBAN that the payee of the wage tax does not have yet. Add an IBAN from which no row has come yet with Edit."
				)
			);
			return;
		}
		const dialog = new frappe.ui.Dialog({
			title: __("Suggest IBANs of the Tax Office"),
			size: "large",
			fields: [
				{
					fieldtype: "HTML",
					options: `<p class="text-muted">${html(
						__(
							"The IBANs of rows whose text the rule of the tax office reads completely, such as a refund, and that the payee of the wage tax does not have yet. Tick those that belong to the tax office; Apply adds them to that payee, and saving the settings keeps them."
						)
					)}</p>`,
				},
				{
					fieldtype: "MultiCheck",
					fieldname: "ibans",
					label: __("IBANs of the Tax Office"),
					columns: 1,
					options: ibans.map((item) => ({ label: html(tax_office_iban_label(item)), value: item.iban })),
				},
			],
			primary_action_label: __("Apply"),
			primary_action(values) {
				frappe
					.call({
						method: `${SETTINGS}.apply_tax_office_ibans`,
						args: { ...args, ibans: JSON.stringify(values.ibans || []) },
						freeze: true,
					})
					.then(({ message }) => {
						frm.set_value("liabilities", message.value || null);
						dialog.hide();
					});
			},
		});
		add_search(dialog, "ibans");
		dialog.show();
	});
}

function own_banks_lines(summary) {
	if (!summary.length) {
		return [`<span class="text-muted">${html(__("No own bank is set."))}</span>`];
	}
	return summary.map((item) => {
		const parts = [...item.names, ...item.ibans].map(html).join(" · ");
		return `<strong>${html(item.bank_account)}</strong>: ${parts || html(__("nothing"))}`;
	});
}

function liability_lines(summary) {
	if (!summary.accounts.length && !summary.payees.length) {
		return [`<span class="text-muted">${html(__("No liability account is set."))}</span>`];
	}
	const accounts = summary.accounts.map(
		(item) =>
			`<strong>${html(item.role_label)}</strong>: ${html(item.account)} (${html(
				period_label(item.period)
			)})`
	);
	const payees = summary.payees.map((item, index) => {
		const parts = [
			html(item.role_labels.join(", ")),
			html(__("IBANs: {0}", [item.ibans])),
			html(__("Creditor IDs: {0}", [item.creditor_ids])),
		];
		if (item.party) {
			parts.push(html(__("Party: {0}", [item.party])));
		}
		return `<strong>${html(__("Payee {0}", [index + 1]))}</strong>: ${parts.join(" · ")}`;
	});
	return [...accounts, ...payees];
}

function show_problems(dialog, problems) {
	const area = dialog.fields_dict.problems.$wrapper;
	if (!problems.length) {
		area.empty();
		return;
	}
	area.html(
		`<div class="alert alert-danger" role="alert"><ul style="margin: 0; padding-left: var(--padding-md);">${problems
			.map((problem) => `<li>${html(problem)}</li>`)
			.join("")}</ul></div>`
	);
	dialog.$wrapper.scrollTop(0);
}

// Applying asks the server for the value and its problems; with problems the dialog stays open and the form is
// unchanged, without them the field is set and the dialog closes.
function apply(frm, dialog, fieldname, method, args) {
	frappe.call({ method, args, freeze: true }).then(({ message }) => {
		show_problems(dialog, message.problems);
		if (message.problems.length) {
			return;
		}
		frm.set_value(fieldname, message.value || null);
		dialog.hide();
	});
}

// A text area of the editor as tall as its lines and one more, between two and six lines.
function compact_height(text) {
	const lines = (text || "").split("\n").length + 1;
	return `${Math.min(6, Math.max(2, lines)) * 1.6}em`;
}

function edit_own_banks(frm) {
	frappe
		.call(`${SETTINGS}.own_banks_editor`, { company: frm.doc.company, own_banks: frm.doc.own_banks || null })
		.then(({ message }) => {
			const rows = message.rows;
			if (!rows) {
				return;
			}
			const ibans = message.ibans || {};
			const fields = [{ fieldtype: "HTML", fieldname: "problems" }];
			if (!rows.length) {
				fields.push({
					fieldtype: "HTML",
					options: `<p class="text-muted">${html(__("The company has no company Bank Account yet."))}</p>`,
				});
			}
			rows.forEach((row, index) => {
				fields.push(
					{
						fieldtype: "Section Break",
						label: html(
							ibans[row.bank_account]
								? `${row.bank_account} · ${ibans[row.bank_account]}`
								: row.bank_account
						),
						description: row.of_company
							? ""
							: html(
									__(
										"This is not a company Bank Account of the company; empty both fields to remove it."
									)
							  ),
					},
					{
						fieldtype: "Small Text",
						fieldname: `names_${index}`,
						label: __("Names of the Bank"),
						default: row.names,
						max_height: compact_height(row.names),
						description: html(
							__("How the bank appears as the counterparty of its fees and interest, one per line.")
						),
					},
					{ fieldtype: "Column Break" },
					{
						fieldtype: "Small Text",
						fieldname: `ibans_${index}`,
						label: __("IBANs of the Bank"),
						default: row.ibans,
						max_height: compact_height(row.ibans),
						description: html(__("One per line.")),
					}
				);
			});
			const dialog = new frappe.ui.Dialog({
				title: __("Own Banks of the Bank Accounts"),
				size: "large",
				fields,
				primary_action_label: __("Apply"),
				primary_action() {
					const values = dialog.get_values(true) || {};
					const edited = rows.map((row, index) => ({
						bank_account: row.bank_account,
						names: values[`names_${index}`] || "",
						ibans: values[`ibans_${index}`] || "",
					}));
					apply(frm, dialog, "own_banks", `${SETTINGS}.apply_own_banks`, {
						company: frm.doc.company,
						rows: JSON.stringify(edited),
					});
				},
			});
			dialog.show();
		});
}

function edit_liabilities(frm) {
	frappe
		.call(`${SETTINGS}.liabilities_editor`, { liabilities: frm.doc.liabilities || null })
		.then(({ message }) => {
			if (!message.rows) {
				return;
			}
			const labels = Object.fromEntries(message.roles.map((role) => [role.value, role.label]));
			// The table holds the label of a role; the server writes it as the role, and a role of its own as typed.
			const roles_of = Object.fromEntries(message.roles.map((role) => [role.label, role.value]));
			const payees = message.rows.payees.map((payee) => ({ ...payee }));
			const dialog = new frappe.ui.Dialog({
				title: __("Liability Accounts and Payees"),
				size: "extra-large",
				fields: [
					{ fieldtype: "HTML", fieldname: "problems" },
					{
						fieldtype: "Section Break",
						label: __("Liability Accounts"),
						description: html(
							__(
								"One row per role: the liability account its liabilities are posted to, and whether they are counted per month or per quarter."
							)
						),
					},
					{
						fieldtype: "Table",
						fieldname: "accounts",
						label: __("Liability Accounts"),
						cannot_add_rows: false,
						in_place_edit: true,
						data: message.rows.accounts.map((row) => ({ ...row })),
						fields: [
							{
								fieldtype: "Autocomplete",
								fieldname: "role",
								label: __("Role"),
								options: message.roles.map((role) => role.label),
								in_list_view: 1,
								columns: 3,
							},
							{
								fieldtype: "Link",
								fieldname: "account",
								label: __("Liability Account"),
								options: "Account",
								in_list_view: 1,
								columns: 5,
								get_query: () => ({
									query: `${SETTINGS}.liability_accounts`,
									filters: { company: frm.doc.company },
								}),
							},
							{
								fieldtype: "Select",
								fieldname: "period",
								label: __("Period"),
								options: message.periods.map((period) => ({
									value: period,
									label: period_label(period),
								})),
								default: "month",
								in_list_view: 1,
								columns: 2,
							},
						],
					},
					{
						fieldtype: "Section Break",
						label: __("Payees"),
						description: html(
							__(
								"Who is paid for the liabilities: an authority, a fund or an employee, recognised by an IBAN or a creditor ID."
							)
						),
					},
					{ fieldtype: "HTML", fieldname: "payees" },
				],
				primary_action_label: __("Apply"),
				primary_action() {
					const accounts = (dialog.get_value("accounts") || []).map((row) => ({
						role: row.role || "",
						account: row.account || "",
						period: row.period || "month",
					}));
					apply(frm, dialog, "liabilities", `${SETTINGS}.apply_liabilities`, {
						company: frm.doc.company,
						accounts: JSON.stringify(accounts),
						payees: JSON.stringify(payees),
					});
				},
			});
			const roles_with_accounts = () =>
				(dialog.get_value("accounts") || []).map((row) => roles_of[row.role] || row.role).filter(Boolean);
			const render_payees = () =>
				render_payee_list(dialog, payees, labels, (index) =>
					edit_payee(payees, index, roles_with_accounts(), labels, render_payees)
				);
			render_payees();
			dialog.show();
		});
}

function render_payee_list(dialog, payees, labels, edit) {
	const area = dialog.fields_dict.payees.$wrapper;
	const lines = (text) => (text || "").split("\n").filter((line) => line.trim()).length;
	const rows = payees.map(
		(payee, index) => `
		<tr>
			<td>${html(payee.roles.map((role) => labels[role] || role).join(", "))}</td>
			<td>${lines(payee.ibans)}</td>
			<td>${lines(payee.creditor_ids)}</td>
			<td>${html(payee.party)}</td>
			<td class="text-right">
				<button type="button" class="btn btn-xs btn-default" data-edit="${index}">${html(__("Edit"))}</button>
				<button type="button" class="btn btn-xs btn-default" data-remove="${index}">${html(
					__("Remove")
				)}</button>
			</td>
		</tr>`
	);
	area.html(`
		<table class="table table-bordered" style="margin-bottom: var(--margin-sm);">
			<thead>
				<tr>
					<th scope="col">${html(__("Roles"))}</th>
					<th scope="col">${html(__("IBANs"))}</th>
					<th scope="col">${html(__("Creditor IDs"))}</th>
					<th scope="col">${html(__("Party"))}</th>
					<th scope="col"><span class="sr-only">${html(__("Actions"))}</span></th>
				</tr>
			</thead>
			<tbody>${
				rows.join("") ||
				`<tr><td colspan="5" class="text-muted">${html(__("No payee is set."))}</td></tr>`
			}</tbody>
		</table>
		<button type="button" class="btn btn-xs btn-default" data-add="1">${html(__("Add Payee"))}</button>
	`);
	area.find("[data-edit]").on("click", (event) => edit(Number(event.currentTarget.dataset.edit)));
	area.find("[data-remove]").on("click", (event) => {
		payees.splice(Number(event.currentTarget.dataset.remove), 1);
		render_payee_list(dialog, payees, labels, edit);
	});
	area.find("[data-add]").on("click", () => edit(payees.length));
}

function edit_payee(payees, index, roles, labels, done) {
	const payee = payees[index] || { roles: [], ibans: "", creditor_ids: "", party: "" };
	const offered = [...new Set([...roles, ...payee.roles])];
	const no_roles = offered.length
		? ""
		: `<p class="text-muted">${html(__("Enter a liability account with its role first."))}</p>`;
	const dialog = new frappe.ui.Dialog({
		title: index < payees.length ? __("Payee {0}", [index + 1]) : __("New Payee"),
		fields: [
			{
				fieldtype: "HTML",
				options: `<p class="text-muted">${html(
					__("A payee needs at least one role with a liability account, and an IBAN or a creditor ID.")
				)}</p>${no_roles}`,
			},
			{
				fieldtype: "MultiCheck",
				fieldname: "roles",
				label: __("Roles"),
				options: offered.map((role) => ({
					label: html(labels[role] || role),
					value: role,
					checked: payee.roles.includes(role),
				})),
				columns: 2,
			},
			{
				fieldtype: "Small Text",
				fieldname: "ibans",
				label: __("IBANs"),
				default: payee.ibans,
				description: html(__("One per line.")),
			},
			{
				fieldtype: "Small Text",
				fieldname: "creditor_ids",
				label: __("Creditor IDs"),
				default: payee.creditor_ids,
				description: html(__("One per line.")),
			},
			{
				fieldtype: "Data",
				fieldname: "party",
				label: __("Party"),
				default: payee.party,
				description: html(
					__(
						"Only for a payee who is a party on the ledger of the liability account, such as the employee for net wages: the party as it stands there. Empty for an authority or a fund."
					)
				),
			},
		],
		primary_action_label: __("Apply"),
		primary_action() {
			const values = dialog.get_values(true) || {};
			payees[index] = {
				roles: values.roles || [],
				ibans: values.ibans || "",
				creditor_ids: values.creditor_ids || "",
				party: values.party || "",
			};
			dialog.hide();
			done();
		},
	});
	dialog.show();
}

// The bank-side settings (transit account, fee account, transfer window, patterns of invoice numbers) are Bankbote's;
// the form says where they are and opens them, or that the pack needs Bankbote.
function show_bank_settings(frm) {
	if (!(frappe.boot.versions || {}).bankbote) {
		frm.set_intro(
			__(
				"The accounting pack needs Bankbote: the transit account, the bank fee account, the transfer window and the patterns of invoice numbers are its Reconciliation Settings, and it books every voucher. Without Bankbote no decision of the pack is certain and nothing is posted."
			),
			"red"
		);
		return;
	}
	frm.set_intro(
		__(
			"The transit account, the bank fee account, the transfer window and the patterns of invoice numbers are set in Bankbote's Reconciliation Settings of the company, which the pack reads."
		),
		"blue"
	);
	if (frm.doc.company) {
		frm.add_custom_button(__("Reconciliation Settings"), () =>
			frappe.set_route("Form", "Reconciliation Settings", frm.doc.company)
		);
	}
}

frappe.ui.form.on("Bank Posting Settings", {
	refresh(frm) {
		show_bank_settings(frm);
	},
});
