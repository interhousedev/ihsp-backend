# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/). Release tags are `vX.Y.Z`; images are published as `X.Y.Z`, `X.Y` and `sha-<commit>`.

## [Unreleased]

## [1.20.1] - 2026-12-12

### Fixed
- Changing the platform settings, the LMS embed origins or the lyceum logo now writes an audit event (changed keys with old and new values, added and removed origins, logo hash) in the same transaction as the change.
- Administration cannot take over privileged accounts: only a superuser may reset, set the password of, edit, block or change the roles of an administrator or superuser; a recovery email change ends the user's sessions and the last active administrator keeps the role.
- Admission items: the optimistic lock is checked in the `UPDATE` itself, item mutations are serialized per student so concurrent requests cannot exceed the caps, and the item list loads the latest reviews in one query.
- Exam answer saves and submits for one learner are serialized by a row lock, and a stale enrollment save can no longer clear `completed_at` or lower progress.
- Admission media mirroring connects to the validated IP address (and revalidates each redirect), closing a DNS-rebinding gap in the SSRF check.
- `GET /v1/lms/courses/{course_id}/steps/{step_id}` and the video, captions, H5P, HTML widget, widget result and hidden tests routes under `/courses/{course_id}` accept the course slug as well as its id; a slug used to answer 422.

## [1.20.0] - 2026-12-12

### Added
- Role `lms_partner`: an external course author who creates courses and works only on their own or shared ones.

### Changed
- `POST /v1/admin/users/{id}/roles` grants and revokes every role except `su`; `lms_admin` and `lms_creator` no longer need a teacher or admin role, and removing `admin` no longer removes `lms_admin`. The errors `id/lms-admin-needs-admin` and `id/course-creator-not-staff` are gone.

## [1.19.0] - 2026-12-11

### Added
- Student achievements: `GET /v1/sp/me/achievements`, `GET /v1/admission/me/achievements` and `GET /v1/admission/students/{student_id}/achievements` return courses with progress, LMS badges, school and LMS certificates and totals.
- Dashboard widget kinds `flashcard_sets`, `opportunities`, `admission_deadlines` and `achievements`, and the widget size `4x2`.
- LMS catalog cards carry `enrolled`, `can_enrol`, `first_step_id` and the progress of enrolled courses.

### Fixed
- Course enrolment follows the landing rules: outside the enrolment window or when enrolment is closed it answers 403 `lms/enrolment_closed`.

## [1.18.3] - 2026-12-03

### Added

- Admission country profiles: seed data for 40 study destinations, with 18 categories in Uzbek, Russian and English.

## [1.18.2] - 2026-11-30

### Fixed

- LMS course covers, banners and badge images load again: the web apps' `img-src` allows the API origin, whose image routes redirect to presigned storage URLs.
- Admission logos and covers load again: the storage provider ignores public-read ACLs, so mirrored images are served by `GET /v1/admission/org-media/{name}`, which redirects to a presigned URL; stored URLs point at that route.

## [1.18.1] - 2026-11-30

### Fixed

- Code runtimes load again on the LMS host: the edge nginx routes `/v1/lms/runtimes/` to the api and compresses WebAssembly and WebR's extensionless files.
- The exam frame renders math with KaTeX (the same build the LMS ships under `/katex/`) and signs the question number in its URL.

## [1.18.0] - 2026-11-30

Migrations `identity_0021`, `identity_0022`, `academic_0021`, `library_0007`, `legal_0005`, `onboarding_0002` and `lms_0016` to `lms_0024` run forward only (`lms_0020` converts text blocks to sanitized HTML). Hydra lists the new library, librarian, question-bank and certificates scopes; the deploy ships the updated `hydra.prod.yml`.

### Added

- LMS code grading limits: per-user, per-IP and per-course grade rate limits, a cap on grades running at once (`IHSP_LMS__CODE_*`, 429/503 with `Retry-After`), and an `Idempotency-Key` header so a retried grade is replayed instead of counted twice. SQL tests compare result rows only (no header, cells joined with ` | `) in the browser and on the server alike.
- Library MCP server `/mcp/library` for every signed-in person: search by words and by meaning, book details, page text, search inside a book, page images, suggestions (names only or with files), reading lists, shelf and progress.
- Librarian MCP server `/mcp/librarian` for librarians and administrators: books and files, reading lists, collections, topics, subjects, moderation, UniLibrary, statistics and reindexing.
- Library search by meaning: books and their page text are embedded (`library_0007` item chunks, daily backfill at 04:50); page images are rendered on demand and cached.
- LMS HTML embed by URL: approved providers only (the Scratch player first); each lesson page gets its own `frame-src` for the providers it uses.
- LMS code runtimes: JavaScript, SQL, Python (Pyodide), C/C++ (clang pilot), R (WebR), Haskell (xeus-haskell pilot), web preview, and a validator for YAML, JSON, TOML and INI; student drafts, stdin, Run and Stop, run limits, and automatic tests graded on the server in an isolated runner. Admin page for runtime downloads.
- LMS interactive video: a timeline with checkpoints (required or optional), feedback, resume where the student stopped, captions and transcripts.
- LMS multilingual course content (en, uz, ru): AI drafts, review, a stale marker when the source changes, and fallback to the course language.
- LMS text blocks are sanitized HTML with a WYSIWYG editor (`lms_0020`).
- LMS AI reviewer reads GitHub and Google Drive files linked in an answer (opt-in per block); `IHSP_GITHUB__TOKEN` and `IHSP_GOOGLE__DRIVE_API_KEY` are optional.
- LMS MCP: `update_blocks` (batch, all or nothing, `dry_run`, `idempotency_key`), `upload_asset`, `set_code_tests`, `set_video_checkpoints`, `get_translations`, `save_translations`, `review_translations`, `draft_translations`, `read_external_source`; `list_block_types` lists runtimes and embed providers.
- Guest mode: a public course can be tried without signing in (practice only, no saved progress) and a course has an about page with its cover, outline and join button.
- Course covers, per-block translation variants (`lms_0022`, `get_block_variants`, `save_block_variant`) and an exam template picker with default templates and Desmos; the TEST picker offers exam templates.
- SAT-style exam mode: top and bottom bars, a question navigator, a review page, highlights and notes, and an answer eliminator (ABC).
- Multi-language code blocks: `languages` lists the runtimes a learner can pick and `variants` holds the starter, solution and tests of each other language (`lms_0024` stores a draft per language); syntax highlighting in the editor.
- LeetCode-style code test cases, with a bulk test add; one shared runner for all runtimes, a warm-up of the chosen runtime and gzip for WebAssembly files make code start faster.
- Embed origins (admin) for the approved embed providers and the matching CSP `frame-src`; runtime limits are configurable.
- MCP parity: the LMS and teacher servers expose block variants, badges, `delete_section`, `add_question_blocks_from_bank`, bank questions (`question-bank:*`) and certificates (`certificates:*`); the scopes, also namespaced for `/mcp/app` (`teacher:question-bank:read` and so on), are in `hydra.dev.yml` and `hydra.prod.yml`. Existing connections keep their grants.
- Student profile page and student search (`/v1/sp/students`), with privacy settings and a mandatory first-entry dialog (`identity_0022`); the identification photo is never shown. Interests are imported from the admission form, and project ideas can suggest students.
- Groups directory with the homeroom teacher and a toggle to hide groups from the list (`academic_0021`).
- Welcome tour in IHT ID and a welcome message from the bot (`onboarding_0002`).
- Legal default drafts in Russian and Uzbek, left unpublished and containing placeholders (`legal_0005`).

