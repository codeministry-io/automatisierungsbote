// The form of a decision: nothing in it can be edited. Above the fields it shows what a person needs to judge the
// decision, as the server presents it in the language of the user: the headline, the document, the voucher as
// proposed, posted or as it would be posted, why, the checks, what happened, the voucher a person posted next to the
// proposal when they disagree, and last and collapsed the technical details. Every text from the server is escaped
// here; markup is only what this script writes. The reviewer and the manager handle an open proposal, undo an
// executed decision, have the document evaluated again and are offered the new decision once it exists, or make a
// draft rule from a decision no rule matched; every reader can verify it against its canonical form and digest. Change shows a control
// for each parameter the action declares, filled with the rule's values. Confirm asks the server first which checks
// the person confirms despite, which refuse, and what the failed checks offer to remember with the confirmation.
const DECISIONS = "automatisierungsbote.decisions";
const DELIVERIES = "automatisierungsbote.deliveries";
const RULES = "automatisierungsbote.rules";
const COLORS = ["orange", "green", "gray", "blue", "red"];
const STYLE_ID = "automatisierungsbote-decision-style";
// After Evaluate Again the form asks this often, this many milliseconds apart, whether the new decision exists.
const LATER_TRIES = 10;
const LATER_WAIT = 3000;
const STYLE = `
.abote-decision { display: flex; flex-direction: column; gap: var(--padding-lg, 20px); color: var(--text-color); }
.abote-decision .abote-head { display: flex; flex-direction: column; gap: var(--padding-xs, 5px); }
.abote-decision .abote-headline { font-size: var(--text-xl, 18px); font-weight: var(--weight-semibold, 600); }
.abote-decision .abote-proposed { font-size: var(--text-lg, 16px); }
.abote-decision .abote-columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: var(--padding-lg, 20px); }
.abote-decision h5 { font-size: var(--text-md, 14px); font-weight: var(--weight-semibold, 600); color: var(--heading-color, var(--text-color)); margin: 0 0 var(--padding-sm, 8px); }
.abote-decision table { margin: 0; }
.abote-decision th { color: var(--text-muted); font-weight: var(--weight-medium, 500); }
.abote-decision th, .abote-decision td { padding: var(--padding-xs, 5px) var(--padding-sm, 8px); vertical-align: top; }
.abote-decision .abote-amount { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.abote-decision tfoot td { font-weight: var(--weight-semibold, 600); }
.abote-decision .abote-note { color: var(--text-muted); margin: var(--padding-xs, 5px) 0 0; }
.abote-decision ul { margin: 0; padding-left: var(--padding-lg, 20px); }
.abote-decision li + li { margin-top: var(--padding-xs, 5px); }
.abote-decision details > summary { cursor: pointer; color: var(--text-muted); margin-top: var(--padding-xs, 5px); }
.abote-decision .abote-group { margin-top: var(--padding-sm, 8px); }
.abote-decision .abote-group-title { font-weight: var(--weight-semibold, 600); }
.abote-decision pre { white-space: pre-wrap; word-break: break-word; }
.abote-decision .abote-mark { font-weight: var(--weight-semibold, 600); }
`;

function e(value) {
	return frappe.utils.escape_html(value === null || value === undefined ? "" : String(value));
}

function add_style() {
	if (!document.getElementById(STYLE_ID)) {
		const style = document.createElement("style");
		style.id = STYLE_ID;
		style.textContent = STYLE;
		document.head.appendChild(style);
	}
}

function href_html(doctype, name) {
	return e(`/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}`);
}

function link_html(link, text) {
	if (!link || !link.doctype || !link.name) {
		return e(text);
	}
	return `<a href="${href_html(link.doctype, link.name)}">${e(link.label || text || link.name)}</a>`;
}

function cell_html(cell) {
	return cell ? link_html(cell.link, cell.text) : "";
}

function cell_class_html(cell) {
	return cell && cell.amount ? ' class="abote-amount"' : "";
}

function mark_html(item) {
	return item.mark ? `<span class="abote-mark">${e(item.mark)}</span>` : "";
}

function rows_html(rows, mark_label) {
	if (!rows || !rows.length) {
		return "";
	}
	const marked = Boolean(mark_label);
	const head_html = marked
		? `<thead><tr><th scope="col"></th><th scope="col"></th><th scope="col">${e(mark_label)}</th></tr></thead>`
		: "";
	const row_mark_html = (row) => (marked ? `<td>${mark_html(row)}</td>` : "");
	const body_html = rows
		.map(
			(row) =>
				`<tr><th scope="row">${e(row.label)}</th><td${cell_class_html(row.value)}>${cell_html(row.value)}</td>${row_mark_html(row)}</tr>`
		)
		.join("");
	return `<table class="table table-sm table-bordered">${head_html}<tbody>${body_html}</tbody></table>`;
}

