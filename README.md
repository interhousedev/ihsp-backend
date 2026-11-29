<p align="center">
  <img src="docs/assets/banner.svg" alt="Interhouse Student Platform backend" width="880">
</p>

<p align="center">
  <a href="https://github.com/interhousedev/ihsp-backend/actions/workflows/test.yml"><img alt="Tests" src="https://github.com/interhousedev/ihsp-backend/actions/workflows/test.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/interhousedev/ihsp-backend/actions/workflows/lint.yml"><img alt="Lint" src="https://github.com/interhousedev/ihsp-backend/actions/workflows/lint.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/interhousedev/ihsp-backend/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/interhousedev/ihsp-backend/actions/workflows/codeql.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/interhousedev/ihsp-backend/actions/workflows/build.yml"><img alt="Build, Trivy, cosign" src="https://github.com/interhousedev/ihsp-backend/actions/workflows/build.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License: AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-273d88"></a>
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-273d88">
</p>

<p align="center">
  <b>The open-source backend of my.iht: one platform for the students, teachers, curators, librarians and
  administrators of the Academic Lyceum International House Tashkent.</b>
</p>

<p align="center">
  <a href="#run">Run</a> ·
  <a href="#screens">Screens</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#security">Security</a> ·
  <a href="#deployment">Deployment</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="SECURITY.md">Report a vulnerability</a>
</p>

---

## Overview

IHSP (Interhouse Student Platform) connects to students' EMIS accounts and covers daily school life: calendar and timetable, marks and the teacher journal, homework, attendance and work-offs, an AI study assistant with notebooks and a Studio for quizzes, flash cards and slides, a library, courses (LMS), files and links, a student mailbox and a Telegram bot. Every user-facing text exists in Uzbek, Russian and English.

