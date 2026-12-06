# Decisions

| Date | Decision | Reason |
|---|---|---|
| 2026-11-19 | Dedicated application rather than a GLPI plugin | GLPI's desktop UI, yearly plugin porting and IT-oriented audience fit rope access teams poorly; a GLPI bridge stays possible later. |
| 2026-11-19 | Django | Admin, ORM, migrations and i18n out of the box; Python ecosystem; mature enough for a small team to maintain. |
| 2026-11-19 | Licence AGPL-3.0 | Keeps hosted versions (SaaS) free software as well. |
| 2026-11-19 | Business services + CLI + MCP | All logic in typed services so the admin, the `gwiriek` command and the MCP server stay thin and consistent; scripts and AI assistants get the same guarantees as the web UI. |
| 2026-11-19 | English in code, French UI through Django i18n | Open source project readable by anyone; users are French rope access companies. |
| 2026-11-19 | Django 6.1 | Latest stable release when the core was started. |
| 2026-11-19 | Official MCP Python SDK (`mcp` 2.x), stdio transport | Reference implementation; stdio needs no network exposure. Remote access requires an authenticated HTTP transport first. |
| 2026-11-19 | Argparse for the CLI | Standard library, no extra dependency. |
| 2026-11-19 | Lifespans in months, `null` meaning "not given", explicit "unlimited" flag | Distinguishes missing catalogue data from a manufacturer's stated unlimited lifetime (e.g. Petzl metal products). |
| 2026-11-19 | End of life computed, never stored | Always consistent with the current catalogue; the list filter and the due report compute it in Python, which suits fleets of a few thousand items. |
| 2026-11-19 | Purchase date never replaces the manufacture date | It would give a later, unsafe end of life; missing data is reported instead. |
| 2026-11-19 | Items past their end of life cannot be put into use or issued | The arrêté of 19 March 1993 requires disposal in due time. |
| 2026-11-19 | Append-only status audit log, enforced in the model layer | Traceability of decisions the tool's users are liable for; database-level enforcement (triggers, signatures) can follow. |
| 2026-11-19 | Items cannot be deleted from the admin | Life records are kept 5 years after disposal (D4711-3, Copalme guide); retire instead. |
| 2026-11-19 | Inspectors are a separate model linked to `Person` for internal ones | External qualified persons are not company staff; one list covers R4323-100 for both. |
| 2026-11-19 | An inspector must be qualified on the inspection day and on the recording day | Prevents backdating around an expired authorization; a real inspection refused this way leads to a new inspection, the safe side. |
| 2026-11-19 | Checklist points and inspector identity are frozen into each inspection | Catalogue or inspector edits must not rewrite the safety register. |
| 2026-11-19 | Inspections are append-only, enforced in the model layer; corrections are new inspections, not dated before the latest one | Same traceability as the status log; the latest inspection stays the one that sets the deadline. |
| 2026-11-19 | A non-compliant point allows only quarantine or retire | "Under watch" keeps the item in use, which a failed check against the manufacturer's procedure does not allow; acceptable wear is recorded as compliant with a comment. |
| 2026-11-19 | Every checklist point needs a result; without a checklist a comment is required | A partial or empty record does not prove the item was checked. |
| 2026-11-19 | Next inspection: model interval (at most 12 months), earlier on request, capped by the end of life, none after retirement | Arrêté of 19 March 1993: inspected less than 12 months before use and disposed of in due time. |
| 2026-11-19 | A never-inspected item counts from the earlier of its date put into service and purchase date; with neither, it is due at once | The arrêté covers stock too; the registration date or a missing date would hide items never checked. |
| 2026-11-19 | A "watch" decision on an item without a date put into service sets it to the inspection date | Same rule as `change_status`; it starts the service-life clock early, the safe side. |
| 2026-11-19 | One due report merges end of life and inspection, with the nearest deadline per item | A single list to act on; `due --check` exit codes unchanged. |
| 2026-11-19 | E-mail digest deduplicated per day by a content fingerprint stored in `DigestLog` | A cron run twice does not spam; a changed situation is sent again the same day. |
| 2026-11-19 | Django `MAILERS` setting, console backend by default | `EMAIL_*` settings are deprecated in Django 6.1; nothing is sent by mistake from a development setup. |
| 2026-11-19 | Migration 0002 recreates the inspection table and stops if it holds rows | The 0001 table had no workflow writing to it; its inspector fields are replaced by a foreign key to `Inspector`. |
| 2026-11-19 | An item counts as put into use only with a service date or an `in_service`/`watch` status | A stock item sent to quarantine or retired without a service date keeps its storage limit; treating it as in use would push its end of life back. |
| 2026-11-19 | Admin in French and English: browser language by default, switcher in the header (cookie) | The source strings are English and the French catalogue is complete; a visible switcher fixes the case of a browser set to English. CLI and MCP follow `GWIRIEK_LANGUAGE_CODE`. |
| 2026-11-27 | ReportLab for PDF output, rendered in the services | Pure Python wheels, BSD licence, no system libraries (WeasyPrint needs Pango); the CLI, admin and later jobs share one rendering. |
| 2026-11-27 | The safety register is a read-only view built from the life records, rendered as JSON, CSV and PDF | One source of truth; the register never stores a second copy that could drift from the inspections and status log. |
| 2026-11-27 | Register CSV: one row per inspection, one row for an item never inspected; ISO dates, localized decimals, semicolons | Fits a spreadsheet set to French and a campaign review; the item columns are repeated so each row stands alone. |
| 2026-11-27 | Retired items stay in the register 5 years after retirement, older ones on request; an item asked for explicitly is always listed | D4711-3 and the Copalme guide; the life record itself is never deleted. |
| 2026-11-27 | Campaign mode: with a period, only items inspected in it, with only those inspections | Matches a yearly inspection campaign handed to a client or an auditor. |
| 2026-11-27 | User company (Copalme field 12) from `GWIRIEK_COMPANY_NAME` and `GWIRIEK_COMPANY_DETAILS` | One company per instance until multi-company support; settings avoid a singleton model. |
| 2026-11-27 | No inspector signature yet (Copalme field 10): the register shows the frozen identity and authorization, the recorder and the report location | A typed name is not a signature; a real one comes with the field workflow (step 4). |
| 2026-11-27 | Full export as a versioned JSON document (`gwiriek-export`, version 1) built from the existing views, with an optional ZIP of the files | Reversibility is the project's promise against SaaS tools; reusing the views keeps one JSON contract, ids keep references resolvable. |
| 2026-11-27 | The full export is not an MCP tool, and is restricted to superusers in the admin | It holds every record and file at once, too large for a tool result, and the whole company's data should not be one click away for any staff account. |
| 2026-11-27 | Admin accounts and e-mail digest logs are not exported | Operational data of one installation, not PPE records; passwords hashes must not travel in an export. |
| 2026-11-27 | Generic CSV import rather than a vendor format (the Copalme spreadsheet) | Free, well-known format any spreadsheet writes; the companies targeted keep their own spreadsheets, not one template. |
| 2026-11-27 | Import headers in English (canonical) or common French, matched without case or accents; separator and UTF-8/Windows-1252 encoding detected | Files come from spreadsheets set to French, which save Windows-1252 with semicolons. |
| 2026-11-27 | Import is all or nothing, every row through the item, catalogue, people and assignment services | A half-imported fleet is worse than none; the same rules as manual entry, so an import cannot bypass the safety checks. |
| 2026-11-27 | Unknown manufacturers, models (family required) and people are created and reported | A first import starts from an empty catalogue; created models have no lifespan data, so their end of life stays undetermined and visible in `due`. |
| 2026-11-27 | No inspection history in the import | An inspection needs a qualified inspector and a full checklist; importing weaker records would dilute the register. Imported items count as never inspected. |
| 2026-11-27 | The MCP import tool is a dry run by default | An assistant converting a spreadsheet shows the report before anything is written. |
| 2026-11-28 | CI also runs the tests on PostgreSQL 17 | PostgreSQL is the production database for shared hosts; SQLite alone hid nothing so far, but nothing proved it either. |
| 2026-11-28 | gunicorn and WhiteNoise are dependencies | A self-hosted instance runs without Docker and without giving the proxy access to static files (it may live on another host). |
| 2026-11-28 | `GWIRIEK_HTTPS` trusts `X-Forwarded-Proto` and turns on secure cookies and HTTPS redirection | One switch for the usual setup behind Caddy or nginx; off by default because a direct exposure would let clients forge the header. |
| 2026-11-28 | Uploaded files are served by a Django view to logged-in staff, also in production | Inspection reports and authorizations are not public; a few files per company do not need a dedicated file server. |
| 2026-11-28 | `GWIRIEK_SILENCED_SYSTEM_CHECKS` | An instance without e-mail or with HSTS set by the proxy can still pass `check --deploy` without code changes. |
| 2026-12-04 | Step 4 (field work) is a PWA: mobile field pages served by Django, web manifest and service worker, not the Django admin | Installable from each instance with an icon, full screen and offline support, no APK to build or store to publish; fits self-hosting, where every company has its own URL. |
| 2026-12-04 | No TWA; Capacitor kept in reserve | A TWA APK is bound to one domain, which conflicts with one instance per company. Capacitor (native QR scanning, server URL asked at first launch) would wrap the same field pages if in-browser scanning proves too slow in the field. |
| 2026-12-04 | Field pages require HTTPS, also during development | Browsers only allow PWA installation and camera access (QR scanning) in a secure context; a local Caddy with internal TLS or the deployed instance provides it. |
| 2026-12-05 | Field pages are a separate Django app (`gwiriek.field`) reserved to staff accounts, like the admin | Same login and permissions as the admin until roles come; the app has no models and only calls the services. |
| 2026-12-05 | QR labels encode the absolute URL of the item's field page, built from `GWIRIEK_BASE_URL` or the admin's own address | Any phone camera opens the page without an app; a label read by another instance is refused, since ids differ between instances. |
| 2026-12-05 | Labels are A4 sheets of 3 x 7 labels (70 x 42.4 mm), rendered with ReportLab's QR code | The most common self-adhesive format; no new dependency. |
| 2026-12-05 | The inspector's signature is a PNG drawn on the field page, stored with the inspection and frozen like it; required on the field page, absent from the CLI and MCP | Completes Copalme field 10 (supersedes the 2026-11-27 decision); a typed name or an assistant cannot sign. |
| 2026-12-05 | Field pages work offline: network first, a copy of each page kept by the service worker, and "Prepare offline use" downloading the pages of every item not retired | Sites often have no network; the server stays the source of truth whenever it answers. |
| 2026-12-05 | Only pages the server marks cacheable are kept, never one showing a one-time message or form errors; kept pages are deleted when the session has ended | A message would come back from the cache; the pages hold the company's data and belong to a logged-in account. |
| 2026-12-05 | Inspections entered offline wait in the browser (IndexedDB) and are sent as the same form when the server answers; the actor is the account logged in at sending time | One code path and one set of rules for online and offline entry; the server decides, the phone never records anything itself. |
| 2026-12-05 | Recording is idempotent on a client reference chosen by the form (`Inspection.client_reference`, unique when set) | A connection lost after the server recorded an inspection makes the phone send it again; an append-only register cannot take a copy back. |
| 2026-12-05 | The phone is considered offline when a request to the server fails, not from `navigator.onLine` | `navigator.onLine` only tells whether the phone has a network, not whether that network reaches the server (site Wi-Fi, USB). |
| 2026-12-05 | Shell assets carry a content hash in their URL and are served by path to pages kept from an earlier version | Pages prepared before an update must keep their style and scripts offline. |
| 2026-12-05 | The manifest, the service worker and the offline page are public | Browsers fetch them without following a login redirect; they hold no data. |
| 2026-12-06 | The in-page scanner uses the browser's `BarcodeDetector` only, shown where it exists (Chrome on Android); no JavaScript decoder is bundled | The installed app runs in Chrome; elsewhere the phone camera opens the QR URL. A scanned code is submitted as a search, so offline lookup and the other-instance check apply unchanged. |