function lines_html(voucher, mark_label) {
	if (!voucher.lines || !voucher.lines.length) {
		return "";
	}
	const parties = voucher.lines.some((line) => line.party && line.party.text);
	const marked = Boolean(mark_label);
	const columns = [
		[__("Account"), false],
		[__("Debit"), true],
		[__("Credit"), true],
	]
		.concat(parties ? [[__("Party"), false]] : [])
		.concat(marked ? [[mark_label, false]] : []);
	const head_html = columns.map(([label, amount]) => `<th scope="col"${cell_class_html({ amount })}>${e(label)}</th>`).join("");
	const party_html = (line) => (parties ? `<td>${cell_html(line.party)}</td>` : "");
	const line_mark_html = (line) => (marked ? `<td>${mark_html(line)}</td>` : "");
	const body_html = voucher.lines
		.map(
			(line) =>
				`<tr><td>${cell_html(line.account)}</td><td class="abote-amount">${cell_html(line.debit)}</td>` +
				`<td class="abote-amount">${cell_html(line.credit)}</td>${party_html(line)}${line_mark_html(line)}</tr>`
		)
		.join("");
	const empty_html = (parties ? "<td></td>" : "") + (marked ? "<td></td>" : "");
	const totals_html = voucher.totals
		? `<tfoot><tr><td>${e(__("Sum"))}</td><td class="abote-amount">${cell_html(voucher.totals.debit)}</td>` +
			`<td class="abote-amount">${cell_html(voucher.totals.credit)}</td>${empty_html}</tr></tfoot>`
		: "";
	return `<table class="table table-sm table-bordered"><thead><tr>${head_html}</tr></thead><tbody>${body_html}</tbody>${totals_html}</table>`;
}

function posted_voucher_html(voucher, mark_label) {
	const remark_html = voucher.remark ? `<p class="abote-note">${e(__("Remark"))}: ${e(voucher.remark)}</p>` : "";
	const name_html = voucher.link ? " " + link_html({ doctype: voucher.link.doctype, name: voucher.link.name }, voucher.link.name) : "";
	const first_html = e(voucher.title) + name_html;
	return `<p>${first_html}</p>${rows_html(voucher.rows, mark_label)}${lines_html(voucher, mark_label)}${remark_html}`;
}

function voucher_html(proposal) {
	if (!proposal.voucher) {
		return proposal.no_voucher ? `<p>${e(proposal.no_voucher)}</p>` : `<p class="abote-note">${e(__("Nothing is proposed."))}</p>`;
	}
	return posted_voucher_html(proposal.voucher, "");
}

function comparison_html(comparison) {
	if (!comparison) {
		return "";
	}
	const proposed_html = comparison.proposed
		? posted_voucher_html(comparison.proposed, comparison.mark_label)
		: `<p class="abote-note">${e(__("Nothing is proposed."))}</p>`;
	const difference_html = comparison.difference ? `<p>${e(comparison.difference)}</p>` : "";
	return (
		difference_html +
		`<div class="abote-columns">` +
		section_html(comparison.proposed_title, proposed_html) +
		section_html(comparison.posted_title, posted_voucher_html(comparison.posted, comparison.mark_label)) +
		`</div>`
	);
}

function document_html(view) {
	const unknown_html = view.document.unknown ? `<p class="abote-note">${e(view.document.unknown)}</p>` : "";
	const link = view.document.link;
	const doctype_html = e(__(link.doctype));
	const name_html = link.readable === false ? e(link.name) : link_html(link, link.name);
	return `<p>${doctype_html} ${name_html}</p>${rows_html(view.document.rows)}${unknown_html}`;
}

// A sentence in pieces, each a text or a link to the document it names.
function parts_html(parts) {
	return (parts || []).map((part) => (part.link ? link_html(part.link, part.text) : e(part.text))).join("");
}

// The reasons of the proposal, each marked as the pack states it: one that speaks against the proposal never reads
// as if it passed.
const reason_marks = () => ({
	passed: ["green", __("For the proposal")],
	failed: ["red", __("Against the proposal")],
});

function why_html(proposal) {
	const states = proposal.why_states || [];
	const marks = reason_marks();
	const items_html = (proposal.why_parts || [])
		.map((parts, index) => {
			const mark = marks[states[index]];
			const mark_html = mark
				? `<span class="indicator ${e(mark[0])}" title="${e(mark[1])}"><span class="sr-only">${e(mark[1])}</span></span> `
				: "";
			return `<li>${mark_html}${parts_html(parts)}</li>`;
		})
		.join("");
	return items_html ? `<ul>${items_html}</ul>` : "";
}

