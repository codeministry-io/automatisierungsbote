// The form of a rule. The fields Trigger, Action and Prompt Template offer what the packs declare, by title, and a
// condition shows the label of its fact and of a value the fact offers. A condition is best added and changed in a
// dialog whose value control follows the fact: a choice for a fact with a closed set of values, a link for a fact
// that names a document, a date or a number for those types, and no value for a test of presence; for a fact whose
// values the rows show, "Choose from the Rows" lists those of the company's latest rows in full, and the server writes
// the chosen values into the value. The state and mode change only by the buttons, each asking for a reason. The
// model step can be chosen only while the settings of the company allow model steps; choosing a template sets its version. The parameters show as a table of what the
// action declares, a document a link names by its title, and the added checks by title, each edited in a dialog: a
// link is chosen from the documents its filters allow for the company of the rule, and links from a list of them.
// The code and text editors stay reachable.
// The server reads and writes the values, and applying a dialog only sets the field, which saving the rule validates
// as always.
const RULES = "automatisierungsbote.rules";
const html = (text) => frappe.utils.escape_html(text == null ? "" : String(text));
const STATE_COLOURS = { Draft: "red", Released: "green", Suspended: "orange", Retired: "gray" };

const MODEL_STEP = ["prompt_template", "template_version", "answer_as"];

// A rule whose parameters say "cross_check": true asks its model about the proposal of the deterministic rules.
function cross_check_note(frm) {
	let declared = false;
	try {
		declared = Boolean(frm.doc.prompt_template) && JSON.parse(frm.doc.parameters || "{}").cross_check === true;
	} catch (error) {
		declared = false;
	}
	return declared
		? __("This rule is a cross-check: it is asked when the deterministic rules only propose, and confirms the proposal when its answer books the same.")
		: "";
}

function show_model_step(frm) {
	const options = frm.rule_options;
	if (!options) {
		return;
	}
	const draft = frm.doc.docstatus === 0;
	const allowed = options.model_steps || Boolean(frm.doc.prompt_template);
	for (const field of MODEL_STEP) {
		frm.toggle_enable(field, draft && allowed && field !== "template_version");
	}
	frm.set_df_property(
		"model_step_section",
		"description",
		options.model_steps ? cross_check_note(frm) : __("The settings of the company do not allow model steps.")
	);
	const template = options.templates.find((item) => item.value === frm.doc.prompt_template);
	frm.set_df_property(
		"template_version",
		"description",
		template ? __("The pack declares version {0} of this template.", [template.version]) : ""
	);
}

// A key of the registry by its title, with the key beside it for whoever writes rules; the key alone where it has no
// other title.
function key_html(value, label) {
	if (!value || !label || label === value) {
		return html(value || "");
	}
	return `${html(label)} <span class="text-muted small">${html(value)}</span>`;
}

// An Autocomplete reads its options once, when its input is made, which is before the options arrive; so they go
// to its control as well, which then shows the label of the value and offers the list on focus. A field that cannot
// be edited, as on a released rule, shows its value through the formatter the desk takes from the field of the
// DocType itself, not from the copy of the form, so that one gets the labels too.
function offer(frm, fieldname, options) {
	frm.set_df_property(fieldname, "options", options);
	const labels = Object.fromEntries(options.map((item) => [item.value, item.label]));
	const formatter = (value) => key_html(value, labels[value]);
	const df = frm.get_docfield(fieldname);
	if (df) {
		df.formatter = formatter;
	}
	const own = (frappe.meta.docfield_map["Automation Rule"] || {})[fieldname];
	if (own) {
		own.formatter = formatter;
	}
	const control = frm.get_field(fieldname);
	if (control && control.set_data) {
		control.set_data(options.map((item) => ({ ...item })));
	}
	frm.refresh_field(fieldname);
}

// What the chosen action produces, below the field, on a draft as on a released rule.
function describe_action(frm) {
	const action = ((frm.rule_options && frm.rule_options.actions) || []).find((item) => item.value === frm.doc.action);
	const what = action && action.description ? action.description : "";
	frm.set_df_property(
		"action",
		"description",
		what || __("What the rule does when its conditions hold; the list shows what each action produces.")
	);
}

// The value of a condition as the table shows it: the label of each value the fact offers (yes and no as words), the
// text otherwise; several values on one line, as a row of the table has the height of one.
function value_text(frm, row, value) {
	const fact = fact_of(frm, row && row.fact);
	const choices = fact && (fact.choices || (fact.type === "boolean" ? BOOLEAN_CHOICES() : null));
	if (!value || !choices) {
		return value == null ? "" : html(value);
	}
	const labels = Object.fromEntries(choices.map((choice) => [choice.value.toLowerCase(), choice.label]));
	return String(value)
		.split("\n")
		.map((line) => html(labels[line.trim().toLowerCase()] || line))
		.join(", ");
}