### Fixed

- "Explain my mistake" sees the question and the correct answer and continues in the tutor chat; the tutor sees the page context.
- Text and video blocks are no longer marked done just by opening the lesson.
- The R runtime (WebR) starts and returns output again.
- Video captions follow the course language and the watch gate counts only watched time.

### Known issues

- Newly published books join search by meaning after the nightly backfill or a librarian reindex.

## [1.17.0] - 2026-11-28

Migrations `academic_0020`, `activities_0005`, `admission_0071`, `files_0006`, `identity_0020`, `lms_0015` and `notify_0025` run forward only.

### Added

- Admission MCP server `/mcp/admission` for students and staff, also part of `/mcp/app`: application, documents, plans, personal finds, calendar export and feed; staff see a student's data only with that student's AI consent, never recommendation, bank or finance data.
- Admission personal plan: a student's own finds (`/opportunities/plan/personal`), proposals to the school list, and `GET /calendar/export.ics` for chosen events or a range.
- Clubs: photos on announcements (also sent in Telegram), event covers, event albums with photos and videos (previews, posters, signed short-lived URLs, reports hide at once, per-club limits and quota), admin moderation and upload blocks; MCP tools to create, edit and publish events, upload media and send announcements.
- Homework: lessons with EMIS homework count as homework; teachers get a homework board, accept text or file answers on my.iht per lesson, grade (2–5, saved as a temporary mark) or return with a comment, and choose Telegram notifications for new submissions; the teacher MCP server can do all of it.
- Student MCP: learning record, own attempts and AI review verdicts for building a personal plan.
- `scripts/import_memory_archive.py` imports a Memory Archive export into club albums.

## [1.16.0] - 2026-11-28

Migrations `academic_0019`, `identity_0017` and `identity_0018` run forward only.

### Added

- Student card: a permanent QR token (`POST /v1/me/student-card/tokens` issues a new one and revokes the old), the full name with patronymic, speciality and the lyceum's full name; Apple Wallet (`GET /v1/me/student-card/wallet/apple`) and Google Wallet (`POST /v1/me/student-card/wallet/google`) passes once `IHSP_WALLET__*` credentials are set.
- "Hide from public" for the face photo: it stays for recognition, other students see a placeholder.
- Admin: hide a group (`PUT /v1/admin/groups/{group_id}/hidden`, `include_hidden` on the list); hidden groups leave lists, standings and schedules.
- Lyceum rating (`GET /v1/me/rating`): 100 base points, plus certificates and marks, minus absences and work-offs (`IHSP_RATING__*`).
- Activities: decline a join request or remove a member without a ban (`:decline`, `:remove`).

### Changed

- EMIS attendance always syncs; the `EMIS_SYNC` feature flag is removed.
- The Telegram bot and the web app share one assistant chat history.
- The question bank only shows subjects the teacher teaches and pages in SQL.

### Fixed

- An absence recorded in both EMIS and the platform for the same lesson counts once in admin and curator reports.
- The combined activities leaderboard sums points per person.
- Course student lists, file search and global search no longer make one query per item; daily stats use the school's local day.

### Known issues

- Wallet buttons stay hidden until Apple and Google signing credentials are configured.

## [1.15.2] - 2026-11-28

### Added

- `POST /v1/admin/activities/clubs` (superusers): create a club that is active at once, with a chosen owner.

## [1.15.1] - 2026-11-28

### Security

- The image picks up the Debian `libzstd1` fix for CVE-2026-124851 (the 1.15.0 image build stopped at the Trivy gate and was not published).

## [1.15.0] - 2026-11-28

Migrations `academic_0016` to `academic_0018`, `activities_0001` to `activities_0004`, `admission_0069` to `admission_0070`, `lms_0010` to `lms_0014`, `media_0001`, `notebooks_0017` to `notebooks_0018` and `notify_0023` to `notify_0024` run forward only.

### Added

- Admission: a catalog push token. Curators create an `admission:catalog-write` token on the staff Catalog page and push country facts and institutions with `POST /v1/admission/staff/catalog/push/{countries,institutions}` or `scripts/push_catalog.py`; each item reports created, updated, unchanged, skipped or invalid.
- LMS Duo: one path through all stages and lessons for every course type, with a coach, levels and badges (v2).
- Question bank per EMIS subject and topic: generate tests from the bank (random shuffle) or into it.
- Unified media module: video and voice-over in one place; the finished material goes to the subject notebook with its text and timecodes, so the assistant can link to the video.
- Teacher AI routes and a homework work check; AI text verification is embedded in the homework checker.
- Clubs and activities module: IHT Volunteers as a club (forms, drafting by performance, points), club to LMS course links in both directions, one shared opportunities database for admission and my.iht.
- Admin: pages for activities, clubs, activities analytics, LMS levels and LMS badges.
- Tests: the test creator chooses whether students see the correct answers. Students always see their score and which questions they missed; with answers allowed they also see the correct answer and can ask the AI to explain the mistake (`GET /v1/lms/attempts/{id}` returns the review; the step view carries `last_attempt_id`).
- Club ownership transfer: the new owner gets an in-app, push and Telegram notification; Telegram has Accept and Decline buttons, and the club page opens an accept or decline dialog. `GET /v1/activities/transfers/incoming` lists open offers.

### Known issues

- The public clubs contact form needs the Turnstile keys set in production before it enforces the captcha.
- Dev curriculum topics stay empty until the EMIS sync runs; the save-to-bank dialog then offers a manual topic.

## [1.14.0] - 2026-11-23

Migrations `admission_0067` to `admission_0068`, `lms_0006` to `lms_0009`, `certificates_0006` and `notify_0022` run forward only.

### Added

- LMS: course info page; Bluebook SAT/AP exam block; sandboxed code execution block; custom HTML widget block with a widget SDK and pass mark; AI Review block.
- LMS: caption tracks (VTT) on videos; tutor and interactive-video micro-checks.
- LMS engagement: FSRS daily review, streaks, mastery map, class quests and Telegram nudges (`/v1/lms/engagement/*`).
- Course certificates: designer, verify URLs with QR, pass mark and honors tiers; course partners.
- Course badges with a block rule builder.
- Content publish API for agents: course manifest, video upload and publish through the `lms` MCP server.
- Admission: LMS courses and library books are listed automatically; manual book attach per student; educational trajectories editor (`/v1/admission/staff/trajectories`); countries panel with deeper data.

### Changed

- Admission settings have no JSON inputs; staff settings are routed to the staff pages.
- Documentation pages for LMS blocks, engagement, certificates and badges, and the publish API.

### Known issues

- With the tutor off the browser console logs a 403.
- The last submitted code of a code block is not restored on reopening.
- Legacy `/course/step/?course=<slug>` links answer 422.
- Some country facts stay English in the Russian interface; median salary is empty.

## [1.13.0] - 2026-11-23

Includes the unreleased 1.11.1 and 1.12 work. Migrations `admission_0062` to `admission_0066` run forward only.

### Added