function check_items_html(items) {
	const items_html = items
		.map((item) => `<li><span title="${e(item.name)}">${e(item.title)}</span>: ${parts_html(item.parts)}</li>`)
		.join("");
	return `<ul>${items_html}</ul>`;
}

function checks_html(checks) {
	const parts_html = [];
	if (checks.failed.length) {
		parts_html.push(`<div class="abote-group"><div class="abote-group-title">${e(__("Did not pass"))}</div>${check_items_html(checks.failed)}</div>`);
	}
	if (checks.not_evaluated.length) {
		parts_html.push(
			`<details class="abote-group"><summary>${e(__("Not evaluated, because no voucher was proposed: {0}", [checks.not_evaluated.length]))}</summary>${check_items_html(checks.not_evaluated)}</details>`
		);
	}
	if (checks.passed.length) {
		parts_html.push(`<details class="abote-group"><summary>${e(checks.passed_summary)}</summary>${check_items_html(checks.passed)}</details>`);
	}
	return parts_html.length ? parts_html.join("") : `<p class="abote-note">${e(__("No checks were run."))}</p>`;
}

function happened_link_html(item) {
	return item.link ? " " + link_html(item.link, item.link.name) : "";
}

function happened_html(items) {
	const entries_html = items.map((item) => `<li>${e(item.text)}${happened_link_html(item)}</li>`).join("");
	return `<ul>${entries_html}</ul>`;
}

function stored_rows(text) {
	let value = {};
	try {
		value = JSON.parse(text || "{}") || {};
	} catch (error) {
		return [];
	}
	const show = (item) => {
		if (item && typeof item === "object") {
			const tag = Object.keys(item)[0];
			return tag && tag.startsWith("$") ? item[tag] : JSON.stringify(item);
		}
		return item === null || item === undefined ? "" : String(item);
	};
	return Object.entries(value).map(([key, item]) => ({ label: key, value: { text: show(item) } }));
}

function technical_html(frm) {
	const facts_html = rows_html(stored_rows(frm.doc.facts));
	const preview_html = rows_html(stored_rows(frm.doc.preview));
	return (
		`<details><summary>${e(__("Technical details"))}</summary>` +
		`<h5 class="abote-group">${e(__("Facts Used"))}</h5>${facts_html}` +
		`<h5 class="abote-group">${e(__("Preview"))}</h5>${preview_html}` +
		`<h5 class="abote-group">${e(__("Reasons"))}</h5><pre>${e(frm.doc.reasons || "")}</pre>` +
		`<p class="abote-note">${e(__("Content Hash"))}: ${e(frm.doc.rule_hash || "")}<br>${e(__("Digest"))}: ${e(frm.doc.digest || "")}</p>` +
		`</details>`
	);
}

function section_html(title, body_html) {
	return body_html ? `<section><h5>${e(title)}</h5>${body_html}</section>` : "";
}

function presentation_html(frm, view) {
	const color = COLORS.includes(view.status.color) ? view.status.color : "gray";
	return (
		`<div class="abote-decision">` +
		`<div class="abote-head"><div><span class="indicator-pill ${e(color)}">${e(view.status.label)}</span></div>` +
		`<div class="abote-headline">${e(view.headline[0])}</div><div class="abote-proposed">${e(view.headline[1])}</div></div>` +
		`<div class="abote-columns">` +
		section_html(__("The document"), document_html(view)) +
		section_html(view.proposal.title, voucher_html(view.proposal)) +
		`</div>` +
		section_html(__("Why"), why_html(view.proposal)) +
		section_html(__("Checks"), checks_html(view.checks)) +
		section_html(__("What happened"), happened_html(view.happened)) +
		section_html(__("Compared with what a person posted"), comparison_html(view.comparison)) +
		technical_html(frm) +
		`</div>`
	);
}