This repository holds the Python backend, the compose files, the edge nginx, the Hydra and Vault configuration and the deployment scripts. The web apps live in the sibling repository [`iht-web`](https://github.com/interhousedev/ihsp-frontend); the two meet at [`openapi/openapi.json`](openapi/openapi.json).

## Screens

| | |
|---|---|
| <img src="docs/assets/screens/sp-home.png" alt="Student home" width="420"><br>**Home.** Today's lessons, deadlines, marks and notices in one view. | <img src="docs/assets/screens/sp-timetable.png" alt="Timetable" width="420"><br>**Timetable.** Synced from EMIS, Monday to Friday, with room pages. |
| <img src="docs/assets/screens/sp-marks.png" alt="Marks" width="420"><br>**Marks.** Current and temporary marks, GPA, ПК and ИК, a planner. | <img src="docs/assets/screens/staff-journal.png" alt="Teacher journal" width="420"><br>**Teacher journal.** Marks, attendance, work-offs, EMIS reconciliation. |
| <img src="docs/assets/screens/sp-assistant.png" alt="AI assistant" width="420"><br>**AI assistant.** Tools for the school knowledge base, web search and generative UI blocks, with soft limits and a usage ledger. | <img src="docs/assets/screens/sp-notebooks.png" alt="Notebooks" width="420"><br>**Notebooks and Studio.** Sources in, grounded answers, quizzes, flash cards and slides out. |
| <img src="docs/assets/screens/library-catalog.png" alt="Library" width="420"><br>**Library.** Catalogue, loans, a reader with reading plans, public book pages. | <img src="docs/assets/screens/lms-catalog.png" alt="LMS courses" width="420"><br>**Courses (LMS).** Authoring, Common Cartridge import, certificates. |

Also: IHT ID single sign-on with passkeys, a Telegram bot (`@ihspbot`), inbound student mail, short links and shares, MCP servers, an admin console with limits, logs, knowledge and feedback.

## Run

```bash
git clone https://github.com/interhousedev/ihsp-backend.git iht-backend
cd iht-backend
uv sync --frozen
scripts/dev.sh all        # dev compose services, migrations, every HTTP router on :8000
```

Every external service (EMIS, OpenRouter, Exa, Telegram) runs in a deterministic fake mode by default, so no key is needed. See [Local development](#local-development) for the worker, the bot, demo data and the full stack in Docker.

## Apps and hosts

Production domain: `ihsu.uz` (the compose files build every host name from `DOMAIN`).

| Product | Host | Served by |
|---|---|---|
| my.iht (students) | `my.ihsu.uz`, installable app on `app.ihsu.uz` | iht-web `apps/sp` |
| IHT Учителям (teachers, curators) | `staff.ihsu.uz` | iht-web `apps/staff` |
| admin.iht (administration) | `admin.ihsu.uz` | iht-web `apps/admin` |
| lms.iht (courses) | `lms.ihsu.uz` | iht-web `apps/lms` |
| library.iht | `lib.ihsu.uz` | iht-web `apps/library`, public book pages by the `api` process |
| IHT ID (sign-in, single sign-on) | `id.ihsu.uz` | iht-web `apps/id` plus Ory Hydra |
| Shares, short links | `s.ihsu.uz` | iht-web `apps/share`, short links by the `api` process |
| API, MCP | `api.ihsu.uz`, `mcp.ihsu.uz` | this repository |

Other hosts: room pages `ihsu.uz/r/{room}`, inbound mail `mail.ihsu.uz`, the Telegram bot `@ihspbot`.

### Search indexing (Google Search Console)

Submit these sitemaps, one property per host:

| Host | Sitemap | Produced by |
|---|---|---|
| `ihsu.uz` | `https://ihsu.uz/sitemap.xml` | `apps/landing` static export (`robots.txt` too) |
| `lib.ihsu.uz` | `https://lib.ihsu.uz/sitemap.xml` (index of `sitemap-pages.xml` and `sitemap-books.xml`) | iht-backend, `api` process; only public published books and materials |

`lms.ihsu.uz` has no public page (every course page needs a sign-in), so its `robots.txt` disallows everything and it has no sitemap. The signed-in pages of the library are `noindex`.

## Architecture

A modular monolith in Python 3.13: FastAPI, aiogram 3, SQLAlchemy 2 (async, asyncpg), Alembic, taskiq on Redis. One Docker image runs several processes (`python -m app <process>`):

| Process | Serves |
|---|---|
| `identity` | `/v1/id/*`, the OAuth token handler `/v1/oauth/*`, the Hydra hook, the internal EMIS gateway. Holds the Vault AppRole and the JWT-bearer signing key |
| `api` | every other `/v1/*` route, MCP servers, short links, room pages, public library pages |
| `bot` | Telegram webhook (production) or polling (development) |
| `mail` | inbound SMTP for `mail.ihsu.uz` |
| `worker` | taskiq tasks: EMIS sync, file processing, notifications, mail, embeddings, notebooks |
| `scheduler` | taskiq cron, exactly one instance |
| `migrate` | `alembic upgrade heads` and the Hydra migration, then exits |
| `all` | development only: every HTTP router on port 8000 |

Infrastructure: PostgreSQL 16 with pgvector (one schema per module), Redis 7, S3-compatible storage (RustFS locally, a provider bucket in production), HashiCorp Vault for EMIS credentials, Ory Hydra for OAuth and OpenID Connect, OpenRouter for language models, Exa for web search, optionally Langfuse for tracing model calls, an external SMTP relay for outgoing mail.

Every module owns a PostgreSQL schema and never reads another module's tables. Inside a module the layers are `domain`, `ports`, `application`, `infrastructure` and `wiring.py`; the process entry points are in `app/interfaces/` (http, bot, mcp, smtp, jobs). The rules are in [CODESTYLE.md](CODESTYLE.md).

```mermaid
flowchart LR
  subgraph clients[Clients]
    web[iht-web apps<br/>my · staff · admin · lms · library · id]
    tg[Telegram]
    mcpc[MCP clients]
    smtp_in[Inbound mail]
  end
  nginx[edge nginx<br/>TLS, headers, routing]
  web --> nginx
  mcpc --> nginx
  tg --> nginx
  subgraph image[One Docker image: python -m app &lt;process&gt;]
    identity[identity<br/>/v1/id, OAuth token handler]
    api[api<br/>/v1/*, MCP, short links]
    bot[bot<br/>aiogram webhook]
    mail[mail<br/>SMTP]
    worker[worker<br/>taskiq]
    scheduler[scheduler<br/>cron, one instance]
  end
  nginx --> identity & api & bot
  smtp_in --> mail
  subgraph modules[Modules: domain · ports · application · infrastructure]
    m1[identity · academic · admin · ai · notebooks · knowledge · vectors]
    m2[library · lms · certificates · files · links · flashcards · mail · notify · dashboard]
  end
  identity & api & bot & mail & worker --> modules
  scheduler --> redis
  modules --> pg[(PostgreSQL 16<br/>+ pgvector<br/>schema per module)]
  modules --> redis[(Redis 7<br/>queues, limits)]
  modules --> s3[(S3 storage)]
  identity --> vault[Vault<br/>EMIS credentials]
  identity --> hydra[Ory Hydra<br/>OAuth / OIDC]
  modules --> ext[EMIS · OpenRouter · Exa · SMTP relay]
```

## Security

MCP OAuth clients register only through `POST /v1/oauth/mcp/register`, which checks the redirect allowlist in `app/modules/identity/domain/mcp_clients.py`; Hydra's own registration is off. A user's own client (`/v1/id/me/mcp-clients`) passes consent for its owner only.

The full policy and the disclosure process are in [SECURITY.md](SECURITY.md). In short:

- **Sign-in.** IHT ID runs on Ory Hydra (OAuth 2.0 and OpenID Connect, authorization code with PKCE for every web app). Refresh tokens live in `HttpOnly` cookies behind a token handler on the `identity` process; passkeys, one-time admin codes and password policy are enforced server side. Only the `identity` process holds the Vault AppRole and the JWT-bearer signing key.
- **Secrets.** EMIS credentials are encrypted with Vault transit and stored in Vault KV, never in PostgreSQL. With `IHSP_ENV=prod` the app refuses development secrets, fake modes and `localhost` URLs.
- **Rate limits and enumeration.** A Redis fixed-window limiter guards sign-in, registration, codes and public endpoints; answers do not reveal whether an account exists.
- **AI access controls.** Every model call is a named AI task, passes an access guard (per-role and per-user access, soft limits changed at runtime) and is written to the usage ledger. Tools that change data need explicit user approval; guest bot users only reach the public knowledge base.
- **Generative UI.** OpenUI blocks in AI answers are parsed against a fixed catalogue, validated and repaired once by a small model; a block that is still broken or unsafe is dropped, and clients without OpenUI get a Markdown rendering. The model never ships raw HTML or script to a browser.
- **SSRF and uploads.** Outbound fetches (link checks, certificates, notebook sources) go through URL policies that refuse private, loopback and link-local addresses and handle redirects themselves; uploads are checked by content type (libmagic) against per-feature allowlists.
- **Faces and entrance devices.** Face embeddings are biometric data: a face set by staff is locked against the student. Entrance devices authenticate with a hashed bearer token (`ihsp_dev_…`) shown once, are rate limited, and their calls and passages are purged after 7 days. See [SECURITY.md](SECURITY.md).
- **Supply chain.** CI pins actions by commit, builds the image with an SBOM and provenance attestations, scans it with Trivy (fixable critical and high findings fail the build), signs it with keyless cosign, and runs CodeQL and a secrets scan. Dependabot updates dependencies weekly.

## MCP servers

Eight servers let an AI app work for a signed-in person, each under scopes the person chose on the connectors page of IHT ID. Only the LMS and librarian servers publish and delete, apart from a student's own flash cards and the club events and media a club manager runs.

- **Students:** `get_schedule`, `get_my_subjects`, `get_subject_lessons`, `get_lesson_detail`, `get_lesson_materials`, `get_homework`, `submit_homework`, `withdraw_homework_submission`, `get_marks`, `get_results`, `get_gpa`, `get_attendance`, `refresh_my_marks`, `get_sync_status`, `get_my_teachers`, `get_teacher_timetable`, `list_files`, `search_files`, `read_file`, `list_flashcard_sets`, `get_flashcard_set`, `create_flashcard_set`, `update_flashcard_set`, `add_flashcards`, `update_flashcard`, `batch_edit_flashcards`, `delete_flashcards`, `list_tests`, `get_test`, `create_test`, `batch_edit_test_questions`, `list_notebooks`, `get_notebook`, `search_notebooks`, `create_notebook`, `add_notebook_sources`, `read_notebook_source`, `list_notebook_outputs`, `generate_notebook_output`, `list_my_courses`, `get_course_curriculum`, `get_course_step`, `get_course_media_link`, `search_library`, `get_library_item`, `read_library_text`, `search_knowledge`, `get_my_group` (`group:read`), `get_rating_book` (`rating_book:read`), `list_notifications` (`notifications:read`, also on the teacher server).
- **LMS:** `list_courses`, `get_course`, `create_course`, `update_course`, `delete_course`, `create_module`, `update_module`, `delete_module`, `create_section`, `get_step`, `create_step`, `update_step`, `delete_step`, `list_block_types`, `add_block`, `update_blocks`, `upload_asset`, `set_code_tests`, `set_video_checkpoints`, `get_translations`, `save_translations`, `review_translations`, `draft_translations`, `read_external_source`, `add_question`, `build_course`, `generate_course_draft`, `generate_lesson`, `update_block`, `move_block`, `delete_block`, `update_question`, `move_question`, `delete_question`, `move_step`, `move_section`, `update_settings`, `get_settings`, `set_access`, `publish`, `restore_version`, `list_staff`, `add_staff`, `remove_staff`, `list_students`, `course_progress`, `list_attempts`, `get_attempt`, `override_score`, `list_pending_changes`, `list_versions`, `find_feature`. Teachers can build a whole course from ChatGPT: `build_course`, fill steps, review `list_pending_changes`, `publish` (there is no unpublish). `set_access` restricts a course or a lesson to signed-in users, students or chosen groups and users, hidden or shown locked.
- **Administration (read-only):** `search_users`, `get_student`, `list_groups`, `get_group`, `list_teachers`, `get_timetable`, `list_lessons`, `attendance_stats`, `missing_attendance`, `list_broadcasts`, `audit_log`, `sync_status`.
- **App** (`/mcp/app`, everyone with a student, teacher or LMS role): the student, teacher and LMS tools in one connector. Every tool name carries its source server (`student_get_marks`, `teacher_set_temporary_mark`, `lms_list_courses`) and every scope is namespaced (`student:marks:read`, `teacher:marks:write`, `lms:lms.courses.read`). The tool list and the consent screen offer only what the roles of the person allow, and every call checks the roles again against its source server.
- **Teachers** (`/mcp/teacher`, teachers only; the teacher's own groups and lessons only): `get_today`, `get_timetable`, `get_lesson`, `find_feature`, `list_my_groups`, `get_group_roster`, `get_journal`, `get_group_attendance`, `my_missing_attendance`, `set_homework`, `clear_homework`, `list_homework_submissions`, `list_temporary_marks`, `get_student_record`, `set_temporary_mark`, `delete_temporary_mark`, `list_assessments`, `create_assessment`, `update_assessment`, `get_unfinished_work_report`, plus the homework board, per-lesson submission settings and submission review (grade 2–5 as a temporary mark, or return with a comment). Scopes: `schedule:read`, `groups:read`, `journal:read`, `homework:read`, `homework:write`, `marks:read`, `marks:write`, `assessments:read`, `assessments:write`, `workoffs:read`, `materials:generate`, `lesson-plans:read`, `lesson-plans:write`. The AI tools (`generate_questions`, `generate_handout`, `check_student_work`, `check_ai_authorship`, `list_plan_templates`, `register_plan_template`, `generate_lesson_plan`) appear only when the container sets `teacher_ai_tools`. Administrators read through the administration server.
- **Admission** (`/mcp/admission`, students and admission staff; also in `/mcp/app`): a student's application, documents, plans, own finds, learning record and calendar export; staff see a student only with that student's AI consent and never recommendation letters, bank or finance data.
- **Library** (`/mcp/library`, every signed-in person; only what that person may see in the library): search books by words or by meaning (`search_books`, `semantic_search`), book details and file links (`get_book`, `get_file_link`), page text (`read_pages`), search inside a book (`search_in_book`), page images (`render_page`), suggestions as names or with files (`suggest_books`), subjects, topics, collections, reading lists, and the person's shelf, progress and annotations. Scopes: `books:read`, `books:search`, `pages:read`, `shelf:write`.
- **Librarian** (`/mcp/librarian`, librarians and administrators): everything the librarian pages do: books (create, edit, attach files, publish, unpublish, take down, import, cover and page backfills, page images), reading lists, collections, topics, subjects, moderation queue, reports and suggestions, UniLibrary search and pinning, statistics and search reindexing; sanctions and UniLibrary settings and feeds stay admin-only. Scopes: `catalogue:read`, `catalogue:write`, `files:write`, `lists:write`, `taxonomy:write`, `external:write`, `moderation:write`, `stats:read`.

`list_files` with origin `flashcards` also returns the person's sets as `flashcard_sets`, with links; this needs `flashcards:read`. The connectors page lists calls (kept 90 days), open offers of new scopes and media links. The trust rules are in [SECURITY.md](SECURITY.md#mcp-boundary).

## School knowledge base

The `knowledge` module holds school facts (rules, schedules, staff, procedures, contacts). Administrators edit them on the admin "Knowledge" page (`iht-web` route `apps/admin/src/app/(console)/knowledge`), backed by `app/interfaces/http/v1/admin_knowledge/`.

- Search is hybrid: pgvector similarity, pg_trgm similarity on key, title and value, and full text, fused by reciprocal rank.
- The AI assistants (`search_knowledge_base` tool) and the notebook chat look facts up through `KnowledgeSearchPort`. A search with zero hits notifies every administrator through `notify_knowledge_gap` (the query only, deduplicated for 24 hours); a failed notification is logged and ignored.
- Settings: `IHSP_KNOWLEDGE__VECTOR_MIN_SIMILARITY` (0.45), `IHSP_KNOWLEDGE__TRIGRAM_MIN_SIMILARITY` (0.2), `IHSP_KNOWLEDGE__CANDIDATES` (20, hits per signal before fusion), `IHSP_KNOWLEDGE__DEFAULT_LIMIT` (5).

## Repository layout

| Path | Content |
|---|---|
| `app/` | The application: `bootstrap/` (one composition root per process), `modules/<name>/`, `interfaces/`, `shared/`, settings |
| `migrations/` | Alembic, one branch per module (see `migrations/README.md`) |
| `tests/` | Unit, HTTP, model/migration, integration and deployment tests, fakes for every port in `tests/fakes/` |
| `materials/` | Compose files (`docker-compose.dev.yaml`, `.local.yaml`, `.prod.yaml`), nginx, Hydra, Vault, certbot, env samples |
| `scripts/` | `dev.sh`, `local_up.sh`, `local_down.sh`, `cloud_deploy.sh`, `prod_init.sh`, `backup.sh`, `export_openapi.py`, seeds and smoke tests |
| `openapi/openapi.json` | The exported OpenAPI document, the contract with iht-web |
| `locales/` | Translations (uz, ru, en) |
| `.github/` | CI workflows, Dependabot, issue and pull request templates, CODEOWNERS |
| `.claude/skills/` | Project skills for coding agents (security review, testing, migrations, API contract, bot, OpenUI, copy, AI Studio) |
| `docs/`, `mkdocs.yml` | MkDocs site (personal tokens, Telegram bots, entrance devices) published to GitHub Pages; `docs/assets/` holds the README banner and screenshots |

## Prerequisites

- Docker 28 or newer with compose v2.
- [uv](https://docs.astral.sh/uv/) (it installs Python 3.13).
- [Bun](https://bun.sh) 1.3, because the local full stack builds the web apps on the host.
- `libmagic` (`brew install libmagic` on macOS; the Docker image already has it).
- For the local full stack, a checkout of `iht-web` next to this repository (`../iht-web`), or its path in `IHSP_WEB_DIR`.

## Local development

Mode 1, infrastructure in Docker and code on the host:

```bash
scripts/dev.sh all          # starts the dev compose services, migrates, serves every HTTP router on :8000
scripts/dev.sh worker       # taskiq worker (second terminal)
scripts/dev.sh scheduler    # cron (third terminal, exactly one)
scripts/dev.sh bot          # Telegram bot (polling, or fake)
uv run python scripts/hydra_bootstrap.py   # once: registers the OAuth clients in Hydra
uv run python -m app seed-demo             # once: demo term, groups, timetable, users
```

The API is on `http://localhost:8000`, Hydra on `http://localhost:4444`, Mailpit (login codes) on `http://localhost:8025`. The web apps run from the `iht-web` checkout with `bun run dev` and call these ports directly.

Mode 2, the whole product in Docker (`*.localhost`, plain HTTP, fake EMIS, OpenRouter and Telegram):

```bash
scripts/local_up.sh          # build, start, register the OAuth clients, seed demo data
scripts/local_down.sh        # stop; add --wipe to delete the data
```

`local_up.sh` needs the `iht-web` checkout (`../iht-web` or `IHSP_WEB_DIR=/path/to/iht-web`) and stops with an error if it is missing. It builds the seven web apps on the host one at a time and packs them with `deploy/Dockerfile.prebuilt` of the web repository, so the Docker VM never runs `next build`. Options: `--no-build`, `--full-build` (build the web image inside Docker; needs a large Docker VM), `--no-seed`. Open `http://my.localhost/` and sign in with a demo login.

Demo logins (local stack only): `admin.ihsp` / `AdminDemo1` (the admin one-time code arrives in Mailpit), `usmonov.bobur` / `TeacherDemo1`, `abdullayev.alisher` / `StudentDemo1`, `tursunov.sardor` / `LibrarianDemo1`.

`python -m app seed-review` (idempotent, safe on production) creates or resets the three public accounts of the ChatGPT app review and their made-up data; it needs a current term and the Vault AppRole, so on a server run it in the `identity` container (`docker compose --env-file .env.prod -f materials/docker-compose.prod.yaml exec identity python -m app seed-review`). See [docs/chatgpt-review.md](docs/chatgpt-review.md).

## Configuration, fake and real modes

All settings are `IHSP_*` environment variables, nested with `__` (for example `IHSP_DATABASE__POOL_SIZE`). `IHSP_ENV_FILE` takes a comma-separated list of dotenv files; later files override earlier ones and a `?` prefix marks a file optional. Templates are `materials/.env.sample`, `materials/.env.local.sample` and `materials/.env.prod.sample`. With `IHSP_ENV=prod` the app refuses development secrets, fake modes and `localhost` URLs.

By default every external service runs in a fake, deterministic mode that needs no key:

| Service | Mode variable | Real mode also needs |
|---|---|---|
| EMIS | `IHSP_EMIS__MODE` | EMIS access of registered students |
| OpenRouter | `IHSP_OPENROUTER__MODE` | `IHSP_OPENROUTER__API_KEY` |
| Langfuse (optional tracing) | on when an administrator saves a project | none: Administration, "Pipelines" -> "Langfuse tracing" (host default `https://cloud.langfuse.com`; secret key in Vault) |
| Exa | `IHSP_EXA__MODE` | `IHSP_EXA__API_KEY` |
| GitHub and Google Drive (AI reviewer and `read_external_source`) | none | optional `IHSP_GITHUB__TOKEN` (higher rate limit), `IHSP_GOOGLE__DRIVE_API_KEY` (public Drive folders) |
| Parallel (primary web search, Exa is the fallback) | `IHSP_PARALLEL__MODE` | `IHSP_PARALLEL__API_KEY` (optional: without it the free MCP endpoint `IHSP_PARALLEL__MCP_URL` answers; `IHSP_PARALLEL__KEYLESS=false` leaves Exa alone) |
| Telegram | `IHSP_TELEGRAM__MODE` | `IHSP_TELEGRAM__BOT_TOKEN`, `IHSP_TELEGRAM__BOT_USERNAME` (the default bot; more bots are added on the admin Bots page, their tokens live in Vault under `IHSP_BOT_VAULT__*`; the token may be left empty after `python -m app import-default-bot` has stored it in Vault) |
| Faces | `IHSP_FACES__MODE` (`opencv`) | the YuNet and SFace models in `IHSP_FACES__MODEL_DIR` (`scripts/download_face_models.sh`; the image bakes them into `/opt/face-models`) |

Secrets live only in git-ignored files: `.env.local` (copy `materials/.env.local.sample`, used by `local_up.sh`), `materials/dev-keys/secrets.env` (used by `scripts/dev.sh`), `.env.prod` and `secrets/`. Never commit or print a key.

## Rebranding

User-visible names come from `IHSP_PUBLIC_APP_NAME` and `IHSP_BRAND__ORG_NAME`, `__ORG_ALIAS`, `__LIBRARY_SITE` (`app/shared/brand.py`, documented in `materials/.env.sample`; production: `PUBLIC_APP_NAME`, `BRAND_*`). Locale files and AI prompts hold the placeholders `{brand}`, `{brand_id}`, `{org_name}`, `{org_alias}`, `{library_site}`. A rename changes these variables only. Changing the name changes the issuer shown for new TOTP enrolments; authenticators already set up keep the old label.

## Tests and checks

The tests need the dev compose services (Postgres with pgvector, Redis, S3, Vault):

```bash
docker compose -f materials/docker-compose.dev.yaml up -d --wait postgres redis s3 s3-init vault vault-init
uv sync --frozen
IHSP_ENV_FILE=materials/dev.env uv run pytest -q -p no:cacheprovider     # everything
uv run pytest tests/<module>/unit -q                                      # unit tests need no services
scripts/style_check.sh      # black --check, isort --check-only, flake8, mypy, ty
scripts/test.sh             # pytest with coverage
```

The dev Vault keeps its data on the `vault_data` volume; `vault-init` initialises it once (unseal key and root token in the git-ignored `materials/dev-keys/vault-init.json`), unseals it on every start and keeps the token `dev-root`. `docker compose down -v` wipes it (delete `vault-init.json` too).

`tests/deploy` parses the Dockerfiles, nginx templates and compose files and runs `docker compose config` and `nginx -t`, so it needs Docker.

## Documentation site

The guides in `docs/` are built with MkDocs Material and published to <https://interhousedev.github.io/ihsp-backend/> on every push to `main` that touches them. Preview locally:

```bash
uv run --group docs mkdocs serve
uv run --group docs mkdocs build --strict    # what CI runs; writes site/
```

## API contract with iht-web

When adding a feature page, add it to `app/shared/app_map.py` (the assistant `find_feature`, the MCP tool and `GET /v1/app-map` read it).

`openapi/openapi.json` is the contract. After any change of a route or schema:

```bash
IHSP_ENV_FILE=materials/dev.env uv run python scripts/export_openapi.py
git add openapi/openapi.json
```

CI fails when the committed document differs from the export. Then, in the `iht-web` checkout, run `bun run sync:openapi` (it copies this file to `packages/api/openapi.json` and regenerates the typed client) and commit the result there.

## Deployment

One Docker host runs everything: PostgreSQL, Redis, Vault, Hydra, the backend processes, the `web` image (static apps), the edge nginx with Let's Encrypt, and certbot. The server pulls images built by CI (`ghcr.io/<owner>/ihsp-backend` and `ihsp-web`); nothing is built on it.

1. Server: Linux with Docker and the compose plugin, at least 4 vCPU and 8 GB RAM, ports 25, 80 and 443 open, an SSH user in the `docker` group that owns `/opt/ihsp`.
2. DNS: A/AAAA records for `ihsu.uz`, `id`, `my`, `app`, `staff`, `admin`, `lms`, `lib`, `s`, `api`, `mcp`, `logs` and `mail`; an MX record for `mail.ihsu.uz`; SPF, DKIM and DMARC TXT records for the mail domain.
3. Object storage: a bucket and an access key at an S3 provider (or the bundled RustFS profile).
4. Accounts: OpenRouter, Exa, a Telegram bot from @BotFather, an outgoing SMTP relay, EMIS access.
5. `cp materials/.env.prod.sample .env.prod` and fill in the `>>> SET <<<` values (`DOMAIN`, `ACME_EMAIL`, `IMAGE_OWNER`, `TAG`, S3, Telegram, OpenRouter, Exa, SMTP). The file is a secret: mode 600, never committed.
6. `scripts/cloud_deploy.sh deploy@<server> --init` copies the files, generates the remaining secrets and the JWT key (`prod_init.sh env`), then runs `prod_init.sh init`: images, PostgreSQL and Redis, Vault initialisation and unseal, TLS certificates, migrations, Hydra and its OAuth clients, the S3 bucket, all services, and the first administrator with a one-time activation link. Production never runs seed data.
7. After the first deployment move `secrets/vault-init.txt` (five unseal keys and the root token) off the server into a password manager and delete it. Install the cron lines that `prod_init.sh` prints (certificate renewal reload, nightly `scripts/backup.sh --keep 14`). Check `https://api.<domain>/health` and open the admin app's Limits & usage page to review the AI limits.

Updates and rollback: `scripts/cloud_deploy.sh deploy@<server> --tag 1.1.0`. It keeps the server's `.env.prod` (`--push-env` overwrites it), pulls images, runs the Hydra and app migrations (a failing migration stops the deploy before any process is replaced) and starts everything. Rollback is `--tag <previous>`; migrations are forward only, so a schema-changing release may need a restored backup.

Local one-command deploy: `cp deploy.local.env.sample deploy.local.env` (git-ignored; set `IHSP_DEPLOY_HOST`, `IHSP_REMOTE_DIR`), then `scripts/deploy.sh --tag <version>`. Before replacing anything it records the running tag and takes a `pg_dump -Fc` of `ihsp` and `hydra` into `backups/pre-<tag>-<ts>.dump.age` (age-encrypted to `BACKUP_AGE_RECIPIENT`; the deploy stops before migrating if `age` or the recipient is missing, unless `IHSP_DEPLOY_PLAIN_DUMP=1`), then migrates and starts the new images. A stability gate (`IHSP_DEPLOY_STABLE_SECS`, default 60) watches restart counts and running state of every service and `/health`; on failure it restores the previous tag and recreates the services. The database is never restored automatically: restore the pre-deploy dump with `scripts/restore.sh backups/pre-<tag>-<ts>.dump.age` (needs the age identity, `BACKUP_AGE_IDENTITY`) if a migration must be undone. A first deploy has no previous tag to fall back to.

When Vault is sealed, TOTP sign-in answers `id/vault-sealed`; administrators sign in with the one-time e-mail code and the admin app shows an unseal banner.

`scripts/prod_init.sh vault` can be re-run: it revokes the previous AppRole secret ids (identity, telegram-bots, backup) and issues new ones in `.env.prod` (recreate api, bot, worker and identity afterwards), and works with a 15 minute Vault token that it revokes at the end; the root token only mints it.

Vault is a single node and starts sealed after every reboot. Until it is unsealed, registration and EMIS sync pause. Unseal with `ssh -t deploy@<server> 'cd /opt/ihsp && scripts/prod_init.sh unseal'`.

Backups: `scripts/backup.sh` dumps both databases, a Redis snapshot and a Vault Raft snapshot, encrypts them to the public key `BACKUP_AGE_RECIPIENT` (keep the private key off the server) and optionally uploads them to a versioned S3 bucket.

Error tracking: self-hosted Bugsink (`bugsink/bugsink`, Sentry-compatible) at `logs.<domain>` receives errors, stack traces and WARNING+ log records from every backend process and, when `NEXT_PUBLIC_BUGSINK_DSN` is set, from the browser apps. Events live in a `bugsink` PostgreSQL database: `BUGSINK_DB_MODE=main` (default) creates it in the main PostgreSQL, `dedicated` runs a separate container. `scripts/backup_bugsink.sh` uploads a nightly encrypted dump to the `sp-logs` bucket (`BUGSINK_BACKUP_S3_*`). After the first start, create a project in the Bugsink UI and set `IHSP_BUGSINK__DSN`; set `IHSP_BUGSINK__API_URL` and `IHSP_BUGSINK__API_TOKEN` so the admin app's Logs page (`GET /v1/admin/logs/issues`) lists recent issues with links to Bugsink. An empty DSN or token turns each part off.


### Server migration

Administrators move the platform to a new server from Admin > Server migration; the source stays untouched and read-only.

1. On the new server install a fresh ihsp (`scripts/cloud_deploy.sh <new-host> --init`, same image tag), then run `scripts/migrate_target.sh prepare --host <new-host>` as root. It creates the restricted user `ihsp-migrate` (write-only `rrsync` into `/opt/ihsp/incoming`, no shell) and prints a single-use pairing token.
2. Once on the old server, as root: `scripts/migrate_runner.sh install`. It creates `data/migration` (mounted into the api as `/migration`, `IHSP_MIGRATION__DIR`) and enables the systemd path unit `ihsp-migration.path`.
3. In the admin app enter the target host and the token, confirm with the step-up code and start. Every web app shows a maintenance banner and all writes answer `503` (`common/maintenance`); logins and the migration page stay open.
4. The host runner (root, started by the path unit) stops worker, scheduler, bot and mail, then copies PostgreSQL (`pg_dump` of `ihsp`, `hydra` and `bugsink`), the Redis snapshot (pending taskiq tasks), the bundled object store (skipped for an external S3), `.env.prod`, `secrets/`, `materials/`, a Vault Raft snapshot and `backups/`, and sends them over SSH to the target. Progress shows on the admin page. The api never gets root or the Docker socket: it only writes a 0600 request file. Nothing on the source is deleted.
5. On the target run `scripts/migrate_target.sh finish <id>`. It first revokes the key and ends the migration user's sessions, moves the upload into the root-only `/opt/ihsp/migration-staging/<id>` and verifies the checksums and every dump there, before anything is stopped. Then it restores everything: databases with their owners and the old passwords, Redis, the object store (replaced), the Vault snapshot and the backups. `prepare`, `finish` and `abort` hold one lock; a second `finish` refuses. Exit code 3 means Vault was not restored (keys or snapshot missing). Then unseal Vault with the old server's keys (`scripts/prod_init.sh unseal`), start the stack with the command `finish` prints (or `scripts/cloud_deploy.sh`) and switch the DNS. The source stays read-only with a link to the target.
6. Rollback: `migrate_target.sh abort` on the target revokes the key. Before the restore started it drops the data; after it, it stops the target stack and keeps the staged data, and you must confirm nothing runs on the target before pressing "Leave maintenance" on the source admin page (workers restart, writes resume).

AI spending is capped by soft limits (`IHSP_LIMITS__*`) that administrators change at runtime on the Limits & usage page; every model call is recorded in the usage ledger. Set a hard spending cap at OpenRouter and at Exa as well.

Verify an image signature with `cosign verify ghcr.io/<owner>/ihsp-backend@<digest> --certificate-identity-regexp 'github.com/<owner>/' --certificate-oidc-issuer https://token.actions.githubusercontent.com`.

## Continuous integration

| Workflow | When | What |
|---|---|---|
| `lint.yml` | every push and pull request | black, isort, flake8, mypy, ty |
| `test.yml` | pull requests and pushes to `main` | the whole pytest suite against the dev compose services, the committed `openapi.json` check, a secrets scan |
| `build.yml` | pushes to `main`, tags `v*`, manual | builds `ghcr.io/<owner>/ihsp-backend`, SBOM and provenance, Trivy scan (fails on fixable critical and high findings), keyless cosign signature, channel tags |
| `codeql.yml` | pull requests, `main`, weekly | CodeQL for Python |

Dependabot updates the actions, the base images, the compose images and the Python dependencies weekly. Release: push a tag `v1.2.3`; the image is published as `1.2.3`, `1.2` and `sha-<commit>`.

## Links

- Web apps: the sibling repository [`iht-web`](https://github.com/interhousedev/ihsp-frontend); the contract is [`openapi/openapi.json`](openapi/openapi.json).
- [CONTRIBUTING.md](CONTRIBUTING.md), [CODESTYLE.md](CODESTYLE.md), [SECURITY.md](SECURITY.md), [CHANGELOG.md](CHANGELOG.md)

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before you open a pull request: setup, tests first, the commit convention and the API contract workflow. [CODESTYLE.md](CODESTYLE.md) has the coding rules, [CLAUDE.md](CLAUDE.md) and [`.claude/skills/`](.claude/skills) have the instructions for coding agents. Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md). Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md), never in a public issue.

## License

Copyright (C) 2026 Alex Sayfi and contributors.

IHSP is free software under the [GNU Affero General Public License v3.0 only](LICENSE) (`AGPL-3.0-only`). You may use, study, change and share it. If you run a modified version as a network service, you must offer its users the corresponding source code of your version under the same licence.

## Third-party licenses

`licenses/python.json` lists the production Python dependencies with their licenses and project links. Write it with `uv sync --frozen && uv run python scripts/export_licenses.py`. The web repository reads the file to regenerate the license list that its Settings page shows (`bun run generate-licenses` in `iht-web`). Run the script after any dependency change and commit the file.

## Privacy: third-party processors of AI data

Model calls go to OpenRouter (and Anthropic as a fallback), web searches to Exa and Parallel. When an administrator saves a Langfuse project (Administration, "Pipelines" -> "Langfuse tracing"; there are no environment settings), every model call is also traced in Langfuse (Langfuse Cloud by default, or a self-hosted instance for data that must stay in-country). A trace holds the AI task name, the model, token counts, latency, the error class, the role, a salted one-way hash of the user id (no id, email or name) and the chat or notebook id as the session. Prompts and answers, which carry personal data, are sent only when the pipeline's content switch is on; the default is off. Tracing never blocks or fails a request, and each process flushes on shutdown. Without keys no client exists and nothing leaves the system. List Langfuse among the processors in the privacy document when it is enabled.