function fact_of(frm, key) {
	return ((frm.rule_options && frm.rule_options.facts) || []).find((fact) => fact.value === key);
}

function load_options(frm) {
	return frappe
		.call(`${RULES}.rule_options`, {
			trigger: frm.doc.rule_trigger || null,
			action: frm.doc.action || null,
			company: frm.doc.company || null,
			template: frm.doc.prompt_template || null,
			answer_as: frm.doc.answer_as || null,
		})
		.then(({ message }) => {
			frm.rule_options = message;
			offer(frm, "rule_trigger", message.triggers);
			offer(frm, "action", message.actions);
			offer(frm, "prompt_template", message.templates);
			describe_action(frm);
			if (frm.is_new() && !frm.doc.rule_trigger && message.triggers.length === 1) {
				frm.set_value("rule_trigger", message.triggers[0].value);
			}
			show_model_step(frm);
			show_checks(frm);
			const labels = Object.fromEntries(message.facts.map((fact) => [fact.value, fact.label]));
			frm.fields_dict.conditions.grid.update_docfield_property("fact", "options", message.facts);
			const docfields = frappe.meta.docfield_map["Automation Rule Condition"] || {};
			if (docfields.fact) {
				docfields.fact.formatter = (value) => (value && labels[value] ? html(labels[value]) : html(value));
			}
			if (docfields.value) {
				docfields.value.formatter = (value, df, options, row) => value_text(frm, row, value);
			}
			frm.refresh_field("conditions");
		});
}

// ---- conditions ----

const BOOLEAN_CHOICES = () => [
	{ value: "yes", label: __("Yes") },
	{ value: "no", label: __("No") },
];

// The control of one value of a condition, after the fact and how many values the comparison takes.
function value_df(fact, shape, operator, label, value) {
	const df = { fieldname: "value", label, default: value };
	if (fact.choices) {
		if (shape === "lines") {
			const chosen = String(value || "")
				.split("\n")
				.map((line) => line.trim().toLowerCase());
			return {
				...df,
				fieldtype: "MultiCheck",
				columns: 2,
				options: fact.choices.map((choice) => ({
					label: html(choice.label),
					value: choice.value,
					checked: chosen.includes(choice.value.toLowerCase()),
				})),
			};
		}
		return { ...df, fieldtype: "Select", options: [{ value: "", label: "" }, ...fact.choices] };
	}
	if (shape === "lines") {
		return {
			...df,
			fieldtype: "Small Text",
			description: html(fact.document_type ? __("One name per line, as the document is named.") : __("One per line.")),
		};
	}
	if (fact.document_type) {
		return { ...df, fieldtype: "Link", options: fact.document_type };
	}
	switch (fact.type) {
		case "number":
			return {
				...df,
				fieldtype: "Data",
				description: html(__("An exact number such as 12.50 or -3,5, without thousands separators.")),
			};
		case "date":
			return { ...df, fieldtype: "Date" };
		case "boolean":
			return { ...df, fieldtype: "Select", options: [{ value: "", label: "" }, ...BOOLEAN_CHOICES()] };
		default:
			if (operator === "matches pattern") {
				return {
					...df,
					fieldtype: "Data",
					description: html(
						__(
							"A pattern of the safe subset, without regard to case, such as fee|charge or ^RE-\\d+$: . for any character, \\d for a digit, [a-z] for a class, * + and ? for repeats, | between alternatives, ^ and $ for the start and the end."
						)
					),
				};
			}
			return { ...df, fieldtype: "Data" };
	}
}

function control_value(control) {
	if (!control) {
		return "";
	}
	const value = control.get_value();
	if (Array.isArray(value)) {
		return value.join("\n");
	}
	return value == null ? "" : String(value).trim();
}