// The readings of a call as the canonical form keeps them: reading, model, duration, whether it was a valid answer
// or why not, the repairs of a tolerant record, and the raw answer.
function readings_table_html(readings) {
	if (!readings.length) {
		return "";
	}
	const row_html = (item) => {
		const outcome = item.answer === "valid" ? __("Valid") : __("No Answer");
		const why = item.reason ? ` (${item.reason}${item.detail ? `: ${item.detail}` : ""})` : "";
		const repairs = (item.repairs || []).join(", ");
		return (
			`<tr><td>${e(item.reading)}</td><td>${e(item.model)}</td><td class="abote-amount">${e(item.duration_ms)}</td>` +
			`<td>${e(outcome + why)}</td><td>${e(repairs)}</td><td><pre>${e(item.raw_answer)}</pre></td></tr>`
		);
	};
	const head_html =
		`<thead><tr><th scope="col">${e(__("Reading"))}</th><th scope="col">${e(__("Model"))}</th>` +
		`<th scope="col">${e(__("Duration in Milliseconds"))}</th><th scope="col">${e(__("Model Answer"))}</th>` +
		`<th scope="col">${e(__("Repairs"))}</th><th scope="col">${e(__("Raw Answer"))}</th></tr></thead>`;
	const body_html = readings.map(row_html).join("");
	return (
		`<h6>${e(__("Readings"))}</h6>` +
		`<table class="table table-sm table-bordered">${head_html}<tbody>${body_html}</tbody></table>`
	);
}

function model_call(frm) {
	try {
		return JSON.parse(frm.doc.canonical_json || "null").model_call || null;
	} catch (error) {
		return null;
	}
}

function readings_html(frm) {
	const call = model_call(frm);
	return call ? readings_table_html(call.readings || []) : "";
}

// The question that follows the first one on the same case (a document: the account of each of its lines): its template,
// the facts it sent, its readings and its answer, as the canonical form keeps them beside the first call.
function follow_up_html(frm) {
	const call = model_call(frm);
	const then = call ? call.then : null;
	if (!then) {
		return "";
	}
	return [
		`<h6>${e(__("Follow-up Question"))}</h6>`,
		`<p>${e(then.template)} v${e(then.template_version)}, ${e(then.model)}: ${e(__(then.answer || ""))}</p>`,
		`<h6>${e(__("Facts Sent"))}</h6>`,
		rows_html(stored_rows(JSON.stringify(then.facts_sent || {}))),
		readings_table_html(then.readings || []),
	].join("");
}

// The setup the question was asked with, as the canonical form keeps it: the version of the operator's text and its SHA-256,
// the mode, and the blocks that were sent. The text itself stays in the settings of the company.
function setup_html(frm) {
	let setup = null;
	try {
		setup = JSON.parse(frm.doc.canonical_json || "null").model_call.question.setup || null;
	} catch (error) {
		return "";
	}
	if (!setup) {
		return "";
	}
	const mode = setup.mode === "replace" ? __("Replace the built-in guidance") : __("Add to the built-in guidance");
	const blocks = (setup.blocks || []).map((name) => `<code>${e(name)}</code>`).join(", ");
	return (
		`<h6>${e(__("Model Setup"))}</h6>` +
		`<p>${e(__("Version {0}", [setup.text_version]))} · ${e(mode)}<br>` +
		`${e(__("Own Instructions"))}: <code>${e(setup.text_sha256 || "")}</code><br>` +
		`${e(__("Context"))}: ${blocks || e(__("None"))}</p>`
	);
}

// The model step: the question by its title, with its key and version for whoever writes rules, the model and
// whether its answer was valid; what was sent to the model, by the labels of its facts, folded, since it is the
// instruction and the data the model read and long.
function model_step_html(frm, view) {
	if (!frm.doc.prompt_template) {
		return "";
	}
	const step = (view && view.model_step) || { title: frm.doc.prompt_template, facts: {} };
	const rows = stored_rows(frm.doc.facts_sent).map((row) => ({ ...row, label: step.facts[row.label] || row.label }));
	const key_html = `<span class="text-muted small">${e(frm.doc.prompt_template)} v${e(frm.doc.template_version || "")}</span>`;
	return [
		`<p><strong>${e(step.title)}</strong> ${key_html}<br>${e(frm.doc.model || "")}: ${e(__(frm.doc.model_answer || ""))}</p>`,
		`<details><summary>${e(__("What was sent to the model"))}</summary>${rows_html(rows)}</details>`,
		setup_html(frm),
		readings_html(frm),
		`<h6>${e(__("Raw Answer"))}</h6>`,
		`<pre>${e(frm.doc.raw_answer || "")}</pre>`,
		follow_up_html(frm),
	].join("");
}

function confirm_html(view) {
	const question_html = `<p>${e(__("Execute the proposed action?"))}</p>`;
	if (!view || !view.proposal.voucher) {
		return question_html;
	}
	return `<p>${e(view.headline[1])}</p>${voucher_html(view.proposal)}${question_html}`;
}

function checks_list_html(items) {
	return `<ul>${items.map((item) => `<li><strong>${e(item.title)}</strong>: ${e(item.text)}</li>`).join("")}</ul>`;
}

