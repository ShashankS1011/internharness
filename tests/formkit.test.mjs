import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const IH = require("../internharness/agent/skills/ih-apply/assets/formkit.js");

// Minimal zero-dependency DOM fixture builder for ATS layout tests.
class FakeElement {
  constructor(tag, attrs = {}, children = []) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    for (const [k, v] of Object.entries(attrs)) this.attrs[k.toLowerCase()] = v;
    this.id = attrs.id || "";
    this.name = attrs.name || "";
    this.type = attrs.type || (this.tagName === "INPUT" ? "text" : "");
    this.value = attrs.value != null ? String(attrs.value) : "";
    this.checked = Boolean(attrs.checked);
    this.required = Boolean(attrs.required);
    this.disabled = Boolean(attrs.disabled);
    this.hidden = Boolean(attrs.hidden);
    this.style = attrs.style || {};
    this.offsetParent = attrs.offsetParent !== undefined ? attrs.offsetParent : {};
    this.parentElement = null;
    this.children = [];
    this._text = attrs.text || "";
    this.events = [];
    this.clicked = false;
    this.focused = false;
    this.onClick = attrs.onClick || null;
    for (const child of children) this.appendChild(child);
    if (this.tagName === "SELECT") {
      this.options = this.children.filter((c) => c.tagName === "OPTION");
      this.selectedIndex = this.options.length ? 0 : -1;
      if (this.options.length && !this.value) this.value = this.options[0].value;
    }
  }
  appendChild(child) {
    child.parentElement = this;
    this.children.push(child);
    if (this.tagName === "SELECT") {
      this.options = this.children.filter((c) => c.tagName === "OPTION");
    }
    return child;
  }
  getAttribute(k) {
    const key = k.toLowerCase();
    return key in this.attrs ? String(this.attrs[key]) : null;
  }
  get textContent() {
    if (this._text) return this._text;
    return this.children.map((c) => c.textContent).join(" ");
  }
  get innerText() { return this.textContent; }
  set innerText(v) { this._text = String(v); }
  dispatchEvent(ev) { this.events.push(ev.type); return true; }
  focus() { this.focused = true; }
  blur() { this.focused = false; }
  click() {
    this.clicked = true;
    if (this.tagName === "INPUT" && this.type === "checkbox") this.checked = !this.checked;
    if (this.tagName === "INPUT" && this.type === "radio") this.checked = true;
    if (typeof this.onClick === "function") this.onClick(this);
  }
  matches(selector) {
    return selector.split(",").some((part) => matchSimple(this, part.trim()));
  }
  closest(selector) {
    let cur = this;
    while (cur) {
      if (cur.matches(selector)) return cur;
      cur = cur.parentElement;
    }
    return null;
  }
  querySelectorAll(selector) {
    const out = [];
    const walk = (node) => {
      for (const c of node.children) {
        if (c.matches(selector)) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
}

function matchSimple(el, sel) {
  if (!sel) return false;
  // Support basic descendant selector "a b"
  const parts = sel.split(/\s+/).filter(Boolean);
  if (parts.length > 1) {
    if (!matchAtom(el, parts[parts.length - 1])) return false;
    let cur = el.parentElement;
    let idx = parts.length - 2;
    while (cur && idx >= 0) {
      if (matchAtom(cur, parts[idx])) idx--;
      cur = cur.parentElement;
    }
    return idx < 0;
  }
  return matchAtom(el, parts[0]);
}

function matchAtom(el, atom) {
  let rest = atom;
  // Handle :not(...)
  const nots = [];
  rest = rest.replace(/:not\(([^)]+)\)/g, (_m, inner) => { nots.push(inner.trim()); return ""; });
  for (const n of nots) if (matchAtom(el, n)) return false;

  // Attribute selectors [k], [k="v"], [k^="v"], [k*="v"]
  const attrRe = /\[([^\]=^*]+)(?:(\^=|\*=|=)["']?([^\]"']*)["']?)?\]/g;
  let m;
  while ((m = attrRe.exec(rest)) !== null) {
    const [, k, op, val] = m;
    const actual = k === "type" ? el.type : (k === "for" ? el.getAttribute("for") : el.getAttribute(k));
    if (actual == null) return false;
    if (op === "=" && actual !== val) return false;
    if (op === "^=" && !actual.startsWith(val)) return false;
    if (op === "*=" && !actual.includes(val)) return false;
  }
  rest = rest.replace(attrRe, "");

  // Classes .foo
  const clsMatches = [...rest.matchAll(/\.([a-zA-Z0-9_-]+)/g)].map((x) => x[1]);
  if (clsMatches.length) {
    const classes = String(el.getAttribute("class") || "").split(/\s+/);
    for (const c of clsMatches) if (!classes.includes(c)) return false;
  }
  rest = rest.replace(/\.[a-zA-Z0-9_-]+/g, "");

  // ID #bar
  const idMatch = rest.match(/#([a-zA-Z0-9_-]+)/);
  if (idMatch && el.id !== idMatch[1]) return false;
  rest = rest.replace(/#[a-zA-Z0-9_-]+/g, "");

  // Tag name
  if (rest && rest !== "*" && el.tagName !== rest.toUpperCase()) return false;
  return true;
}

function makeDoc(children, hostname = "example.com") {
  const root = new FakeElement("body", {}, children);
  const doc = {
    body: root,
    activeElement: null,
    querySelectorAll: (s) => root.querySelectorAll(s),
    querySelector: (s) => root.querySelector(s),
    getElementById: (id) => root.querySelectorAll("*").find((e) => e.id === id) || null,
  };
  const win = { location: { hostname } };
  return { doc, win, root };
}

const el = (tag, attrs, children) => new FakeElement(tag, attrs, children);

describe("formkit pure helpers and refusals", () => {
  it("normalizes whitespace and labels", () => {
    assert.equal(IH.norm("  Hello   world \n "), "Hello world");
    assert.equal(IH.normalizeLabel("First Name *"), "First Name");
    assert.equal(IH.normalizeLabel("Email Address (Required)"), "Email Address");
  });

  it("refuses all submit-like actions and only allows safe next controls", () => {
    for (const text of [
      "Submit", "Submit Application", "Apply", "Apply Now",
      "Send Application", "Finish", "Complete Application", "",
    ]) {
      assert.equal(IH.isRefusedAction(text), true, `Expected refused: ${text}`);
      assert.equal(IH.isSafeNextAction(text), false, `Expected not safe next: ${text}`);
    }
    for (const text of ["Save and Continue", "Save & Continue", "Continue", "Next", "Next Step"]) {
      assert.equal(IH.isRefusedAction(text), false, `Expected allowed: ${text}`);
      assert.equal(IH.isSafeNextAction(text), true, `Expected safe next: ${text}`);
    }
  });

  it("refuses consent, terms, privacy, signature, and AI-use checkboxes", () => {
    for (const lbl of [
      "I agree to the Terms and Conditions",
      "I consent to data processing",
      "Privacy Policy acknowledgment",
      "I certify all statements are true",
      "Electronic signature",
      "Candidate AI Usage Attestation",
      "AI-use pledge",
    ]) {
      assert.equal(IH.isRefusedCheckbox(lbl), true, `Expected refused checkbox: ${lbl}`);
      assert.equal(IH.isRefusedField("checkbox", lbl), "refused_consent");
    }
    assert.equal(IH.isRefusedCheckbox("Nationwide relocation"), false);
    assert.equal(IH.isRefusedField("password", "Account Password"), "refused_password");
  });

  it("matches options strictly without near-misses", () => {
    assert.equal(IH.matchOption("Yes", ["No", "Yes"]), "Yes");
    assert.equal(IH.matchOption("decline to self-identify", ["Male", "Female", "Decline to Self-Identify"]), "Decline to Self-Identify");
    assert.equal(IH.matchOption("Decline to self-identify", ["Yes", "No"]), null);
  });

  it("coerces map objects and ih_apply_prepare answer arrays", () => {
    assert.deepEqual(
      IH.coerceFillMap([
        { id: "ih_0", value: "Jane", reason: null },
        { id: "ih_1", value: null, reason: "consent" },
      ]),
      [["ih_0", "Jane"]],
    );
    assert.deepEqual(
      IH.coerceFillMap({ ih_0: "Jane", ih_1: { value: "Doe" }, ih_2: null }),
      [["ih_0", "Jane"], ["ih_1", "Doe"]],
    );
  });

  it("detects all supported ATS platforms by hostname", () => {
    const cases = [
      ["job-boards.greenhouse.io", "greenhouse"],
      ["jobs.lever.co", "lever"],
      ["jobs.ashbyhq.com", "ashby"],
      ["acme.wd5.myworkdayjobs.com", "workday"],
      ["jobs.smartrecruiters.com", "smartrecruiters"],
      ["apply.workable.com", "workable"],
      ["careers-acme.icims.com", "icims"],
      ["careers.example.org", "other"],
    ];
    for (const [host, expected] of cases) {
      assert.equal(IH.detectAts(null, { location: { hostname: host } }), expected);
    }
  });
});

describe("formkit ATS fixture scanning, filling, and built-in refusals", () => {
  it("scans and fills Greenhouse with react-select, skips passwords, refuses consent & submit", async () => {
    let menuVisible = false;
    const optYes = el("div", { role: "option", text: "Yes", offsetParent: null });
    const optNo = el("div", { role: "option", text: "No", offsetParent: null });
    const comboValue = el("div", { class: "select__single-value", text: "" });
    const comboInput = el("input", {
      id: "auth_combo", role: "combobox", "aria-label": "Authorized to work in the US*",
      onClick() { menuVisible = true; optYes.offsetParent = {}; optNo.offsetParent = {}; },
    });
    optYes.onClick = () => { comboValue.innerText = "Yes"; };

    const submitBtn = el("button", { type: "submit", text: "Submit Application" });
    const consentCb = el("input", { id: "terms", type: "checkbox" });
    const { doc, win } = makeDoc([
      el("form", { id: "application_form" }, [
        el("div", { class: "field" }, [
          el("label", { for: "first_name", text: "First Name *" }),
          el("input", { id: "first_name", type: "text", required: true }),
        ]),
        el("div", { class: "field" }, [
          el("label", { for: "email", text: "Email *" }),
          el("input", { id: "email", type: "email", required: true }),
        ]),
        el("div", { class: "field" }, [
          el("label", { for: "pw", text: "Password" }),
          el("input", { id: "pw", type: "password" }),
        ]),
        el("input", { type: "hidden", name: "csrf", value: "tok" }),
        el("div", { class: "field" }, [
          el("div", { class: "select__control" }, [comboInput, comboValue, optYes, optNo]),
        ]),
        el("div", { class: "field" }, [
          el("label", { for: "resume", text: "Resume/CV" }),
          el("input", { id: "resume", type: "file", offsetParent: null }),
        ]),
        el("div", { class: "field" }, [
          el("label", { for: "terms", text: "I agree to the Privacy Policy and Terms" }),
          consentCb,
        ]),
        submitBtn,
      ]),
    ], "job-boards.greenhouse.io");

    const kit = IH._withDom(doc, win);
    const scanned = kit.scan();
    assert.equal(scanned.ats, "greenhouse");
    assert.equal(scanned.frame, false);
    assert.equal(scanned.fields.some((f) => f.label === "Password"), false);
    assert.equal(scanned.fields.some((f) => f.label === "csrf"), false);

    const byLabel = Object.fromEntries(scanned.fields.map((f) => [f.label, f]));
    assert.equal(byLabel["First Name"].kind, "text");
    assert.equal(byLabel["First Name"].required, true);
    assert.equal(byLabel["Authorized to work in the US"].kind, "combobox");
    assert.equal(byLabel["Resume/CV"].kind, "file");

    const res = await kit.fill([
      { id: byLabel["First Name"].id, value: "Jane", reason: null },
      { id: byLabel["Email"].id, value: "jane@example.edu", reason: null },
      { id: byLabel["Authorized to work in the US"].id, value: "Yes", reason: null },
      { id: byLabel["Resume/CV"].id, value: "/tmp/resume.pdf", reason: null },
      { id: byLabel["I agree to the Privacy Policy and Terms"].id, value: "true", reason: null },
    ]);

    assert.equal(menuVisible, true);
    assert.deepEqual(res.ok, [
      byLabel["First Name"].id,
      byLabel["Email"].id,
      byLabel["Authorized to work in the US"].id,
    ]);
    assert.equal(res.readback[byLabel["First Name"].id], "Jane");
    assert.equal(res.readback[byLabel["Authorized to work in the US"].id], "Yes");
    assert.equal(res.needs_click.length, 1);
    assert.equal(res.needs_click[0].hint, "file_upload");
    assert.equal(res.failed.length, 1);
    assert.equal(res.failed[0].reason, "refused_consent");
    assert.equal(consentCb.checked, false);

    // Built-in submit refusal
    const nextRes = kit.clickNext();
    assert.equal(nextRes.ok, false);
    assert.equal(nextRes.refused, true);
    assert.equal(nextRes.reason, "refused_submit");
    assert.equal(submitBtn.clicked, false);
  });

  it("handles Workday formFields, listbox buttons, focus_and_type, and Save and Continue vs Submit", async () => {
    const selectedChip = el("div", { "data-automation-id": "selectedItem" }, [
      el("div", { role: "option", "aria-label": "Old Chip, press delete to clear value", text: "Old Chip" }),
    ]);
    const optNo = el("div", { role: "option", text: "No", offsetParent: null });
    const optYes = el("div", { role: "option", text: "Yes", offsetParent: null });
    const lbBtn = el("button", {
      "aria-haspopup": "listbox", text: "Select One",
      onClick() { optNo.offsetParent = {}; optYes.offsetParent = {}; },
    });
    optNo.onClick = () => { lbBtn.innerText = "No"; };

    const firstInp = el("input", { id: "wd_first", type: "text" });
    const saveNextBtn = el("button", { text: "Save and Continue" });
    const submitBtn = el("button", { text: "Submit" });

    const { doc, win } = makeDoc([
      selectedChip,
      el("div", { "data-automation-id": "formField-legalNameSection_firstName" }, [
        el("label", { for: "wd_first", text: "First Name *" }),
        firstInp,
      ]),
      el("div", { "data-automation-id": "formField-sponsorship" }, [
        el("label", { text: "Will you require sponsorship? *" }),
        lbBtn,
      ]),
      optNo, optYes,
      saveNextBtn,
      submitBtn,
    ], "acme.wd5.myworkdayjobs.com");

    const kit = IH._withDom(doc, win);
    const scanned = kit.scan();
    assert.equal(scanned.ats, "workday");
    const byLabel = Object.fromEntries(scanned.fields.map((f) => [f.label, f]));
    assert.equal(byLabel["First Name"].kind, "text");
    assert.equal(byLabel["Will you require sponsorship?"].kind, "combobox");

    // Async run/result pattern
    assert.equal(kit.run("fill", {
      [byLabel["First Name"].id]: "Jane",
      [byLabel["Will you require sponsorship?"].id]: "No",
    }), "started fill");
    await new Promise((r) => setTimeout(r, 20));
    const res = kit.result();
    assert.deepEqual(res.ok, [byLabel["Will you require sponsorship?"].id]);
    assert.equal(res.readback[byLabel["Will you require sponsorship?"].id], "No");
    // Workday text inputs must NOT be scripted via native setter
    assert.equal(firstInp.value, "");
    assert.equal(res.needs_click.length, 1);
    assert.equal(res.needs_click[0].hint, "focus_and_type");

    assert.equal(kit.focus(byLabel["First Name"].id).ok, true);
    assert.equal(firstInp.focused, true);

    // Safe Save and Continue works; Submit is never clicked
    const nextRes = kit.clickNext();
    assert.equal(nextRes.ok, true);
    assert.equal(nextRes.clicked, "Save and Continue");
    assert.equal(saveNextBtn.clicked, true);
    assert.equal(submitBtn.clicked, false);
  });

  it("handles Lever, Ashby, Workable, SmartRecruiters, and iframe ATS layouts", async () => {
    // Lever radio + textarea + submit refusal
    const rYes = el("input", { id: "r_yes", type: "radio", name: "auth", value: "Yes" });
    const rNo = el("input", { id: "r_no", type: "radio", name: "auth", value: "No" });
    const leverApply = el("button", { text: "Submit application" });
    const leverEnv = makeDoc([
      el("div", { class: "application-form" }, [
        el("div", { class: "application-question" }, [
          el("label", { class: "application-label", text: "Are you authorized to work?" }),
          el("label", { for: "r_yes", text: "Yes" }, [rYes]),
          el("label", { for: "r_no", text: "No" }, [rNo]),
        ]),
        el("div", { class: "application-question" }, [
          el("label", { for: "why", text: "Why Acme?" }),
          el("textarea", { id: "why" }),
        ]),
        leverApply,
      ]),
    ], "jobs.lever.co");
    const leverKit = IH._withDom(leverEnv.doc, leverEnv.win);
    const leverScan = leverKit.scan();
    assert.equal(leverScan.ats, "lever");
    assert.equal(leverScan.fields[0].kind, "radio");
    assert.deepEqual(leverScan.fields[0].options, ["Yes", "No"]);
    const leverFill = await leverKit.fill({ [leverScan.fields[0].id]: "Yes", [leverScan.fields[1].id]: "Great team." });
    assert.equal(leverFill.readback[leverScan.fields[0].id], "Yes");
    assert.equal(leverFill.readback[leverScan.fields[1].id], "Great team.");
    assert.equal(leverKit.clickNext().ok, false);
    assert.equal(leverApply.clicked, false);

    // Ashby select
    const ashbyEnv = makeDoc([
      el("div", { class: "ashby-application-form-field-entry" }, [
        el("label", { for: "deg", text: "Degree *" }),
        el("select", { id: "deg", required: true }, [
          el("option", { value: "", text: "Select one" }),
          el("option", { value: "bs", text: "Bachelor's Degree" }),
          el("option", { value: "ms", text: "Master's Degree" }),
        ]),
      ]),
    ], "jobs.ashbyhq.com");
    const ashbyKit = IH._withDom(ashbyEnv.doc, ashbyEnv.win);
    const ashbyScan = ashbyKit.scan();
    assert.equal(ashbyScan.ats, "ashby");
    assert.deepEqual(ashbyScan.fields[0].options, ["Bachelor's Degree", "Master's Degree"]);
    const ashbyFill = await ashbyKit.fill({ [ashbyScan.fields[0].id]: "Bachelor's Degree" });
    assert.equal(ashbyFill.readback[ashbyScan.fields[0].id], "Bachelor's Degree");

    // Workable + SmartRecruiters detection
    const workableEnv = makeDoc([
      el("form", { "data-ui": "application-form" }, [
        el("label", { for: "w_phone", text: "Phone" }),
        el("input", { id: "w_phone", type: "tel" }),
      ]),
    ], "apply.workable.com");
    assert.equal(IH._withDom(workableEnv.doc, workableEnv.win).scan().ats, "workable");

    const srEnv = makeDoc([
      el("div", { class: "sr-application-form" }, [
        el("label", { for: "sr_url", text: "LinkedIn" }),
        el("input", { id: "sr_url", type: "url" }),
      ]),
    ], "jobs.smartrecruiters.com");
    assert.equal(IH._withDom(srEnv.doc, srEnv.win).scan().ats, "smartrecruiters");

    // iCIMS iframe detection
    const icimsEnv = makeDoc([
      el("iframe", { id: "icims_content_iframe", src: "https://careers-acme.icims.com/jobs/1234/job?in_iframe=1", title: "iCIMS Content" }),
    ], "careers-acme.icims.com");
    const icimsScan = IH._withDom(icimsEnv.doc, icimsEnv.win).scan();
    assert.equal(icimsScan.ats, "icims");
    assert.equal(icimsScan.frame, true);
    assert.equal(icimsScan.frames.length, 1);

    // Embedded Greenhouse iframe detection on company career page
    const embGhEnv = makeDoc([
      el("iframe", { id: "grnhse_iframe", src: "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=42", title: "Greenhouse Job Board" }),
    ], "careers.acme.com");
    const embGhScan = IH._withDom(embGhEnv.doc, embGhEnv.win).scan();
    assert.equal(embGhScan.frame, true);
    assert.equal(embGhScan.frames.length, 1);
  });

  it("never clicks any submit-like button or option across all refusal phrases", () => {
    for (const label of [
      "Submit", "Submit Application", "Apply", "Apply Now",
      "Send Application", "Finish", "Complete", "Complete Application",
    ]) {
      const btn = el("button", { text: label });
      const opt = el("div", { role: "option", text: label });
      const env = makeDoc([btn, opt], "example.com");
      const kit = IH._withDom(env.doc, env.win);
      const nextRes = kit.clickNext();
      assert.equal(nextRes.ok, false, `clickNext must refuse ${label}`);
      assert.equal(nextRes.refused, true);
      assert.equal(btn.clicked, false, `button must not be clicked: ${label}`);
      const optRes = kit.clickOpt(label);
      assert.equal(optRes.ok, false, `clickOpt must refuse ${label}`);
      assert.equal(opt.clicked, false, `option must not be clicked: ${label}`);
    }
  });
});
