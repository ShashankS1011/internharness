# Claude Code browser workflow

Requires the Claude in Chrome extension (`claude --chrome` or `/chrome`).

- Load `mcp__claude-in-chrome__*` tools (`tabs_context_mcp`, `tabs_create_mcp`, `navigate`, `find`, `get_page_text`, `javascript_tool`, `file_upload`, `browser_batch`, `computer`, `tabs_close_mcp`).
- Open ONE new tab with `tabs_create_mcp` and navigate there. Never touch other tabs.
- Inject `assets/formkit.js` once per page load with `javascript_tool`.
- Reduce focus-stealing jank: combine steps inside `browser_batch` using short tool names (`javascript_tool`, `computer`, `file_upload`, `get_page_text`). Skip screenshots unless something fails.
- `javascript_tool` does not await promises: start async fills with `IH.run('fill', answers)`, wait ~1s per dropdown (min 2s), then read `IH.result()` in the same batch.
- Resume upload: use `find` to locate the file input ref and call `file_upload` with the absolute `resume_path` (never click "Select files").
- Workday text fields (`hint: "focus_and_type"`): run `IH.focus(id)` then `computer` type. Never press Enter inside Greenhouse dropdowns.
- Leave the prefilled tab open at the Review page for the student to click Submit.