// Confirm: the proposed voucher, the checks that refuse it (then nothing can be confirmed), the checks the person
// confirms it despite, and each remedy a failed check offers as a check box, off by default, with its own fields.
function confirm_dialog(frm) {
	frappe.call({ method: DECISIONS + ".confirmation", args: { decision: frm.doc.name } }).then(({ message }) => {
		const fields = [{ fieldname: "proposal", fieldtype: "HTML", options: confirm_html(frm.automatisierungsbote_view) }];
		if (message.refused.length) {
			const intro_html = e(__("Checks that protect the books do not pass, so the proposal cannot be confirmed:"));
			fields.push({
				fieldname: "refused",
				fieldtype: "HTML",
				options: `<div class="alert alert-danger" role="alert">${intro_html}${checks_list_html(message.refused)}</div>`,
			});
		}
		if (message.despite.length) {
			const intro_html = e(__("These checks keep the voucher from being posted without a person. Confirming posts it despite them:"));
			fields.push({
				fieldname: "despite",
				fieldtype: "HTML",
				options: `<div class="alert alert-warning" role="alert">${intro_html}${checks_list_html(message.despite)}</div>`,
			});
		}
		const remedies = message.refused.length ? [] : message.remedies;
		remedies.forEach((remedy, index) => {
			const key = `remedy_${index}`;
			fields.push({
				fieldname: key,
				fieldtype: "Check",
				label: e(remedy.label),
				description: e(remedy.disabled || remedy.description || ""),
				read_only: remedy.disabled ? 1 : 0,
				default: 0,
			});
			for (const field of remedy.fields || []) {
				fields.push({
					...field,
					label: e(field.label || ""),
					fieldname: `${key}_${field.fieldname}`,
					depends_on: `eval:doc.${key}`,
					mandatory_depends_on: `eval:doc.${key}`,
				});
			}
		});
		const dialog = new frappe.ui.Dialog({
			title: __("Confirm"),
			fields,
			primary_action_label: __("Confirm"),
			primary_action(values) {
				if (message.refused.length) {
					return;
				}
				const chosen = {};
				remedies.forEach((remedy, index) => {
					const key = `remedy_${index}`;
					if (values[key] && !remedy.disabled) {
						chosen[remedy.check] = Object.fromEntries(
							(remedy.fields || []).map((field) => [field.fieldname, values[`${key}_${field.fieldname}`]])
						);
					}
				});
				dialog.hide();
				call(frm, "confirm", Object.keys(chosen).length ? { remedies: JSON.stringify(chosen) } : {});
			},
		});
		if (message.refused.length) {
			dialog.get_primary_btn().prop("disabled", true);
		}
		dialog.show();
	});
}

function parameter_html(item) {
	const help_html = item.text ? ": " + e(item.text) : "";
	return `<strong>${e(item.label)}</strong> (<code>${e(item.name)}</code>)${help_html}`;
}

function parameters_html(view) {
	const intro_html = e(__("The parameters of the action that replace those of the rule, as a JSON object."));
	if (!view || !view.parameters.length) {
		return intro_html;
	}
	const items_html = view.parameters.map((item) => `<li>${parameter_html(item)}</li>`).join("");
	return `${intro_html}<br>${e(__("The action takes:"))}<ul>${items_html}</ul>`;
}

// Change asks for the own values as JSON only when the parameters of the rule do not read as controls, and says why.
function change_as_json(frm, problem) {
	const why_html = `<p class="text-warning">${e(
		problem || __("The action of this rule declares no values that can be shown as fields.")
	)}</p>`;
	frappe.prompt(
		[
			{
				fieldname: "values",
				fieldtype: "Code",
				options: "JSON",
				label: __("Own Values"),
				description: why_html + parameters_html(frm.automatisierungsbote_view),
				reqd: 1,
			},
		],
		({ values }) => call(frm, "change", { values }),
		__("Change"),
		__("Execute")
	);
}

