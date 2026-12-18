/* InternHarness browser form kit (plain JS, zero dependencies). */
(function (root) {
	"use strict";

	const SUBMIT = /\b(?:submit|apply|send|finish|complete)\b/i;
	const NEXT = /\b(?:continue|next)\b/i;
	const CONSENT = /\b(?:agree|consent|terms|acknowledg\w*|attest\w*|certif\w*|privacy|signature|e-?sign|ai[- ]?use|ai\s+usage|artificial\s+intelligence|biometric|pledge)\b/i;
	const SENSITIVE = /\b(?:legal|visa|immigra\w*|age|18 years|criminal|convict\w*|background check|sponsor\w*|authori[sz]\w*|right to work|work eligib\w*|citizen\w*|eeo|equal employment|demographic\w*|self[- ]identif\w*|gender|race|ethnic\w*|hispanic|latin[oa]|disab\w*|veteran\w*|military)\b/i;
	const FRAME_SRC = /greenhouse\.io|icims\.com|myworkdayjobs\.com|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|job_app|\/apply/i;
	const PLACEHOLDER = /^select\s*(one|\.\.\.)?$/i;
	const FIELD = ".field, .application-question, .form-group";
	const WORKDAY = '[data-automation-id^="formField"]';
	const GROUP = '[role="group"], fieldset';
	const MENU = '[role="listbox"], .select__menu, [data-automation-id="activeListContainer"]';
	const PROMPT = '[data-automation-id="promptOption"]';
	const OPTION = '[role="option"], ' + PROMPT;
	const CHIP = '[data-automation-id="selectedItem"]';
	const COMBO = '[role="combobox"]:not(select)';

	const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
	const norm = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
	const normKey = (s) => norm(norm(s).toLowerCase().replace(/[*:'"\u2019`]+/g, ""));
	const normalizeLabel = (s) => norm(s).replace(/[*\u2731\u2733\ufe61\uff0a]+\s*$/, "").replace(/\s*\(required\)\s*$/i, "").trim();
	const all = (scope, selector) => [...(scope?.querySelectorAll(selector) ?? [])];
	const attr = (el, name) => el?.getAttribute(name) || "";
	const textOf = (el) => norm(el?.innerText ?? el?.textContent);
	const isRefusedAction = (text) => !norm(text) || SUBMIT.test(norm(text));
	const isSafeNextAction = (text) => !isRefusedAction(text) && NEXT.test(norm(text));
	const isRefusedCheckbox = (label) => CONSENT.test(norm(label));

	const refusal = (reason) => ({ ok: false, reason });

	function isRefusedField(kind, label) {
		if (kind?.toLowerCase() === "password") return "refused_password";
		if (kind?.toLowerCase() === "checkbox" && isRefusedCheckbox(label)) return "refused_consent";
		return null;
	}

	function matchOption(want, options, label = "") {
		const w = norm(want);
		if (!w || !Array.isArray(options)) return null;
		const values = options.map(norm);
		if (values.includes(w)) return w;
		const key = normKey(w);
		if (!key) return null;
		const exact = values.find((option) => normKey(option) === key);
		if (exact) return exact;
		if (CONSENT.test(label) || SENSITIVE.test(label)) return null;
		const matches = values.filter((option) => {
			const candidate = normKey(option);
			return candidate.startsWith(key) && /^[^\p{L}\p{N}_]/u.test(candidate.slice(key.length));
		});
		return matches.length === 1 ? matches[0] : null;
	}

	function coerceFillMap(map) {
		if (Array.isArray(map)) return map.filter((x) => typeof x?.id === "string" && x.value != null)
			.map(({ id, value }) => [id, value]);
		if (!map || typeof map !== "object") return [];
		return Object.entries(map).map(([id, x]) => [id, x && typeof x === "object" && "value" in x ? x.value : x])
			.filter(([, value]) => value != null);
	}

	function detectAts(doc, win) {
		const host = win?.location?.hostname.toLowerCase() || "";
		const ats = host.match(/greenhouse\.io|lever\.co|ashbyhq\.com|(?:myworkdayjobs|myworkdaysite|workday)\.com|smartrecruiters\.com|workable\.com|icims\.com/);
		if (ats) return ats[0].split(".")[0].replace(/^myworkday(?:jobs|site)$/, "workday").replace("ashbyhq", "ashby");
		const selectors = {
			workday: WORKDAY,
			greenhouse: "#application_form, .select__control",
			lever: ".application-form .application-question",
			ashby: '[class*="ashby-application"]',
			workable: '[data-ui="application-form"]',
			smartrecruiters: "oc-input, .sr-application-form",
			icims: "#icims_content_iframe, .iCIMS_MainWrapper",
		};
		return Object.keys(selectors).find((name) => doc?.querySelector(selectors[name])) || "other";
	}

	function createInstance(d = root.document, w = root.window) {
		const registry = new Map();

		function isVisible(el) {
			for (let node = el; node; node = node.parentElement) {
				if (node.hidden || attr(node, "aria-hidden") === "true" ||
					node.style?.display === "none" || node.style?.visibility === "hidden") return false;
			}
			return !!el && (el.offsetParent !== null || el.tagName === "BODY" ||
				(w?.getComputedStyle?.(el).position ?? el.style?.position) === "fixed");
		}

		function findSection(el) {
			for (let cur = el; cur; cur = cur.parentElement) {
				if (!cur.matches('fieldset, section, [role="group"], [data-automation-id]')) continue;
				const label = named(cur) || textOf(cur.querySelector('legend, h1, h2, h3, h4, [data-automation-id="formSectionHeader"]'));
				if (label && label.length <= 80) return normalizeLabel(label);
			}
			return "";
		}

		function named(el) {
			return attr(el, "aria-label") || attr(el, "aria-labelledby").split(/\s+/)
				.map((id) => id && textOf(d.getElementById(id))).filter(Boolean).join(" ");
		}

		function fileLabel(group) {
			const groupName = named(group) || textOf(group?.querySelector("legend, h1, h2, h3, h4"));
			if (groupName) return groupName;
			return textOf(group).match(/^(?:r[eé]sum[eé](?:\s*\/\s*cv)?|cv|cover\s+letter)\b/i)?.[0];
		}

		function labelFor(el, container) {
			const groupLabel = el.type === "file" && fileLabel(el.closest(GROUP));
			const label = el.labels?.[0] || el.id && d.querySelector('label[for="' + el.id.replace(/[\\"]/g, "\\$&") + '"]');
			const scope = container || el.closest(FIELD + ", " + WORKDAY);
			return normalizeLabel(groupLabel || named(el) || textOf(label || el.closest("label")) ||
				textOf(scope?.querySelector("label, legend, .application-label")) ||
				attr(el, "placeholder") || el.name || el.id);
		}

		function isRequired(el, container) {
			return el.required || attr(el, "aria-required") === "true" ||
				!!container?.querySelector('[aria-required="true"], .required, .asterisk') ||
				/\*/.test(textOf(container?.querySelector("label, legend")));
		}

		function trimOpts(list) {
			return [...new Set(list.map(norm).filter((t) => t && t !== "--" && !PLACEHOLDER.test(t)))].slice(0, 40);
		}

		function uploadedFile(group) {
			if (!group) return "";
			const ext = /[\p{L}\p{N}_)]\.(?:pdf|docx?|rtf|txt|odt)\b/iu;
			for (const node of all(group, "*")) {
				if (node.children.length) continue;
				const text = textOf(node);
				const match = ext.exec(text);
				if (match) return text.slice(0, match.index + match[0].length);
			}
			const text = textOf(group);
			return text.split(" ").find((word) => ext.test(word)) ||
				(/successfully uploaded/i.test(text) ? "(file uploaded)" : "");
		}

		function readValue({ el, kind, radios, container }) {
			if (kind === "radio") {
				const checked = radios.find((r) => r.checked);
				return checked ? radioLabel(checked) : "";
			}
			if (kind === "checkbox") return el.checked ? "checked" : "";
			if (kind === "file") {
				return el.files?.length ? el.files[0].name || "(file)" : uploadedFile(el.closest(GROUP) || container);
			}
			if (kind === "select" || kind === "combobox" && el.tagName === "BUTTON") {
				const text = kind === "select" ? textOf(el.options[el.selectedIndex]) || norm(el.value) : textOf(el);
				return PLACEHOLDER.test(text) ? "" : text;
			}
			if (kind === "combobox") {
				const selected = all(container, CHIP + ", .select__single-value").map(textOf).filter(Boolean);
				return selected.join(", ") || norm(el.value) || textOf(el);
			}
			return norm(el.value);
		}

		// A CSS selector that finds this control again, for clients that cannot run page
		// scripts that edit the page and fill through their own locators instead.
		function selectorFor(el) {
			const quote = (v) => '"' + String(v).replace(/["\\]/g, "\\$&") + '"';
			const unique = (sel) => {
				try { return d.querySelectorAll(sel).length === 1; } catch { return false; }
			};
			const tag = el.tagName.toLowerCase();
			if (el.id) {
				const sel = /^[A-Za-z][\w-]*$/.test(el.id) ? "#" + el.id : `[id=${quote(el.id)}]`;
				if (unique(sel)) return sel;
			}
			if (el.name && el.type !== "radio") {
				const sel = `${tag}[name=${quote(el.name)}]`;
				if (unique(sel)) return sel;
			}
			const parts = [];
			for (let node = el; node && node.parentElement && parts.length < 8; node = node.parentElement) {
				if (node !== el && node.id && /^[A-Za-z][\w-]*$/.test(node.id)) {
					parts.unshift("#" + node.id);
					break;
				}
				const same = node.parentElement.children.filter
					? node.parentElement.children.filter((c) => c.tagName === node.tagName)
					: [...node.parentElement.children].filter((c) => c.tagName === node.tagName);
				parts.unshift(node.tagName.toLowerCase() + `:nth-of-type(${same.indexOf(node) + 1})`);
			}
			return parts.join(" > ");
		}

		// Searchable menus that only list a first batch of options until you type: city and school.
		const isTypeToSearch = ({ el, kind, ats, label }) => kind === "combobox" &&
			(el.id === "candidate-location" || ats === "greenhouse" && /^location \(city\)$/i.test(label) ||
				/\b(?:school|university|college|institution)\b/i.test(label));

		// The visible button that opens the file picker. The file input itself is often hidden, and a
		// click on a hidden input opens nothing.
		function uploadTrigger(el, container) {
			const scope = el.closest(GROUP) || container || el.parentElement;
			const trigger = all(scope, 'button, [role="button"], label, a').find((node) => isVisible(node) &&
				/\b(?:attach|upload|choose file|select file|browse)\b/i.test(textOf(node) || attr(node, "aria-label")) &&
				!isRefusedAction(textOf(node)));
			if (!trigger) return null;
			const sel = selectorFor(trigger);
			try { return d.querySelectorAll(sel).length === 1 ? sel : null; } catch { return null; }
		}

		function reg(spec) {
			const id = "ih_" + registry.size;
			registry.set(id, spec);
			const { label, kind, required, options, section } = spec;
			const out = { id, label, kind, required: !!required, value: readValue(spec), sel: selectorFor(spec.el) };
			// Clients that fill through their own locators need what fill() would decide.
			const refused = isRefusedField(spec.el.type || kind, (section || "") + " " + label) ||
				(spec.el.type === "submit" || kind === "combobox" && SUBMIT.test(textOf(spec.el)) ? "refused_submit" : null);
			if (refused) out.refused = refused;
			else if (kind === "file") {
				out.hint = "file_upload";
				const trigger = uploadTrigger(spec.el, spec.container);
				if (trigger) out.trigger_sel = trigger;
			} else if (isTypeToSearch(spec)) out.hint = "type_and_pick";
			if (kind === "radio" && spec.radios?.length > 1) out.option_sels = spec.radios.map(selectorFor);
			if (options?.length) out.options = options;
			if (section) out.section = section;
			return out;
		}

		function detectFrames() {
			return all(d, "iframe").filter(isVisible).flatMap((f) => {
				const { id } = f, src = attr(f, "src"), title = attr(f, "title");
				return FRAME_SRC.test(src) || /icims|greenhouse|application|job/i.test(id + " " + title)
					? [{ src: src.slice(0, 200), title: title.slice(0, 80), id: id.slice(0, 80) }] : [];
			});
		}

		function scanWorkday() {
			const fields = [];
			for (const container of all(d, WORKDAY).filter(isVisible)) {
				const label = labelFor(container, container), section = findSection(container);
				const required = isRequired(container, container);
				const add = (el, kind, extra) => fields.push(reg({ el, kind, container, label, section, required, ats: "workday", ...extra }));
				const groups = [
					["combobox", 'button[aria-haspopup="listbox"]'],
					["file", 'input[type="file"]'],
					["radio", 'input[type="radio"]'],
					["checkbox", 'input[type="checkbox"]'],
					["combobox", 'input[data-uxi-widget-type="selectinput"], input[role="combobox"]'],
					["date", '[data-automation-id="dateSectionYear-input"]'],
					["", "textarea, input"],
				];
				for (const [kind, selector] of groups) {
					const inputs = all(container, selector).filter((el) => kind || !/^(hidden|password|submit|button|reset|image)$/.test(el.type));
					const [el] = inputs;
					if (!el) continue;
					if (kind === "checkbox") for (const cb of inputs) add(cb, kind, { label: labelFor(cb, cb.parentElement) || label });
					else if (kind === "radio") add(el, kind, { radios: inputs, options: trimOpts(inputs.map(radioLabel)) });
					else if (kind === "file") add(el, kind, { label: fileLabel(el.closest(GROUP)) || label || "Resume" });
					else add(el, kind || inputKind(el));
					break;
				}
			}
			return fields;
		}

		function inputKind(el) {
			if (el.tagName === "TEXTAREA") return "textarea";
			if (el.tagName === "SELECT") return "select";
			return /^(email|tel|url|date|file|radio|checkbox)$/.test(el.type) ? el.type : "text";
		}

		const radioLabel = (el) => labelFor(el, el.parentElement) || norm(el.value);

		function scanGeneric(ats) {
			const fields = [], seenRadios = new Set();
			for (const el of all(d, COMBO + ", input, textarea, select")) {
				if (el.tagName === "INPUT" && /^(hidden|password|submit|button|reset|image)$/.test(el.type)) continue;
				if (el.type !== "file" && !isVisible(el)) continue;
				// Search boxes inside open menus (e.g. the phone country list) are not form fields.
				if (el.closest(MENU) || el.closest(".iti__dropdown-content")) continue;
				const kind = el.matches(COMBO) ? "combobox" : inputKind(el);
				const scope = kind === "combobox" ? ".select-shell, .select, " + FIELD : GROUP + ", " + FIELD;
				const container = el.closest(scope) || el.parentElement;
				const spec = { el, kind, container, ats, label: labelFor(el, container), required: isRequired(el, container), section: findSection(el) };
				if (kind === "radio") {
					const key = el.name || el.id;
					if (key && seenRadios.has(key)) continue;
					if (key) seenRadios.add(key);
					spec.radios = key ? all(d, 'input[type="radio"]').filter((r) => r.name === key && isVisible(r)) : [el];
					if (!spec.radios.length) spec.radios = [el];
					spec.label = normalizeLabel(textOf(container?.querySelector("legend, .application-label, label"))) || spec.label;
					spec.required = spec.radios.some((r) => isRequired(r, container));
					spec.options = trimOpts(spec.radios.map(radioLabel));
				} else if (kind === "select") spec.options = trimOpts([...el.options].map(textOf));
				else if (kind === "combobox") {
					const options = ownedOptions(spec).map(textOf);
					// A truncated country list can hide the student's country.
					if (!/\bcountry\b/i.test(spec.label) || options.length <= 40) spec.options = trimOpts(options);
				}
				fields.push(reg(spec));
			}
			return fields;
		}

		function scan() {
			registry.clear();
			const ats = detectAts(d, w), frames = detectFrames();
			const fields = ats === "workday" ? scanWorkday() : scanGeneric(ats);
			const out = { ats, frame: frames.length > 0 && (fields.length === 0 || ats === "icims"), fields };
			if (frames.length) out.frames = frames;
			return out;
		}

		function setNativeValue(el, value) {
			const proto = el.tagName === "TEXTAREA" ? w?.HTMLTextAreaElement?.prototype : w?.HTMLInputElement?.prototype;
			const set = proto && Object.getOwnPropertyDescriptor(proto, "value")?.set;
			if (set) set.call(el, value);
			else el.value = value;
			notify(el);
		}

		function notify(el) {
			for (const type of ["input", "change", "blur"]) el.dispatchEvent(new (w?.Event || Event)(type, { bubbles: true }));
		}

		const visibleOptions = (scope) => all(scope, OPTION).filter((el) =>
			isVisible(el) && !el.closest(CHIP) && !/press delete/i.test(attr(el, "aria-label")));

		function ownedOptions({ el, container, ats }, previous) {
			const ids = [attr(el, "aria-controls"), attr(el, "aria-owns")].join(" ").trim();
			const linked = ids ? ids.split(/\s+/).flatMap((id) => visibleOptions(d.getElementById(id))) : [];
			if (linked.length) return [...new Set(linked)];

			const shell = el.closest(".select-shell"), control = el.closest(".select__control");
			if (shell || el.classList?.contains("select__input") || control) {
				const prefix = el.id && "react-select-" + el.id + "-option-";
				return visibleOptions(d).filter((option) =>
					prefix && option.id.startsWith(prefix) ||
					shell && option.closest(".select__menu")?.closest(".select-shell") === shell ||
					control && option.closest(".select__control") === control);
			}
			if (ids) return [];
			const local = all(container, COMBO).length === 1 ? visibleOptions(container) : [];
			if (local.length) return local;
			if (ats === "workday" && (previous || attr(el, "aria-expanded") === "true")) {
				const prompt = visibleOptions(d).filter((option) => option.matches(PROMPT) && !previous?.has(option));
				if (new Set(prompt.map(menuFor)).size === 1) return prompt;
			}
			return [];
		}

		const menuFor = (option) => option.closest(MENU) || option.parentElement;

		function pickOption(text, options, label) {
			if (isRefusedAction(text)) return refusal("refused_submit");
			const texts = options.map(textOf);
			const hit = matchOption(text, texts, label);
			const option = options[texts.indexOf(hit)];
			if (!option) return { ok: false, reason: "option_not_found", options: texts.slice(0, 20) };
			if (isRefusedAction(hit) || option.type === "submit") return refusal("refused_submit");
			option.click();
			return { ok: true, clicked: hit };
		}

		async function pickListbox(spec, value) {
			const { el, label, section } = spec;
			let options = ownedOptions(spec);
			if (!options.length) {
				const previous = spec.ats === "workday" ? new Set(visibleOptions(d)) : undefined;
				scrollTo(el);
				el.click();
				if (!ownedOptions(spec).length && w?.MouseEvent) {
					for (const type of ["mousedown", "mouseup", "click"]) {
						el.dispatchEvent(new w.MouseEvent(type, { bubbles: true }));
					}
				}
				options = ownedOptions(spec, previous);
				for (let i = 0; i < 6 && !options.length; i++) {
					await sleep(40);
					options = ownedOptions(spec, previous);
				}
			}
			if (!options.length) return "open_and_pick";
			const result = pickOption(value, options, section + " " + label);
			if (!result.ok) return result.reason;
			d.activeElement?.blur?.();
			return null;
		}

		function fillChoice({ el, label, section, kind, radios }, value) {
			const options = kind === "radio" ? radios : [...el.options];
			const labels = options.map(kind === "radio" ? radioLabel : textOf);
			const hit = matchOption(value, labels, section + " " + label);
			const selected = options[labels.indexOf(hit)] ||
				(kind === "select" && options.find((option) => norm(option.value) === norm(value)));
			if (!selected) return "option_not_found";
			if (kind === "radio") {
				if (isRefusedCheckbox(label) || isRefusedCheckbox(radioLabel(selected))) return "refused_consent";
				selected.checked = true;
				selected.click();
			} else {
				el.value = selected.value;
				el.selectedIndex = options.indexOf(selected);
				notify(el);
			}
			return null;
		}

		async function fill(map) {
			const ok = [], failed = [], needs_click = [], readback = {};
			for (const [id, raw] of coerceFillMap(map)) {
				const spec = registry.get(id);
				if (!spec) { failed.push({ id, reason: "unknown_id" }); continue; }
				const { el, kind, label, ats } = spec, value = String(raw);
				let reason = isRefusedField(el.type || kind, spec.section + " " + label);
				let hint;
				if (!reason) {
					if (el.type === "submit" || kind === "combobox" && SUBMIT.test(textOf(el))) reason = "refused_submit";
					else if (kind === "file") hint = "file_upload";
					else if (kind === "combobox") {
						if (isTypeToSearch(spec)) hint = "type_and_pick";
						else {
							reason = await pickListbox(spec, value);
							if (reason === "open_and_pick") { hint = reason; reason = null; }
						}
					} else if (kind === "select" || kind === "radio") reason = fillChoice(spec, value);
					else if (kind === "checkbox") {
						const checked = /^(true|yes|checked|1)$/i.test(value) || normKey(value) === normKey(label);
						if (el.checked !== checked) el.click();
					} else if (ats === "workday") hint = "focus_and_type";
					else setNativeValue(el, value);
				}
				if (reason) failed.push({ id, label, reason });
				else if (hint) needs_click.push({ id, label, value, hint });
				else ok.push(id);
				readback[id] = readValue(spec);
			}
			return { ok, failed, needs_click, readback };
		}

		const scrollTo = (el) => el.scrollIntoView?.({ block: "center" });

		function focus(idOrLabel) {
			const key = normKey(idOrLabel);
			const spec = registry.get(idOrLabel) || key && [...registry.values()].find(({ label }) => normKey(label).includes(key));
			if (!spec) return refusal("not_found");
			const { el, label } = spec;
			if (el.type === "password") return refusal("refused_password");
			scrollTo(el);
			el.focus?.();
			try { el.select?.(); } catch {}
			return { ok: true, id: label };
		}

		function clickOpt(text, id) {
			if (isRefusedAction(text)) return refusal("refused_submit");
			if (id != null) {
				const spec = registry.get(id);
				if (spec?.kind !== "combobox") return refusal("unknown_id");
				return pickOption(text, ownedOptions(spec), spec.section + " " + spec.label);
			}
			const options = visibleOptions(d), menus = new Set(options.map(menuFor));
			for (const menu of all(d, MENU).filter(isVisible)) {
				if (!menu.querySelector(MENU)) menus.add(menu);
			}
			if (menus.size > 1) return refusal("ambiguous_menu");
			// Without a known owner, only match complete option text.
			const owners = [...registry.values()].filter((spec) =>
				spec.kind === "combobox" && ownedOptions(spec).some((option) => options.includes(option)));
			const [owner] = owners;
			return pickOption(text, options, owners.length === 1 ? owner.section + " " + owner.label : "legal");
		}

		// Read-only: the selector of the one option in this control's open menu that matches
		// the answer (or one of its alternatives), for clients that click through locators.
		function optionFor(sel, values) {
			const el = d.querySelector(sel);
			if (!el) return { ok: false, reason: "no_field" };
			scan();
			const spec = [...registry.values()].find((s) => s.el === el);
			if (!spec) return { ok: false, reason: "no_field" };
			const options = ownedOptions(spec), texts = options.map(textOf);
			for (const value of [].concat(values)) {
				if (isRefusedAction(value)) return refusal("refused_submit");
				const hit = matchOption(value, texts, spec.section + " " + spec.label);
				const option = options[texts.indexOf(hit)];
				if (option && !isRefusedAction(hit) && option.type !== "submit") {
					return { ok: true, sel: selectorFor(option), text: hit };
				}
			}
			return { ok: false, reason: "option_not_found", options: texts.slice(0, 20) };
		}

		function clickNext() {
			let refused = false;
			for (const el of all(d, 'button, input[type="button"], input[type="submit"], a[role="button"]')) {
				if (!isVisible(el) || el.disabled) continue;
				const label = textOf(el) || norm(el.value) || attr(el, "aria-label");
				if (isRefusedAction(label)) refused = true;
				else if (isSafeNextAction(label)) { el.click(); return { ok: true, clicked: label }; }
			}
			return { ok: false, refused, reason: refused ? "refused_submit" : "no_next_button" };
		}

		return {
			_busy: false, _out: null,
			norm, normalizeLabel, isRefusedAction, isSafeNextAction, isRefusedCheckbox, isRefusedField,
			matchOption, coerceFillMap, detectAts, scan, fill, focus, clickOpt, clickNext, optionFor,
			run(method, arg) {
				if (this._busy) return "busy";
				if (typeof this[method] !== "function" || method === "run" || method === "result") return "unknown method";
				this._busy = true; this._out = null;
				Promise.resolve(this[method](arg))
					.then((r) => { this._out = r; }, (e) => { this._out = { error: String(e) }; })
					.finally(() => { this._busy = false; });
				return "started " + method;
			},
			result() { return this._busy ? "BUSY" : this._out; },
			_withDom: createInstance,
		};
	}

	const IH = createInstance();
	if (typeof module !== "undefined" && module.exports) module.exports = IH;
	// Some clients run this in a sealed context where window cannot take new properties.
	// There, load the kit with a local `module` and call module.exports instead.
	if (root && Object.isExtensible(root)) root.IH = IH;
	return "IH ready";
})(typeof window !== "undefined" ? window : globalThis);
