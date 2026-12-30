// The fields Model and Second Model offer the Flow Models of the site; without Frappe's Flow module there are none to
// offer, and model steps cannot be allowed.
//
// An Autocomplete reads its options once, when its input is made, which can be before the models arrive; setting the
// options of the field later does not reach the list. So the models are handed to the control of the field as well,
// which offers them as soon as the field is focused.
//
// Model Setup holds what each model question is asked with: the operator's own instructions, which add to the built-in
// guidance or replace it, and which blocks of context are sent. A summary and the button Edit Model Setup stand above the
// JSON, which stays reachable with Show as JSON. The dialog reads and writes through the server (model_setup.py); applying
// it only sets the field, and saving the settings validates it and counts the version of each question that changed. A
// question can be tried on the latest cases with the setup as the dialog shows it, saved or not: a background job asks the
// model for each case again, executes nothing, and the dialog shows the old answer, the new answer and what was booked.
const SETTINGS =
	"automatisierungsbote.automatisierungsbote.doctype.automation_company_settings.automation_company_settings";
const MODEL_SETUP = "automatisierungsbote.model_setup";
const DEFAULT_CASES = 50;
// The dialog asks this often, this many milliseconds apart, how far a trial is.
const TRIAL_POLLS = 360;
const TRIAL_WAIT = 5000;
const html = (text) => frappe.utils.escape_html(text == null ? "" : String(text));

function offer_models_to(frm, fieldname, description) {
	const models = frm.flow.models.map((name) => ({ value: name, label: name }));
	frm.set_df_property(fieldname, "options", models);
	const control = frm.get_field(fieldname);
	if (control && control.set_data) {
		control.set_data(models.map((item) => ({ ...item })));
	}
	if (frm.flow.available && !models.length) {
		description = __("This site has no enabled Flow Model yet. Create one under Flow Model, then choose it here.");
	}
	frm.set_df_property(fieldname, "description", description);
}

function offer_models(frm) {
	if (!frm.flow) {
		return;
	}
	offer_models_to(frm, "model", __("The Flow Model the model steps of the company use."));
	offer_models_to(
		frm,
		"second_model",
		__("A second model that is asked every reading as well; an answer then counts only when both models agree.")
	);
}

function load_models(frm) {
	return frappe.call(`${SETTINGS}.model_options`).then(({ message }) => {
		frm.flow = message;
		offer_models(frm);
		frm.trigger("refresh");
	});
}

// Permissions change after the settings were saved, so the form asks each time whether the acting user still reads the
// accounts of the company, and says why not above the form.
function show_acting_user_access(frm) {
	if (frm.is_new() || !frm.doc.acting_user) {
		return;
	}
	frappe.call({ method: `${SETTINGS}.acting_user_access`, args: { company: frm.doc.name } }).then(({ message }) => {
		if (message) {
			frm.dashboard.set_headline_alert(html(message), "red");
		}
	});
}

function setup_entries(frm) {
	try {
		const value = JSON.parse(frm.doc.model_setup || "{}");
		return value && value.questions ? Object.entries(value.questions) : [];
	} catch (error) {
		return null;
	}
}

// The area above the JSON of Model Setup: one line for each question with a setup, the button of the dialog and Show as JSON.
function render_setup_area(frm) {
	const field = frm.fields_dict.model_setup;
	if (!field || !field.$wrapper) {
		return;
	}
	let area = field.$wrapper.find(".automation-editor-area");
	if (!area.length) {
		area = $('<div class="automation-editor-area"></div>');
		field.$wrapper.find(".control-input-wrapper").before(area);
	}
	const entries = setup_entries(frm);
	const readable = entries !== null;
	const lines = !readable
		? [`<span class="text-danger">${html(__("Model Setup does not have the documented form; correct it as JSON, or choose Edit Model Setup."))}</span>`]
		: entries.length
		? entries.map(([name, entry]) => {
				const mode = entry.mode === "replace" ? __("Replace the built-in guidance") : __("Add to the built-in guidance");
				const own = entry.text ? mode : __("No own instructions");
				return `<code>${html(name)}</code>: ${html(__("Version {0}", [entry.version || 0]))} · ${html(own)}`;
		  })
		: [`<span class="text-muted">${html(__("Every question is asked as the app ships it."))}</span>`];
	area.html(`
		<div class="automation-summary" style="margin-bottom: var(--margin-sm); color: var(--text-color);">
			${lines.map((line) => `<div>${line}</div>`).join("")}
		</div>
		<div class="automation-buttons" style="margin-bottom: var(--margin-sm);"></div>
	`);
	const buttons = area.find(".automation-buttons");
	if (frm.has_perm("write") && !frm.is_new() && frm.doc.company) {
		$(`<button type="button" class="btn btn-xs btn-default">${html(__("Edit Model Setup"))}</button>`)
			.on("click", () => edit_setup(frm))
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
			render_setup_area(frm);
			field.editor?.resize?.();
		})
		.appendTo(buttons)
		.toggle(readable);
}