function own_value_field(parameter, value) {
	const help = [parameter.help];
	if (parameter.type === "number") {
		help.push(__("An exact number such as 100.50, without thousands separators."));
	}
	if (parameter.type === "lines") {
		help.push(__("One per line."));
	}
	const explained = parameter.placeholder_help || [];
	if (parameter.placeholders.length && !explained.length) {
		help.push(__("Placeholders: {0}", [parameter.placeholders.join(", ")]));
	}
	const placeholders_html = explained.length
		? `<br>${e(__("Each of these is replaced by its value:"))}<ul>${explained
				.map((item) => `<li><code>${e(item.name)}</code>: ${e(item.label)}</li>`)
				.join("")}</ul>`
		: "";
	const field = {
		fieldname: parameter.key,
		label: e(parameter.label),
		description: e(help.filter(Boolean).join(" ")) + placeholders_html,
		default: value,
	};
	if (parameter.type === "check") {
		return { ...field, fieldtype: "Check", default: value ? 1 : 0 };
	}
	// A link offers only the documents the filters of its parameter allow for the company of the decision; when the
	// person may not read them, it says so with the roles that may and keeps the rule's value.
	if (parameter.unreadable) {
		return {
			fieldtype: "HTML",
			fieldname: parameter.key,
			options: `<div class="form-group"><label class="control-label">${e(
				parameter.label
			)}</label><div class="alert alert-warning" role="alert">${e(parameter.unreadable)}</div></div>`,
		};
	}
	if (parameter.type === "link") {
		return {
			...field,
			fieldtype: "Link",
			options: parameter.document_type,
			get_query: () => ({ filters: parameter.filters }),
		};
	}
	if (parameter.type === "links") {
		return {
			...field,
			fieldtype: "MultiSelectList",
			get_data: (text) => frappe.db.get_link_options(parameter.document_type, text, parameter.filters),
		};
	}
	return { ...field, fieldtype: parameter.type === "number" ? "Data" : "Small Text" };
}

function same_value(parameter, before, after) {
	if (parameter.type === "check") {
		return Boolean(before) === Boolean(after);
	}
	return String(before == null ? "" : before).trim() === String(after == null ? "" : after).trim();
}

// The own values in a control for each parameter the action declares, filled with what the rule gives; only the
// values a person changes replace those of the rule, and they are what the decision records.
function change(frm) {
	frappe.db
		.get_value("Automation Rule", frm.doc.rule, ["action", "parameters"])
		.then(({ message }) => {
			const rule = message || {};
			return frappe
				.call(RULES + ".parameter_form", {
					action: rule.action || null,
					parameters: rule.parameters || null,
					company: frm.doc.company || null,
				})
				.then(({ message: form }) => {
					if (form.values === null || (!form.parameters.length && !form.other)) {
						change_as_json(frm, form.problem);
						return;
					}
					// What only the rule may set, such as where something is sent, the server refuses; it is not offered.
					form.parameters = form.parameters.filter((parameter) => !parameter.rule_only);
					if (!form.parameters.length) {
						frappe.msgprint(__("Only the rule sets the values of this action. Release a new version of the rule to change them."));
						return;
					}
					change_in_controls(frm, rule, form);
				});
		});
}

// The keys the rule holds beyond what the action declares, which only JSON can show; empty when there are none.
function other_keys(form) {
	try {
		return Object.keys(JSON.parse(form.other || "{}"));
	} catch (error) {
		return [];
	}
}

// Below a text with placeholders, the text the voucher would get with what is typed, as the server builds it.
function show_text_preview(frm, dialog, parameter) {
	const area = dialog.fields_dict[`preview_${parameter.key}`];
	if (!area) {
		return;
	}
	const text = dialog.get_value(parameter.key) || "";
	frappe
		.call({
			method: DECISIONS + ".change_preview",
			args: { decision: frm.doc.name, values: JSON.stringify(text ? { [parameter.key]: text } : {}) },
			quiet: true,
		})
		.then(({ message }) => {
			const said_html = message.remark
				? `<strong>${e(__("The voucher gets this text:"))}</strong> ${e(message.remark)}`
				: `<span class="text-danger">${e(message.problem)}</span>`;
			area.$wrapper.html(`<p class="text-muted">${said_html}</p>`);
		});
}