- Admission: Today roadmap with XP, creative practice and new programs; "What project can I make?" with staff-curated helpers, a future-interest field and ideas that cross current and future interests.
- Admission: voice fill endpoint `POST /v1/admission/voice-fill` turns a spoken answer into form fields.
- Admission: QS overall rankings on match cards and institution detail; import script `scripts/admission_import_qs_rankings.py`; research script for rankings and experience scores as pending proposals.
- Admission: country facts with a staff editor and seed; sourced university focuses from official pages.
- Admission: counselor card editing, Scorecard attach, richer match cards, custom professions, per-university essay reads with history, dismissed list and budget fit.
- Admission: application review per section and subsection, owner-only essay search, prompt map that keeps university-specific prompts apart.
- Admission: essay key backup, restore and rotation with lease and fencing; unreadable essays are flagged; admin essay keys page.
- Admission: mirror external university media into S3.

### Fixed

- Production compose passes the AI connector Vault settings to the services.
- Match card cost falls back to the international cost-of-attendance fact; blank optional scholarship fields are accepted.

### Known issues

- Subject rankings need the research script with model credits; 114 institutions have no QS rank.
- Country facts exist for three countries only.

### Changed

- Production compose turns outbound mail on by default (api, worker) through the `IHSP_SMTP_OUT__*` relay, and passes `IHSP_ADMISSION__SCORECARD_API_KEY` (default `DEMO_KEY`).
- Langfuse traces carry the internal user id, a `<surface>:<id>` session (web, telegram, lms, admission, lib, notebooks, mcp) and a surface tag. Admission and essay calls are always sent as `[redacted]`; the new preference `limit_ai_tracing` (iht.id security page, off by default) keeps text only for the general chat on web and Telegram.

### Removed

- `IHSP_LANGFUSE__*` settings: Langfuse is configured only in Administration, "Pipelines" -> "Langfuse tracing". `GET/PUT/DELETE /v1/admin/ai/tracing` drop `env_configured`, `env_host` and the `env` source.

## [1.11.0] - 2026-11-21

### Added

- Admission activities and honors: soft length warnings (organization 100/110, description 150/600, position 50/60) instead of hard size limits; numbers are a writing helper in the creation flow (`admission_0059`).
- Activity auto-grading on change with A–E descriptors shared 1:1 between the prompt and the API.
- "Not in the list" opportunities: one injection-safe string, AI research, unified suggestions, counselor verification into the library, and linked activities updated on approval (`admission_0060`).
- Staff management of opportunities (`/v1/admission/staff/opportunities`) and universities (`/v1/admission/staff/catalog/institutions`).
- Approximate university fit before research and a short Haiku fit analysis after it.
- Langfuse keys and per-pipeline tracing and content-capture switches (`ai_0014`).
- Institution descriptions (`admission_0061`), Canadian and Kazakh universities, organization logos and campus photos, and sourced acceptance rates, test policies and deadlines for 271 institutions.

### Fixed

- Review of an activity or honor no longer fails with `admission/words_not_set`; a partly filled activity can move from draft to ready.

### Known issues

- Most catalogue facts are `verified: false`; ru/uz descriptions are machine-written.

## [1.10.0] - 2026-11-21

### Added

- Admission counselor workspace: caseload scopes (`/staff/students?scope=mine|all&q=`), admin assign/revoke, pinned notes (`admission_0056`), caseload deadlines (`/staff/caseload-deadlines`); counselors read the profile frame, list, tasks, documents and scores without consent, everything else stays behind it.
- Admission fit: fit total and known share on catalogue, detail and match (`sort=fit`), international aid and admit facts, `estimates_visible` on `/me`; Today snooze (`admission_0055`).
- Admission essays: server essay categories, a shared Common App slot (`PUT /essays/match/common-app`), sealed short answers (`/essays/short-answers/{prompt_key}`, `admission_0058`); institution detail carries the aid profile.
- Admission honors: shared honor categories (`app/shared/honor_categories.py`), a `standard` flag and category on certificate types (`certificates_0005`), honor suggestions from the student's certificates (`GET /v1/admission/me/honor-suggestions`, dismiss), standard certificates merged into `/test-scores` (`admission_0045`).
- Admission universities: per-university aid profile (full need, need-blind, aid composition, average international aid, international admit rate, with sources; `admission_0046`), the budget step marks itself reviewed, and an AI list brief (`POST /v1/admission/list/brief`, task `ADMIT_LIST_BRIEF`).
- Admission opportunities: hours per week, start date and delivery (local/external) with filters, a planned term on plan entries (`admission_0047`); the school grade range is admin-editable (`GET/PUT /v1/admission/settings/school-grades`, `admission_0048`).
- Admission essays: a linear flow with a prompt map clustered by embeddings, daily practice, prompt-group drafts and forks, a consent-gated anonymous gallery, a paragraph-level deep read, and drag-and-drop matching of essays to university slots (`admission_0049`, tasks `ADMIT_ESSAY_PRACTICE`, `ADMIT_ESSAY_DEEP_READ`).

### Fixed

- Admission: a student without an eligible lyceum group (for example a staff account that also holds the student role) got 404 on `/list`, `/list/insights`, `/me/profile`, `/readiness`, `/test-scores` and other owner routes; the per-student access policy now applies the same role-stacking entitlement as the caller resolver.
- Admission: readiness no longer needs the essay key; an essay that does not decrypt is logged and left out instead of failing the list; Common App prompts are offered only when a listed university uses Common App.
- Deploy: `cloud_deploy.sh` recreates only application services, so Vault stays unsealed across deploys.

## [1.9.0] - 2026-11-20

### Added

- AI harness: connectors declared in code with keys in Vault KV (`ai/connectors/<id>`, off by default via `IHSP_AI_CONNECTOR_VAULT__ENABLED`), runtime pipeline routes (connector, model, reasoning; DB route > env task > env pipeline > default, 30 s refresh), a request registry published by each module, prompt versions with source and diff (code defaults re-pushed on startup), analytics (prompt size, answer length, tool calls, spend per request, user and day), admin endpoints under `/v1/admin/ai` and seven read-only `ai_*` MCP tools. Migrations `ai_0010`–`ai_0012`.
- Per-app assistant skills: the app (header `X-IHSP-App`, else the OAuth client) picks the tool set and a system-prompt section; a library search tool.
- Groups keep the EMIS group name, course, direction, speciality and institution (`academic_0015`); EMIS profile reads are cached in Redis (`IHSP_EMIS__CACHE_TTL_SECONDS`) behind an in-process LFU cache, with hit/miss/age logged.

### Changed

- Admission access stacks: the student role opens the student side alongside any other role; only an explicit revocation closes it (1.8.1, 1.8.2).
- `scripts/ci_local.sh` fails the migrations stage when Postgres is unreachable (`--allow-skip` to skip); the server-to-server migration verifies row counts per database.

### Security

- `GET /v1/id/me` no longer returns linked Telegram accounts; they are read only from `GET /v1/id/me/telegram`.

## [1.8.0] - 2026-11-19

### Added

- Admission catalog proposals carry study programs (school, degree, canonical field ids); the study field list grows from 31 to 88 fields with uz, ru and en labels. Catalog tokens may submit opportunities.
- `next_deadline` on institutions and opportunities and `sort=deadline` (soonest first) on both lists.

### Changed

- Student-only admission routes (profile, essays, list, items, reviews, courses, career, documents, deadlines, plans, quizzes) need the student role; other callers get 403 `admission/not_applicant`. Staff routes are unchanged.