const field_name = (kind, index, block) => `${kind}_${index}` + (block === undefined ? "" : `_${block}`);

// The fields of one question of the dialog; they show when the question is the one chosen at the top.
function question_fields(question, index, hooks) {
	const shown = `eval:doc.question == "${question.template}"`;
	const fields = [
		{ fieldtype: "Section Break", fieldname: field_name("section", index), depends_on: shown },
		{
			fieldtype: "HTML",
			fieldname: field_name("guidance", index),
			depends_on: shown,
			options: `<details><summary>${html(__("Built-in guidance"))}</summary><pre style="white-space: pre-wrap;">${html(
				question.guidance
			)}</pre></details>`,
		},
		{
			fieldtype: "Text",
			fieldname: field_name("text", index),
			label: __("Own Instructions"),
			default: question.text,
			depends_on: shown,
		},
		{
			fieldtype: "Select",
			fieldname: field_name("mode", index),
			label: __("Mode"),
			default: question.mode,
			depends_on: shown,
			options: [
				{ label: __("Add to the built-in guidance"), value: "extend" },
				{ label: __("Replace the built-in guidance"), value: "replace" },
			],
		},
		{ fieldtype: "Section Break", fieldname: field_name("context", index), label: __("Context"), depends_on: shown },
	];
	question.blocks.forEach((block, position) => {
		fields.push({
			fieldtype: "Check",
			fieldname: field_name("block", index, position),
			label: block.title,
			default: block.on ? 1 : 0,
			read_only: block.required ? 1 : 0,
			description: block.required ? __("Required") : "",
			depends_on: shown,
		});
	});
	const gone = question.ignored.length
		? `<p class="text-warning">${html(__("Ignored, because the app does not have it (any more): {0}", [question.ignored.join(", ")]))}</p>`
		: "";
	fields.push({
		fieldtype: "HTML",
		fieldname: field_name("version", index),
		depends_on: shown,
		options: `${gone}<p class="text-muted">${html(
			question.version
				? __("Version {0}, changed {1}", [question.version, question.changed_at])
				: __("Version {0}", [question.version])
		)}</p>`,
	});
	if (question.notice !== "none") {
		const text =
			question.notice === "tried"
				? __("Automatic rules asking this question: {0}. This version was tried on the latest cases.", [question.automatic])
				: __(
						"Automatic rules asking this question: {0}. A change applies to their next cases at once; this version has not been tried on the latest cases yet.",
						[question.automatic]
				  );
		fields.push({
			fieldtype: "HTML",
			fieldname: field_name("notice", index),
			depends_on: shown,
			options: `<p class="${question.notice === "tried" ? "text-muted" : "text-warning"}">${html(text)}</p>`,
		});
	}
	fields.push(
		{ fieldtype: "Section Break", fieldname: field_name("trial", index), depends_on: shown },
		{
			fieldtype: "Int",
			fieldname: field_name("cases", index),
			label: __("Cases"),
			default: DEFAULT_CASES,
			depends_on: shown,
			change: () => hooks.cost(index),
		},
		{ fieldtype: "HTML", fieldname: field_name("cost", index), depends_on: shown },
		{
			fieldtype: "Button",
			fieldname: field_name("try", index),
			label: __("Try on the Latest Cases"),
			depends_on: shown,
			click: () => hooks.try(index),
		},
		{ fieldtype: "HTML", fieldname: field_name("result", index), depends_on: shown }
	);
	return fields;
}

// One question as the server takes it: its text, its mode and the names of the blocks that are ticked.
function question_row(dialog, question, index) {
	return {
		template: question.template,
		text: dialog.get_value(field_name("text", index)) || "",
		mode: dialog.get_value(field_name("mode", index)) || "extend",
		blocks: question.blocks
			.filter((block, position) => block.required || dialog.get_value(field_name("block", index, position)))
			.map((block) => block.name),
	};
}

function cases_of(dialog, index, data) {
	const cases = parseInt(dialog.get_value(field_name("cases", index)), 10);
	return Math.min(Math.max(cases > 0 ? cases : DEFAULT_CASES, 1), data.maximum);
}