function change_in_controls(frm, rule, form) {
	const kept = other_keys(form);
	const previewed = form.parameters.filter((parameter) => parameter.placeholders.length && !parameter.unreadable);
	const dialog = new frappe.ui.Dialog({
		title: __("Change"),
		size: "large",
		fields: [
			{
				fieldtype: "HTML",
				fieldname: "problems",
				options: `<p class="text-muted">${e(
					__("The values of the rule are filled in. Only what you change replaces them for this document.")
				)}</p>`,
			},
			...form.parameters.flatMap((parameter) => {
				const field = own_value_field(parameter, form.values[parameter.key]);
				return previewed.includes(parameter)
					? [field, { fieldtype: "HTML", fieldname: `preview_${parameter.key}` }]
					: [field];
			}),
			...(kept.length
				? [
						{ fieldtype: "Section Break", label: __("Other Values") },
						{
							fieldtype: "HTML",
							options: `<p class="text-muted">${e(
								__(
									"The rule also holds values the action does not offer as fields: {0}. They can only be shown as JSON; leave them as they are unless you know what they do.",
									[kept.join(", ")]
								)
							)}</p>`,
						},
						{ fieldtype: "Code", fieldname: "other", label: __("Other Values"), options: "JSON" },
				  ]
				: []),
		],
		primary_action_label: __("Execute"),
		primary_action() {
			const values = dialog.get_values(true) || {};
			const changed = {};
			for (const parameter of form.parameters) {
				if (!parameter.unreadable && !same_value(parameter, form.values[parameter.key], values[parameter.key])) {
					changed[parameter.key] = values[parameter.key] ?? "";
				}
			}
			if (!Object.keys(changed).length && !(values.other || "").trim()) {
				frappe.msgprint(__("Change at least one value; the others stay as the rule gives them."));
				return;
			}
			frappe
				.call({
					method: RULES + ".parameters_from_form",
					args: {
						action: rule.action,
						values: JSON.stringify(changed),
						other: values.other || "",
						company: frm.doc.company || null,
					},
					freeze: true,
				})
				.then(({ message }) => {
					if (message.problems.length) {
						const items_html = message.problems.map((problem) => `<li>${e(problem)}</li>`).join("");
						dialog.fields_dict.problems.$wrapper.html(
							`<div class="alert alert-danger" role="alert"><ul>${items_html}</ul></div>`
						);
						return;
					}
					if (!message.parameters) {
						frappe.msgprint(__("Change at least one value; the others stay as the rule gives them."));
						return;
					}
					dialog.hide();
					call(frm, "change", { values: message.parameters });
				});
		},
	});
	dialog.show();
	for (const parameter of previewed) {
		show_text_preview(frm, dialog, parameter);
		const field = dialog.fields_dict[parameter.key];
		field.$input &&
			field.$input.on(
				"input",
				frappe.utils.debounce(() => show_text_preview(frm, dialog, parameter), 400)
			);
	}
}

function call(frm, method, args) {
	return frappe.call({ method: DECISIONS + "." + method, args: { decision: frm.doc.name, ...args } }).then(() => frm.reload_doc());
}

function ask(frm, method, title) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		({ reason }) => call(frm, method, { reason }),
		title,
		__("Confirm")
	);
}

// After a new evaluation was scheduled, asks a bounded number of times whether its decision exists; once it does, the
// form reloads, so that it reads as superseded with the link under What happened, and offers to open the new one.
// Without it in time, the form says that a reload shows it under What happened.
function offer_later(frm, tries) {
	const name = frm.doc.name;
	frappe.call({ method: DECISIONS + ".later_decision", args: { decision: name }, type: "GET", quiet: true, silent: true }).then(({ message }) => {
		if (frm.doc.name !== name) {
			return;
		}
		if (message) {
			frm.reload_doc();
			frappe.msgprint({
				title: __("Evaluate Again"),
				indicator: "green",
				message: e(__("The document has been evaluated again; the new decision supersedes this one.")),
				primary_action: {
					label: __("Open the New Decision"),
					action: () => frappe.set_route("Form", "Automation Decision", message),
				},
			});
		} else if (tries > 1) {
			setTimeout(() => offer_later(frm, tries - 1), LATER_WAIT);
		} else {
			frappe.show_alert({ message: __("The new decision is not there yet; reload the form to find it under What happened."), indicator: "orange" });
		}
	});
}

// A new draft rule of the decision's company from what the server prefills; nothing is saved until the person saves.
function new_rule(frm) {
	frappe.call({ method: DECISIONS + ".rule_draft", args: { decision: frm.doc.name } }).then(({ message }) => {
		frappe.model.with_doctype("Automation Rule", () => {
			const rule = frappe.model.get_new_doc("Automation Rule");
			Object.assign(rule, message.fields);
			for (const condition of message.conditions) {
				Object.assign(frappe.model.add_child(rule, "Automation Rule Condition", "conditions"), condition);
			}
			frappe.automatisierungsbote_rule_notes = { [rule.name]: message.notes };
			frappe.set_route("Form", "Automation Rule", rule.name);
		});
	});
}

function show(frm) {
	const name = frm.doc.name;
	frm.automatisierungsbote_view = null;
	const shown = (message) => {
		if (frm.doc.name !== name) {
			return;
		}
		if (message && message.rule_from_decision && frm.automatisierungsbote_rule_button) {
			// The form offers it at once where the decision's own fields tell; otherwise the server says so.
			if (!["None", "Candidate"].includes(frm.doc.outcome) && !frm.doc.compared_document) {
				frm.add_custom_button(__("Create Rule from This Decision"), () => new_rule(frm));
			}
		}
		if (message) {
			frm.automatisierungsbote_view = message;
			add_style();
			frm.dashboard.add_section(presentation_html(frm, message));
			frm.page.set_indicator(message.status.label, message.status.color);
			if (message.document.link.label) {
				frm.page.set_title(message.document.link.label);
			}
			add_review_buttons(frm, message);
		}
		const asked_html = model_step_html(frm, message);
		if (asked_html) {
			frm.dashboard.add_section(asked_html, __("Model Step"));
		}
		frm.dashboard.show();
	};
	frappe
		.call({ method: DECISIONS + ".presentation", args: { decision: name } })
		.then(({ message }) => shown(message), () => shown(null));
}