### Upgrade notes

- Migration `admission_0044_program_fields`.

## [1.7.0] - 2026-11-19

### Added

- Admission: `GET /v1/admission/consent/purposes` (localized titles and texts), `student_name` in the caseload rows and `stages` in the config.
- Admission notifications for staff comments, affordability sign-off requests and grants, and ready item reviews; app map entries for the chooser, documents, help, activities and setup pages.
- The `admission` Hydra client, the `admission.ihsu.uz` host in compose and nginx, and the `X-IHSP-App` CORS header.
- Admission workflow: journey path, preferences questionnaire, Discover matches with swipe decisions and undo, per-university chances (hidden unless `ESTIMATES_STUDENT_VISIBLE`), university logo and cover, documents checklist priorities, mentoring switches, and voice input behind the AI consent.
- Demo catalog: Wikimedia logos and covers, institution type and setting facts, and checklist priorities for the demo student.
- Admission refinement round: activity and honor categories with A–E grades and Common App limits, self-reported outcomes with deadline nudges, prep plans, a catalog of opportunities and scholarships (tuition, money, fellowships; local and international) with organization logos, comments and reports, a per-university AI chat with automatic research once per student and university (Exa results cached 14 days), supplemental essay prompts per institution and cycle, consultations in place of help requests, a staff-edited knowledge base, scoped MCP personal tokens, logo zoom and fit, and per-university academic and activity suggestions.
- Admission international-student catalog: a fact spec (`GET /v1/admission/staff/catalog/fact-spec`) with typed facts, a cited `source_url` and year per fact on proposals, `details` and `factors` on the institution detail, `binding` and `time_zone` on deadlines, and `IHSP_ADMISSION__CATALOG_PROPOSALS_PER_DAY`.
- Admission supplemental prompts carry `limit_unit` (words or characters), `limit_min` and `choice_group` (for "choose one of" prompts); a catalog proposal may name only the admission cycle open today or the next one (`admission/catalog_cycle`). Institutions expose `website_url` in the chooser.
- Admission essay check: `POST /v1/admission/essays/{essay_id}/coach/check` scores six dimensions against the prompt (score, band, quotes, first fix); it is not stored and answers `admission/essay_too_short` under 50 words.
- Personal token scope `admission:catalog` with an agent catalog API: staff-only, sole scope, at most 90 days, a route allowlist for reading the catalog and creating proposals; a human still approves, and MCP refuses it.
- Admission essay reviews: one base review per essay text and locale plus one review per chosen university (at most 5 per request). Weekly limits `IHSP_LIMITS__ADMIT_ESSAY_REVIEW_PER_WEEK` (10) and `IHSP_LIMITS__ADMIT_ESSAY_UNI_REVIEW_PER_WEEK` (30), and the admin "Limits & usage" group "Essay reviewer" (with `admit_essay_studio_runs_per_day`, 30 prompt studio runs per staff member and day).
- Admission essay sharing for review: a link whose token sits in the URL fragment and is stored as a SHA-256 hash, valid 1 to 90 days (30 by default, at most 20 active links per essay), revocable; guests comment on anchored spans (20 comments per link and hour, 60 opens per address and hour) through `/v1/public/admission/essay-review`. The reviewer page is in the share app.
- Admission exemplar library of admitted essays: counselors add or import (up to 50 at once) exemplars, students see excerpts with a link to the source, and the AI compares an essay with exemplars. Prompt studio for staff (`/v1/admission/staff/prompt-studio`): edit the four reviewer prompt slots (base, university, check, feedback) with validation, test runs on up to 3 samples, publish and revert to an earlier version.
- `python -m app backfill-profile-photos` and `PUT`/`DELETE /v1/me/photo`: a profile photo for every role (`/v1/staff/me/photo` is deprecated).
- Admission: `GET /v1/admission/chooser/budget` (cost to apply per university with the fee status: unpaid, paid, waiver requested, waiver approved), ED/REA/SCEA conflict warnings and the SCEA round, an opportunities `research` kind, study fields and a relevance sort, seeded real opportunity offerings, preference lists for campus setting and country or region, SAT English as evidence, and university logos in documents, deadlines and outcomes.
- Admission knowledge base: rich-text articles with OpenUI blocks and safe links; an invalid body answers 422 `admission/kb_body_invalid`.
- The assistant discovers LMS courses with a new tool and shows OpenUI blocks.
- `scripts/admission_essay_bench.py`, a quality and fairness benchmark of the essay reviewer (with a statistical fairness gate and an identity-neutral review rule), and an undecided-student account in the demo seed.
- Migrations `admission_0035` to `admission_0043`.

### Changed

- Admission: a binding round without an affordability sign-off answers `admission/affordability_gate`; proofs with several sources answer `admission/proof_source`; help notifications carry `request_id`.
- The AI consent purpose is version 2 (it now mentions audio); students re-consent once.
- Admission access: the outcomes summary shows hidden names only to admins and assigned staff, and audits each view; consultations are limited to admins and staff assigned to the student; supplemental prompts and logo edits need `catalog:curate`; MCP `read_document` needs the new `admission:documents` scope and the student's consent; erasing a student also clears authored KB articles and opportunities and revokes admission tokens (`opportunities.created_by` is nullable, migration `admission_0034`). `AdmissionActor.blocked` and the `blocked` ineligible reason are removed.
- Admission uni chats run on the fast tier, so automatic research no longer uses the weekly smart limit; deadline PATCH clears fields sent as null; deadline removal is one transaction; KB status filtering happens in SQL.
- Admission preferences no longer ask for a distance; the setup no longer asks for residence, field and countries; the study focus is one source of truth. The student app is organised in five sections (Career & study, Activities & honors, Universities & budget, Essays, Documents & applying) with a Home overview; old routes redirect.
- The Face ID photo now syncs to the profile photo reliably, and the header shows the user's name and photo.

### Fixed

- Admission essay routes answer 503 `admission/essay_key_unavailable` when a student's key is missing, instead of failing with an internal error.
- The essay reviewer retries a model answer that comes back broken instead of failing the review.
- Admission money (budgets, costs, fees) is capped at `Numeric(12,2)`; pending catalog proposals are deduplicated per domain; submissions are serialised so concurrent submits do not race; proposal fields are typed.
- Admission catalog API fixes found while wiring the research agents, plus official links, localized study fields, a plan filter and corrected uz wording.
- An entrance photo stays the profile photo until the user uploads one; the photo's origin is recorded as `photo_source`.

### Security

- Admission essay text is encrypted per student (AES-256-GCM, a key per student in Vault KV v2, `owner|record|column` bound as associated data, in-process key cache of 5 minutes). Without the `admission-essays` AppRole essays fail closed with 503. Erasing a student destroys the key, which shreds the essays. Migration `admission_0035` replaces the plaintext columns and deletes existing essays, versions, ideas, essay comments and search chunks; production had no admission data yet.
- Guest review links are bearer capabilities stored only as hashes, with rate limits and revocation; the `admission:catalog` token allowlist now also covers adding and importing exemplars.
- The edge nginx runs 1.31.9, which fixes the ten vulnerabilities disclosed on 2026-11-18, among them the HTTP/2 remote code execution CVE-2026-123007 ("nginx2root"). The web image keeps `nginx-unprivileged` 1.31.7 until upstream publishes 1.31.9; it listens only on the internal network behind the edge nginx.
- Compose images: bugsink 2.6.3, python 3.13.18.

