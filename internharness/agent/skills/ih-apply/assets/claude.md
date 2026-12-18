# Claude Code browser workflow

Requires the Claude in Chrome extension (`claude --chrome` or `/chrome`).

- Load `mcp__claude-in-chrome__*` tools (`tabs_context_mcp`, `tabs_create_mcp`, `navigate`, `find`, `get_page_text`, `javascript_tool`, `file_upload`, `browser_batch`, `computer`, `tabs_close_mcp`).
- Open ONE new tab with `tabs_create_mcp` and navigate there. Never touch other tabs.
- Inject `assets/formkit.js` once per page load with `javascript_tool`.
- Reduce focus-stealing jank: combine steps inside `browser_batch` using short tool names (`javascript_tool`, `computer`, `file_upload`, `get_page_text`). Skip screenshots unless something fails.
- `javascript_tool` does not await promises: start async fills with `IH.run('fill', answers)`, wait ~1s per dropdown (min 2s), then read `IH.result()` in the same batch.
- Dropdowns (`hint: "open_and_pick"`): use `find` once to collect the control refs for these fields. Run one `browser_batch` of pairs, each with a `computer` `left_click` on the control's ref followed by `javascript_tool` calling `IH.clickOpt(value, id)`. Use the `value` and field `id` from the corresponding `needs_click` entry.
- Search-as-you-type menus such as city and school (`hint: "type_and_pick"`): use `find` for the combobox ref. Click the ref with `computer`, type the `value` with `computer` `type`, wait about two seconds for suggestions, then call `IH.clickOpt(value, id)`. If several suggestions start with it (for example several campuses), ask the student which one and save their exact choice.
- Resume upload: use `find` to locate the file input ref and call `file_upload` with the absolute `resume_path` (never click "Select files").
- Workday text fields (`hint: "focus_and_type"`): run `IH.focus(id)` then `computer` type. Never press Enter inside Greenhouse dropdowns.
- Leave the prefilled tab open at the Review page for the student to click Submit.
