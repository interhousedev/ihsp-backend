# Security policy

IHSP handles minors' school records, EMIS credentials and staff accounts. We take every report seriously and thank everyone who reports responsibly.

## Supported versions

| Version | Supported |
|---|---|
| The latest release (`vX.Y.Z` tag) and `main` | Yes |
| The previous minor release | Critical fixes only, for 30 days after the next minor release |
| Anything older | No |

Releases are container images `ghcr.io/interhousedev/ihsp-backend:<version>`, signed with keyless cosign (see [README.md](README.md#deployment) for the verification command).

## Reporting a vulnerability

**Never open a public issue, discussion or pull request for a vulnerability.**

1. Preferred: open a private report through [GitHub Security Advisories](https://github.com/interhousedev/ihsp-backend/security/advisories/new).
2. Or write to **alex@sayfi.uz**, or on Telegram to **@megaplov**.

Please include the affected component (process, route, bot command or module), the version or commit, the steps to reproduce, the impact you see, and whether you have shared the finding with anyone else. Do not send real student data; describe it instead.

## Response targets

| Step | Target |
|---|---|
| Acknowledgement | 2 business days |
| First assessment and severity (CVSS 3.1) | 5 business days |
| Fix or mitigation for critical and high | 14 days |
| Fix for medium and low | the next regular release, at most 90 days |
| Public advisory and credit | after a fixed release is deployed, coordinated with you |

The school week is Monday to Friday, Tashkent time (UTC+5). We keep you informed at least weekly until the issue is closed.

## Scope

In scope:

- This repository: the backend processes (`identity`, `api`, `bot`, `mail`, `worker`, `scheduler`, `migrate`), the MCP servers, the compose files, the nginx, Hydra and Vault configuration, and the deployment scripts.
- Authentication and authorization: OAuth/PKCE flows, the token handler, passkeys, role and scope checks, IDOR between students, groups, courses or notebooks, guest and revoked-user access.
- AI features: prompt injection that leads to data disclosure or to a data-changing tool call without approval, bypass of AI access revocation or limits, unsafe OpenUI output.
- SSRF, upload validation, rate limit bypass, account enumeration, secret leakage, supply-chain issues in the build.

Langfuse (optional) is a third-party processor of AI metadata: task, model, tokens, latency, a hashed user id and the chat id. It is configured only on the admin "Langfuse tracing" page (secret key in Vault). Prompts and answers are sent only when a pipeline's content switch is on (default off). A tracing error never affects a request.

Out of scope:

- The production instance at `ihsu.uz` beyond what is needed to show an issue with the code. No load or denial-of-service testing, no automated scanning, no social engineering, no physical attacks.
- Third-party services (EMIS, OpenRouter, Exa, Langfuse, Telegram) themselves; report those to their owners.
- Model output quality or a jailbreak that has no security impact.
- Findings that need a compromised server, a leaked administrator session or development-only settings (`materials/dev.env`, fake modes).
- Missing hardening headers or best practices without a demonstrated impact.

## Sharing boundary

Students and teachers can share a manual notebook or a personal file with a signed-in user, by name or by a link that requires sign-in. A recipient reads current sources and chats in a private thread on their own AI limits, and cannot change sources or see the owner's chats. Revoking applies to the next request. A presigned download URL issued before revocation keeps working until it expires (at most 60 seconds), and an answer already streaming may finish on screen but is not stored. Access beyond this is in scope as IDOR.

Club photos and videos are served by signed URLs, because an image tag cannot send a Bearer token. Every open re-checks the item and its album: a hidden, reported or deleted item, a deleted album, or an album narrowed to members stops the URL at once. A copied URL still works for anyone who holds it until it expires (one to two hours), and a browser may keep the bytes for 10 minutes; no shared proxy caches them. Passing on such a URL is accepted and out of scope.

## LMS embeds

- **Lessons may frame any https page; approval decides which.** The lesson routes send `frame-src 'self' https:` because administrators approve sites at runtime (`PUT /v1/lms/embed-origins`, roles admin, LMS admin, su; a platform-wide list in `admin.platform_settings`). The CSP is therefore not the boundary: the sanitizer keeps only `<iframe>` with an `https` `src`, `title` and `height` (no `srcdoc`, `sandbox`, `allow` or event attributes), and the player frames an origin only when it is built in (`embed_providers.py`) or on the approved list, always with a sandbox; any other frame is shown as a link. The platform's own origins cannot be approved, because a frame with scripts and its own origin would escape the sandbox.
- **Approving a site trusts its content for every lesson.** A teacher cannot add origins, only ask an administrator.

## MCP boundary

- **A media link is a bearer capability.** `get_course_media_link` issues a personal link whose token sits in the URL fragment and is stored only hashed. Anyone holding it can open the media for 5 hours without signing in, and an enrolled student or course staff member can always open it. A signed-in person who is not enrolled is refused, but they can sign out and open the same link within the 5 hours: this is accepted, and treating it as a defect is out of scope. The issuer can pass the link on, and an AI app can too.
- **What ends a link.** Asking again replaces the previous link. A link also dies when it is revoked (`DELETE /v1/lms/media/grants/{id}`, or the connectors page), its issuer is blocked or unenrolled, the course is archived, the block is gone, the connector behind it is revoked, or anonymous use passes its ceiling. All of this is checked on each open. If a process cannot check the connector, the link is refused.
- **`upload_file` fetches a URL the model supplies.** The student and teacher MCP servers (scope `files:write`) accept a ChatGPT file parameter or base64 content (5 MiB). A download URL must be https on port 443 without credentials and on a host of `IHSP_MCP__UPLOAD_HOSTS`; every resolved address must be public, the connection goes to the checked address, redirects are re-checked on each hop (3 at most), and the size is capped by `file_max_bytes`. A refused URL opens no connection. The file counts against the caller's own storage and is owned by the caller.
- **Presigned URLs outlive revocation briefly.** An open returns a presigned storage URL that lives up to 15 minutes, and revoking does not cancel one already issued.
- **Call log.** Each MCP tool call is logged with redacted arguments and counts, never content. Traces are removed after 90 days. Users see their own calls; administrators' reads are audited.
- **Scope offers.** A new release may offer new scopes for existing student and LMS connectors, never Administration ones. Nothing widens until the owner accepts, from the Telegram buttons or the signed-in connectors page. An offer is single use, lasts 14 days and re-checks the user's status, role and each key at the moment of the grant. Someone else's offer answers the same as an unknown one. The web path needs no step-up code, the same bar as creating a student or LMS connector.
- **The `admission:catalog` token is a proposal-queue key.** Only non-student staff can issue it (OTP step-up, sole scope, at most 90 days). It may read the catalog and create or list catalog proposals through the route allowlist `_CATALOG_ALLOWLIST`; it cannot approve or review them, edit institutions, or read any student data. The MCP servers refuse it. Proposals take effect only after a human review.

## Admission essays and catalog

- **Essay text is sealed per student.** Essays, versions, ideas, comments and reviews are stored as AES-256-GCM blobs under a per-student key in Vault KV v2, with the owner, record and column bound as associated data. The `admission-essays` AppRole (`IHSP_ESSAY_VAULT__*`) is the only Vault access for essays; without it essays answer 503 and nothing is written in plaintext. A process may use a cached key for up to 5 minutes after it is destroyed. Erasing a student destroys the key. Anyone with Vault access to that KV path, or the application process memory, can read essays: that is the trust boundary, not the database alone.
- **A guest review link is a bearer capability.** Its token is in the URL fragment and stored only as a SHA-256 hash; anyone holding it can read that one essay and, if the link allows, comment, until it expires (1 to 90 days) or the student revokes it. Opens and comments are rate limited. A guest reaches no other essay or student data; a link passed on by the guest is accepted.
- **The `admission:catalog` token** reaches only the routes of `_CATALOG_ALLOWLIST` in `app/interfaces/http/dependencies.py`: catalog reads, creating and listing proposals, and adding or importing exemplars. It cannot approve proposals, edit institutions or read student data, and MCP refuses it.

## Faces and entrance devices

- **A face is biometric data.** The embedding and the photo of a student are kept in `faces.face_profiles` and the files module, shown only to their owner and to the curator or an administrator who set them, and removed with the profile. A face a curator or an administrator sets is locked: the student cannot replace or delete it, only staff can.
- **A device token is a bearer secret.** An administrator creates an entrance device and sees its `ihsp_dev_` token once; only its SHA-256 is stored, with a short prefix for recognition. Anyone holding the token can ask who is on a photo, so it lives only in the device. Revoking applies to the next request, and each device is rate limited per minute.
- **Calls and passages are short lived.** What a device sent and who it recognised is kept for 7 days and then purged by `faces.purge_old`; photos sent to `/v1/device/identify` are not stored.
- **The identification photo is never shown to other users.** The entrance (face) photo is used only for recognition and is visible to its owner and to the staff who set it. A student's profile photo is a separate file; `show_photo` in `id.profile_privacy` (default off) controls only that profile photo and never exposes the identification photo. Other profile sections follow the owner's `show_*` flags, and `discoverable` (default on) decides whether other students may find the student by interests for projects; staff always see everything.

## Telegram bots and consent

- **Bot tokens live only in Vault.** Extra bots are added by administrators (audited); their tokens are stored under the `telegram-bots` AppRole, which cannot open the EMIS secrets, and the API shows only the last four characters. The default bot's token comes from the environment and cannot be rotated through the API.
- **Legal consent is enforced on the server.** Until the user accepts the current published documents, authenticated HTTP routes answer `403` `legal/acceptance-required`, MCP tools are refused and the bot replies with a link to accept. A personal token is subject to the same rule.

## Safe harbour

We will not pursue or support legal action against you for research that:

- stays within the scope above and makes a good-faith effort to avoid privacy violations, data destruction and service interruption;
- uses only your own accounts or test accounts, and stops and reports as soon as you reach anyone else's data, without keeping, sharing or using it;
- gives us reasonable time to fix the issue before any disclosure.

If in doubt, ask first at the contacts above.

## Security design

The [Security section of the README](README.md#security) summarises the controls: Hydra with PKCE, Vault for EMIS credentials, rate limits, AI access controls and the usage ledger, OpenUI validation, SSRF guards, upload allowlists, SBOM, Trivy and cosign.

Server migration crosses a host boundary on purpose: the api container only writes a 0600 request file into a bind-mounted directory, and a root runner on the host (`scripts/migrate_runner.sh`, started by a systemd path unit) does the copying, so the api never holds root or the Docker socket. The pairing token (a temporary SSH key plus the target's host key) lives only in that request file, never in state, audit or logs; the target accepts it only for write-only `rrsync` into one directory and revokes it when the migration finishes or aborts. Start and rollback are admin-only, need a step-up code and are audited.

Untrusted text from tools, search results and notebook sources passes through a pattern filter (`app/shared/ai/injection.py`) before it reaches a model. This filter reduces prompt injection but does not prevent it, so tool approval and access checks remain the real boundary.