### Known issues

- Dev Vault runs in memory: after a restart, dev essays answer 503 until the demo data is re-seeded (run the seed repair).
- After log out, my.iht lands on the ID welcome page.
- The fairness benchmark's full re-score under the new identity-neutral rule is pending. A small per-university run (3 essays) failed the band and magnitude checks and showed no Holm-significant group shift.
- Production needs `scripts/prod_init.sh vault` (essay AppRole) before essays work; until then they fail closed with 503.
- The web image stays on `nginx-unprivileged` 1.31.7.
- Next 16.4.3 has two moderate advisories (GHSA-mfr8-8qww-v76h, GHSA-vc7v-qv4w-wrv8) in `iht-web`.
- A destroyed essay key may stay usable in another process for up to 5 minutes (key cache).
- UniLibrary stays off until the operator agrees in writing.

### Upgrade notes

- `scripts/prod_init.sh vault` now also creates the `admission-essays` AppRole and writes `IHSP_ESSAY_VAULT__ROLE_ID` and `IHSP_ESSAY_VAULT__SECRET_ID` to `.env.prod`; run it (or set both) before deploying, then recreate the services, otherwise essays answer 503. Re-running it revokes earlier secret ids.
- Run `python -m app backfill-profile-photos` once to turn enrolled faces into profile photos.
- `iht-web` needs `bun run sync:openapi`.
- Run `alembic upgrade heads`; migrations `admission_0035` to `admission_0043` apply, and `admission_0035` deletes essays (none in production).

## [1.6.3] - 2026-11-16

### Added

- Telegram Guest Mode: the bot answers @mentions and replies in any chat through `answerGuestQuery`, with the public guest assistant only (needs `open_ai_agent` and Guest Mode in @BotFather). Quoted messages are treated as untrusted data, unknown links are dropped, and there are per-chat and global daily limits (`IHSP_TELEGRAM__GUEST_CHAT_*`).

### Changed

- The default dashboard keeps only what the shell does not already show: next lesson, upcoming controls, homework, new marks, flash cards due, alerts and announcements. Saved layouts are unchanged.
- Dependencies: aiobotocore 3.10, anthropic 2.3, fastapi 0.162, pydantic-settings 2.16, sentry-sdk 2.73, tzdata 2026.6, uuid-utils 1.2 and the dev tools; compose images mailpit 1.33, nginx 1.31, certbot 5.9; docker/login-action 4.7. taskiq stays below 0.13 (taskiq-redis 1.2.4 needs redis 8). Dependabot no longer proposes Python minor versions (the image and lock target 3.13).
- Code scanning receives only fixable CRITICAL and HIGH image findings; unfixed Debian findings (ffmpeg 7.1.5 and others) no longer open alerts.

### Fixed

- `/v1/public/client-config` answers CORS preflights from every app origin (it was share-only, so app boots failed with a CORS error).
- A face photo now becomes the user's profile photo, so avatars show it. A student's own upload keeps an admin-set photo, and removing the face removes its copy.
- Server-to-server migration restores everything: all three databases with their owners and passwords, Redis from its RDB (it was ignored under AOF), external and merged S3 buckets, and Vault with the old unseal keys. Runs hold a lock, `finish` refuses a second run, and `abort` knows whether the restore had started. Verified twice between two hosts with row, key and object counts identical.
- The Lint workflow passes again (a missing return annotation in the deploy tests).

## [1.6.2] - 2026-11-15

### Fixed

- Production treats an unset or empty `IHSP_TELEGRAM__BOT_TOKEN` as "use the default bot's Vault token" in every process; in 1.6.1 removing the line stopped all services (the empty value fell back to the dev token) and migrate, mail and scheduler needed the bot AppRole.
- `prod_init.sh vault` also revokes its short-lived Vault token when the run fails.

## [1.6.1] - 2026-11-15

### Changed

- `IHSP_TELEGRAM__BOT_TOKEN` is optional in production when `IHSP_BOT_VAULT__*` is set: login, mini-app sign-in, the bot and notifications then use the Vault token of the default bot. `python -m app import-default-bot` stores the env token in Vault once (idempotent, never prints it); the identity service now gets the `IHSP_BOT_VAULT__*` AppRole.

### Security

- `prod_init.sh vault` revokes every earlier AppRole secret id (identity, telegram-bots, backup) before issuing new ones, does its work with a 15 minute Vault token instead of the root token and revokes it at the end, and reminds the operator to move `secrets/vault-init.txt` off the server.

## [1.6.0] - 2026-11-15

### Added

- Legal consent is enforced on the server: until a signed-in user has accepted the current published documents, every authenticated HTTP route answers `403` `legal/acceptance-required`, MCP tools are refused and the Telegram bot replies with a link to accept. Open without consent: `/v1/legal/*`, `/v1/me/legal/*`, `GET /v1/id/me`, `/v1/id/me/sessions*`, `/v1/me/privacy/*`. The web apps show the consent gate on that error.
- Server-to-server migration: Admin > Server migration (`GET /v1/admin/migration`, `POST /v1/admin/migration/start|rollback`, admin, step-up, audited) queues a request for the root host runner `scripts/migrate_runner.sh` (systemd path unit `materials/systemd/ihsp-migration.*`); the target is prepared with `scripts/migrate_target.sh`. Maintenance mode answers writes with `503` `common/maintenance` and `GET /v1/public/maintenance` feeds the banner of every web app. New setting `IHSP_MIGRATION__DIR`.
- Telegram AI chat: one forum topic per AI chat in private chats (table `ai.telegram_topics`, rename sync, icon pick, `/delete` with confirmation); UI blocks come through the `show_ui_block` tool and are shown at the end of the answer message, after the text, with per-channel prompts.

