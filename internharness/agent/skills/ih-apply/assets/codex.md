# Codex CLI browser workflow

Uses the official Codex Chrome extension (plugin `chrome@openai-bundled`). Its page scripts are read-only, so
Codex reads the form and prepares every answer, and the student enters them. Do not use desktop computer use or
Skydive.

- In the Node REPL, set up the browser runtime, call `browser.nameSession(...)`, open a new tab with
  `browser.tabs.new()`, then `tab.goto(url)`. Keep it in the background: never make it visible.
- Scan without changing the page. Read `assets/formkit.js` from disk with `fs.readFileSync` (do not paste it
  into the conversation), then run
  ``tab.playwright.evaluate(`(() => { const module = { exports: {} }; ${kit}\nreturn module.exports.scan(); })()`)``.
  If a field has `frame: true`, open that frame's URL in the tab and scan again.
- Call `ih_apply_prepare` with the scanned fields.
- Do not run `IH.fill`: the extension blocks scripts from editing the page. Give the student one short list in
  form order: label, then the value to enter or pick. Put the resume path next to the upload field. List the
  `null` items after it (essays, knockouts, consents for the student).
- Leave the tab open with `tab.markDeliverable()`. Do not record `prefilled`; the student records it after filling.
