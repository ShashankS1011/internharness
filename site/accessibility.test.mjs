import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("./index.html", import.meta.url), "utf8");
const app = readFileSync(new URL("./app.js", import.meta.url), "utf8");
const css = readFileSync(new URL("./style.css", import.meta.url), "utf8");

function idsIn(source) {
  return Array.from(source.matchAll(/\bid="([^"]+)"/g), (match) => match[1]);
}

describe("site accessibility structure", () => {
  it("has unique ids and every static ARIA reference resolves", () => {
    const ids = idsIn(html);
    assert.equal(new Set(ids).size, ids.length, "duplicate id in index.html");
    const known = new Set(ids);
    for (const match of html.matchAll(/\baria-(?:controls|labelledby|describedby)="([^"]+)"/g)) {
      for (const id of match[1].split(/\s+/)) {
        assert.ok(known.has(id), `ARIA reference to missing id: ${id}`);
      }
    }
  });

  it("keeps a skip link to a focusable main landmark", () => {
    assert.match(html, /class="skip-link" href="#main-content"/);
    assert.match(html, /<main id="main-content"[^>]*tabindex="-1">/);
    assert.match(html, /<header[\s>]/);
    assert.match(html, /<nav[^>]*aria-label="Primary views">/);
    assert.match(html, /<footer[\s>]/);
  });

  it("gives both views and the results list headings", () => {
    assert.match(html, /<h1>Find internships/);
    assert.match(html, /<h2 class="sr-only">Matching postings<\/h2>/);
    assert.match(html, /<h2 class="sr-only">My list<\/h2>/);
  });

  it("labels every static form control", () => {
    const labelled = new Set(
      Array.from(html.matchAll(/<label[^>]*\bfor="([^"]+)"/g), (match) => match[1])
    );
    for (const match of html.matchAll(/<(?:input|select)[^>]*\bid="([^"]+)"[^>]*>/g)) {
      const [tag, id] = match;
      const wrappedInLabel = new RegExp(
        `<label[^>]*>[\\s\\S]*?\\bid="${id}"[\\s\\S]*?</label>`
      ).test(html);
      assert.ok(
        labelled.has(id) || wrappedInLabel || tag.includes("aria-label="),
        `unlabelled control: ${id}`
      );
    }
  });

  it("does not promise a menu pattern for the mixed utility panel", () => {
    assert.doesNotMatch(html, /role="menu(?:item)?"/);
    assert.match(html, /<summary id="actions-menu-trigger"[^>]*aria-label="More options">/);
    assert.match(app, /els\.actionsMenuTrigger\.focus\(\)/);
    assert.match(css, /label\.menu-item:focus-within/);
  });

  it("uses a complete tab pattern for the tracker lists", () => {
    const tabs = Array.from(html.matchAll(/<button[^>]*role="tab"[^>]*>/g), (match) => match[0]);
    assert.equal(tabs.length, 4);
    for (const tab of tabs) {
      assert.match(tab, /aria-controls="mylist-panel"/);
      assert.match(tab, /aria-selected="(?:true|false)"/);
    }
    assert.equal(tabs.filter((tab) => !tab.includes('tabindex="-1"')).length, 1);
    assert.match(html, /id="mylist-panel" role="tabpanel" aria-labelledby="tab-active" tabindex="0"/);
    assert.match(app, /e\.key === "ArrowRight"/);
    assert.match(app, /els\.myListPanel\.setAttribute\("aria-labelledby", btn\.id\)/);
  });

  it("uses radio semantics for single choice sort controls", () => {
    assert.match(html, /role="radiogroup" aria-label="Sort postings"/);
    assert.equal(Array.from(html.matchAll(/role="radio"/g)).length, 2);
    assert.match(app, /makeSingleChoiceGroup\(els\.sortNewest\.parentElement\)/);
    assert.match(app, /btn\.setAttribute\("role", "radio"\)/);
    assert.match(css, /\.sort-btn\[aria-checked="true"\]/);
  });

  it("exposes expandable state for the posted today toggle", () => {
    assert.match(
      html,
      /id="today-toggle-btn"[^>]*aria-expanded="false" aria-controls="today-list"/
    );
    assert.match(app, /els\.todayToggleBtn\.setAttribute\("aria-expanded"/);
  });

  it("keeps the preferences dialog labelled, described and trapped on visible controls", () => {
    assert.match(html, /role="dialog" aria-modal="true" aria-labelledby="onboarding-title" aria-describedby="onboarding-subtitle"/);
    assert.match(html, /id="onboarding-dots" aria-hidden="true"/);
    assert.match(app, /setBackgroundInert\(true\)/);
    assert.match(app, /getClientRects\(\)\.length > 0/);
    assert.match(app, /makeSingleChoiceGroup\(list, "Work authorization"\)/);
    assert.match(app, /makeSingleChoiceGroup\(list, "Location preference"\)/);
  });

  it("names repeated card controls with the posting they act on", () => {
    for (const name of ["saveBtn", "appliedBtn", "hideBtn"]) {
      assert.match(app, new RegExp(`${name}\\.setAttribute\\(\\s*"aria-label"`));
    }
    assert.match(app, /article\.setAttribute\("aria-labelledby", titleEl\.id\)/);
    assert.match(app, /btn\.setAttribute\("aria-controls", evidenceBox\.id\)/);
    assert.match(app, /opens in a new tab/);
  });

  it("announces results once and reports menu actions outside My list", () => {
    assert.match(html, /id="results-status"[^>]*aria-live="polite"/);
    assert.doesNotMatch(html, /id="feed-meta"[^>]*aria-live/);
    assert.match(html, /id="global-status" class="sr-only" role="status"/);
    assert.match(app, /announceStatus\("Link copied\."\)/);
  });

  it("keeps a visible focus indicator and reduced motion support", () => {
    assert.match(css, /:focus-visible \{\s*outline: 2px solid/);
    assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
    assert.doesNotMatch(css, /\*\s*\{[^}]*outline:\s*none/);
  });
});