- Langfuse tracing of model calls (`IHSP_LANGFUSE__PUBLIC_KEY`, `__SECRET_KEY`, `__HOST`, `__CAPTURE_CONTENT`): task, model, tokens, latency, hashed user id and chat/notebook session; content only when `CAPTURE_CONTENT=true`; off without keys, never blocks a request, flushed on shutdown.
- Legal documents module: administrators edit versioned privacy, terms, biometric and AI documents (uz, ru, en) and publish them; `GET /v1/legal/documents[/{kind}]`, `GET /v1/me/legal/pending`, `POST /v1/me/legal/accept`, `/v1/admin/legal/*`. Registration (`POST /v1/id/register/complete`) takes `accepted_legal` and answers `legal/consent-required` when a published document is not accepted.
- Privacy module: a ZIP export of the user's data (`POST`/`GET /v1/me/privacy/exports`, `GET .../{id}/download`, one per 24 hours, link valid 7 days) and administrator-reviewed account erasure (`GET`/`DELETE /v1/me/privacy/erasure`, `/v1/admin/privacy/erasure-requests[/{id}/approve|reject]`). A personal-data spec per module drives export and erasure; the `privacy.erase_owner` job runs after the retention window.
- Reading lists: librarians pin lists (`PUT /v1/library/reading-lists/{id}/pin`) and set their sequence (`PUT /v1/library/reading-lists/order`); everyone sees pinned lists first, then the manual order. New cards carry `pinned` and `sort_order`; migration `library_0004`.
- Several Telegram bots: a registry (`admin.telegram_bots`, migration `admin_0005`) with per-bot features (`ai_agent`, `open_ai_agent`, `commands`, `notifications`, `announcements`, `mini_app`); tokens live only in Vault (`IHSP_BOT_VAULT__*`, AppRole `telegram-bots`, one path per bot) and the API shows the last four characters. The env token is imported as the default bot, which keeps today's behaviour. Admin routes `GET`/`POST /v1/admin/bots`, `PATCH /v1/admin/bots/{bot_id}`, `POST /v1/admin/bots/{bot_id}/rotate-token`, `POST /v1/admin/bots/announcements` (audited; every write needs a step-up `otp_code`, a wrong code answers 403 `identity/step-up-invalid`; 503 `admin/bot-telegram-unavailable` when Telegram is unreachable). Each extra bot has its own webhook path `/telegram/b/{hmac}` and secret header. Feature switches apply within 30 seconds; adding, enabling or rotating a bot needs a bot process restart. Existing servers need the `telegram-bots` AppRole first: see "Upgrading an existing server" in `docs/telegram-bots.md`. `iht-web` needs `bun run sync:openapi`.
- LMS access rules per course and per lesson: audience `public`, `signed_in`, `students` or `chosen` (groups and users), and `hidden` or `locked` when denied (`GET`/`PUT /v1/lms/courses/{id}/access`, `PUT /v1/lms/courses/{id}/steps/{step_id}/access`, MCP tool `set_access` under `lms.courses.write`; migration `lms_0005_access_rules`). A locked lesson answers 403 `lms/content-locked` and cards and outlines carry `locked`/`access`; the course page gives the lead as a contact (no Telegram handle for guests). Progress and points count only lessons the viewer can see; an attempt started before a lock can still be saved and submitted. Guest routes under `/v1/lms/public` are limited to 120 requests per minute per address.
- MCP tools `get_my_group` (scope `group:read`), `get_rating_book` (new scope `rating_book:read`) for students and `list_notifications` (scope `notifications:read`) for students and teachers; scope release `2026-12-mcp-2`. The scheduler queues `identity.offer_mcp_scopes` on every start, so after an update users of earlier connectors are offered the new scopes at once (deduplicated per user and release); accepting widens the connector without a Hydra client change.
- Academic: administrators delete a group (migration `academic_0014`); a student's group can be unset (`profile.group` is `null`) and every reader handles it. My group shows classmates' photos unless a student opts out of photo sharing.
- ПК/ИК control periods in the timetable, subgroup filtering, and EMIS-like student screens (rating book, honours) backed by EMIS data; EMIS sign-in failures answer 409 instead of 401.
- Library: catalogue text search, reader markup, covers, and an administrator backfill button for book metadata.
- MCP history tools for chats (`list_chats`, `get_chat`, scope `chats:read`); quick AI questions from the assistant; a notice in the web chat when the conversation continues in Telegram; per-bot chat descriptions.
- Public LMS: guests browse and read public courses under `/v1/lms/public`; course outlines group lessons by section.
- Sitemaps and robots for the public apps. Administrators upload the lyceum logo (png, jpeg or webp, up to 1 MiB, stored in S3): `PUT`/`DELETE /v1/admin/settings/lyceum-logo`, public `GET /v1/public/lyceum-logo`, and `branding.lyceum_logo_url` in `GET /v1/public/client-config`.
- The data export asks for a step-up code; maintenance mode refuses writes everywhere, including background ones.
- The pre-migration dump of `scripts/cloud_deploy.sh` covers the main and Hydra databases and is encrypted with `age` to `BACKUP_AGE_RECIPIENT` (`backups/pre-<tag>-<stamp>.dump.age`); the deploy stops before migrating without a recipient unless `IHSP_DEPLOY_PLAIN_DUMP=1`. `scripts/restore.sh` restores it and a failed deploy prints the command.

### Changed

- The calendar hides other subgroup lessons by default: the `timetable:hide-other-subgroup` flag in `preferences.onboarding_dismissed` is replaced by `timetable:show-other-subgroup` (migration `identity_0015` drops the old flag).
- `DELETE /v1/id/me` answers 202 with `{request_id, status}`: it files an erasure request for administrator review instead of scheduling deletion at once. Signing in during the window restores the account and closes the request.

### Fixed

- Lesson generation no longer revives a cancelled lesson linked to EMIS; reviving it collided with the EMIS lesson on `ex_lessons_room_no_overlap` on every run.
- The production bot process gets the SMTP relay settings, so "Telegram linked" mail is sent instead of failing on `localhost:1025`.
- EMIS outages and missing files log at info or warning instead of error; a missing file is not downloaded again on every sync.
- Learner LMS responses are `Cache-Control: private, no-store`: a shared browser no longer shows another account's cached course or lesson.
- The production compose passes the Langfuse settings, `IHSP_LIMITS__AI_TEXT_MAX_BYTES` and the notebook web-material settings, which were documented but ignored; a test keeps `.env.prod.sample` and the compose in step.
- `alembic check` covers the `certificates` schema.
- `materials/.env.prod.sample` documents `IHSP_BOT_VAULT__ROLE_ID` and `IHSP_BOT_VAULT__SECRET_ID`.

## [1.5.1] - 2026-11-14

### Added

- Universal MCP server `app` (`/app`, audience `mcp-app`) for students, teachers and LMS users: the student, teacher and LMS tools in one connector, tool names prefixed by their source server (`student_`, `teacher_`, `lms_`) and scopes namespaced (`teacher:marks:write`). The tool list, consent screen and every call honour the roles of the source server. `GET /v1/id/mcp-scopes`, connectors and the `server` filter of the admin MCP activity accept `app`.

### Fixed

- A connector of the teacher MCP server could not be stored: migration `identity_0014` widens the `server` CHECK of `id.mcp_connectors` to student, lms, admin, teacher and app.

## [1.5.0] - 2026-11-14

### Changed

- `GET /v1/me/today` is faster: the student, the next study day, the homework and the lesson items are resolved once per request, and all teachers come from one identity lookup (response unchanged).

### Added

- `python -m app seed-review`: creates or resets the public test accounts of the ChatGPT app review (student, teacher and LMS) with made-up data (group, timetable, lessons, marks, attendance, homework, a quiz, flash cards and a published course); safe on production, reruns change nothing that is right. The reviewer guide is `docs/chatgpt-review.md`.
- Login cues kill switch `IHSP_FEATURES__LOGIN_CUES` (off by default: admin and public cue routes answer 404, the admin page leaves the app map), `POST /v1/admin/login-cues/bulk-delete`, and the public `GET /v1/public/client-config` (feature flags and `IHSP_DOCS__*` links).
- A group added without an EMIS id is adopted by a normalized name match (case, spaces, hyphens, Cyrillic look-alikes), and the first EMIS link of a group kicks the new task `academic.repull_group`: it forces the curriculum and a full timetable backfill and queues a sync for every other member with a working EMIS link. Later registrations do nothing extra.
- Step-up and other one-time codes: a failed Telegram send is retried once, falls back to the verified recovery email, and when nothing delivers the code and cooldown are dropped and the request answers 503 `id/otp-delivery-failed` instead of a silent 202.
- Documentation site (MkDocs Material, published to GitHub Pages by `.github/workflows/docs.yml`) with guides for personal tokens and entrance devices; the `docs` dependency group holds `mkdocs-material`.
- Planner: each target of `GET /v1/me/marks/subjects/{id}/planner` has `paths`, up to five minimal ways to reach it (`extra_lesson_fives`, lowest `midterm` and `final`).
- Student card: `GET /v1/me/student-card`, `POST /v1/me/student-card/tokens` (a two-minute token, only its SHA-256 is kept in Redis) and the public `GET /v1/public/student-cards/{token}` with `/photo` (404 `student_card_not_found`); `iht-web` needs `bun run sync:openapi`.
- Honours: `GET /v1/me/honours` (red diploma, gold and silver medal rules with the blocking marks), admin rules under `honours` of `PUT /v1/admin/settings`, `GET /v1/me/emis/rating-book` (the EMIS rating book link); the EMIS profile gains the institution name, school certificate serial and number, direction and speciality; `iht-web` needs `bun run sync:openapi`.
- CORS exposes the `Date` header so the share card counts down by server time.

