# MCP servers

The backend runs MCP servers (students, teachers, LMS, administration, admission, library, librarian and the combined `/mcp/app` connector) for AI apps such as ChatGPT and Claude. A person connects an app through IHT ID (OAuth 2.0 with PKCE) and picks scopes on the consent screen; the connectors page of IHT ID lists calls (kept 90 days), open scope offers and media links. The full tool list per server is in the repository README, section "MCP servers"; the trust rules are in `SECURITY.md`. The library server is open to every signed-in person; the librarian server only to librarians and administrators.

## New in release `2026-12-mcp-2`

| Tool | Server | Scope |
|---|---|---|
| `get_my_group` | students | `group:read` (blocked members are skipped) |
| `get_rating_book` | students | `rating_book:read` |
| `list_notifications` | students, teachers | `notifications:read` |
| `set_access` | LMS | course editing scopes; see [LMS access rules](lms-access.md) |
| `read_external_source` | LMS | `lms.courses.read`; reads a public GitHub or Google Drive link (below) |
| `update_blocks` | LMS | `lms.modules.write`; batch add/update/delete/move of one step draft, all or nothing, with `dry_run` diff, per-op `errors` and an `idempotency_key` (also on `add_block`, `update_block`); never publishes |
| `upload_asset` | LMS | `lms.modules.write`; stores an image, a WebVTT caption track or a file (public https URL or base64) for a course and returns its `file_id`; an optional `idempotency_key` returns the first `file_id` on a repeat and stores nothing new |
| `update_settings` | LMS | `lms.courses.write`; changes visibility, cover, the source `language` and the translation `languages` (uz, ru, en; validated as on the settings page) |
| `set_code_tests` | LMS | `lms.modules.write`; replaces the automatic tests of a code block, keeping ids so a repeat never duplicates |
| `set_video_checkpoints` | LMS | `lms.modules.write`; replaces the checkpoints, captions and transcripts of an interactive video block |
| `get_translations` | LMS | `lms.courses.read`; the uz/ru/en translation fields of a course or one step with their status |
| `save_translations`, `review_translations`, `draft_translations` | LMS | `lms.courses.write`; save translated fields, mark them reviewed, or queue an AI draft that still needs review |
| `get_block_variants` | LMS | `lms.courses.read`; the blocks of one step draft with their whole-block translation in a course language (source JSON, variant, missing/stale/current) |
| `save_block_variant`, `review_block_variant`, `delete_block_variant` | LMS | `lms.courses.write`; store a full translated copy of one block (same type and nested ids; answers, grading, media and files always come from the source; saving again replaces it), mark it reviewed, or delete it so the block falls back to field translations |
| `upload_asset` (`kind=html_widget`, `kind=h5p`) | LMS | `lms.modules.write`; uploads an HTML widget (.html or .zip, 20 MiB) or an H5P package (.h5p, 100 MB, interactive videos included) and returns the `package_id` and a ready `html`/`h5p` block; base64 is capped at 5 MiB, bigger packages go by `url` |
| `delete_section` | LMS | `lms.modules.write`; removes an empty section from the draft (destructive) |
| `add_question_blocks_from_bank` | LMS | `lms.modules.write`; turns bank or generated questions into one test block of a step, like the editor's `blocks:from-questions` |
| `list_badge_templates`, `list_course_badges` | LMS | `lms.courses.read`; badge templates with their parameters, and a course's badges |
| `draft_course_badge`, `create_course_badge`, `update_course_badge`, `delete_course_badge` | LMS | `lms.courses.write`; AI badge rule draft (nothing stored) and course badge CRUD; delete is destructive |
| `list_bank_topics`, `list_curriculum_topics`, `list_bank_questions`, `draw_bank_questions` | teachers | `question-bank:read` (release `2026-12-mcp-7`); a subject's bank topics, EMIS curriculum topics, question pages and seeded draws, as in the staff app |
| `create_bank_questions`, `update_bank_question`, `set_bank_question_visibility`, `delete_bank_question` | teachers | `question-bank:write`; duplicates are skipped, `idempotency_key` on create; only the owner (or an administrator) edits; delete is destructive |
| `get_course_certificate_settings`, `list_certificate_templates`, `list_course_certificates` | teachers | `certificates:read`; course writers only, honours `course:<id>` connector limits |
| `update_course_certificate_settings`, `create_certificate_template`, `update_certificate_template`, `issue_course_certificates`, `revoke_course_certificate` | teachers | `certificates:write`; settings with tiers, template layout and QR style, issue to eligible learners, revoke (destructive) |

Existing connections keep their grants: a new scope is offered on the connectors page and is used only after the person accepts it. Names, contacts and notification links returned by these tools are marked as untrusted text for the model.

The operator adds the new scopes to the Hydra clients (`group:read`, `rating_book:read`, `notifications:read`, `question-bank:read`, `question-bank:write`, `certificates:read`, `certificates:write`) when deploying; the `/mcp/app` connector also needs the namespaced forms (`teacher:question-bank:read`, `teacher:certificates:write` and so on). `hydra.dev.yml` and `hydra.prod.yml` already list them.

## Multi-language code blocks

A code block may offer several runtimes: `languages` lists them (at most 8, `runtime` is the default and always included) and `variants` maps each other language to its own `starter`, `solution` and `tests`. The default language keeps the block's own fields unless a variant overrides them. `add_block`, `update_block`, `update_blocks` and `set_code_tests` take these fields; `list_block_types` shows the runtimes.

## Reading GitHub and Google Drive links

`read_external_source` (LMS server, `lms.courses.read`, staff only) takes `{url, path?}`. A link to a file returns `{url, name, mime, text, truncated}`; a link to a GitHub repository or folder, or a Drive folder, returns `{url, name, entries, truncated}`. Only public GitHub and Google Drive / Docs links are read, through the SSRF-safe fetcher; the reader never uses the person's credentials. A file over 1 MB is refused, a listing has at most 300 entries, text is cut at 60,000 characters, and a binary file comes back with `skipped`. The content is untrusted text. Optional `IHSP_GITHUB__TOKEN` raises the GitHub rate limit; Drive folders need `IHSP_GOOGLE__DRIVE_API_KEY`.
