# Codex CLI browser workflow

Uses the official Codex Chrome extension (plugin `chrome@openai-bundled`) in a background tab. Its page scripts
are read-only, so the kit only scans; Codex fills through the extension's Playwright locators, which type and
click without moving the student's pointer. Do not use desktop computer use or Skydive.

- In the Node REPL, set up the browser runtime, call `browser.nameSession(...)`, open a new tab with
  `browser.tabs.new()`, then `tab.goto(url)`. Never make it visible. `pw` below is `tab.playwright`.
- Scan: read `assets/formkit.js` with `fs.readFileSync` (never paste it into the conversation), then
  ``pw.evaluate(`(() => { const module = { exports: {} }; ${kit}\nreturn module.exports.scan(); })()`)``.
  Each field has `sel` (and `option_sels` for radio groups). If a field has `frame: true`, open that frame's URL
  and scan again. Call `ih_apply_prepare` with the fields.
- Fill each non-null answer by the field's `kind`, using `const loc = pw.locator(field.sel)`:
  - text, email, tel, url, date, textarea: `await loc.fill(value)`.
  - select: `await loc.selectOption({ label: value })`.
  - radio: `await pw.locator(field.option_sels[field.options.indexOf(value)]).check()`.
  - checkbox: `await loc.check()` only when the answer says so; never for consent or attestation boxes.
  - combobox: `await loc.click()`, wait 500 ms, then
    `await pw.getByRole("option", { name: value, exact: true }).first().click()`. For `hint: "type_and_pick"`
    use `await loc.pressSequentially(value)`, wait 2 s, then click the option that starts with it.
  - file (`hint: "file_upload"`): start `pw.waitForEvent("filechooser")`, then `await loc.click()`, then
    `chooser.setFiles([resume_path])`.
- Never press Enter in dropdowns. If an action fails twice, leave the field and list it for the student.
- Scan again to read values back. Click only Save, Continue or Next between pages, then scan and fill again.
- Stop at Review or Submit. Call `tab.markDeliverable()` so the tab stays open, list what the student must do,
  and record `prefilled` only if the read-back shows the fields filled.