### Security

- `opentelemetry-api` 1.45.2.

### Known issues

- The assistant `find_feature` still lists the login cues page when cues are switched off.
- `seed-review` has no ПК/ИК period marks or notebooks; the admin MCP server has no review account.

## [1.4.0] - 2026-11-11

### Added

- Homework submissions: a student hands in files (`PUT/GET/DELETE /v1/me/homework/{lesson_id}/submission`, files uploaded through `/v1/files`), the teacher sees who submitted, who is late or missing, with download links (`GET /v1/staff/lessons/{lesson_id}/homework/submissions`); MCP tools `submit_homework`, `withdraw_homework_submission` (scope `homework:submit`) and `list_homework_submissions` (teacher scope `homework:read`); `get_homework` shows the submission status. New table `academic.homework_submissions`; `iht-web` needs `bun run sync:openapi`.
- MCP tool `upload_file` (scope `files:write`) on the student and teacher servers: a ChatGPT file parameter or base64 content becomes a ready file in the caller's Files; unsafe URLs are refused before any connection.
- Bot: the sign-in screen for an unlinked account offers two buttons, one to sign in with an existing ID account and one to register a new account with EMIS.

## [1.3.0] - 2026-11-11

### Added

- LMS MCP tool set: teachers can build whole courses from ChatGPT (`build_course`, AI drafts, block and question editing, `publish`, `restore_version`, staff, students, progress, attempts and `override_score`).
- Teachers MCP server at `/mcp/teacher` with tools over the teacher's own schedule, groups, journal, homework, temporary marks, ПК/ИК assessments and unfinished work, plus the teacher AI tools when the AI backend is wired.
- Teacher AI tools (questions, handouts, work checks, AI-authorship estimate with a caveat, lesson plan templates and plans) in the notebooks module; new AI tasks `teacher_questions`, `teacher_handout`, `teacher_work_check`, `teacher_ai_check`, `teacher_lesson_plan`. Templates and plans are the teacher's own files.
- Studio slides: a research step per planned slide and free pictures from Wikimedia Commons (credit shown on the slide and in the pptx notes), new image, stats, timeline and comparison layouts, and a build stage (`planning`, `researching`, `images`, `designing`) on the artifact. Settings `IHSP_NOTEBOOKS__SLIDES_*`; `iht-web` needs `bun run sync:openapi`.

### Changed

- Teachers are LMS administrators by default: new teachers (admin creation, EMIS sync, seed) get `lms_admin`, and migration `identity_0013` grants it once to every existing teacher. `ChangeRoles` lets `lms_admin` be granted to a teacher or an administrator; revoking `admin` removes `lms_admin` only from users who are not teachers. The admin role editor follows the same rule.
- Web search asks Parallel first (`IHSP_PARALLEL__*`, shared Redis limiter) and falls back to Exa on an error, a timeout, a rate limit or an empty answer; a deep search asks both and merges the pages by URL. The usage ledger and the logs name the provider.
- Parallel web search works without a key: in live mode without `IHSP_PARALLEL__API_KEY` it uses Parallel's free MCP endpoint (`IHSP_PARALLEL__MCP_URL`, `IHSP_PARALLEL__KEYLESS`, `IHSP_PARALLEL__KEYLESS_MAX_QPS`), with Exa as the fallback; a keyed setup still uses the Parallel API.
- New subject and lesson notebooks keep a title suffix (`notebooks.subject_title_suffix`, migration `notebooks_0016`) and show the subject's current name in the reader's language when opened (`NotebookTitles`, `ScheduleQueries.subject_titles`); a renamed notebook keeps its typed title.
- Teacher AI tools write questions and handouts in the language of the topic when no language is given.

### Fixed

- The Hydra discovery metadata lists the teacher MCP scopes, and the production env sample documents `IHSP_PARALLEL__MODE` and `IHSP_PARALLEL__API_KEY`.

## [1.2.1] - 2026-11-11

### Changed

- `POST /v1/admin/vault/unseal` takes only `{key}`: the `otp_code` field and the step-up code requirement are removed (administrator role, rate limit and audit stay). Other admin step-up flows are unchanged. `iht-web` needs `bun run sync:openapi`.

### Fixed

- `GET /v1/me/files` answered 500: the excuse attachment lookup used `.overlap` on a generic `ARRAY` column; it now uses the `&&` operator with a bound `uuid[]`.

## [1.2.0] - 2026-11-10

### Added

- Bot: with `IHSP_BOT__WIDGETS_ENABLED=true`, OpenUI blocks in private-chat answers are sent as Telegram widgets (Bot API 10.4) that follow the Telegram theme; group chats, unsupported or oversized blocks and API errors keep the Markdown rendering.
- Bot: every answer with OpenUI blocks gets a "See visualization" Mini App button (a URL button in groups) that opens the share app, for clients without widget support.
- Guest bot: answers may contain OpenUI blocks, sent as widgets in private chats (or degraded to Markdown), with a Mini App button to a 7-day public `g-` share stored in Redis.
- Excuses: curators exclude a student from lessons ("officially excused", from a date with an optional end, whole days, specific lessons or subjects); students request an excuse with a template (illness, volunteering, olympiad, family, other), dates, lessons, documents and a message thread; the curator approves or rejects from the web or Telegram. Excused lessons are locked in the journal, counted absent and excused, and get a work-off; the AI and MCP show them as officially excused.
- Face photos for entrance devices: students upload their own unless a curator or administrator has set one; administrators issue, revoke and audit entrance device keys (7-day call log); `POST /v1/device/identify` returns the student and the excuse status and tells the curator when a student who is not excused leaves during lessons. New dependency `opencv-python-headless` (YuNet and SFace models baked into the image).
- Personal API tokens (`ihsp_pat_`, scopes `me:read`/`me:write`, expiry, revocation, last use) for the `/v1/me/*` API.
- Administrators unseal Vault from the admin app (`/v1/admin/vault/*`, OTP step-up, the key share is never logged or stored).
- App map: `GET /v1/app-map` and a `find_feature` tool for the assistant and every MCP server; a four-step onboarding tour in the bot.
- Deployment: `scripts/deploy.sh` reads a git-ignored local env file and calls `scripts/cloud_deploy.sh`, which runs migrations, waits for a stability gate and rolls back to the previous image tag when the gate fails.
- Admin: `GET /v1/admin/users/{user_id}/face-photo` returns a student's face photo to administrators only.
- Dashboard: widgets `library_loans` and `notebook_recents`, and a full-width `4x1` size for announcements, alerts and today's lessons.