// What a trial costs, in the words of the dialog: one call for each case, reading and model.
function show_cost(dialog, question, index, data) {
	const cases = cases_of(dialog, index, data);
	const total = cases * question.readings * data.models;
	dialog.fields_dict[field_name("cost", index)].$wrapper.html(
		`<p class="text-muted">${html(
			__(
				"A trial asks the model {0} times ({1} cases, {2} readings, {3} models) and executes nothing. It uses the setup as shown here, saved or not.",
				[total, cases, question.readings, data.models]
			)
		)}</p>`
	);
}

function trial_html(state) {
	const rows = state.rows || [];
	const differs = rows.filter((row) => !row.same && row.new).length;
	const same = rows.filter((row) => row.same).length;
	const none = rows.filter((row) => !row.new).length;
	const status = state.state === "failed" ? __("The trial failed: {0}", [state.error || ""]) : state.state === "done"
		? __("Done.")
		: __("Running: {0} of {1} cases.", [rows.length, state.total || "?"]);
	const row_html = (row) => {
		const answer = row.new || (row.reason ? `(${row.reason})` : "");
		const missing = row.unavailable.length ? row.unavailable.map((title) => `${title}: ${__("not available")}`).join("; ") : "";
		return (
			`<tr><td><a href="/app/automation-decision/${encodeURIComponent(row.decision)}">${html(row.decision)}</a></td>` +
			`<td>${html(row.old)}</td><td${!row.same && row.new ? ' class="text-warning"' : ""}>${html(answer)}</td>` +
			`<td>${html(row.booked)}</td><td>${html(missing)}</td></tr>`
		);
	};
	return (
		`<p>${html(status)} ${html(__("{0} the same, {1} different, {2} without a new answer.", [same, differs, none]))}</p>` +
		`<table class="table table-sm table-bordered"><thead><tr>` +
		`<th scope="col">${html(__("Decision"))}</th><th scope="col">${html(__("Old Answer"))}</th>` +
		`<th scope="col">${html(__("New Answer"))}</th><th scope="col">${html(__("Booked"))}</th>` +
		`<th scope="col">${html(__("Context"))}</th></tr></thead><tbody>${rows.map(row_html).join("")}</tbody></table>`
	);
}

function poll_trial(dialog, index, key, tries) {
	frappe
		.call({ method: `${MODEL_SETUP}.trial_result`, args: { key }, type: "GET", quiet: true, silent: true })
		.then(({ message }) => {
			dialog.fields_dict[field_name("result", index)].$wrapper.html(trial_html(message));
			const running = message.state === "queued" || message.state === "running";
			if (running && tries < TRIAL_POLLS && dialog.$wrapper.is(":visible")) {
				setTimeout(() => poll_trial(dialog, index, key, tries + 1), TRIAL_WAIT);
			}
		}, () => {});
}

function try_question(dialog, question, index, data, frm) {
	frappe
		.call({
			method: `${MODEL_SETUP}.try_latest`,
			args: {
				company: frm.doc.company,
				row: JSON.stringify(question_row(dialog, question, index)),
				count: cases_of(dialog, index, data),
			},
			freeze: true,
		})
		.then(({ message }) => {
			dialog.fields_dict[field_name("result", index)].$wrapper.html(`<p>${html(__("Queued."))}</p>`);
			poll_trial(dialog, index, message.key, 0);
		});
}

