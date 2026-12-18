/* InternHarness browser form kit (plain JS, zero dependencies). */
(function (root) {
  "use strict";

  const MAX_OPTS = 40;
  const SUBMIT_RE = /\b(?:submit(?:\s+application)?|apply(?:\s+now)?|send(?:\s+application)?|finish(?:\s+application)?|complete(?:\s+application)?)\b/i;
  const NEXT_RE = /\b(?:save\s*(?:&|and)\s*continue|continue|next(?:\s+step|\s+page)?)\b/i;
  const CONSENT_RE = /\b(?:agree|consent|terms|acknowledg\w*|certif\w*|privacy|signature|e-?sign|ai[- ]?use|ai\s+usage|artificial\s+intelligence|biometric|pledge)\b/i;
  const FRAME_SRC_RE = /(?:greenhouse\.io|icims\.com|myworkdayjobs\.com|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|job_app|\/apply)/i;
  const TEXT_KINDS = new Set(["text", "textarea", "email", "tel", "url", "date"]);

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (s) => String(s == null ? "" : s).replace(/\s+/g, " ").trim();
  const normKey = (s) => norm(s).toLowerCase().replace(/[*:'"\u2019`]+/g, "").replace(/\s+/g, " ").trim();
  const normalizeLabel = (s) => norm(s).replace(/\*+\s*$/, "").replace(/\s*\(required\)\s*$/i, "").trim();

  const isRefusedAction = (text) => { const t = norm(text); return !t || SUBMIT_RE.test(t); };
  const isSafeNextAction = (text) => { const t = norm(text); return !!t && !isRefusedAction(t) && NEXT_RE.test(t); };
  const isRefusedCheckbox = (label) => CONSENT_RE.test(norm(label));
  const isRefusedField = (kind, label) => {
    const k = String(kind || "").toLowerCase();
    if (k === "password") return "refused_password";
    if (k === "checkbox" && isRefusedCheckbox(label)) return "refused_consent";
    return null;
  };

  function matchOption(want, options) {
    if (!Array.isArray(options) || !options.length) return null;
    const w = norm(want);
    if (!w) return null;
    const trimmed = options.map(norm).filter(Boolean);
    for (const o of trimmed) if (o === w) return o;
    const wk = normKey(w);
    for (const o of trimmed) if (normKey(o) === wk) return o;
    return null;
  }

  function coerceFillMap(input) {
    const out = [];
    if (Array.isArray(input)) {
      for (const x of input) if (x && typeof x.id === "string" && x.value != null) out.push([x.id, x.value]);
    } else if (input && typeof input === "object") {
      for (const [k, v] of Object.entries(input)) {
        if (v == null) continue;
        if (typeof v === "object" && "value" in v) { if (v.value != null) out.push([k, v.value]); }
        else out.push([k, v]);
      }
    }
    return out;
  }

  function detectAts(doc, win) {
    const host = String((win && win.location && win.location.hostname) || "").toLowerCase();
    const byHost = [
      ["greenhouse.io", "greenhouse"], ["lever.co", "lever"], ["ashbyhq.com", "ashby"],
      ["myworkdayjobs.com", "workday"], ["myworkdaysite.com", "workday"], ["workday.com", "workday"],
      ["smartrecruiters.com", "smartrecruiters"], ["workable.com", "workable"], ["icims.com", "icims"],
    ];
    for (const [h, name] of byHost) if (host.includes(h)) return name;
    if (doc && doc.querySelector) {
      const byDom = [
        ['[data-automation-id^="formField"]', "workday"],
        ["#application_form, .select__control", "greenhouse"],
        [".application-form .application-question", "lever"],
        ['[class*="ashby-application"]', "ashby"],
        ['[data-ui="application-form"]', "workable"],
        ["oc-input, .sr-application-form", "smartrecruiters"],
        ["#icims_content_iframe, .iCIMS_MainWrapper", "icims"],
      ];
      for (const [sel, name] of byDom) if (doc.querySelector(sel)) return name;
    }
    return "other";
  }

  function createInstance(doc, win) {
    const registry = new Map();
    let seq = 0;
    const getDoc = () => doc || (typeof document !== "undefined" ? document : null);
    const getWin = () => win || (typeof window !== "undefined" ? window : null);
    const textOf = (el) => norm(el ? (el.innerText != null ? el.innerText : el.textContent) : "");

    function isVisible(el) {
      if (!el || el.hidden) return false;
      if (el.getAttribute && el.getAttribute("aria-hidden") === "true") return false;
      if (el.style && (el.style.display === "none" || el.style.visibility === "hidden")) return false;
      if ("offsetParent" in el && el.offsetParent === null && String(el.tagName || "").toUpperCase() !== "BODY") {
        if (!el.style || el.style.position !== "fixed") return false;
      }
      return true;
    }

    function findSection(el) {
      let cur = el;
      for (let i = 0; i < 8 && cur; i++) {
        const fs = cur.closest ? cur.closest("fieldset, section, [data-automation-id]") : null;
        if (fs && fs.querySelector) {
          const h = fs.querySelector('legend, h1, h2, h3, h4, [data-automation-id="formSectionHeader"]');
          if (h && h !== el) { const t = normalizeLabel(textOf(h)); if (t && t.length <= 80) return t; }
        }
        cur = cur.parentElement;
      }
      return "";
    }

    function labelFor(el, container) {
      const d = getDoc();
      if (el.getAttribute) {
        const al = el.getAttribute("aria-label");
        if (al) return normalizeLabel(al);
        const alb = el.getAttribute("aria-labelledby");
        if (alb && d && d.getElementById) {
          const parts = alb.split(/\s+/).map((id) => textOf(d.getElementById(id))).filter(Boolean);
          if (parts.length) return normalizeLabel(parts.join(" "));
        }
      }
      if (el.id && d && d.querySelector) {
        const lbl = d.querySelector('label[for="' + String(el.id).replace(/"/g, '\\"') + '"]');
        if (lbl) return normalizeLabel(textOf(lbl));
      }
      const wrap = el.closest ? el.closest("label") : null;
      if (wrap) return normalizeLabel(textOf(wrap));
      const scope = container || (el.closest ? el.closest('.field, .application-question, .form-group, [data-automation-id^="formField"]') : null);
      if (scope && scope.querySelector) {
        const lbl = scope.querySelector("label, legend, .application-label");
        if (lbl) return normalizeLabel(textOf(lbl));
      }
      if (el.getAttribute && el.getAttribute("placeholder")) return normalizeLabel(el.getAttribute("placeholder"));
      return normalizeLabel(el.name || el.id || "");
    }

    function isRequired(el, container) {
      if (el.required || (el.getAttribute && el.getAttribute("aria-required") === "true")) return true;
      const scope = container || (el.closest ? el.closest('.field, .application-question, [data-automation-id^="formField"]') : null);
      if (scope && scope.querySelector) {
        if (scope.querySelector('[aria-required="true"], .required, .asterisk')) return true;
        const lbl = scope.querySelector("label, legend");
        if (lbl && /\*/.test(textOf(lbl))) return true;
      }
      return false;
    }

    function trimOpts(list) {
      const seen = new Set(), out = [];
      for (const raw of list) {
        const t = norm(raw);
        if (!t || /^select\s*(one|\.\.\.)?$/i.test(t) || t === "--") continue;
        if (!seen.has(t)) { seen.add(t); out.push(t); if (out.length >= MAX_OPTS) break; }
      }
      return out;
    }

    function readValue(s) {
      const { el, kind, radios, container } = s;
      if (kind === "radio") {
        const checked = (radios || []).find((r) => r.checked);
        return checked ? (labelFor(checked, checked.parentElement) || norm(checked.value)) : "";
      }
      if (kind === "checkbox") return el.checked ? "checked" : "";
      if (kind === "select") {
        const opt = el.options && el.selectedIndex >= 0 ? el.options[el.selectedIndex] : null;
        const txt = opt ? textOf(opt) : norm(el.value);
        return /^select\s*(one|\.\.\.)?$/i.test(txt) ? "" : txt;
      }
      if (kind === "combobox") {
        if (el.tagName && el.tagName.toUpperCase() === "BUTTON") {
          const t = textOf(el);
          return /^select\s*one$/i.test(t) ? "" : t;
        }
        if (container && container.querySelectorAll) {
          const chips = [...container.querySelectorAll('[data-automation-id="selectedItem"], .select__single-value')].map(textOf).filter(Boolean);
          if (chips.length) return chips.join(", ");
        }
        return norm(el.value || textOf(el));
      }
      if (kind === "file") {
        if (el.files && el.files.length) return el.files[0].name || "(file)";
        if (container && /successfully uploaded|\.pdf/i.test(textOf(container))) return "(file uploaded)";
        return "";
      }
      return norm(el.value);
    }

    function reg(spec) {
      const id = "ih_" + seq++;
      registry.set(id, spec);
      const out = { id, label: spec.label, kind: spec.kind, required: !!spec.required, value: readValue(spec) };
      if (spec.options && spec.options.length) out.options = spec.options;
      if (spec.section) out.section = spec.section;
      return out;
    }

    function detectFrames(d) {
      const frames = [];
      for (const f of [...(d.querySelectorAll ? d.querySelectorAll("iframe") : [])]) {
        if (!isVisible(f)) continue;
        const src = String((f.getAttribute && f.getAttribute("src")) || f.src || "");
        const title = String((f.getAttribute && f.getAttribute("title")) || f.title || "");
        const id = String(f.id || "");
        if (FRAME_SRC_RE.test(src) || /icims|greenhouse|application|job/i.test(id + " " + title)) {
          frames.push({ src: src.slice(0, 200), title: title.slice(0, 80), id: id.slice(0, 80) });
        }
      }
      return frames;
    }

    function scanWorkday(d, ats) {
      const fields = [];
      for (const c of [...d.querySelectorAll('[data-automation-id^="formField"]')]) {
        if (!isVisible(c)) continue;
        const label = labelFor(c, c), required = isRequired(c, c), section = findSection(c);
        const lb = c.querySelector('button[aria-haspopup="listbox"]');
        if (lb) { fields.push(reg({ el: lb, container: c, label, kind: "combobox", required, options: [], section, ats })); continue; }
        const fileEl = c.querySelector('input[type="file"]');
        if (fileEl) { fields.push(reg({ el: fileEl, container: c, label: label || "Resume", kind: "file", required, options: [], section, ats })); continue; }
        const radios = [...c.querySelectorAll('input[type="radio"]')];
        if (radios.length) {
          fields.push(reg({ el: radios[0], radios, container: c, label, kind: "radio", required, options: trimOpts(radios.map((r) => labelFor(r, r.parentElement) || r.value)), section, ats }));
          continue;
        }
        const checks = [...c.querySelectorAll('input[type="checkbox"]')];
        if (checks.length) {
          for (const cb of checks) fields.push(reg({ el: cb, container: c, label: labelFor(cb, cb.parentElement) || label, kind: "checkbox", required, options: [], section, ats }));
          continue;
        }
        const prompt = c.querySelector('input[data-uxi-widget-type="selectinput"], input[role="combobox"]');
        if (prompt) { fields.push(reg({ el: prompt, container: c, label, kind: "combobox", required, options: [], section, ats })); continue; }
        const dateYear = c.querySelector('[data-automation-id="dateSectionYear-input"]');
        if (dateYear) { fields.push(reg({ el: dateYear, container: c, label, kind: "date", required, options: [], section, ats })); continue; }
        const inp = c.querySelector('textarea, input:not([type="hidden"]):not([type="password"]):not([type="file"]):not([type="submit"]):not([type="button"])');
        if (inp) {
          const tag = String(inp.tagName || "").toUpperCase(), t = String(inp.type || "text").toLowerCase();
          const kind = tag === "TEXTAREA" ? "textarea" : (["email", "tel", "url", "date"].includes(t) ? t : "text");
          fields.push(reg({ el: inp, container: c, label, kind, required, options: [], section, ats }));
        }
      }
      return fields;
    }

    function scanGeneric(d, ats) {
      const fields = [], seenRadios = new Set(), seenEls = new Set();
      for (const el of [...d.querySelectorAll('input[role="combobox"], [role="combobox"]:not(select)')]) {
        if (!isVisible(el) || seenEls.has(el)) continue;
        seenEls.add(el);
        const container = el.closest ? (el.closest(".field, .select, .application-question, .form-group") || el.parentElement) : el.parentElement;
        const optNodes = container && container.querySelectorAll ? [...container.querySelectorAll('[role="option"]')] : [];
        fields.push(reg({ el, container, label: labelFor(el, container), kind: "combobox", required: isRequired(el, container), options: trimOpts(optNodes.map(textOf)), section: findSection(el), ats }));
      }
      for (const el of [...d.querySelectorAll("input, textarea, select")]) {
        if (seenEls.has(el)) continue;
        const tag = String(el.tagName || "").toUpperCase(), type = String(el.type || "text").toLowerCase();
        if (tag === "INPUT" && ["hidden", "password", "submit", "button", "reset", "image"].includes(type)) continue;
        if (type !== "file" && !isVisible(el)) continue;
        if (tag === "INPUT" && type === "radio") {
          const key = el.name || el.id;
          if (key && seenRadios.has(key)) continue;
          if (key) seenRadios.add(key);
          const radios = key ? [...d.querySelectorAll('input[type="radio"]')].filter((r) => r.name === key && isVisible(r)) : [el];
          const container = el.closest ? (el.closest("fieldset, .application-question, .field, .form-group") || el.parentElement) : el.parentElement;
          const gl = (container && container.querySelector && textOf(container.querySelector("legend, .application-label, label"))) || labelFor(el, container);
          fields.push(reg({ el, radios, container, label: normalizeLabel(gl), kind: "radio", required: radios.some((r) => isRequired(r, container)), options: trimOpts(radios.map((r) => labelFor(r, r.parentElement) || r.value)), section: findSection(el), ats }));
          continue;
        }
        const container = el.closest ? (el.closest(".application-question, .field, .form-group, fieldset") || el.parentElement) : el.parentElement;
        const kind = tag === "TEXTAREA" ? "textarea" : tag === "SELECT" ? "select" : (["email", "tel", "url", "checkbox", "file", "date"].includes(type) ? type : "text");
        const options = tag === "SELECT" ? trimOpts([...(el.options || [])].map(textOf)) : [];
        fields.push(reg({ el, container, label: labelFor(el, container), kind, required: isRequired(el, container), options, section: findSection(el), ats }));
      }
      return fields;
    }

    function scan() {
      const d = getDoc(), w = getWin();
      registry.clear(); seq = 0;
      const ats = detectAts(d, w), frames = detectFrames(d);
      const fields = ats === "workday" ? scanWorkday(d, ats) : scanGeneric(d, ats);
      const out = { ats, frame: frames.length > 0 && (fields.length === 0 || ats === "icims"), fields };
      if (frames.length) out.frames = frames;
      return out;
    }

    function setNativeValue(el, value) {
      const w = getWin(), tag = String(el.tagName || "").toUpperCase();
      const proto = tag === "TEXTAREA" ? (w && w.HTMLTextAreaElement && w.HTMLTextAreaElement.prototype) : (w && w.HTMLInputElement && w.HTMLInputElement.prototype);
      const desc = proto ? Object.getOwnPropertyDescriptor(proto, "value") : null;
      if (desc && typeof desc.set === "function") desc.set.call(el, String(value));
      else el.value = String(value);
      if (typeof el.dispatchEvent === "function") {
        const Ev = (w && w.Event) || (typeof Event !== "undefined" ? Event : function (t) { return { type: t }; });
        for (const ev of ["input", "change", "blur"]) { try { el.dispatchEvent(new Ev(ev, { bubbles: true })); } catch (_e) {} }
      }
    }

    function visibleOptions(d) {
      return [...(d.querySelectorAll ? d.querySelectorAll('[role="option"], [data-automation-id="promptOption"]') : [])].filter((o) => {
        if (!isVisible(o)) return false;
        const al = (o.getAttribute && o.getAttribute("aria-label")) || "";
        return !/press delete/i.test(al) && !(o.closest && o.closest('[data-automation-id="selectedItem"]'));
      });
    }

    async function pickListbox(d, el, want) {
      if (el.scrollIntoView) try { el.scrollIntoView({ block: "center" }); } catch (_e) {}
      const before = visibleOptions(d).length;
      if (typeof el.click === "function") el.click();
      let opts = visibleOptions(d);
      if (!opts.length && typeof el.dispatchEvent === "function") {
        const ME = (getWin() && getWin().MouseEvent) || (typeof MouseEvent !== "undefined" ? MouseEvent : null);
        if (ME) for (const t of ["mousedown", "mouseup", "click"]) try { el.dispatchEvent(new ME(t, { bubbles: true })); } catch (_e) {}
      }
      for (let i = 0; i < 6 && (!opts.length || (before > 0 && opts.length < before)); i++) {
        await sleep(40);
        opts = visibleOptions(d);
      }
      if (!opts.length) return { status: "needs_click", reason: "no_options_opened" };
      const texts = opts.map(textOf);
      const hitText = matchOption(want, texts);
      if (!hitText) { if (typeof el.click === "function") el.click(); return { status: "failed", reason: "option_not_found" }; }
      const hit = opts[texts.indexOf(hitText)];
      if (isRefusedAction(textOf(hit))) return { status: "failed", reason: "refused_submit" };
      hit.click();
      if (d.activeElement && typeof d.activeElement.blur === "function") d.activeElement.blur();
      return { status: "ok" };
    }

    async function fill(map) {
      const d = getDoc(), ok = [], failed = [], needs_click = [], readback = {};
      for (const [id, rawVal] of coerceFillMap(map)) {
        const s = registry.get(id);
        if (!s) { failed.push({ id, reason: "unknown_id" }); continue; }
        const refused = isRefusedField(s.kind, s.label);
        if (refused) { failed.push({ id, label: s.label, reason: refused }); readback[id] = readValue(s); continue; }
        const elType = String((s.el && s.el.type) || "").toLowerCase();
        if (elType === "password") { failed.push({ id, label: s.label, reason: "refused_password" }); continue; }
        if (elType === "submit") { failed.push({ id, label: s.label, reason: "refused_submit" }); continue; }

        const val = String(rawVal);
        if (s.kind === "file") {
          needs_click.push({ id, label: s.label, value: val, hint: "file_upload" });
        } else if (s.ats === "workday" && TEXT_KINDS.has(s.kind)) {
          needs_click.push({ id, label: s.label, value: val, hint: "focus_and_type" });
        } else if (TEXT_KINDS.has(s.kind)) {
          setNativeValue(s.el, val); ok.push(id);
        } else if (s.kind === "select") {
          const opts = [...(s.el.options || [])];
          const hitText = matchOption(val, opts.map(textOf));
          const hit = hitText ? opts.find((o) => textOf(o) === hitText) : opts.find((o) => norm(o.value) === norm(val));
          if (!hit) failed.push({ id, label: s.label, reason: "option_not_found" });
          else { s.el.value = hit.value; if (typeof s.el.selectedIndex === "number") s.el.selectedIndex = opts.indexOf(hit); setNativeValue(s.el, hit.value); ok.push(id); }
        } else if (s.kind === "radio") {
          const radios = s.radios || [s.el];
          const labels = radios.map((r) => labelFor(r, r.parentElement) || norm(r.value));
          const hitText = matchOption(val, labels);
          const idx = hitText ? labels.indexOf(hitText) : -1;
          if (idx < 0) failed.push({ id, label: s.label, reason: "option_not_found" });
          else if (isRefusedCheckbox(labels[idx])) failed.push({ id, label: s.label, reason: "refused_consent" });
          else { radios[idx].checked = true; if (typeof radios[idx].click === "function") radios[idx].click(); ok.push(id); }
        } else if (s.kind === "checkbox") {
          const wantCheck = /^(true|yes|1|checked)$/i.test(val) || normKey(val) === normKey(s.label);
          if (Boolean(s.el.checked) !== wantCheck) { if (typeof s.el.click === "function") s.el.click(); else s.el.checked = wantCheck; }
          ok.push(id);
        } else if (s.kind === "combobox") {
          const r = await pickListbox(d, s.el, val);
          if (r.status === "ok") ok.push(id);
          else if (r.status === "needs_click") needs_click.push({ id, label: s.label, value: val, hint: "open_and_pick" });
          else failed.push({ id, label: s.label, reason: r.reason });
        } else {
          failed.push({ id, label: s.label, reason: "unsupported_kind" });
        }
        readback[id] = readValue(s);
      }
      return { ok, failed, needs_click, readback };
    }

    function focus(idOrLabel) {
      let s = registry.get(idOrLabel);
      if (!s) { const n = normKey(idOrLabel); for (const v of registry.values()) if (normKey(v.label).includes(n)) { s = v; break; } }
      if (!s || !s.el) return { ok: false, reason: "not_found" };
      if (String(s.el.type || "").toLowerCase() === "password") return { ok: false, reason: "refused_password" };
      if (s.el.scrollIntoView) try { s.el.scrollIntoView({ block: "center" }); } catch (_e) {}
      if (typeof s.el.focus === "function") s.el.focus();
      if (typeof s.el.select === "function") try { s.el.select(); } catch (_e) {}
      return { ok: true, id: s.label };
    }

    function clickOpt(text) {
      const d = getDoc();
      if (isRefusedAction(text)) return { ok: false, reason: "refused_submit" };
      const opts = visibleOptions(d), texts = opts.map(textOf), hitText = matchOption(text, texts);
      if (!hitText) return { ok: false, reason: "option_not_found", options: texts.slice(0, 20) };
      const hit = opts[texts.indexOf(hitText)];
      if (isRefusedAction(textOf(hit))) return { ok: false, reason: "refused_submit" };
      hit.click();
      return { ok: true, clicked: hitText };
    }

    function clickNext() {
      const d = getDoc();
      const btns = [...(d.querySelectorAll ? d.querySelectorAll('button, input[type="button"], input[type="submit"], a[role="button"]') : [])];
      let sawRefused = false;
      for (const b of btns) {
        if (!isVisible(b) || b.disabled) continue;
        const label = textOf(b) || norm(b.value) || norm(b.getAttribute && b.getAttribute("aria-label"));
        if (isRefusedAction(label)) { sawRefused = true; continue; }
        if (isSafeNextAction(label)) { b.click(); return { ok: true, clicked: label }; }
      }
      return { ok: false, refused: sawRefused, reason: sawRefused ? "refused_submit" : "no_next_button" };
    }

    return {
      _busy: false, _out: null,
      norm, normalizeLabel, isRefusedAction, isSafeNextAction, isRefusedCheckbox, isRefusedField,
      matchOption, coerceFillMap, detectAts, scan, fill, focus, clickOpt, clickNext,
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

  const IH = createInstance(null, null);
  if (typeof module !== "undefined" && module.exports) module.exports = IH;
  if (root) root.IH = IH;
  return "IH ready";
})(typeof window !== "undefined" ? window : globalThis);