function edit_condition(frm, row) {
	const options = frm.rule_options;
	if (!options || !options.facts.length) {
		frappe.msgprint(__("Choose the trigger first; the conditions test the facts it declares."));
		return;
	}
	const groups = (frm.doc.conditions || []).map((item) => item.condition_group || 1);
	const facts = [...options.facts].sort((a, b) => a.label.localeCompare(b.label));
	const controls = {};
	const dialog = new frappe.ui.Dialog({
		title: row ? __("Edit Condition") : __("Add Condition"),
		fields: [
			{
				fieldtype: "Int",
				fieldname: "condition_group",
				label: __("Condition Group"),
				default: row ? row.condition_group : groups.length ? Math.max(...groups) : 1,
				reqd: 1,
				description: html(__("The rows of a group must all hold; one of the groups must hold.")),
			},
			{
				fieldtype: "Select",
				fieldname: "fact",
				label: __("Fact"),
				options: [{ value: "", label: "" }, ...facts],
				default: row ? row.fact : "",
				reqd: 1,
				onchange: () => show_operators(),
			},
			{
				fieldtype: "Select",
				fieldname: "operator",
				label: __("Comparison"),
				reqd: 1,
				onchange: () => show_values(),
			},
			{ fieldtype: "HTML", fieldname: "values" },
		],
		primary_action_label: __("Apply"),
		primary_action(values) {
			const shape = options.shapes[values.operator] || "one";
			const value = shape === "none" ? "" : control_value(controls.value);
			const second = shape === "range" ? control_value(controls.second_value) : "";
			if ((shape !== "none" && !value) || (shape === "range" && !second)) {
				frappe.msgprint(__("Enter the value the comparison takes."));
				return;
			}
			const fields = {
				condition_group: values.condition_group,
				fact: values.fact,
				operator: values.operator,
				value,
				second_value: second,
			};
			if (row) {
				for (const [fieldname, value_of_field] of Object.entries(fields)) {
					frappe.model.set_value(row.doctype, row.name, fieldname, value_of_field);
				}
			} else {
				frm.add_child("conditions", fields);
			}
			frm.refresh_field("conditions");
			dialog.hide();
		},
	});
	const show_operators = () => {
		const fact = fact_of(frm, dialog.get_value("fact"));
		const offered = fact ? fact.operators || options.operators[fact.type] || [] : [];
		// A stored condition keeps a comparison the form no longer offers for its fact, so that it shows unchanged.
		const kept = row && fact && fact.value === row.fact && row.operator && !offered.includes(row.operator);
		const allowed = kept ? [...offered, row.operator] : offered;
		const field = dialog.get_field("operator");
		field.df.options = allowed.map((option) => ({ value: option, label: __(option) }));
		field.refresh();
		const current = row && fact && fact.value === row.fact ? row.operator : allowed[0] || "";
		dialog.set_value("operator", allowed.includes(current) ? current : allowed[0] || "");
		show_values();
	};
	const show_values = () => {
		const area = dialog.get_field("values").$wrapper.empty();
		delete controls.value;
		delete controls.second_value;
		const fact = fact_of(frm, dialog.get_value("fact"));
		const operator = dialog.get_value("operator");
		if (!fact || !operator) {
			return;
		}
		const shape = options.shapes[operator] || "one";
		if (shape === "none") {
			area.html(`<p class="text-muted">${html(__("This comparison takes no value."))}</p>`);
			return;
		}
		const same = row && row.fact === fact.value && row.operator === operator;
		const first = shape === "range" ? __("Lowest Value") : shape === "lines" ? __("Values") : __("Value");
		const make = (fieldname, label, value) => {
			const df = { ...value_df(fact, shape, operator, label, value), fieldname };
			const control = frappe.ui.form.make_control({ df, parent: area, render_input: true });
			control.refresh();
			if (value && df.fieldtype !== "MultiCheck") {
				control.set_value(value);
			}
			controls[fieldname] = control;
		};
		make("value", first, same ? row.value : "");
		if (shape === "range") {
			make("second_value", __("Highest Value"), same ? row.second_value : "");
		}
		if (fact.observed && (shape === "one" || shape === "lines")) {
			$(`<button type="button" class="btn btn-xs btn-default">${html(__("Choose from the Rows"))}</button>`)
				.on("click", () => choose_from_rows(frm, fact, operator, shape, controls.value))
				.appendTo($('<div class="form-group"></div>').appendTo(area));
		}
	};
	dialog.show();
	show_operators();
}

// What a line of the list says besides the value: the number of rows, the kinds of row and the date of the latest,
// or that only the condition holds the value.
function observed_details(item) {
	if (!item.seen) {
		return __("in the condition, not seen in the rows");
	}
	return [
		item.rows === 1 ? __("1 row") : __("{0} rows", [item.rows]),
		item.kinds.join(", "),
		item.latest ? __("latest {0}", [frappe.datetime.str_to_user(item.latest)]) : "",
	]
		.filter(Boolean)
		.join(" · ");
}

function observed_intro(frm, fact, answer) {
	const parts = [];
	if (answer.values.some((item) => item.seen)) {
		parts.push(
			__("The values of {0} on the latest {1} rows of {2}, the most frequent first.", [
				fact.label,
				answer.rows,
				frm.doc.company,
			])
		);
	} else {
		parts.push(__("No row of {0} shows a value of {1} yet; type the value instead.", [frm.doc.company, fact.label]));
	}
	if (answer.limited) {
		parts.push(__("Only the most frequent values are listed; type a rarer one by hand."));
	}
	return parts.join(" ");
}

