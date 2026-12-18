# Gemini / Antigravity guided hand-off

Gemini CLI and Antigravity have no official browser bridge. Never use third-party browser bridges.

1. Run `ih_apply_prepare(posting_id)` (or `ih apply prepare <posting_id>`). This writes `packets/<local_id>/gemini_prompt.md`.
2. Report any knockout warnings first. If required `applicant` fields are missing, ask once, save with `ih_profile_write`, and re-run `ih_apply_prepare` so the prompt file is complete.
3. Give the student:
   - The posting URL to open in Chrome.
   - The path `packets/<local_id>/gemini_prompt.md` and the ready-to-paste prompt for **Gemini in Chrome** ("auto browse", which fills from those answers, stops before Submit, and lists anything it could not fill).
   - The copy-paste fallback answers from `gemini_prompt.md` in case Gemini in Chrome hits its daily limit or skips a field.
4. Remind the student to review consents, essays, and every field before clicking Submit, then record `prefilled` when ready.
