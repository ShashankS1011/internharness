# Codex CLI browser workflow

Uses the official Codex Chrome extension (plugin `chrome@openai-bundled`) in a background tab. Its page scripts
are read-only, so the kit only scans; Codex fills through the extension's Playwright locators, which type and
click without moving the student's pointer. Do not use desktop computer use or Skydive.

- In the Node REPL: `const { browsers } = await setupBrowserRuntime()`,
  `const browser = await browsers.get("extension")`, `await browser.nameSession(...)`, then
  `const tab = await browser.tabs.new()` and `await tab.goto(url)`. The new tab being Chrome's selected tab is
  normal; never call a visibility or presentation API or bring Chrome to the front. `pw` below is `tab.playwright`.
- Load the kit for each read: `const kit = fs.readFileSync(<path to assets/formkit.js>, "utf8")` (never paste it
  into the conversation) and
  ``const ih = (call) => pw.evaluate(`(() => { const module = { exports: {} }; ${kit}\nreturn module.exports.${call}; })()`)``.
  Scan with `await ih("scan()")`.
  Each field has `sel` (and `option_sels` for radio groups), and may have `hint` or `refused`. Never touch a
  field with `refused`. If a field has `frame: true`, open that frame's URL
  and scan again. Call `ih_apply_prepare` with the fields.
- Fill each non-null answer by the field's `kind`, using `const loc = pw.locator(field.sel)`:
  - text, email, tel, url, date, textarea: `await loc.fill(value)`.
  - select: `await loc.selectOption({ label: value })`.
  - radio: `await pw.locator(field.option_sels[field.options.indexOf(value)]).check()`.
  - checkbox: `await loc.check()` only when the answer says so; never for consent or attestation boxes.
  - combobox: `await loc.click()` (if the field has `hint: "type_and_pick"`, also `await loc.pressSequentially(value)`), wait
    1 s, then `const o = await ih(\`optionFor(${JSON.stringify(field.sel)}, ${JSON.stringify([value, ...alternatives])})\`)`.
    If `o.ok`, `await pw.locator(o.sel).click()`. If not, press Escape and leave the field for the student.
    NEVER click an option `optionFor` did not return, and never pick one by position or by guessing.
  - file: start `pw.waitForEvent("filechooser")`, then click `pw.locator(field.trigger_sel || field.sel)` (the
    visible Attach/Upload button), then `chooser.setFiles([resume_path])`. The extension asks the student to allow the upload; if they decline, tell
    them to attach the resume themselves.
- After each dropdown, scan and check that field's value. If it is not the answer, tell the student which field
  is wrong; do not keep clicking. Never press Enter in dropdowns. Email and phone read back masked; that is normal.
- Scan again to read values back. Click only Save, Continue or Next between pages, then scan and fill again.
- Stop at Review or Submit. Call `tab.markDeliverable()` so the tab stays open, list what the student must do,
  and record `prefilled` only if the read-back shows the fields filled.