// The values the rows show, with a search over what the list shows: boxes to tick for is one of, one choice
// otherwise. The browser sends back the values that are ticked, and the server answers with the value to write.
function choose_from_rows(frm, fact, operator, shape, control) {
	if (!frm.doc.company) {
		frappe.msgprint(__("Choose the company first; the values come from its rows."));
		return;
	}
	const args = { trigger: frm.doc.rule_trigger, fact: fact.value, company: frm.doc.company, operator };
	const current = control_value(control);
	frappe.call(`${RULES}.observed_values`, { ...args, value: current || null }).then(({ message }) => {
		const items = message.values;
		const dialog = new frappe.ui.Dialog({
			title: __("Choose from the Rows"),
			size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "list" }],
			primary_action_label: __("Apply"),
			primary_action() {
				const chosen = area
					.find("input[data-index]:checked")
					.map((index, input) => items[Number($(input).attr("data-index"))].value)
					.get();
				if (!chosen.length) {
					frappe.msgprint(__("Tick a value, or close the list and type the value."));
					return;
				}
				frappe
					.call({
						method: `${RULES}.apply_observed`,
						args: { ...args, value: current || null, values: JSON.stringify(chosen) },
						freeze: true,
					})
					.then(({ message: applied }) => {
						control.set_value(applied.value || "");
						dialog.hide();
					});
			},
		});
		const area = dialog.get_field("list").$wrapper.empty();
		$('<p class="text-muted"></p>').text(observed_intro(frm, fact, message)).appendTo(area);
		const search = $('<input type="search" class="form-control input-sm">')
			.attr("placeholder", __("Search"))
			.appendTo($('<div class="form-group"></div>').appendTo(area));
		const list = $('<div style="max-height: 55vh; overflow-y: auto"></div>').appendTo(area);
		const group = `observed-${frappe.utils.get_random(8)}`;
		items.forEach((item, index) => {
			const input = $(`<input type="${shape === "lines" ? "checkbox" : "radio"}">`)
				.attr({ name: group, "data-index": String(index) })
				.prop("checked", item.chosen);
			const text = $("<span></span>").append($("<strong></strong>").text(item.value));
			if (item.name) {
				text.append(document.createTextNode(` · ${item.name}`));
			}
			text.append($('<div class="text-muted small"></div>').text(observed_details(item)));
			$('<div class="checkbox"></div>')
				.attr("data-search", [item.value, item.name].join(" ").toLowerCase())
				.append($("<label></label>").append(input, " ", text))
				.appendTo(list);
		});
		search.on("input", () => {
			const wanted = String(search.val() || "").trim().toLowerCase();
			list.children().each((index, entry) => {
				$(entry).toggle(!wanted || String($(entry).attr("data-search")).includes(wanted));
			});
		});
		dialog.show();
	});
}

function selected_condition(frm) {
	const selected = frm.fields_dict.conditions.grid.get_selected_children();
	if (selected.length !== 1) {
		frappe.msgprint(__("Tick the box of the one condition to edit."));
		return null;
	}
	return selected[0];
}

function show_condition_buttons(frm) {
	const grid = frm.fields_dict.conditions.grid;
	grid.clear_custom_buttons();
	if (frm.doc.docstatus !== 0 || !frm.has_perm("write")) {
		return;
	}
	grid.add_custom_button(__("Edit Condition"), () => {
		const row = selected_condition(frm);
		if (row) {
			edit_condition(frm, row);
		}
	});
	grid.add_custom_button(__("Add Condition"), () => edit_condition(frm, null));
}

// ---- added checks ----

