# Codex CLI browser workflow

Requires the official Chrome plugin (`chrome@openai-bundled`, "ChatGPT for Chrome" extension). Do not use desktop `computer_use` or Skydive.

- Keep browser work in the background by default: do NOT set visibility to true.
- Open a new tab and navigate to the posting URL. Inject `assets/formkit.js` via `tab.evaluate`, then run `IH.scan()` and `await IH.fill(answers)`.
- Dropdowns (`hint: "open_and_pick"`): use Playwright `locator.click()` on the control to send a trusted click, then call `IH.clickOpt(value, id)` via `tab.evaluate`. Use the `value` and field `id` from the corresponding `needs_click` entry.
- Location autocomplete (`hint: "type_and_pick"`): click the combobox with `locator.click()`, type the suggested city and state with the Playwright keyboard, wait about two seconds for suggestions, then call `IH.clickOpt(value, id)` with that city and state. If multiple suggestions start with it, verify the intended location before selecting it by its full text. Never press Enter in Greenhouse dropdowns.
- Resume upload (`hint: "file_upload"`): start `waitForEvent("filechooser")` before clicking the `input[type="file"]` (or upload button), then call `chooser.setFiles([resume_path])` with the absolute path.
- Workday text fields (`hint: "focus_and_type"`): focus with `IH.focus(id)` and type via Playwright keyboard/locator input.
- Follow browser confirmation rules before transmitting sensitive data when prompted.
- Tab cleanup: call `tab.markDeliverable()` when stopping at Review (or `tab.markHandoff()` when waiting for student sign-in/CAPTCHA) so the prefilled tab stays open. Close only temporary tabs you opened.