function edit_setup(frm) {
	frappe
		.call({ method: `${MODEL_SETUP}.editor`, args: { company: frm.doc.company, model_setup: frm.doc.model_setup || null } })
		.then(({ message }) => {
			const data = message;
			if (!data.questions.length) {
				frappe.msgprint(__("The app has no question whose setup you can change."));
				return;
			}
			const fields = [];
			if (data.problem) {
				fields.push({ fieldtype: "HTML", fieldname: "problem", options: `<p class="text-danger">${html(data.problem)}</p>` });
			}
			fields.push({
				fieldtype: "Select",
				fieldname: "question",
				label: __("Question"),
				default: data.questions[0].template,
				options: data.questions.map((question) => ({ label: question.title, value: question.template })),
			});
			const hooks = {};
			data.questions.forEach((question, index) => fields.push(...question_fields(question, index, hooks)));
			const dialog = new frappe.ui.Dialog({
				title: __("Model Setup"),
				size: "extra-large",
				fields,
				primary_action_label: __("Apply"),
				primary_action() {
					const rows = data.questions.map((question, index) => question_row(dialog, question, index));
					const warned = data.questions.filter(
						(question, index) =>
							question.automatic > 0 && JSON.stringify(rows[index]) !== JSON.stringify(initial[index])
					);
					if (warned.length) {
						const count = warned.reduce((sum, question) => sum + question.automatic, 0);
						frappe.confirm(
							__(
								"Automatic rules asking the changed questions: {0}. The change applies to their next cases at once. Choose No to go back and try it on the latest cases; Yes applies it.",
								[count]
							),
							() => apply_rows(dialog, frm, rows)
						);
						return;
					}
					apply_rows(dialog, frm, rows);
				},
			});
			const initial = data.questions.map((question, index) => question_row(dialog, question, index));
			const apply_rows = (dialog, frm, rows) => {
				{
					dialog.hide();
					frappe
						.call({
							method: `${MODEL_SETUP}.apply`,
							args: { company: frm.doc.company, current: frm.doc.model_setup || null, rows: JSON.stringify(rows) },
							freeze: true,
						})
						.then(({ message: applied }) => {
							frm.set_value("model_setup", applied.value || "");
							frappe.show_alert({ message: __("Save the settings to make the setup take effect."), indicator: "orange" });
						});
				}
			};
			hooks.cost = (index) => show_cost(dialog, data.questions[index], index, data);
			hooks.try = (index) => try_question(dialog, data.questions[index], index, data, frm);
			data.questions.forEach((question, index) => hooks.cost(index));
			dialog.show();
		});
}

frappe.ui.form.on("Automation Company Settings", {
	onload(frm) {
		frm.set_query("acting_user", () => ({ query: `${SETTINGS}.acting_users` }));
		load_models(frm);
	},
	refresh(frm) {
		const available = !frm.flow || frm.flow.available;
		frm.toggle_enable("model_steps_allowed", available || frm.doc.model_steps_allowed);
		if (!available) {
			frm.set_df_property("model_steps_allowed", "description", __("This site has no Flow module, so model steps cannot be allowed."));
		}
		offer_models(frm);
		render_setup_area(frm);
		show_acting_user_access(frm);
		if (!frm.is_new() && frm.doc.company) {
			frm.add_custom_button(__("Load Document Rules"), () => {
				frappe.call({
					method: "automatisierungsbote.documents_rules.load_starter_rules",
					args: { company: frm.doc.company },
					freeze: true,
				}).then(({ message }) => frappe.msgprint(message.message));
			});
			frm.add_custom_button(__("Load Reminder Rules"), () => {
				frappe.call({
					method: "automatisierungsbote.receivables_rules.load_starter_rules",
					args: { company: frm.doc.company },
					freeze: true,
				}).then(({ message }) => frappe.msgprint(message.message));
			});
			frm.add_custom_button(__("Sweep Now"), () => {
				frappe.call({
					method: "automatisierungsbote.engine.run_sweep",
					args: { company: frm.doc.company },
					freeze: true,
				}).then(({ message }) => {
					const counts = [
						message.enqueued === 1
							? __("{0} document scheduled for its first evaluation", [message.enqueued])
							: __("{0} documents scheduled for their first evaluation", [message.enqueued]),
						message.rechecked === 1
							? __("{0} open decision looked at again", [message.rechecked])
							: __("{0} open decisions looked at again", [message.rechecked]),
						__("{0} of them recorded anew", [message.changed]),
						message.evaluated_again === 1
							? __("{0} document scheduled again after a change of mode", [message.evaluated_again])
							: __("{0} documents scheduled again after a change of mode", [message.evaluated_again]),
						message.compared === 1
							? __("{0} decision compared or settled by its draft", [message.compared])
							: __("{0} decisions compared or settled by their draft", [message.compared]),
						message.retried === 1
							? __("{0} case tried again with the model provider", [message.retried])
							: __("{0} cases tried again with the model provider", [message.retried]),
					];
					frappe.msgprint(__("The sweep of the company ran: {0}.", [counts.join(", ")]));
				});
			});
			frm.add_custom_button(__("Try the Model Provider Again"), () => {
				frappe.call({
					method: "automatisierungsbote.engine.retry_model_provider",
					args: { company: frm.doc.company },
					freeze: true,
				}).then(({ message }) =>
					frappe.msgprint(__("{0} cases that waited for the model provider are evaluated again.", [message.scheduled]))
				);
			});
		}
	},
	model_setup(frm) {
		render_setup_area(frm);
	},
	company(frm) {
		offer_models(frm);
	},
	model_steps_allowed(frm) {
		offer_models(frm);
	},
});