function show_checks(frm) {
	const field = frm.fields_dict.checks;
	const options = frm.rule_options;
	if (!field || !field.$wrapper || !options) {
		return;
	}
	let area = field.$wrapper.find(".automation-editor-area");
	if (!area.length) {
		area = $('<div class="automation-editor-area"></div>');
		field.$wrapper.find(".control-input-wrapper").before(area);
	}
	const titles = Object.fromEntries(options.checks.map((check) => [check.value, check.label]));
	const added = (frm.doc.checks || "")
		.split("\n")
		.map((line) => line.trim())
		.filter(Boolean);
	const lines = [];
	if (frm.doc.action) {
		const running = options.checks.map((check) => html(check.label));
		lines.push(
			`<p class="text-muted" style="margin-bottom: var(--margin-xs);">${html(
				__("These checks of the action always run:")
			)}</p><ul>${running.map((title) => `<li>${title}</li>`).join("")}</ul>`
		);
	}
	lines.push(
		added.length
			? `<p style="margin-bottom: var(--margin-xs);">${html(__("This rule depends on:"))}</p><ul>${added
					.map((name) => `<li>${html(titles[name] || name)}</li>`)
					.join("")}</ul>`
			: `<p class="text-muted">${html(__("This rule depends on no particular check."))}</p>`
	);
	area.html(`${lines.join("")}<div class="automation-buttons" style="margin-bottom: var(--margin-sm);"></div>`);
	const buttons = area.find(".automation-buttons");
	const readable = added.every((name) => titles[name]) || !frm.doc.action;
	if (frm.doc.docstatus === 0 && frm.has_perm("write") && frm.doc.action) {
		$(`<button type="button" class="btn btn-xs btn-default">${html(__("Choose Checks"))}</button>`)
			.on("click", () => choose_checks(frm, added))
			.appendTo(buttons);
	}
	const raw = field.$wrapper.find(".control-input-wrapper");
	const shown = !readable || Boolean(field.automation_text_shown);
	raw.toggle(shown);
	if (readable) {
		$(
			`<button type="button" class="btn btn-xs btn-link" aria-expanded="${shown}">${html(
				shown ? __("Hide Text") : __("Show as Text")
			)}</button>`
		)
			.on("click", () => {
				field.automation_text_shown = !shown;
				show_checks(frm);
			})
			.appendTo(buttons);
	}
}

function choose_checks(frm, added) {
	const dialog = new frappe.ui.Dialog({
		title: __("Checks the Rule Depends On"),
		fields: [
			{
				fieldtype: "HTML",
				options: [
					__("Ticking a check adds no check: every check listed here runs for this action anyway."),
					__(
						"It is a safeguard. The rule can only be released, and only keeps working, as long as the ticked check exists for its action. Should a later version of the app drop that check, the rule stops instead of going on without it."
					),
					__(
						"Tick a check when the rule is only right because of it, for example the stop list for a rule that is to post on its own. Otherwise leave all boxes empty."
					),
				]
					.map((text) => `<p class="text-muted">${html(text)}</p>`)
					.join(""),
			},
			{
				fieldtype: "MultiCheck",
				fieldname: "checks",
				label: __("Checks"),
				columns: 1,
				options: frm.rule_options.checks.map((check) => ({
					label: html(check.label),
					value: check.value,
					checked: added.includes(check.value),
				})),
			},
		],
		primary_action_label: __("Apply"),
		primary_action(values) {
			frm.set_value("checks", (values.checks || []).join("\n"));
			dialog.hide();
		},
	});
	dialog.show();
}

function ask_for_reason(title, action) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		({ reason }) => action(reason),
		title,
		__("Confirm")
	);
}

function change_state(frm, change, title) {
	const run = (reason) =>
		frappe.call(`${RULES}.change_state`, { rule: frm.doc.name, change, reason }).then(() => frm.reload_doc());
	if (change === "discard") {
		frappe.confirm(__("Discard this draft? It is kept as a retired version."), () => run(""));
	} else {
		ask_for_reason(title, run);
	}
}