// Confirm, Change and Reject only while the server says the decision waits for a person: not executed, not handled,
// not superseded, and its document still waiting, as the review queue and the workbench count it.
function add_review_buttons(frm, view) {
	if (!view.waiting || !frappe.user.has_role(["Automatisierungsbote Reviewer", "Automatisierungsbote Manager"])) {
		return;
	}
	if (frm.doc.outcome === "Proposal" && frm.doc.preview && frm.doc.rule) {
		frm.add_custom_button(__("Confirm"), () => confirm_dialog(frm));
		frm.add_custom_button(__("Change"), () => change(frm));
	}
	frm.add_custom_button(__("Reject"), () => ask(frm, "reject", __("Reject")));
}

// A mail that was handed over and whose end is not known: a person who asked the recipient says whether it arrived.
// Neither button sends; a released mail goes out once more when the proposal is confirmed.
function offer_settling(frm) {
	const name = frm.doc.name;
	if (frm.doc.executed || !(frm.doc.preview || "").includes('"delivery.send_mail"')) {
		return;
	}
	frappe.call({ method: DELIVERIES + ".unsettled", args: { decision: name }, type: "GET", quiet: true, silent: true }).then(({ message }) => {
		if (!message || frm.doc.name !== name) {
			return;
		}
		frm.dashboard.add_comment(
			e(__("The mail with {0} was handed over on {1}, and it is not known whether it arrived. Check at the recipient.", [message.source, message.since])),
			"orange",
			true
		);
		const settle = (arrived, title, description) =>
			frappe.prompt(
				[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1, description }],
				({ reason }) =>
					frappe
						.call({ method: DELIVERIES + ".settle", args: { decision: name, arrived, reason } })
						.then(() => frm.reload_doc()),
				title,
				__("Confirm")
			);
		frm.add_custom_button(__("It Arrived"), () => settle(1, __("It Arrived"), __("The mail is kept as sent and is never sent again.")), __("Mail"));
		frm.add_custom_button(__("It Did Not Arrive"), () => settle(0, __("It Did Not Arrive"), __("Confirming the proposal then sends the mail once more. If it did arrive after all, the recipient has the document twice.")), __("Mail"));
	});
}

frappe.ui.form.on("Automation Decision", {
	refresh(frm) {
		frm.disable_save();
		show(frm);
		frm.add_custom_button(__("Verify"), () =>
			frappe.call(DECISIONS + ".verify", { decision: frm.doc.name }).then(({ message }) => {
				const items_html = message.problems.map((problem) => `<li>${e(problem.text)}</li>`).join("");
				frappe.msgprint({
					title: __("Verify"),
					indicator: message.valid ? "green" : "red",
					message: message.valid
						? e(__("The decision is as it was made: its digest and its fields match its canonical form."))
						: `<ul>${items_html}</ul>`,
				});
			})
		);
		if (!frappe.user.has_role(["Automatisierungsbote Reviewer", "Automatisierungsbote Manager"])) {
			return;
		}
		offer_settling(frm);
		if (frm.doc.executed && frm.doc.result_document && !frm.doc.undone_at) {
			frm.add_custom_button(__("Undo"), () => ask(frm, "undo", __("Undo")));
		}
		if (!frm.doc.executed || frm.doc.undone_at) {
			frm.add_custom_button(__("Evaluate Again"), () =>
				frappe.confirm(__("Evaluate the document again with the rules released now?"), () =>
					frappe
						.call({
							method: "automatisierungsbote.engine.reevaluate",
							args: { subject_type: frm.doc.subject_type, subject: frm.doc.subject },
						})
						.then(() => {
							frappe.show_alert(__("The document will be evaluated again shortly."));
							setTimeout(() => offer_later(frm, LATER_TRIES), LATER_WAIT);
						})
				)
			);
		}
		if (["None", "Candidate"].includes(frm.doc.outcome) || frm.doc.compared_document) {
			frm.add_custom_button(__("Create Rule from This Decision"), () => new_rule(frm));
		}
		frm.automatisierungsbote_rule_button = true;
	},
});