### Changed

- One rule for "excused" across the timetable, journal, attendance, dashboard and AI tools; schedule items carry `excused` and `excuse`.
- Bot: per-chat command menus, a hub menu, paginated lists and navigation footers.
- A sealed Vault is reported as sealed, so the admin app can offer the unseal page.
- README: a new banner and current screenshots.

### Fixed

- Gemini redirect sync received no query from nginx, so the `redirect_uri` error remained.

### Known issues

- Telegram widget method field names are not yet confirmed against the live Bot API; widgets stay off by default.
- Guest visualization links are public to anyone holding the link for 7 days.
- A sealed Vault is detected by matching the error text.
- A first deploy has no previous tag to roll back to.

## [1.1.1] - 2026-11-06

### Added

- First-time EMIS registration with a typed EMIS ID and a date of birth or unique password, limited to 5 wrong passwords per ID per hour.
- A required Telegram step in registration: a one-time `/start` link, or automatic linking inside the mini app.
- `POST /v1/id/me/emis-password/change`: change the password in EMIS with the current EMIS password and a second factor.

### Changed

- The public registration picker shows initials instead of given names.

### Fixed

- `/v1/admin/login-cues` and `/v1/admin/oauth-clients` answered 404 in production: nginx did not route them to the identity process.
- Gemini connectors failed with a `redirect_uri` error: per-user Google redirect URIs are now added to Gemini clients at authorization.

- `scripts/cloud_deploy.sh` could report success without restarting containers: `docker compose run` consumed the piped deploy script.

### Known issues

- The Telegram step is enforced in the web flow only; an account that leaves the page stays without a link.

## [1.1.0] - 2026-11-06

- Sharing: share a notebook or file by sign-in link or with named people, chat read-only in a private thread on your own limits, copy a shared notebook, attach one as live base materials.

### Changed

- **Breaking for MCP clients:** `get_marks` now returns marks grouped by subject (`{"subjects": [{"subject_id", "subject_name", "marks": [...]}]}`), for a date range or for exact semesters. A flat list of marks is gone, and a subject without marks has no entry.
- The MCP tool `get_course_media_link` now reports `idempotentHint: false`, because each call replaces the previous link.
- Bot menu buttons have icons, and their wording now matches the web apps: "Grades", "Email" and "Open the app" in English, "Уроки" in Russian.

### Added

- MCP lessons carry local start and end times, and `get_lesson_detail` returns material status and resources.
- MCP tools have no 200-card limit per call. A set still holds at most 500 cards.
- MCP create tools accept an optional `idempotency_key`: a retry within 24 hours returns the first result.
- `GET /v1/certificates/files/{id}/download-url`, so a certificate file can be opened from the Telegram mini app.
- The Test workflow also runs on pushes to `main`.
- MCP tools for students and course authors: flash cards, tests, notebooks, files, enrolled courses and media links. See the MCP section of the README for the list.
- `list_files` with origin `flashcards` also lists your flash card sets, your own and copies shared with you, with links. It needs `flashcards:read`.
- Media links from MCP can be listed and stopped (`GET /v1/lms/media/grants`, `DELETE /v1/lms/media/grants/{id}`).
- New MCP permissions are offered once per release and stay off until accepted. You can decide in Telegram or, new here, on the connectors page (`GET /v1/id/me/connectors/offers`, `POST /v1/id/me/connectors/offers/{id}/decision`).
- MCP call log for each person, kept for 90 days.
- Flash cards: merge sets, per-card statistics, restart a study session, review statistics and set settings.
- Certificate statistics group by a type's starred field, with an average when that field is a number.
- Open-source release: AGPL-3.0-only licence, SECURITY.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md, issue and pull request templates, CODEOWNERS, project skills for coding agents.
- `release` project skill: local CI, changelog, tagging, and image builds.
- `ty` type checker beside mypy in `scripts/style_check.sh`.
- Hydra `urls.error` points at a friendly page of the ID app.
- Lesson time blocks per weekday, Saturday and Sunday included: timetable entries accept weekdays 1 to 7 when the day has the block, and blocks of one day may not overlap. Migration `academic_0011` keeps Monday to Friday and retires old Saturday rows.

### Fixed

- Lessons EMIS still lists are no longer shown as cancelled when a weekday has different lesson times; a day without its own time borrows the nearest one until Administration sets it.
- Injected instructions in tool output, search results and notebook passages are removed before the model sees them, and messages attacking the rules get a fixed refusal.
- Assistant answers keep only the result of a worked sum, unless the question asks how or why.
- A media link tied to a connector is refused if the process cannot check that connector. The check is now set up with the LMS rather than in a later step.
- A star stored on a multiple-choice certificate field is ignored, so it can no longer break the statistics.
- Gemini MCP: Gemini CLI loopback redirects can self-register, and pre-created Gemini clients list the fixed CLI redirects. Each deploy updates existing pre-created clients.
- The EMIS bell sync no longer removes a different Friday or brings back a block removed from one day.

### Known issues

- Friday lesson times have not been checked against real EMIS data. EMIS sends no weekday times, so Administration sets them. Lessons wrongly cancelled earlier may need restoring by hand.
- The student assistant sometimes answers a Russian question about marks in English.
- The injection filter uses patterns: it can remove harmless text and miss new attacks.
- Telegram behaviour has not been checked on a real device, and Gemini sign-in has not been tried against the real service.
- MCP media links work as bearer links for 5 hours.

## [1.0.18] - 2026-11-05

### Added

- Prompt contract tests (`tests/ai/prompts`) and a real-model evaluation suite (`tests/ai/evals`, marker `real_model`, run only with `IHSP_AI_EVAL=1`).
- A normaliser that writes the Uzbek apostrophe as `ʼ` in final chat, notebook and guest answers.

### Changed

- Prompts ask for the result without the arithmetic and forbid repeating injected text.
- The answer language is set per request for every assistant. The author assistant also gets the narration guard.
- Shorter author tool descriptions.
- Notebook answers without citations no longer offer follow-up questions, unless they carry a valid action.

### Fixed

- `.env.prod.sample` documents the brand variables that the production compose file reads.
- Deployment tests match the current image versions.

### Known issues

- Answers sometimes still show worked sums, or repeat injected text while refusing it.

## [1.0.17] - 2026-11-04

### Added

- AI: projects, voice transcription, OpenUI block repair and table guidance, and safeguards for answer language, narration and tables.
- Bot: voice intake and rich answer rendering.
- Notebooks: AI flash card workspace with a hidden notebook.
- Academic: group photo export, group view and notes on future lessons.
- Identity: pre-created AI connectors with guarded MCP access.
- Dashboard: AI alert and composition wiring.
- One brand setting for user-visible names, and an export of Python dependency licences.

### Changed

- Shorter system prompts and tool descriptions, about 40% fewer input tokens per student message.
- Students use `make_document` instead of the separate document, presentation and spreadsheet tools.

### Security

- Updated joserfc, dnspython, pyasn1 and pypdf for known vulnerabilities.
- Pinned the base image and limited the secret-scanner exception for the anthropic SDK to exact files.

### Fixed

- The containers receive the OpenUI, Studio pipeline, guest and Bugsink settings.