function change_mode(frm) {
	const action = ((frm.rule_options && frm.rule_options.actions) || []).find((item) => item.value === frm.doc.action);
	const fallback = Boolean(action && action.fallback);
	const posts_nothing = Boolean(action && action.posts === false);
	const modes = ["Off", "Shadow", "Proposal", "Automatic"].filter(
		(mode) => mode !== frm.doc.mode && !(fallback && mode === "Automatic")
	);
	frappe.prompt(
		[
			{
				fieldname: "mode",
				fieldtype: "Select",
				label: __("New Mode"),
				options: modes.map((mode) => ({ value: mode, label: __(mode) })),
				description: fallback
					? __("The action of this rule is a fallback, which is only ever proposed, so Automatic is not offered.")
					: posts_nothing
						? __("The action of this rule posts nothing, so it goes from Shadow to Automatic without the hit-rate gate.")
						: "",
				reqd: 1,
			},
			{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
		],
		({ mode, reason }) =>
			frappe
				.call(`${RULES}.change_mode`, { rule: frm.doc.name, mode, reason })
				.then(() => frm.reload_doc()),
		__("Change Mode"),
		__("Change Mode")
	);
}

// While documents whose decisions wait on this version are evaluated again after its latest change of mode, the form
// says how many are left; the server counts them from the decisions themselves.
function show_evaluated_again(frm) {
	if (frm.doc.docstatus !== 1 || frm.doc.state !== "Released") {
		return;
	}
	const name = frm.doc.name;
	frappe.call({ method: "automatisierungsbote.engine.evaluated_again", args: { rule: name }, type: "GET", quiet: true, silent: true }).then(({ message }) => {
		if (frm.doc.name !== name) {
			return;
		}
		if (!message) {
			frm.set_intro("");
			return;
		}
		const text =
			message === 1
				? __("1 document is being evaluated again in the new mode.")
				: __("{0} documents are being evaluated again in the new mode.", [message]);
		frm.set_intro(html(text), "blue");
	});
}

function show_gate(frm) {
	frappe.call(`${RULES}.gate`, { rule: frm.doc.name }).then(({ message }) => {
		const reasons = message.reasons.map((reason) => `<li>${frappe.utils.escape_html(reason.text)}</li>`).join("");
		frappe.msgprint({
			title: __("Hit-Rate Gate"),
			indicator: message.passed ? "green" : "orange",
			message: `<p>${frappe.utils.escape_html(message.summary)}</p>${reasons ? `<ul>${reasons}</ul>` : ""}`,
		});
	});
}

function show_parameters_later(frm) {
	clearTimeout(frm.automation_parameters_timer);
	frm.automation_parameters_timer = setTimeout(() => show_parameters(frm), 400);
}

function show_parameters(frm) {
	frappe
		.call(`${RULES}.parameter_form`, {
			action: frm.doc.action || null,
			parameters: frm.doc.parameters || null,
			company: frm.doc.company || null,
		})
		.then(({ message }) => render_parameters(frm, message));
}

function shown_value(parameter, value, text) {
	if (parameter.type === "check") {
		return html(value ? __("Yes") : __("No"));
	}
	if (value === "" || value == null || (Array.isArray(value) && !value.length)) {
		return `<span class="text-muted">${html(__("not set"))}</span>`;
	}
	if (text) {
		return html(text);
	}
	return html(value).replace(/\n/g, "<br>");
}

// The table of the parameters above the code editor of the field, with Edit Parameters on a draft.
function render_parameters(frm, form) {
	const field = frm.fields_dict.parameters;
	if (!field || !field.$wrapper) {
		return;
	}
	let area = field.$wrapper.find(".automation-editor-area");
	if (!area.length) {
		area = $('<div class="automation-editor-area"></div>');
		field.$wrapper.find(".control-input-wrapper").before(area);
	}
	const readable = form.values !== null;
	let content = "";
	if (!readable) {
		content = `<p class="text-danger">${html(form.problem)}</p>`;
	} else if (form.parameters.length || form.other) {
		const rows = form.parameters.map(
			(parameter) =>
				`<tr><th scope="row" style="width: 40%; font-weight: var(--weight-medium);">${html(
					parameter.label
				)}</th><td>${shown_value(parameter, form.values[parameter.key], (form.texts || {})[parameter.key])}</td></tr>`
		);
		if (form.other) {
			rows.push(
				`<tr><th scope="row" style="font-weight: var(--weight-medium);">${html(
					__("Other Parameters")
				)}</th><td><pre style="margin: 0; white-space: pre-wrap; background: none; padding: 0; color: var(--text-color);">${html(
					form.other
				)}</pre></td></tr>`
			);
		}
		content = `<table class="table table-bordered" style="margin-bottom: var(--margin-sm);"><tbody>${rows.join(
			""
		)}</tbody></table>`;
	} else {
		content = `<p class="text-muted">${html(__("The action declares no parameters, and the rule gives none."))}</p>`;
	}
	area.html(`${content}<div class="automation-buttons" style="margin-bottom: var(--margin-sm);"></div>`);
	const buttons = area.find(".automation-buttons");
	if (readable && frm.doc.docstatus === 0 && frm.has_perm("write")) {
		$(`<button type="button" class="btn btn-xs btn-default">${html(__("Edit Parameters"))}</button>`)
			.on("click", () => edit_parameters(frm, form))
			.appendTo(buttons);
	}
	const raw = field.$wrapper.find(".control-input-wrapper");
	const shown = !readable || Boolean(field.automation_json_shown);
	raw.toggle(shown);
	if (readable) {
		$(
			`<button type="button" class="btn btn-xs btn-link" aria-expanded="${shown}">${html(
				shown ? __("Hide JSON") : __("Show as JSON")
			)}</button>`
		)
			.on("click", () => {
				field.automation_json_shown = !shown;
				render_parameters(frm, form);
				field.editor?.resize?.();
			})
			.appendTo(buttons);
	}
}

function parameter_field(parameter, value, suggested) {
	if (parameter.type === "link" || parameter.type === "links") {
		return link_field(parameter, value, suggested || []);
	}
	const help = [parameter.help];
	if (parameter.type === "number") {
		help.push(__("An exact number such as 100.50, without thousands separators."));
	}
	if (parameter.type === "lines") {
		help.push(__("One per line."));
	}
	if (parameter.placeholders.length) {
		help.push(__("Placeholders: {0}", [parameter.placeholders.join(", ")]));
	}
	const field = {
		fieldname: parameter.key,
		label: html(parameter.label),
		description: html(help.filter(Boolean).join(" ")),
	};
	if (parameter.type === "check") {
		return { ...field, fieldtype: "Check", default: value ? 1 : 0 };
	}
	if (parameter.type === "number") {
		return { ...field, fieldtype: "Data", default: value };
	}
	return { ...field, fieldtype: "Small Text", default: value };
}

// A link offers only the documents the filters of its parameter allow, which the server gives with the company of
// the rule put in; links offer the same documents to tick several of. When the person may not read the documents,
// the dialog says so with the roles that may, keeps the value as it is and offers no empty search.
// The suggestions of a link under its help: an empty single link takes the first, marked as suggested, and every
// suggestion says why; the person confirms them with Apply and saves the rule.
function suggestion_text(suggested, preselected) {
	if (!suggested.length) {
		return "";
	}
	const lines = suggested.map((item, index) =>
		index === 0 && preselected
			? `<strong>${html(__("Suggested and pre-selected, check it: {0}", [item.value]))}</strong> – ${html(item.why)}`
			: `${html(__("Suggestion: {0}", [item.value]))} – ${html(item.why)}`
	);
	return `<div class="text-warning" style="margin-top: var(--margin-xs);">${lines.join("<br>")}</div>`;
}

function link_field(parameter, value, suggested) {
	if (parameter.unreadable) {
		return {
			fieldtype: "HTML",
			fieldname: parameter.key,
			options: `<div class="form-group"><label class="control-label">${html(
				parameter.label
			)}</label><div class="alert alert-warning" role="alert">${html(parameter.unreadable)}</div></div>`,
		};
	}
	const preselected = parameter.type === "link" && !value && suggested.length > 0;
	const field = {
		fieldname: parameter.key,
		label: html(parameter.label),
		description: html(parameter.help) + suggestion_text(suggested, preselected),
		default: preselected ? suggested[0].value : value,
	};
	if (parameter.type === "link") {
		return {
			...field,
			fieldtype: "Link",
			options: parameter.document_type,
			get_query: () => ({ filters: parameter.filters }),
		};
	}
	return {
		...field,
		fieldtype: "MultiSelectList",
		get_data: (text) => frappe.db.get_link_options(parameter.document_type, text, parameter.filters),
	};
}

// The suggestions of the action for its link parameters, from the company and the conditions as the form holds them;
// none without both.
function edit_parameters(frm, form) {
	if (!frm.doc.company || !frm.doc.action) {
		open_parameters(frm, form, {});
		return;
	}
	const conditions = (frm.doc.conditions || []).map((row) => ({
		fact: row.fact,
		operator: row.operator,
		value: row.value,
	}));
	frappe
		.call(`${RULES}.parameter_suggestions`, {
			action: frm.doc.action,
			company: frm.doc.company,
			conditions: JSON.stringify(conditions),
		})
		.then(({ message }) => open_parameters(frm, form, message.suggestions || {}));
}

function open_parameters(frm, form, suggestions) {
	const preselected = form.parameters.some(
		(parameter) =>
			parameter.type === "link" &&
			!parameter.unreadable &&
			!form.values[parameter.key] &&
			(suggestions[parameter.key] || []).length
	);
	const intro = preselected
		? `<div class="alert alert-warning" role="alert">${html(
				__(
					"Fields marked as suggested are pre-selected from earlier bookings, the settings and the chart of accounts. Check each one and change it where it is wrong; nothing is kept until you apply and save the rule."
				)
		  )}</div>`
		: "";
	const dialog = new frappe.ui.Dialog({
		title: __("Parameters of the Action"),
		size: "large",
		fields: [
			{ fieldtype: "HTML", fieldname: "problems" },
			{ fieldtype: "HTML", fieldname: "suggested", options: intro },
			...form.parameters.map((parameter) =>
				parameter_field(parameter, form.values[parameter.key], suggestions[parameter.key])
			),
			{
				fieldtype: "Section Break",
				label: __("Other Parameters"),
				collapsible: 1,
				collapsible_depends_on: form.other ? "eval:true" : "",
			},
			{
				fieldtype: "Code",
				fieldname: "other",
				label: __("Other Parameters"),
				options: "JSON",
				default: form.other,
				description: html(
					__("Parameters the action does not declare, as a JSON object; they are kept as they are.")
				),
			},
		],
		primary_action_label: __("Apply"),
		primary_action() {
			const values = dialog.get_values(true) || {};
			const controls = Object.fromEntries(
				form.parameters.map((parameter) => [
					parameter.key,
					parameter.unreadable ? form.values[parameter.key] : values[parameter.key] ?? "",
				])
			);
			frappe
				.call({
					method: `${RULES}.parameters_from_form`,
					args: {
						action: frm.doc.action || null,
						values: JSON.stringify(controls),
						other: values.other || "",
						company: frm.doc.company || null,
					},
					freeze: true,
				})
				.then(({ message }) => {
					const area = dialog.fields_dict.problems.$wrapper;
					if (message.problems.length) {
						area.html(
							`<div class="alert alert-danger" role="alert"><ul style="margin: 0; padding-left: var(--padding-md);">${message.problems
								.map((problem) => `<li>${html(problem)}</li>`)
								.join("")}</ul></div>`
						);
						dialog.$wrapper.scrollTop(0);
						return;
					}
					frm.set_value("parameters", message.parameters);
					dialog.hide();
				});
		},
	});
	dialog.show();
}

// The print view of the format Rule Sheet in a tab of its own; the print button of the form offers it too.
function open_rule_sheet(frm) {
	const query = new URLSearchParams({
		doctype: frm.doctype,
		name: frm.doc.name,
		format: "Rule Sheet",
		no_letterhead: 1,
	});
	window.open(`/printview?${query.toString()}`, "_blank", "noopener");
}

// A draft made from a decision carries notes from the server: what is only a suggestion and what is still to choose.
function show_draft_notes(frm) {
	const notes = (frappe.automatisierungsbote_rule_notes || {})[frm.doc.name];
	if (notes && notes.length) {
		frm.set_intro(notes.map((note) => html(note)).join("<br>"), "blue");
	}
}

frappe.ui.form.on("Automation Rule", {
	onload(frm) {
		load_options(frm);
	},
	rule_trigger(frm) {
		load_options(frm);
	},
	action(frm) {
		load_options(frm);
		show_parameters(frm);
	},
	parameters(frm) {
		show_model_step(frm);
		show_parameters_later(frm);
	},
	company(frm) {
		load_options(frm);
		show_parameters(frm);
	},
	prompt_template(frm) {
		const template = (frm.rule_options?.templates || []).find((item) => item.value === frm.doc.prompt_template);
		frm.set_value("template_version", template ? template.version : 0);
		if (template && !frm.doc.answer_as) {
			frm.set_value("answer_as", template.value.split(".").pop());
		}
		load_options(frm);
	},
	checks(frm) {
		show_checks(frm);
	},
	answer_as(frm) {
		load_options(frm);
	},
	refresh(frm) {
		show_model_step(frm);
		show_parameters(frm);
		show_checks(frm);
		show_condition_buttons(frm);
		frm.toggle_enable("mode", frm.is_new());
		if (frm.is_new()) {
			show_draft_notes(frm);
			return;
		}
		const state = frm.doc.state;
		frm.page.set_indicator(__(state), STATE_COLOURS[state] || "gray");
		show_evaluated_again(frm);
		frm.add_custom_button(__("Rule Sheet"), () => open_rule_sheet(frm));
		const actions = __("Actions");
		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(__("Hit-Rate Gate"), () => show_gate(frm), actions);
		}
		// The changes of state and mode and a new version are the manager's; the server refuses them to anyone else.
		if (!frappe.user.has_role("Automatisierungsbote Manager")) {
			return;
		}
		if (frm.doc.docstatus === 0 && state === "Draft") {
			frm.add_custom_button(__("Discard"), () => change_state(frm, "discard", __("Discard")), actions);
		}
		if (frm.doc.docstatus === 1 && state === "Released") {
			frm.add_custom_button(__("Suspend"), () => change_state(frm, "suspend", __("Suspend")), actions);
		}
		if (frm.doc.docstatus === 1 && state === "Suspended") {
			frm.add_custom_button(__("Resume"), () => change_state(frm, "resume", __("Resume")), actions);
		}
		if (frm.doc.docstatus === 1 && state !== "Retired") {
			frm.add_custom_button(__("Retire"), () => change_state(frm, "retire", __("Retire")), actions);
		}
		if (state !== "Retired") {
			frm.add_custom_button(__("Change Mode"), () => change_mode(frm), actions);
		}
		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(__("New Version"), () =>
				frappe
					.call(`${RULES}.amend`, { rule: frm.doc.name })
					.then(({ message }) => frappe.set_route("Form", "Automation Rule", message))
			);
		}
	},
});

frappe.ui.form.on("Automation Rule Condition", {
	// A test of presence takes no value, and only between takes a second one.
	operator(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const shape = (frm.rule_options && frm.rule_options.shapes[row.operator]) || "one";
		if (shape === "none") {
			frappe.model.set_value(cdt, cdn, { value: "", second_value: "" });
		} else if (shape !== "range" && row.second_value) {
			frappe.model.set_value(cdt, cdn, "second_value", "");
		}
	},
});
