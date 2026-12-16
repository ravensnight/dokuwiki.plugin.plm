# revision.html "Documents" tab — upload implementation plan

> Status: **Round 1 (Steps 1–8) implemented 2026-12-01. Round 2 (§11) — real file name +
> ItemContainer table with delete — implemented 2026-12-02, verified and closed.**
> Committed 2026-12-02: `e15778c` (Round-2 code), `9e3f167` (update0001 trailing-comma fix, §11.5).
> Not pushed.
> All "verified" facts below were checked against the code in this repo + the wiki root
> before writing this plan.
>
> **Open issues:** §10.3 #1 (upload 400) was root-caused + fixed (commit f6399bc).
> §10.3 #2 (drag-and-drop opens a new tab) was fixed 2026-12-02 (front-end only,
> `@dragover.prevent` / `@drop.prevent` on the drop zone + shared `addFiles()` path).
> The `plm_categories` trailing-comma bug in `update0001.sql` (breaks fresh installs) was
> fixed 2026-12-02 — see §11.5.
> **Round 3 (§12): four enhancement TODOs noted 2026-12-02.** Task 2 (move storage to
> `data/media/plm`) implemented 2026-12-03 (see §12.2). Task 1 (friendly errors + accept all
> file types) implemented 2026-12-03 (see §12.1). Task 3 (document categories) implemented
> 2026-12-04 (see §12.3). Task 4 (editable name/category in the documents table) implemented
> 2026-12-04 (see §12.4). **All four tasks implemented, verified and accepted 2026-12-04 —
> Round 3 closed.**
>
> **Round 4 (§13): implemented 2026-12-04.** Two Master-Data enhancements: tab-ify the masterdata
> section (§13.1) and enable create/edit on all masterdata tables (§13.2 — status, companyTypes,
> categories). **Requirement changed mid-implementation to "retire, don't delete":** no delete
> action in the UI; rows are retired via the existing `active` (Activity Status) flag, which blocks
> them from dropdowns and renders them struck through. A follow-up bug fix on the same day made
> re-activation work (the enum `update()` methods compared the string select value strictly). Both
> implemented 2026-12-04; **verified 2026-12-05 — Round 4 closed.**
>
> **Round 5 (§14): Parts "Sourcing" — Manufacturers (MPN) + Suppliers (SPN).** Implemented 2026-12-04
> (commit `beb558c`): per-part Manufacturer/Supplier tabs with MPN/SPN link rows, client-side scoping
> of suppliers to the selected MPN, and the broken "Is Manufacturer" column removed. **Verified
> 2026-12-05 — Round 5 closed.**
>
> **Round 6 (§15): Task 1 (BOM detail side pane) implemented and committed 2026-12-05**
> (plugin commit `085f0bb`, pushed): the side pane in `bommain.html` now stacks five
> sections — Part, Revision, Usage-in-BOM (the BOM-join-only fields), Manufacturers (with
> per-MPN nested supplier rows) and Documents — fetched in `BomControl.setNodeDetails()`
> (part + revision fields already in the node payload; MPN/SPN/documents fetched by id in
> parallel). New "Open Part Editor" link (admin page `view=parts&partId=…`, part
> auto-focused); the existing "Open Revision Editor" link kept.
>
> **Task 2 (revision logo) implemented 2026-12-05** (§15.2): a per-revision logo is
> attachable in the Revision view and shown in the BOM detail side pane. Dedicated
> `plm_revision_logo` table (one row per revision, replace-on-reupload), files under
> `data/media/plm/logos/revision/<revisionId>/`, served only via the authed +
> traversal-guarded `logo/…` API. The unused `reference` column was dropped from the
> revision object (DB via `db/update0005.sql`, PHP, all UI) — no data at risk, every
> existing row held an empty string.
>
> **Task 2 UI follow-ups (2026-12-05, same day):** the logo is managed in its own
> "Logo" tab in the Revision view (Documents / Children / Logo — Logo was moved
> from second to last on 2026-12-06, `0ae318a`; Documents default; `tab` param
> honors `logo`). In the BOM detail pane the logo sits in the panel
> header, top right — a default "profile image" placeholder (`fa-user` glyph,
> FA 4.5.0) when none is attached — and selecting another tree node no longer
> flickers the pane: the previous content stays on screen (dimmed via a
> `switching` class) until the new data is ready, then swaps atomically.
>
> **Task 3 (ItemContainer focus-edit) committed 2026-12-08** (plugin `2ba32f2`,
> wiki `dbadb77`, both pushed): re-implemented 2026-12-07 (design in §15.3) and
> committed together with the user-adopted button-conformity styling, whose
> final state as committed is documented in §15.3.
>
> **Round 7 (§16): implemented 2026-12-09** — professional BOM tree (plugin
> commits `8d272b9` + `5749cdc` + `d756b91`; wiki commits `10a3eaf` + `2f8b0bd`
> + `4d1c76c`, CSS rebuild). **Round 7b (§17): noted
> 2026-12-10** — the user's design tweaks of the shipped tree (sitemap/file-o
> glyphs, orange hover/selection, transparent border-only card, page-level
> scroll) recorded as the new spec; doc sync + orange accent bar approved.
>
> **2026-12-16 closures:** Round 7 closed — manual browser pass on a
> populated variant confirmed by the user (§16.5). Round 9 (§19,
> implemented 2026-12-11) closed — browser-side checklist items 3–7
> confirmed by the user in the running wiki (§19.9). §19.8 resolved the
> same day: `getAncestors()`/`countBOM()` cycle guards now match the
> child id as a whole path element (`NOT LIKE '%,' || id || ',' || '%'`);
> verification found and fixed a missing trailing wildcard in the guard
> pattern (end-anchored `%,id,` never fires → infinite recursion on
> cyclic data; `countBOM` had carried it since Round 9).

---

## 1. Goal

In the **Documents** tab of the Revision view, let the user pick file(s) and **really** send
them to the server: the file is stored to disk, a row is inserted into a new `plm_documents`
table, and the file appears in the "Attached Documents" list. The existing per-file status /
progress UI in `revision.html` must work.

---

## 2. Locked decisions (already confirmed with the user)

| # | Decision | Choice |
|---|----------|--------|
| D1 | Scope | **End-to-end** — front-end **and** PHP backend (endpoint + service + DAO + schema). |
| D2 | Where document state lives | **On the `Revision` controller** (`control`). No new Alpine providers, no `$wireModel` magic, no new `Documents.js`. |
| D3 | File storage + schema | **New `plm_documents` table** + **dedicated plugin data dir**; files are **never** served from a direct URL. |

---

## 3. Verified current state (facts that shape the design)

### 3.1 How the fragment runs
- `revision.html` is injected **inside** `<div x-data="control">` (`plmadmin.html:19`).
  `control` **is the `Revision` instance** (`PlmManager.getViewControl` → `new Revision(this, context)`).
- The fragment already calls controller methods directly: `getCategoryName()`, `getStatusName()`,
  `setTab()`, `openPart()`, `childSelect(...)`. → **Document state + helpers belong on `Revision`.**
- `PlmManager.loadView()` (`PlmManager.js:44`) fetches `revision.html` via `PagesApi` and injects
  with `x-html="html"`; Alpine initializes directives **at injection time**.

### 3.2 What the fragment references that does NOT exist (verified absent from the whole project)
- Alpine providers `uploadArea()` (line 86) and `documentUpload()` (line 100).
- `$wireModel` (used 6×, lines 176, 179, 185, 186, 187, 195) — not an Alpine magic, defined nowhere.
- Helpers: `getFileTypeName`, `formatFileSize`, `removeFile`, `isDocumentPdf`, `isDocumentDoc`,
  `isDocumentXls`, `getDocumentUrl` — defined nowhere.
- A stray Vue-style `ref="fileInput"` attribute (`revision.html:105`) sits next to the real
  Alpine `x-ref="fileInput"` (line 106). The `ref` is a no-op leftover — remove it.
- The `<form>` (`revision.html:100`) has **no `@submit.prevent` handler** — clicking
  "Upload File(s)" would do a native page navigation today.

### 3.3 Back-end gaps
- `ContentApi::handleCreate()` (`ContentApi.php:54`) reads the body as **JSON**
  (`file_get_contents('php://input')`) → it **cannot** carry `multipart/form-data`. A dedicated
  upload path is required.
- No `documents`/`upload` sub-service in `PlmMgrService.php`; no `Document` DAO in `src/persist`;
  no `plm_documents` table in `db/`.
- `Api.js` has `put/post/delete/get/all` (all JSON) — **no** FormData/upload method.

### 3.4 Migration mechanism (verified in the SQList plugin)
- `PlmDB` opens the DB as `new SQLiteDB('plmdb', DOKU_PLUGIN . 'plm/db')`.
- `SQLiteDB::applyMigrations()` (sqlite plugin `SQLiteDB.php:421`) reads `db/latest.version`,
  then for each version > current DB version runs `db/update%04d.sql` in a transaction.
- `db/latest.version` currently = `1`; only `update0001.sql` exists.
- → **Add `db/update0002.sql` and bump `db/latest.version` to `2`.** Existing installs migrate
  automatically on next DB access.

### 3.5 Patterns to mirror
- **DAO:** `src/persist/PartItemVariant.php` (extends `DbObject`, parameterized queries,
  `save()` uses `$db->lastInsertedId(...)`).
- **Service:** `src/service/PlmMgrVersions.php` (extends `PlmMgrBase`, `getData/create/update/delete`,
  transforms via a factory or local method, throws `Exception` on bad input).
- **API:** `src/api/ContentApi.php` (extends `AbstractApi`, parses `nodePath` depth, calls
  `PlmMgrService::get()`, writes via `$this->out`).
- **Sub-service routing:** `src/service/PlmMgrService.php::getSubService()` (`case '…'`).
- **Auth helpers:** `AbstractApi::requireAuthentication()`, `requireRole('reader'|'author'|'admin')`,
  `currentUser()`. Roles: `reader` = any of `plm_read/plm_editor/plm_admin`; `author` =
  `plm_editor/plm_admin`; `admin` = `plm_admin`.
- **Registration:** `init.php` (ordered `require_once` blocks) — add new files in the right block.
- **Response:** `src/util/ResponseWriter.php` has `statusCode`, `contentType`, `additionalHeaders`,
  `write()`, `flush()`. Binary download can either set those or `header()`/`echo` directly.

### 3.6 CSS — already done
Per AGENTS.md §3.9, all upload-related classes (`file-input-hidden`, `file-drop-zone`,
`upload-*`, `status-badge`, `progress-*`, `doc-*`, `empty-state`, `explanation`) are already
styled in the wiki-level `scss/userall/07-plugin-plm.scss`. **No SCSS / CSS build work is needed** for this
task. The fragment markup's class names are fine; only the JS/PHP wiring is missing.

---

## 4. Design summary

- **Front-end:** move all document/upload state + helpers onto the `Revision` controller; reference
  them as `control.*` from the fragment (Alpine resolves them because the fragment renders inside
  the `x-data="control"` scope). Add a real `@submit.prevent` handler that POSTs each selected file
  as `FormData` to a new `documents` endpoint.
- **Back-end:** a new `documents` API route accepting `multipart/form-data`, a `PlmMgrDocuments`
  service, a `Document` DAO, and an `update0002.sql` migration.
- **No new JS classes, files, or Alpine providers; no SCSS change.**

---

## 5. Step-by-step implementation

> Suggested order: backend first (schema → DAO → service → API → registration) so the front-end
> has a real endpoint to hit. Each item lists the file(s) to touch.

### Step 1 — Schema
**File: `db/update0002.sql` (new)**
```sql
CREATE TABLE plm_documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id INTEGER NOT NULL,
    file_name   TEXT NOT NULL,
    mime_type   TEXT,
    size        INTEGER,
    stored_path TEXT NOT NULL,
    uploaded_by TEXT,
    created_at  TEXT,
    FOREIGN KEY (revision_id) REFERENCES plm_part_revision(id)
);
CREATE INDEX idx_plm_documents_revision ON plm_documents(revision_id);
```
**File: `db/latest.version`** — change `1` → `2`.

Notes:
- Additive / non-destructive; existing data untouched.
- `created_at` is a TEXT set from PHP (`date('c')`) at insert time — SQLite has no portable
  timestamp default. Keep `stored_path` **relative** to the data dir (e.g. `<revisionId>/<random>.<ext>`).

### Step 2 — Persistence DAO
**File: `src/persist/Document.php` (new)** — mirror `PartItemVariant.php` (extends `DbObject`):
- Public props: `revisionId, fileName, mimeType, size, storedPath, uploadedBy, createdAt`.
- `assign(array $fields)` mapping snake_case columns.
- `createNew(int $revisionId, string $fileName, ?string $mimeType, int $size, string $storedPath, string $uploadedBy, string $createdAt): self`.
- `byPK(PlmDB $db, int $pk): ?static`, `byRevisionId(PlmDB $db, int $revisionId): ?array`,
  `entries(PlmDB $db): array`.
- `save(PlmDB $db)` (insert if `pk` empty, else update; `$this->pk = $db->lastInsertedId('plm_documents')`).
- `delete(PlmDB $db, bool $approve)` (guarded by `!$approve || empty($this->pk)`).
- Parameterized queries only; no dynamic SQL from external input.

### Step 3 — Service
> ⚠️ **Superseded (2026-12-03):** the whitelist in step 2 and the fragment `accept` list no
> longer exist — all file types are accepted, and storage moved to `data/media/plm` (see §12.1 /
> §12.2). Keep this section only as the Round-1 design record.

**File: `src/service/PlmMgrDocuments.php` (new)** — extends `PlmMgrBase`:
- `getData(array $params): ?array` — list documents for a revision.
  Accept the revision id from `$params['id']` (set by `nodePath[1]` in the API) **or**
  `$params['revisionId']`. Return the transformed array (see `transform()`).
- `create(array $inputData): array` — **the upload path** (this reads `$_FILES`, not JSON):
  1. `$file = $_FILES['file'] ?? null;` validate presence.
  2. Validate: `is_uploaded_file($file['tmp_name'])`, `$file['error'] === UPLOAD_OK`,
     non-empty original name, size ≤ `MAX_SIZE` (e.g. 20 MB), and MIME **and** extension in a
     server-side whitelist (mirror the fragment `accept` list: pdf, doc, docx, xls, xlsx, txt,
     png, jpg, jpeg, gif, zip, rar).
  3. Validate the target revision exists (`Revision::byPK`).
  4. Build a **safe stored name**: `<revisionId>/<bin2hex(random_bytes(16))>.<ext>` under the
     data dir (e.g. `DOKU_PLUGIN . 'plm/data/documents'`, created with `mkdir(..., 0750, true)`
     if missing). The original file name is stored only as display metadata.
  5. `move_uploaded_file($file['tmp_name'], $absoluteStoredPath)`; on failure throw with a
     clean message.
  6. Insert a `Document` row; return `transform($doc)`.
- `delete(array $inputData): void` — load by PK, verify, delete DB row **and** the stored file.
- `download(int $docId): ?array` helper returning `[headers, string $bytes]` for the API
  (path resolution + traversal guard).
- Local `transform(Document $d): array` →
  `{ id, revisionId, fileName, mimeType, size, created, uploadedBy, url }` where `url` is the
  download URL (or leave `url` to the front-end — decide while implementing; keep it minimal).
- Keep `stored_path` **out of** the API response (no filesystem paths in responses — AGENTS §9.5).

### Step 4 — API endpoint
**File: `src/api/DocumentsApi.php` (new)** — extends `AbstractApi`.
**File: `src/api/AbstractApi.php`** — in `handleRequest()` (the `switch ($apiName)` at line 106) add:
```php
case 'documents':
    $api = new DocumentsApi($w);
    break;
```

Routes (parse `nodePath` depth like `ContentApi` does):
| Method | Path (`/api/v1/...`) | Role | Action |
|---|---|---|---|
| `GET` | `documents/<revisionId>` | `reader` | list → `PlmMgrService::get()->getData('documents', ['revisionId' => $revisionId])` |
| `POST` | `documents/<revisionId>` | `author` | upload (reads `$_FILES`, does **not** JSON-decode `php://input`) |
| `DELETE` | `documents/<revisionId>/<docId>` | `author` | remove |
| `GET` | `documents/<revisionId>/<docId>/download` | `reader` | stream bytes |

- In each `handle*` override, call `requireRole(...)` first, validate `revisionId`/`docId` are
  positive integers, then dispatch to `PlmMgrService::get()`.
- **Download:** set `Content-Type` from stored mime, `Content-Disposition: attachment; filename="<safe original name>"`,
  then `echo` the file bytes. Use `ResponseWriter` (`contentType`, `additionalHeaders`) or
  direct `header()`/`echo`; **do not** route the binary through the JSON buffer path.
- On failure return clean messages (`terminate(400/404/413, ...)`); put details in `error_log` only
  (never paths/stack in the response body).

### Step 5 — Registration
- **`src/service/PlmMgrService.php`** — in `getSubService()`, add:
  ```php
  case 'documents':
      $this->registry[$name] = new PlmMgrDocuments();
      break;
  ```
- **`init.php`** — add `require_once` in the correct ordered blocks:
  - Persist block (section 2): `require_once(__DIR__ . '/src/persist/Document.php');`
  - Service block (section 3): `require_once(__DIR__ . '/src/service/PlmMgrDocuments.php');`
  - API block (section 4): `require_once(__DIR__ . '/src/api/DocumentsApi.php');`

### Step 6 — `res/js/plm/Api.js` — add upload + download-url helpers
```js
// POST a single file as multipart FormData; optional progress callback (percent 0..100).
upload(file, onProgress = null) {
    const fd = new FormData();
    fd.append('file', file);
    return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', this.baseUri);          // baseUri already includes ?plm=/api/v1/...
        xhr.responseType = 'json';
        if (onProgress) {
            xhr.upload.onprogress = (e) => {
                if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
            };
        }
        xhr.onload = () => {
            if (xhr.status >= 200 && xhr.status < 300) resolve(xhr.response);
            else reject(new Error(`Upload failed: ${xhr.status} ${xhr.statusText}`));
        };
        xhr.onerror = () => reject(new Error('Upload network error'));
        xhr.send(fd);
    });
}

// URL to download an already-stored document (authed endpoint).
downloadUrl(revisionId, docId) {
    return `/doku.php?plm=/api/v1/documents/${revisionId}/${docId}/download`;
}
```
- **XHR (not `fetch`) is deliberate** so the existing progress bar (`activeUpload.progress`) gets
  real percent. If you'd rather stay on `fetch`, drop the progress bar and keep an indeterminate
  "Uploading…" state.
- Deletion can reuse existing `Api.delete(docId)` via a controller-scoped
  `new Api(\`documents/${revisionId}/${docId}\`)`.

### Step 7 — `res/js/plm/Revision.js` — document state + handlers
**Constructor** — add:
```js
this.selectedFiles = [];   // [{ file, name, type, size, status, progress, error }]
this.documents = [];       // server-backed list
this.uploading = false;
this.activeUpload = null;  // { fileName, progress } for the progress bar
this.uploadError = null;
```
**`setup()`** — after `this.revision` is resolved, if non-null:
```js
this.documents = await this.loadDocuments();
```
**New methods:**
- `async loadDocuments()` → `return (await new Api(\`documents/${this.revision.id}\`).all()) || [];`
- `onFileChosen($event)` → build `this.selectedFiles` entries
  `{ file, name, type, size, status:'queued', progress:0, error:null }` from `$event.target.files`;
  then reset the input (`$event.target.value = ''`) so re-picking the same file re-fires `change`.
- `removeFile(index)` → `this.selectedFiles.splice(index, 1);`
- `async uploadFiles($event)`:
  ```js
  $event.preventDefault();
  if ((this.revision == null) || this.uploading || this.selectedFiles.length === 0) return;
  this.uploading = true;
  this.uploadError = null;
  const api = new Api(`documents/${this.revision.id}`);
  for (const entry of this.selectedFiles) {
      entry.status = 'uploading';
      entry.progress = 0;
      this.activeUpload = { fileName: entry.name, progress: 0 };
      try {
          const doc = await api.upload(entry.file, (p) => {
              entry.progress = p;
              if (this.activeUpload) this.activeUpload.progress = p;
          });
          entry.status = 'success';
          this.documents.push(doc);
      } catch (e) {
          entry.status = 'error';
          entry.error = e.message;
          this.uploadError = e.message;
      }
  }
  this.activeUpload = null;
  this.uploading = false;
  ```
- `getDocumentUrl(doc)` → `new Api('documents').downloadUrl(this.revision.id, doc.id)`
  (or build the URL string directly).
- `isDocumentPdf(doc)`, `isDocumentDoc(doc)`, `isDocumentXls(doc)` → match `doc.mimeType`
  (and/or `doc.fileName` extension) against `application/pdf`, `application/msword` /
  `...wordprocessingml.document`, `application/vnd.ms-excel` / `...spreadsheetml.sheet`.
- `getFileTypeName(mime)` → short human label (PDF, Word, Excel, Image, Zip, Text, …).
- `formatFileSize(bytes)` → `B / KB / MB` with one decimal.
- (Optional) `async removeDocument(doc)` → DELETE then re-`loadDocuments()`; wire to a remove
  button if the markup gets one.

### Step 8 — `res/html/revision.html` — rewire to `control.*`
- Remove `x-data="uploadArea()"` (line 86) and `x-data="documentUpload()"` (line 100).
- Remove the stray `ref="fileInput"` (line 105); keep `x-ref="fileInput"` (line 106).
- Add `@change="onFileChosen($event)"` to the `<input type="file">`.
- Replace the `$refs.fileInput.files` iteration (lines 130–147) with the reactive `selectedFiles`:
  - `x-for="(file, index) in selectedFiles" :key="index"`
  - `file.status` / `file.error` / `file.progress` now read from these entries.
  - Name/type/size cells read `file.name`, `getFileTypeName(file.type)`, `formatFileSize(file.size)`.
  - Remove button: `@click="removeFile(index)"`.
- Submit button (line 168): add `@click="uploadFiles($event)"` and
  `:disabled="uploading || selectedFiles.length === 0"` (keep `type="submit"`; the handler
  calls `preventDefault`).
- Document list (lines 176–197): replace `$wireModel.documents` → `documents`;
  `$wireModel.getDocumentUrl(doc)` → `getDocumentUrl(doc)`. `isDocumentPdf/Doc/Xls(doc)` names
  are unchanged (now resolve to controller methods).
- Make the upload area inert when no revision is selected (the section is already inside
  `x-show="tab == 'documents'"`; gate the form/`disabled` on `revision != null`).
- Delete the stale trailing HTML comment (lines 203–212) describing a JSON endpoint that never
  existed.

---

## 6. Security (AGENTS.md §9)

- **Auth + roles:** `requireAuthentication()` on every route; `author` (`plm_editor`/`plm_admin`)
  for upload/delete, `reader` for list/download — reuse `AbstractApi::requireRole`.
- **File safety:** server-side whitelist on **both** MIME and extension; max-size cap;
  `is_uploaded_file()` + `UPLOAD_OK`; stored file name generated server-side
  (`random_bytes`), original name only as display metadata.
- **Path traversal:** on download, resolve the stored path and assert
  `str_starts_with($resolved, $dataDir)` before reading; never trust a client-supplied path.
- **Output:** no filesystem paths / stack traces in API responses; `error_log` for details.
- **CSRF:** baseline relies on DokuWiki session auth + same-origin requests.
  ⚠️ **Known gap (not introduced by this task):** *no* CSRF token exists anywhere in the plugin's
  API today — the existing JSON `put`/`post` send none either. Adding a token **only** for uploads
  would be a partial, inconsistent fix. **Optional hardening (separate task):** inject a DokuWiki
  security nonce into the SPA context and send it on **all** state-changing calls.
  Default for this task: auth + same-origin.

---

## 7. Verification checklist

1. **Migration:** hit any PLM view → DB migrates to v2, `plm_documents` table exists
   (`sqlite3 plmdb.sqlite3 '.tables'` or check via the app).
2. **Upload:** in the Revision Documents tab, pick file(s) → rows go Queued → Uploading
   (progress %) → Done; "Attached Documents" lists them.
3. **Persistence:** refresh the page → the document list is still present (server-backed).
4. **Delete:** remove a document → DB row and stored file both gone.
5. **Authz:** upload as a non-editor → 403; as a guest → 401.
6. **Validation:** oversized or disallowed file type → 400 with a clean message.
7. **Network (DevTools):** confirm `POST /api/v1/documents/<rid>` is
   `multipart/form-data` with a field named `file`; confirm the download URL streams the bytes
   with the right `Content-Type` + `Content-Disposition`.

---

## 8. Risks / open notes

- **Progress:** real percent requires XHR (chosen in Step 6). Alternative: `fetch` + indeterminate
  "Uploading…" state, dropping the progress bar.
- **Download endpoint** is the one byte-serving route; it is authed + traversal-guarded. To
  de-risk, you can ship list + upload first and leave document links as placeholders (store-only),
  adding the download route in a follow-up.
- **Multi-file:** the plan uploads **sequentially** (one `file` per request) to match the per-row
  status UI. A single batch `files[]` upload is simpler server-side but loses per-file granularity.
- **Data dir location:** use `DOKU_PLUGIN . 'plm/data/documents'` (create on demand). Confirm this
  path is writable in the deployment; it must be outside the web-served area / not directly
  reachable by URL.
- **`created_at`:** set from PHP (`date('c')`) at insert time.

---

## 9. Files touched (summary)

| File | Action |
|------|--------|
| `db/update0002.sql` | **new** — `plm_documents` table + index |
| `db/latest.version` | `1` → `2` |
| `src/persist/Document.php` | **new** — DAO |
| `src/service/PlmMgrDocuments.php` | **new** — service (upload/list/delete/download) |
| `src/api/DocumentsApi.php` | **new** — `documents` API routes |
| `src/api/AbstractApi.php` | add `case 'documents'` in `handleRequest()` |
| `src/service/PlmMgrService.php` | add `case 'documents'` in `getSubService()` |
| `init.php` | `require_once` the three new files (persist / service / api blocks) |
| `res/js/plm/Api.js` | add `upload(file, onProgress)` + `downloadUrl(revisionId, docId)` |
| `res/js/plm/Revision.js` | document state + handlers (Step 7) |
| `res/html/revision.html` | rewire to `control.*` (Step 8) |

**No** new JS classes/files/providers, **no** SCSS/CSS build, **no** DokuWiki core changes.

---

## 10. Implementation status (2026-12-01)

### 10.1 Status of steps

| Step | Item | Status |
|------|------|--------|
| 1 | `db/update0002.sql` + `latest.version` → 2 | ✅ done |
| 2 | `src/persist/Document.php` (DAO) | ✅ done |
| 3 | `src/service/PlmMgrDocuments.php` | ✅ done |
| 4 | `src/api/DocumentsApi.php` + `case 'documents'` in `AbstractApi` + `PlmMgrService::downloadDocument()` | ✅ done |
| 5 | `init.php` requires + `PlmMgrService` registry case | ✅ done |
| 6 | `res/js/plm/Api.js` → `upload()` + `downloadUrl()` | ✅ done |
| 7 | `res/js/plm/Revision.js` → document state + handlers | ✅ done |
| 8 | `res/html/revision.html` → rewired to `control.*` | ✅ done |
| 9 | Verification (§7 checklist) | ✅ done — user tested through all rounds; accepted 2026-12-04 |

All PHP files pass `php -l`; JS passes `node --check`. Committed 2026-12-02 (`e15778c`, Round-2
code; `9e3f167`, the §11.5 migration fix). Not pushed.

**Design deviations from the original plan (intentional):**
- Column `stored_path` renamed to **`media_path`**. During v1 the separate `file_name` column
  was **dropped** (the name was recovered as `basename(media_path)`); it was **re-added as its own
  `file_name` column** in v3 (2026-12-02) so the *original* upload name survives — see §11.2.
- `PlmMgrDocuments` also has a `currentUser()` helper (reads `REMOTE_USER`) for the `uploaded_by` column.

### 10.2 ⚠️ Migration incident (root cause found — do NOT re-diagnose)

**Symptom:** `no such table: plm_documents` (400) even though `dbversion` was already `2`.

**Root cause:** the migrator (`SQLiteDB::applyMigrations`) only runs when
`currentDbVersion() < latestDbVersion()`. The live DB had `dbversion = 2` (from an earlier
partial/aborted run or a restore that kept the version bump) **but the `plm_documents` table
was never actually created**. Because both versions read as `2`, the migrator did nothing and
the table was never (re)created. Fresh installs are fine — `update0002.sql` is correct and runs
cleanly (verified through the real `Tools::SQLstring2array()` splitter).

**Important location fact:** the **live DB file is `data/meta/plmdb.sqlite3`** (from
`$conf['metadir']`), *not* `db/` — `db/` only holds the `update*.sql` + `latest.version`
migration files. `PlmDB::init()` passes `DOKU_PLUGIN.'plm/db'` as the *schema dir*, not the DB
file location.

**Fix applied (2026-12-01):** executed the two statements from `update0002.sql` directly against
`data/meta/plmdb.sqlite3` (additive only). After: table + index exist, `dbversion` is now
truly consistent. **General lesson:** if a PLM migration leaves the DB at version N with a
missing table, re-running won't happen automatically — apply the SQL directly and reconcile
`dbversion`.

### 10.3 Open issues (captured 2026-12-01, to fix on resume)

Both reported by the user on 2026-12-01 after the DB fix.

1. **Upload fails: `Upload failed: 400 Bad Request`** — ✅ **RESOLVED (2026-12-01, commit f6399bc).**
   **Root cause:** the per-revision storage subdirectory
   (`data/documents/<revisionId>/`) was never created, so `move_uploaded_file()` failed. The
   `revisionDir()` helper now `mkdir(..., 0750, true)`s it on demand before the move. The other
   suspects in the original notes (CSRF, `$_FILES` empty, size caps) were ruled out. The upload
   size cap was also aligned to the live PHP limits (`upload_max_filesize` / `post_max_size`,
   min finite value, 20 MB fallback) in the same commit.
2. **Drag-and-drop does nothing; dropping a file opens a new browser window/tab instead.** ✅ **RESOLVED (2026-12-02, user-verified, uncommitted).**
   **Root cause:** the drop zone in `res/html/revision.html` had **no** `@dragover.prevent` /
   `@drop.prevent` handlers, so the browser's default behavior (navigate to the dropped file) ran.
   **Fix:** `@dragover.prevent` (required to allow drop) and `@drop.prevent="onFilesDropped($event)"`
   on the `.file-drop-zone`; `Revision.onFilesDropped()` pushes `e.dataTransfer.files` through a new
   shared `addFiles(fileList)` helper that `onFileChosen` also uses (same `selectedFiles` entry
   shape). No backend change involved.
   **Follow-up (2026-12-02):** visual drag-over highlight added — `.file-drop-zone.drag-over` in
   `07-plugin-plm.scss` (orange border + `rgba($logo_color_orange, 0.15)` fill, referencing the
   `$logo_color_orange` definition in `scss/_colors.scss`), toggled by a `dragOver` state on the
   `Revision` controller with a depth counter (dragenter/dragleave fire on child elements too),
   reset on drop. `conf/userall.css` rebuilt via `synthhead-tools/web/scss-compile.py`.

---

## 11. Round-2 improvements (2026-12-02)

Two user requests on the Revision "Documents" tab, implemented 2026-12-02:

1. **Show the real uploaded file name** instead of the random hex on-disk id (e.g.
   `c14849fe6aaf414288b38825ddccd949.pdf` → `License4you.pdf`).
2. **Render the attached documents as a proper table** (name, type, size, uploaded-by, uploaded-on)
   using the reusable `ItemContainer` + `ItemContainer.html` (same as the other pages), with a
   **delete button in the last column**.

### 11.1 Files touched

| File | Change |
|------|--------|
| `db/update0003.sql` | **new** — `ALTER TABLE plm_documents ADD COLUMN file_name TEXT;` |
| `db/latest.version` | `2` → `3` |
| `src/persist/Document.php` | add `$fileName` (column `file_name`); `fileName()` prefers the column, falls back to `basename(media_path)` for legacy rows; `save()` persists the column |
| `src/service/PlmMgrDocuments.php` | `create()` passes the original `$_FILES['file']['name']` into `Document::createNew()` |
| `res/js/plm/Revision.js` | `documents` array → `docList` ItemContainer (`buildDocumentList()`); `deleteDocument()` + `formatDate()` + `escapeHtml()`; upload refreshes via `docList.loadItems(true)` |
| `res/html/revision.html` | replace the `<ul class="doc-list">` block with the `ItemContainer` table (+ loading / empty states) |
| `scss/userall/07-plugin-plm.scss` | style the `.documents-list` table; drop the now-dead `.doc-list`/`.doc-item` rules |

### 11.2 Real file name (the `file_name` column)

The on-disk name is deliberately a random hex id (no collisions, unguessable). The **original**
upload name is now persisted in its own `file_name` column so it can be displayed.

- **Migration `update0003.sql`:** single additive statement
  `ALTER TABLE plm_documents ADD COLUMN file_name TEXT;`. `db/latest.version` → `3`.
  - **Applied cleanly via the normal mechanism** — no manual SQL needed (contrast §10.2, where a
    migration left the DB stuck at the target version). On next page load
    `applyMigrations()` saw `dbversion=2 < latest=3`, ran `update0003.sql`, committed, set
    `dbversion=3`. Verified: `PRAGMA table_info(plm_documents)` shows `file_name`, and a real
    upload (id=2, rev=17) stored `file_name='License4you.pdf'`.
  - Legacy rows (uploaded before v3) have `file_name = NULL`; the DAO falls back to
    `basename(media_path)` (the random hex) for those — same as before, no data loss.
- **DAO (`Document.php`):** new `?string $fileName` (column `file_name`), set in `assign()` /
  `createNew()` / `save()`. `fileName()` returns `$this->fileName` if set, else
  `basename($this->mediaPath)`. Note the property is `$fileName` and the *method* is also
  `fileName()` — PHP permits a property and method to differ only in case-sensitivity of the
  identifier, and here they are distinct (property vs method), so no clash.
- **Service:** `create()` already read `$originalName` from `$_FILES['file']['name']` but discarded
  it; it is now passed to `Document::createNew()`.

### 11.3 Documents table via `ItemContainer`

The attached-documents list is now a **`docList` `ItemContainer`** (mirrors `childList` on the
same controller), instead of a hand-rolled `<ul>`.

- **`buildDocumentList()`** returns `new ItemContainer(\`documents/${revision.id}\`, metadata, null)`:
  - `contentUri = documents/<revisionId>` → the container fetches `GET documents/<rid>` itself and
    re-loads after any action (`itemAction` → `loadItems(true)`).
  - `actions: { delete: { icon, callback: item => this.deleteDocument(item) } }` — a **delete-only**
    action (passing a non-null `actions` object suppresses `ItemContainer`'s default edit+delete).
    `defaultData: null` → no "Create new item" button; no `metadata.select` → rows are read-only
    (no row-select, no editor).
  - `fields`: id / revisionId (hidden) + **fileName** (an `<a>` download link with a type icon),
    **type** (`getFileTypeName(mimeType)`), **size** (`formatFileSize`), **uploadedBy**,
    **uploaded-on** (`formatDate(created)`). User-supplied strings (`fileName`, `uploadedBy`) are
    HTML-escaped (`escapeHtml`) because they render through `x-html`.
- **`deleteDocument(doc)`** confirms, then `new Api(\`documents/${revision.id}\`).delete(doc.id)` →
  `DELETE documents/<rid>/<docId>` (the existing `DocumentsApi::handleDelete`, which removes the DB
  row **and** the stored file). The container then auto-refreshes; the empty/loading/has-rows states
  in `revision.html` switch accordingly.
- **Upload refresh:** after a successful upload, `docList.loadItems(true)` replaces the old
  `this.documents.push(doc)`.

### 11.4 Status & verification

- `php -l` clean on `Document.php` + `PlmMgrDocuments.php`.
- Migration applied to the live DB (`dbversion=3`, column present, real name stored).
- ✅ **Verified and closed (assumed by user 2026-12-03):** open a Revision → Documents tab →
  the table renders with the real file names + type/size/by/on columns and a working delete
  (removes row + file).

### 11.5 Pre-existing bug fixed: trailing comma in `update0001.sql` (2026-12-02)

While verifying the `update0003` migration via a **fresh-install replay** (empty DB →
`update0001` + `update0002` + `update0003`), the replay failed on `update0001.sql` with
`near ")": syntax error` at the very first table.

- **Root cause:** the `plm_categories` table definition ended with a **trailing comma** before the
  closing `)`:
  ```
  isComposite INTEGER NOT NULL DEFAULT 1,
  );                      <-- trailing comma = invalid SQL
  ```
  `CREATE TABLE … ( … col, )` is not valid SQLite; the parser/SQL engine rejects it at `)`.
- **Scope:** only affects **fresh installs** — `update0001` runs only when a brand-new DB migrates
  from v0. Existing DBs (already ≥ v1, e.g. this one at v3) never re-run it, so they are
  unaffected. A clean install, however, would have died at `plm_categories`.
- **Fix:** removed the trailing comma (`isComposite INTEGER NOT NULL DEFAULT 1`). Verified: a full
  fresh-install replay of `update0001` + `update0002` + `update0003` now applies cleanly
  (15 `plm_*` tables, `plm_documents` has `file_name`).
- **Lesson:** migration files are only exercised by fresh installs (existing DBs skip already-applied
  versions), so a syntax error in an early migration can sit silently for a long time. Replay the
  whole `update*.sql` chain on a scratch DB when touching migrations.

---

## 12. Round-3 enhancements (noted 2026-12-02 — closed 2026-12-04)

Four enhancement requests captured from the user. Upload area + drag-over highlight are confirmed
working (see §10.3 #2). **All four tasks implemented and accepted 2026-12-04** (Tasks 1–3:
§12.1–12.3; Task 4, §12.4). Round 3 is **closed**.

### 12.1 Task 1 — Friendly upload errors + accept all file types — ✅ IMPLEMENTED (2026-12-03)

- **Original symptom:** uploading a file whose name/type is not allowed (e.g. `.bashrc`) shows
  only `Upload failed: 400 Bad Request` in the upload box.
- **Refined requirement (user, 2026-12-03):** accept **every** file type (no whitelist — a file
  that is unknown simply gets the type "Generic"), and for non-filetype failures surface an
  informative, user-actionable message instead of a bare HTTP status. Also: a file that uploads
  successfully must not stay in the drop box (it was re-uploaded on every later submit).
- **Implementation:**
  - **All types accepted.** `PlmMgrDocuments::create()` no longer has an
    `ALLOWED_EXTENSIONS` whitelist or the `mimeMatchesExt()` mismatch check — both removed.
    Unknown types are simply stored; the front-end renders them as "Generic"
    (`Revision.getFileTypeName()` fallback changed from `'File'` to `'Generic'`). The
    `accept="..."` attribute was dropped from the `<input type="file">` so the picker no longer
    hides unknown types.
  - **Stored type stays a MIME (no schema change).** The browser-reported MIME is stored in the
    existing `mime_type` column (`safeMime()` falls back to an ext→MIME map, then
    `application/octet-stream`), so the stable schema is reused and the download route keeps a
    sensible `Content-Type`. (An earlier draft switched the column to a display-name `type`
    value, which required a migration that was never run and broke the live DB — reverted.)
  - **Informative errors.** PHP `UPLOAD_ERR_*` codes are mapped to actionable messages via
    `uploadErrorMessage()` (size exceeded / partial / no file / temp-dir / cant-write), and the
    API already returns the exception text in the 400 body (`{status,message,trace}`). The
    front-end surfaces it: `Api.upload()` now rejects with `extractErrorMessage(xhr)` (pulls
    `body.message` from the parsed JSON error body, falls back to the status text) and the
    fragment shows it in the per-row "Error" badge (`:title`) plus a dedicated
    `.upload-error-box` bound to `uploadError`.
  - **Drop box cleared on success.** `Revision.uploadFiles()` now iterates a snapshot
    (`this.selectedFiles.slice()`) and removes each file from `selectedFiles` as it succeeds,
    so it can't be re-uploaded by a later submit; failed files stay flagged in the list for
    retry/removal.

### 12.2 Task 2 — Move file storage to the DokuWiki media folder — ✅ IMPLEMENTED (2026-12-03)

- **Requirement:** files shall **not** be stored in `<plm-plugin-folder>/data` anymore. Use
  DokuWiki's media folder `<wiki>/data/media` with a dedicated subfolder **`plm`**.
- **Chosen structure:**
  ```
  data/media/plm/            ← fullpath($conf['mediadir'] . '/plm')
  └── <revisionId>/          ← per-revision sub-dir (layout unchanged)
      └── <64-hex>.<ext>     ← random server-side name; original name in the file_name column
  ```
- **Decisions on the open questions (resolved 2026-12-03):**
  - **Layout → keep `<revisionId>/` sub-dirs.** The `media_path` DB column stays *relative to
    the base dir* and is **unchanged**, so the move needs **no DB/schema migration** — only the
    base directory changes and existing files are physically moved.
  - **Direct-URL protection → not required.** `data/.htaccess` already applies
    `Require all denied` to the whole `data/` tree (incl. `data/media`), so files under
    `data/media/plm` are **not** directly web-served. The authed, traversal-guarded download
    route stays the only supported byte-serving path; no extra dot-file/deny rule is needed.
- **Implementation (`src/service/PlmMgrDocuments.php`):**
  - `dataDir()` now returns `fullpath($conf['mediadir'] . '/plm')` (was
    `DOKU_PLUGIN.'plm/data/documents'`), created on demand. `$conf['mediadir']` is already an
    absolute path (DokuWiki `init_paths()`/`init_path()`), and `fullpath()` keeps it correct
    for a relocated data dir.
  - `revisionDir()` and the `resolve()` traversal guard are **unchanged** — both call
    `dataDir()`, so they transparently use the new base; `resolve()`'s
    `str_starts_with($resolved, $dataDir)` guard still holds.
  - **One-time file move:** `migrateLegacyFiles()` runs at the top of `create()`. It is
    idempotent and gated on the legacy dir (`DOKU_PLUGIN.'plm/data/documents'`, exposed via
    `legacyDataDir()`) existing: it recursively moves any remaining files into the media base
    (preserving `<revisionId>/<name>`, never overwriting), then removes the now-empty legacy
    tree via `moveTree()` / `removeTree()`. Because it self-terminates (the legacy dir is gone
    after the first run), steady-state cost is a single `is_dir()` check.
  - The `@` on the best-effort filesystem calls in the migration is deliberate: DokuWiki's
    `ErrorHandler` converts `E_WARNING` into a thrown `ErrorException`, and `delete()` already
    uses `@unlink` for the same reason.
  - **No front-end, SCSS, schema, or other-PHP changes.** `transform()`/`download()`/`delete()`
    already go through `dataDir()`/`resolve()`, and they expose no filesystem path.
  - No live data was present at implementation time (`plm_documents` was empty, the old
    `plm/data/documents/17/` dir was empty); the migration is defensive for any deployment that
    has files.
- **Storage layout refined (2026-12-05):** per the user, documents now live under
  `<base>/documents/revision/<revisionId>/` instead of directly in the media base.
  Implementation: `PlmMgrDocuments::STORED_ROOT = 'documents/revision'` is prepended in
  `create()` (relative `media_path`) and `revisionDir()` (directory creation); everything else
  (`resolve()`, `download()`, `delete()`) is layout-agnostic because it goes through
  `dataDir()` + the stored relative path. `migrateLayout()` is an idempotent, self-terminating
  migration that moves any remaining bare `<base>/<revisionId>` dirs into the new layout
  (`moveTree()`/`removeTree()`, same pattern as `migrateLegacyFiles()`) and rewrites only the
  `plm_documents` rows whose `media_path` still carries the old prefix
  (`media_path LIKE '<id>/%'` → `documents/revision/<id>/` || rest), called from `getData()`,
  `create()`, `delete()` and `download()` so upgraded installs self-heal on read or write
  (DB update + file move in one process, no inconsistent window). No schema change —
  `media_path` stays a base-relative string. The live install was migrated on 2026-12-05
  (2 rows, revision 17).

### 12.3 Task 3 — Document categories (new enumeration) — ✅ IMPLEMENTED (2026-12-04)

- **Requirement:** each document gets a **document category**. Create a dedicated enumeration
  table, mirroring the existing **CompanyType** pattern
  (`src/persist/CompanyType.php` + `DbEnum`, `PlmMgrCompanyTypes` service, masterdata table).
- **UI (masterdata):** add a new table to the **masterdata** section of the plmadmin page
  (entry point: `res/html/masterdata.html` + `Masterdata.js`), with the same CRUD/edit
  behaviour as the other masterdata tables (default edit+delete actions, shared `fieldList`/
  `defaults`).
- **Initial values:** `ROHS-Conformity`, `REACH-Conformity`, `CAD Drawing`, `Schematic`,
  `PCB Drawing`, `Other` (seeded in the migration, guarded/idempotent).
- **Assignment UI — per-category drop canvases (user decision 2026-12-04, replaces the
  originally planned dropdown + file-type pre-mapping):** the upload area renders **one small
  drop-canvas per category** (icon + name, name emphasized on hover/drag-over). Dropping files
  onto a canvas assigns that category. There is **no dropdown and no file-type → category
  mapping** — the canvas the file is dropped on is the sole category selector.
- **Default:** `Other`. Files that arrive via the **file picker** (button) get the default
  `Other` category (server-side fallback: a missing/invalid category id resolves to the
  `Other` row).
- **Pending files:** stay in a **single list** (the existing `selectedFiles` table) with a
  "Category" column showing the assigned category; dropping onto a different canvas only
  affects newly dropped files.
- **Schema:** `plm_documents` gains a nullable `category_id` column (FK →
  `plm_document_categories(id)` ON UPDATE CASCADE ON DELETE SET NULL, so legacy rows and
  deleted categories degrade to NULL). The category is sent with the upload request as the
  extra multipart form field **`category`** (alongside `file`). The schema anticipates Task 4
  (editable name + category in the documents table).
- **Implies:** new `db/update0004.sql` (enum table + index + guarded seed rows +
  `plm_documents.category_id`), `src/persist/DocumentCategory.php`, `Document` DAO +
  `PlmMgrDocuments` (create/transform), `src/service/PlmMgrDocumentCategories.php`
  (full CRUD, mirrors `PlmMgrCategories`), `case 'documentcategories'` in
  `PlmMgrService::getSubService()`, `init.php` requires — no `AbstractApi` change (enum CRUD
  flows through the generic `content/<view>` route). Front-end: category canvases in
  `revision.html` + `Revision.js` (load categories once, assign on drop, picker → default),
  `Api.js::upload()` gains the `category` form field, masterdata section for the table,
  SCSS for the canvases.
- **Implementation (2026-12-04):**
  - **Schema (`db/update0004.sql`, `db/latest.version` 3 → 4):** `plm_document_categories`
    (shape of `plm_company_types`: `id`, `name` UNIQUE, `description`, `sort_order`,
    `active`) + `idx_plm_document_categories_active_order`; six seed rows inserted via
    guarded `INSERT … SELECT … WHERE NOT EXISTS` (idempotent per row);
    `ALTER TABLE plm_documents ADD COLUMN category_id INTEGER` with an inline FK
    `REFERENCES plm_document_categories(id) ON UPDATE CASCADE ON DELETE SET NULL` and
    `idx_plm_documents_category`. Verified: full fresh-install replay of
    `update0001…update0004` on a scratch DB passes (Python port of SQList's
    `SQLstring2array` splitter), and the migration was applied to the **live**
    `data/meta/plmdb.sqlite3` (backup first), leaving `dbversion = 4` so the version
    gate skips cleanly on next load.
  - **Persistence:** `src/persist/DocumentCategory.php` (extends `DbEnum`, table name
    only — same shape as `CompanyType`); `Document` DAO gains `?int $categoryId`
    (assign/createNew/save — both the explicit-column INSERT and UPDATE statements).
    **Pre-existing bug fixed along the way:** `DbEnum::byName()` had a missing space
    (`…tableName'WHERE name…`) and an `int` type hint on the name parameter — both
    corrected (plus the matching `Category::byName()` override signature), since the
    default-category fallback relies on it.
  - **Service:** `PlmMgrDocumentCategories` mirrors `PlmMgrCategories` full CRUD
    (create/update/delete + getData) without the `composite` field; registered in
    `PlmMgrService::getSubService()` as `case 'documentcategories'` and in `init.php`
    (persist after `Document.php`, service after `PlmMgrDocuments.php`).
  - **Upload path:** `PlmMgrDocuments::create()` reads the multipart field `category`
    (`$_POST['category']`) and resolves it via `resolveCategoryId()`: valid existing id
    → stored; missing/non-numeric/unknown → the row named `Other`; `Other` missing
    (degenerate) → NULL. `transform()` now returns `categoryId` + `categoryName`
    (NULL stays null for legacy rows).
  - **Front-end:** `Masterdata` gains a `documentCategories` `ItemContainer` on
    `content/documentcategories` using the **default** actions (null `actions` key →
    injected edit+delete + "Create new item" button) and the shared enum
    `fieldList`/`defaults`; `masterdata.html` renders the new section like
    `companyTypes`. `Revision` loads `docCategories` in `setup()` (like
    `statusList`), keeps pending files in the single `selectedFiles` list with a
    per-file `categoryId` (picker → `defaultCategoryId()` = the `Other` row), and
    renders one small drop canvas per category in `revision.html`
    (`.cat-canvas-list` / `.cat-canvas`): drop handlers per canvas with a
    per-category drag-depth counter (`dragCat`), name shown on the canvas +
    emphasized on hover/drag-over. `Api.upload()` accepts an optional `category`
    argument (omitted from the FormData when null). The pending-file preview table
    and the attached-documents table both show a Category column.
  - **SCSS:** `.cat-canvas-list` / `.cat-canvas` (incl. `.drag-over`) added to the
    wiki-level `scss/userall/07-plugin-plm.scss`; `conf/userall.css` rebuilt with the
    official `synthhead-tools/web/scss-compile.py` (diff = only the new canvas
    rules; the old `.file-drop-zone` rules were removed with the zone).
  - **Task 4 (§12.4)** — editable name + category in the documents table — implemented
    2026-12-04 (see §12.4). The schema already anticipated it (`category_id` column).

### 12.4 Task 4 — Editable document name + category in the documents table — ✅ IMPLEMENTED (2026-12-04)

- **Requirement:** **Document Name** and **Document Category** shall be editable in the
  "Uploaded documents" table (`revision.html` `docList` container).
- **Mechanism:** use the **edit button** in the actions column, as already implemented in the
  other ItemContainer-based implementations (`res/js/plm/ItemContainer.js` +
  `res/html/ItemContainer.html` — the default edit+delete action set and its metadata/edit
  pattern).
- **Implies:** `PlmMgrDocuments` needs an `update()` path for `file_name` (and the new
  `category` column from Task 3), a `PUT`-style route in `DocumentsApi`, and `buildDocumentList()`
  must switch from the delete-only `actions` object to one that includes edit (with an editor
  for name + category) while keeping delete.
- **Implementation (2026-12-04):**
  - **Service:** `PlmMgrDocuments::update($inputData, $attrNames)` (mirrors
    `PlmMgrDocumentCategories::update`). Looks the document up by `id`, then applies each
    field **only when present** so a partial edit never wipes the other field: `fileName`
    (free text) is applied when a non-blank value is supplied; `categoryId` is applied when a
    value is supplied and resolved via the existing `resolveCategoryId()` (same fallback rules
    as upload — an unknown/blank category degrades to the default `Other` row rather than
    failing). Returns `transform($doc)` so the response shape is unchanged.
  - **API:** `DocumentsApi::handleUpdate()` — `PUT documents/<revisionId>/<docId>`, role
    `author`; validates both path ints, reads the JSON payload from `php://input`, sets
    `id`, and calls `PlmMgrService::update('documents', …)`. (The base `AbstractApi::handle()`
    already dispatches `put → handleUpdate()`; only the override was missing.)
  - **Front-end:** `buildDocumentList()` in `Revision.js` — `actions` now has **edit** (icon
    `fa fa-pencil-square-o`, callback `editDocument` delegating to `this.docList.doEdit(item)`
    exactly as `Masterdata.editCategory` does) **and** delete. The `fileName` field is
    `editable: true` (keeps its download-link `html` for the table; the editor renders a text
    input bound to `fileName`); the former `category` display field is renamed `categoryId`
    (so the editor binds to the real data field and the PUT sends an integer id) and carries
    `editable: true` + `choice: this.docCategories` + an `html` showing the display name
    (so the table is unchanged and a legacy row with `categoryId` null renders `—` instead of
    crashing the choice lookup). Pattern mirrors `Parts.js` (`revisionTag` = editable+html;
    `status` = editable+choice). No `ItemContainer.html` / SCSS changes — the editor reuses the
    existing `.editor-area`/`.form-field` markup and the `ItemContainer` default fields loop.
  - **No schema change** — `plm_documents.file_name` (v3) and `category_id` (v4) already exist.

---

## 13. Round 4 — Master Data enhancements (implemented 2026-12-04, **verified 2026-12-05 — closed**)

Two enhancement requests for the **Master Data** view (`res/html/masterdata.html` +
`res/js/plm/Masterdata.js`). Round 3 is closed; both Round-4 tasks are implemented and
**verified 2026-12-05 — Round 4 closed.**

### 13.1 Task 1 — Tab-ify the masterdata section — ✅ IMPLEMENTED (2026-12-04)

- **Requirement:** the Master Data page currently renders all four tables in a **vertical
  sequence** (`categories`, `status`, `companyTypes`, `documentCategories`, each in a
  `<section x-if>`). Instead, show **one table per tab / sub-page**, the same way the Revision
  view shows **Children / Documents** and the Part view shows **Revisions / Sourcing**.
- **Mechanism (mirror the existing `revision.html` / `parts.html` pattern):**
  - `Masterdata` gains `this.tab = 'categories'` (constructor) + `setTab(tab)` (sets `this.tab`).
  - `masterdata.html` adds a `<nav class="navigation">` with one button per table
    (`:class="{ 'selected': tab == '…' }" @click="setTab('…')"` — **Categories**, **Status**,
    **Company Types**, **Document Categories**), and each table moves into its own
    `<div x-show="tab == '…'" class="tabcontent">`. The existing `.navigation`/`.selected`/
    `.tabcontent` styling already exists (used by `parts.html`/`revision.html`), so **no SCSS
    change** is expected.
  - Keep the per-table containers as Alpine providers exactly as today (`x-data="categories"` etc.);
    only the wrapping changes from stacked `<section x-if>` to tabbed `<div x-show>`. All four
    containers are loaded in `setup()` regardless of tab (the `x-show` just hides/shows — no lazy
    loading needed at this scale).
- **Implies:** edit `res/js/plm/Masterdata.js` (tab state + `setTab`) and `res/html/masterdata.html`
  (tab bar + tabbed content). No backend, schema, or SCSS change.
- **Implementation (2026-12-04):** `Masterdata` constructor sets `this.tab = 'categories'` and
  adds `setTab(tab)`. `masterdata.html` now opens with a `<nav class="navigation">` of four
  buttons (`:class="{ 'selected': tab == '…' }" @click="setTab('…')"`), and each table's
  `<section x-data="…" x-html="html()">` is wrapped in `<div x-show="tab == '…'" class="tabcontent">`
  inside its existing `<template x-if="…">` (the `x-if` keeps the container mounted once loaded; the
  `x-show` just hides/shows it per tab). `.navigation`/`.selected`/`.tabcontent` already exist in
  `07-plugin-plm.scss` (nested under `.plm-app`, which wraps the whole admin including the injected
  masterdata fragment), so no SCSS change was needed.

### 13.2 Task 2 — Full editing for the masterdata tables — ✅ IMPLEMENTED (2026-12-04)

- **Requirement:** every masterdata table should support create + edit. **Requirement change
  mid-implementation:** no real deletion. Enum rows are **retired** by toggling their Activity
  Status to No (`active = 0`) rather than hard-deleted — this keeps existing references intact
  and removes the value from "choose a value" dropdowns. Retired values are surfaced (not hidden):
  struck through in tables, and disabled + labelled `(inactive)` in dropdowns. Verified current
  state (2026-12-04, before the change):

  | Table | Container `actions` | Front-end | Backend `create`/`update`/`delete` |
  |---|---|---|---|
  | **categories** | `{edit}` + defaults | edit + create, **no delete** | ✅ all exist (`PlmMgrCategories`) |
  | **status** | `{}` (empty) + defaults | create button only (no edit/delete column) | ❌ **throws** — `PlmMgrStatus` implements only `getData` |
  | **companyTypes** | `{}` (empty) + defaults | create button only (no edit/delete column) | ❌ **throws** — `PlmMgrCompanyTypes` implements only `getData` |
  | **documentCategories** | absent → defaults | full CRUD | ✅ all exist (`PlmMgrDocumentCategories`) |

  So the read-only ones are **status** and **companyTypes** (their "Create new item" button is
  currently visible but **fails** — `PlmMgrBase::create/update/delete` throw `not implemented`),
  and **categories** is missing **delete** on the front end. `documentCategories` is already done.
- **Mechanism (original spec, superseded by the retire-don't-delete change):**
  - **Front end (`Masterdata.js`):** give each container the **default edit+delete** action set.
    The simplest way is to **omit the `actions` key** (the `ItemContainer` constructor injects the
    default edit+delete, exactly as `documentCategories` does) — so drop the `actions: {}` /
    `actions: {edit}` overrides on `status`, `companyTypes`, and `categories`. Keep the
    `defaults` arg on each so the "Create new item" button works (the create button is gated on
    `defaultData != null`).
  - **Backend (`PlmMgrStatus`, `PlmMgrCompanyTypes`):** implement `create()`, `update()`,
    `delete()` mirroring **`PlmMgrDocumentCategories`** (the reference enum implementation, which
    also uses `DbEnum` + `transformEnum`). Both tables are plain enums with the same columns
    (`id`, `name` UNIQUE, `description`, `sortorder`, `active`); reuse the DAOs (`Status`,
    `CompanyType`) and the shared `PlmMgrBase::transformEnum`.
  - **`PlmMgrCategories`:** backend already has all three — only the front-end `actions` needs the
    default set so delete appears.
- **Open question (resolved 2026-12-04):** deleting a referenced status / company type /
  category is **safe by design** — all three enum tables are FK targets declared
  `ON DELETE SET NULL` (`plm_companies.type_id`, `plm_part.category_id`,
  `plm_part_revision.status_id`), and the SQList integration never enables
  `PRAGMA foreign_keys` (only `journal_mode=WAL`), so deleting an enum row simply nulls the
  referencing FK columns rather than failing. This is consistent with the pre-existing
  `PlmMgrCategories::delete()`, which already deletes an FK-target enum without a guard. A
  server-side "reject if referenced" guard was **not** added, to stay consistent with that
  precedent.
- **Implies:** `res/js/plm/Masterdata.js` (actions), `src/service/PlmMgrStatus.php` +
  `src/service/PlmMgrCompanyTypes.php` (new CRUD), `src/persist/Status.php` (remove the
  throwing `save`/`delete` overrides so the `DbEnum` base implementations are used;
  `CompanyType` already inherited them). No schema change; the tables already exist.
- **Implementation (2026-12-04):**
  - **`PlmMgrStatus` / `PlmMgrCompanyTypes`:** added `create()`, `update()`, `delete()`
    mirroring `PlmMgrDocumentCategories` (the reference enum service). Each validates `name`
    non-empty on create, applies `name`/`description`/`active`/`sortorder` on update, and
    resolves by `id` (throwing if not found). All reuse the existing `Status` / `CompanyType`
    DAOs and `PlmMgrBase::transformEnum` — no new DAO methods. `ContentApi` +
    `PlmMgrService` already route `content/status` and `content/companytypes` CRUD generically,
    so no routing change was needed.
  - **`src/persist/Status.php`:** removed the `save()` / `delete()` overrides that threw
    `Not implemented`, so `Status` now inherits the working `DbEnum::save` / `DbEnum::delete`
    (insert/update by `pk`, delete by `id`) — the same base `CompanyType` already used.
  - **`res/js/plm/Masterdata.js`:** dropped the `actions` overrides — `categories` had
    `actions: { edit }` (edit-only) and `status`/`companyTypes` had `actions: {}` (which
    suppressed the whole action column, while the create button still showed because
    `defaults` is set). All four containers now omit `actions`, so the `ItemContainer`
    constructor injects the default **edit + delete** set for every table — giving full CRUD
    on all four, matching `documentCategories`. The now-unused `editCategory()` helper was
    removed.
  - Verified the live schema (`plm_status`, `plm_company_types`): columns `id`, `name`,
    `description`, `sort_order`, `active` — matches the SQL the `DbEnum` base writes.

- **Requirement change — retire, don't delete (2026-12-04):**
  - **No delete in the UI:** all four masterdata containers in `Masterdata.js` now declare an
    **explicit `actions: { edit }`** (a shared `editEnum(container, item)` helper delegates to the
    container's `doEdit`, mirroring `Revision.js`'s `editDocument`). Omitting the key would
    re-inject the default edit+delete, so edit must be provided explicitly. The "Create new item"
    button still comes from `defaults`. Backend `delete()` methods remain in place but are no
    longer reachable from the UI.
  - **Retirement flag is the existing `active` column** (Activity Status Yes/No, already exposed
    in the editor). No schema or backend change for the invalidation itself.
  - **Dropdowns (`res/html/ItemContainer.html`):** the editor `<select>` now renders **all**
    entries (retired ones stay visible) but marks inactive ones `:disabled="c.active === 0"` with
    an `"(inactive)"` label suffix — native `<option>` elements cannot carry text-decoration, so
    disabling + labelling is the visible way to show a value is disabled. Static yes/no option
    lists have no `active` property and are untouched.
  - **Tables (`res/js/plm/ItemContainer.js`):** `fieldHtml()` wraps the cell in `<s>…</s>` when
    the cell's `choice` list maps its value to an entry with `active === 0` (reference columns:
    Category/Status/Type in parts, revisions, companies), or when it is the enum table's own
    `name` cell and the row's `active === 0`. Editor inputs use `fieldValue` directly, so a
    retired row's name is still editable. The display path keeps the full choice list, so
    already-assigned values still resolve their name (also relied on by `BomControl` name lookups).
    Verified: `active` is exposed **only** by the enum transforms (`transformEnum` and
    `PlmMgrCategories::getCategoryData`), so the `field.name == 'name'` branch can never misfire
    on parts/products/companies.
  - **New-item defaults pick the first *active* entry:** a new part's default category/status and
    a new company's default type now resolve to the first active entry (a `firstActiveId` helper
    in `Parts.js`, a local filter in `Companies.js`) instead of `list[0]`, which could be a
    retired value.
  - **Known edge case (left as-is by decision):** the Revision "Documents" tab's Category column
    renders its name via a custom `html` cell, which bypasses the generic strikethrough — a
    retired document category shows as plain text there.
- **Bug fix (2026-12-04) — could not re-activate a retired row:** the four enum `update()`
  methods compared the submitted `active` (and Categories' `composite`) value **strictly**
  (`=== 1`). The editor sends `<select>` values as **strings** (Alpine `x-model` yields `"1"`/
  `"0"`), and in PHP `"1" === 1` is `false`, so re-activating never persisted while
  "deactivating" only appeared to work because `false` was already the stored value. The same
  loose `== 1` comparison the `create()` methods already used is now applied in all four
  `update()` methods (`PlmMgrCategories`, `PlmMgrStatus`, `PlmMgrCompanyTypes`,
  `PlmMgrDocumentCategories`). FK choice fields (`categoryId`/`statusId`/`typeId`) are assigned
  to int columns and coerced by PDO, so they were unaffected.

### 13.3 Task 1 + Task 2 can land independently

Tab-ifying (13.1) is pure front-end and needs no backend work; enabling editing (13.2) touches
front end **and** back end. They are independent and can be committed separately — tab first if
desired, then editing.

---

## 14. Round 5 — Parts "Sourcing": Manufacturers (MPN) + Suppliers (SPN) (**implemented 2026-12-04, verified 2026-12-05 — closed**)

Task noted 2026-12-04; implemented 2026-12-04 (commit `beb558c`); **verified 2026-12-05 — Round 5 closed.**
The Parts page Sourcing area must let the user assign, per part:

- one or more **Manufacturers** (Companies of type **MAN** or **BOT**), each carrying a
  **MPN** (Manufacturer Part Number), and
- one or more **Suppliers** (Companies of type **SUP** or **BOT**), each carrying a
  **SPN** (Supplier Part Number).

Plus: **fix the broken "Is Manufacturer" column** ("the selection of a manufacturer in column
'Is Manufacturer' does not really work").

User hint: *"Maybe it is helpful to have two tabs instead of 'Sourcing' only. But you decide the
best option."*

### 14.1 Domain facts (verified against schema + live DB)

- Types are data, not code (`plm_company_types`): `MAN`(id=1), `SUP`(id=2), `BOT`(id=3).
  "Manufacturer" = type `MAN` **or** `BOT`; "supplier" = type `SUP` **or** `BOT`.
- **No schema change is needed.** Both link tables already exist (`db/update0001.sql`):
  - `plm_manufacturer_part`: `id`, `part_ipn_id` (FK→part, ON DELETE **RESTRICT**),
    `manufacturer_id` (FK→company, ON DELETE **RESTRICT**), `mpn TEXT NOT NULL UNIQUE`,
    `description`.
  - `plm_supplier_part`: `id`, `mpn_id` (FK→`plm_manufacturer_part(id)`, **ON DELETE RESTRICT**),
    `supplier_id` (FK→company, RESTRICT), `spn`, `description`,
    `UNIQUE (supplier_id, spn)`.
- **A supplier row is scoped to a specific MPN row** (`mpn_id`), not to the part directly.
  `mpn_id` is `ON DELETE RESTRICT` (verified `db/update0001.sql` line 163), so the service
  delete path removes the supplier rows explicitly first — see 14.3 (works whether SQLite FK
  enforcement is on or off, and never orphans a supplier row).
- Persistence already exists and is complete:
  - `PartManufacturer` (`src/persist/PartManufacturer.php`): `byPK`, `byPartId`, `byManufacturerId`,
    `entries`, `hasManufacturer`, `assignManufacturer` (idempotent no-op if the part+manufacturer
    pair already exists), `removeManufacturer`, instance `save()` (keys off `$this->id`),
    `delete($db,$approve)`.
  - `PartSupplier` (`src/persist/PartSupplier.php`): same shape, keyed on `mpn_id`
    (`byMpnId`, `bySupplierId`, `hasSupplier`, `assignSupplier` no-op if mpn+supplier pair exists,
    `removeSupplier`, `save()`, `delete()`, `fetchManufacturerPart`, `fetchSupplier`).
- **Empty live tables** (verified): `plm_manufacturer_part` and `plm_supplier_part` both have 0
  rows. All 3 seed companies are type `BOT`.

### 14.2 Design decisions

1. **Two tabs, not one.** Replace the single "Sourcing" tab with two tabs — **Manufacturers** and
   **Suppliers** — alongside "Revisions". Rationale:
   - Manufacturers (MPN) and Suppliers (SPN) are **different entities** backed by different link
     tables and different services. Keeping them in one scrolling "Sourcing" panel forced the old
     markup to mix two unrelated ItemContainers and hid the fact that suppliers only exist
     *under* a chosen manufacturer/MPN.
   - Two tabs make the dependency visible: the **Suppliers** tab is disabled until a manufacturer
     row (MPN) is selected in the **Manufacturers** tab.
   - This also lets the "Is Manufacturer" fix fall out naturally: with a proper part-scoped
     manufacturer list, each row shows its MPN and a checked state that actually reflects the link.
2. **Two new sub-services**, following the existing `PlmMgr*` + `ContentApi` pattern (no new
   `Api` class; the generic `content/<view>` route already carries CRUD):
   - `PlmMgrPartManufacturer` (view name `partmanu`) — part-scoped MPN links.
   - `PlmMgrPartSupplier` (view name `partsup`) — MPN-scoped SPN links.
3. **Scoping is done client-side**, mirroring how the `versions` container works (the frontend
   passes `?partId=…`; the backend service just reads it). So:
   - `content/partmanu?partId=<id>` → manufacturers of that part.
   - `content/partsup?mpnId=<id>` → suppliers of that MPN row.
4. **Response shapes** (transformed in the services; on-disk/DB columns are never exposed):
   - `partmanu` row: `{ id, partId, manufacturerId, manufacturerName, mpn, description }`.
   - `partsup` row: `{ id, mpnId, supplierId, supplierName, spn, description }`.
5. **Create-vs-duplicate semantics.** Because `assignManufacturer`/`assignSupplier` are no-ops when
   the pair already exists, and `mpn` is `UNIQUE`, the **create** path must not silently drop an
   MPN change. Decision: create = plain insert (a duplicate MPN or a duplicate
   part+manufacturer/supplier pair is rejected with a clear error rather than swallowed), and the
   **update** path handles "change MPN/SPN/manufacturer/supplier" on an existing row. This keeps
   user intent visible instead of hiding it behind an idempotent no-op.
6. **Company-type filtering is client-side** (no new backend). The frontend already loads the
   `companyTypes` and (all) `companies` lists; the manufacturer dropdown is filtered to
   type `MAN`/`BOT`, the supplier dropdown to `SUP`/`BOT`. Type ids are data-driven
   (`MAN`=1, `SUP`=2, `BOT`=3), read from the loaded `companyTypes` list by name so a renamed or
   reordered enum does not silently break the filter.
7. **"Is Manufacturer" fix.** The old column compared `item.id` against `{manufacturerId, mpn}`
   entries that have no `.id`, and its guard was inverted (`return false` when a part *was*
   selected). With the new part-scoped list, the whole "Is Manufacturer" toggle column is
   removed in favour of a proper **Manufacturers** tab where every listed row *is* an assigned
   manufacturer with its MPN. (No stray checkbox remains.)

### 14.3 Backend (new files)

**`src/service/PlmMgrPartManufacturer.php`** — extends `PlmMgrBase`:
- `getData(array $params)`: require `partId` (from `partId()`); `PartManufacturer::byPartId`;
  transform each row, joining `Company::byPK` for `manufacturerName`. Return `[]` when none.
- `create(array $data)`: validate `partId`, `manufacturerId`, non-blank `mpn`; check the part and
  company exist; reject if `mpn` is already used **or** the part+manufacturer pair already exists;
  `PartManufacturer::createNew(...)->save($db)`; return transformed row.
- `update(array $data, ?array $attrs)`: require `id`; load row; validate part/manufacturer still
  exist; reject duplicate `mpn` (excluding self); apply `mpn`/`description`; `save($db)`; return row.
- `delete(array $data)`: require `id`; `byPK`; first delete all `PartSupplier::byMpnId` rows
  under the MPN row (because `mpn_id` is `ON DELETE RESTRICT` — an explicit cascade that works
  whether SQLite FK enforcement is on or off and never orphans a supplier row), then
  `delete($db, true)`.
- private `transform(PlmDB, PartManufacturer): array` (shape in 14.2/4).

**`src/service/PlmMgrPartSupplier.php`** — extends `PlmMgrBase`:
- `getData(array $params)`: require `mpnId`; `PartSupplier::byMpnId`; join `Company::byPK` for
  `supplierName`; return `[]` when none.
- `create(array $data)`: validate `mpnId`, `supplierId`, non-blank `spn`; check the MPN row
  (`PartManufacturer::byPK`) and supplier company exist; reject if `spn` already used for the
  supplier **or** the mpn+supplier pair exists; `PartSupplier::createNew(...)->save($db)`; return row.
- `update(array $data, ?array $attrs)`: require `id`; load row; validate mpn row + supplier exist;
  reject duplicate `spn` (excluding self); apply `spn`/`description`; `save($db)`; return row.
- `delete(array $data)`: require `id`; `byPK`; `delete($db, true)`.
- private `transform(PlmDB, PartSupplier): array` (shape in 14.2/4).

**Registry** — `PlmMgrService::getSubService()` gains `case 'partmanu'` → `new
PlmMgrPartManufacturer()` and `case 'partsup'` → `new PlmMgrPartSupplier()`.

**Registration** — `init.php` section 3 gains
`require_once(__DIR__ . '/src/service/PlmMgrPartManufacturer.php');` and
`require_once(__DIR__ . '/src/service/PlmMgrPartSupplier.php');` (placed after
`PlmMgrCompanies.php`, before `PlmMgrService.php`).

No change to `ContentApi` or `AbstractApi`. **No** DB migration.

**Latent DAO bug fixed (discovered during implementation).** `PartManufacturer::createNew()`
and `PartSupplier::createNew()` pass no `id` key to the constructor, but both DAOs declared
`public int $id` (non-nullable, no default) and their `assign()` read `$fields['id']`
unconditionally. Because both link tables were always empty, `createNew`+`save()` was never
exercised and the crash was latent. Fixed minimally, matching the existing working pattern in
`Document` (nullable PK with a `null` default):

- `DbObject::__construct` reads `$fields['id'] ?? null` (so `pk` is `null` for a fresh object).
- `PartManufacturer` / `PartSupplier`: `public ?int $id = null;` and `assign()` reads
  `$fields['id'] ?? null`. `save()` already keyed off `empty($this->id)`, which now correctly
  treats a fresh object (id = `null`) as an INSERT.

These are the only edits to the two DAOs.

### 14.4 Frontend

**`res/js/plm/Parts.js`** — rework the Sourcing area:
- Constructor: replace `this.manufacturer`/`this.suppliers` with `this.manufacturers` (part-scoped
  MPN links) and `this.suppliers` (mpn-scoped SPN links); add `this.selectedMpn = null`.
- `selectPart(part, field)`: keep revisions loading; build `this.manufacturers` once (lazily) as an
  `ItemContainer('content/partmanu', …)` with fields: id, **Manufacturer** (choice filtered to
  MAN/BOT, editable), **MPN** (editable text), **Description** (editable). `defaultData`
  `{ id: null, partId: part.id, manufacturerId: <first MAN/BOT company>, mpn: '', description: '' }`
  (the create button appears iff `defaultData != null`). On each row **select** (the
  manufacturer/MPN cell), set `this.selectedMpn` and (re)load the suppliers container for that row.
  Load with `loadFiltered({ partId: part.id })`.
- `selectManufacturer(item, field)`: **a `null` item is a no-op** — `ItemContainer.doCreate`/`doEdit`
  call `selectCallback(null, null)`, and treating that as "deselect" would clear the active MPN and
  bounce the tab back to Revisions every time the user opens the editor. With a real item: set
  `this.selectedMpn = item`, ensure the `this.suppliers` container exists,
  `await this.suppliers.loadFiltered({ mpnId: item.id })`, and switch `tab` to `suppliers`.
- `deleteManufacturer(item)`: if the row being deleted is the active MPN, clear `selectedMpn` +
  `suppliers` (its suppliers are removed with it by the backend). The manufacturers container uses
  explicit actions (edit → `manufacturers.doEdit`, delete → `deleteManufacturer`), not the `null`
  default, so this path is reachable. The MPN scope is otherwise managed by `selectPart` (cleared
  on a part switch or part clear), so no separate "deselect" path is needed.
- Suppliers `ItemContainer('content/partsup', …)`: fields id, **Supplier** (choice filtered to
  SUP/BOT, editable), **SPN** (editable), **Description** (editable). `defaultData`
  `{ id: null, mpnId: this.selectedMpn?.id, supplierId: <first SUP/BOT company>, spn: '',
  description: '' }`.
- Company-type filters: local helpers `manufacturerCompanies()` / `supplierCompanies()` that read
  the loaded `companyTypes` + `companies`, resolve the MAN/SUP/BOT ids **by name**, and return the
  matching company lists (used as `choice`). A `companies` list (all companies) is loaded in
  `setup()` via `Api('content/companies')` and cached.
- **Remove** the broken `isPartManufacturer()` and `manufacturerSelect()` methods and the
  `isManufacturer` field/column entirely.
- `loadFiltered` caching caveat: `ItemContainer.loadFiltered` short-circuits when
  `filter == this.hardFilter` (reference compare). For suppliers the filter object changes per MPN
  row (`{mpnId: X}`), so each selection is a fresh reference and reloads correctly. For a new part
  the container is built fresh, so no stale-cache issue. (The manufacturers container is also built
  fresh per part selection via the `if (this.manufacturers == null)` guard — see below.)

  *Caveat to keep in mind:* `this.manufacturers` is currently built once and reused across part
  selections (matching the existing `revisions`/`manufacturer` pattern of `setDefaults` then
  `loadFiltered`). Since the part changes, `setDefaults` is called with the new `partId` and
  `loadFiltered({partId})` uses a fresh filter object, so the list tracks the selected part.

**`res/html/parts.html`** — replace the Sourcing tab markup:
- Nav: three buttons — Revisions / Manufacturers / Suppliers. The **Suppliers** button is
  disabled (and non-clickable) until `selectedMpn` is set (`:disabled="!selectedMpn"` +
  `@click="setTab('suppliers')"` guarded in `setTab` so it can't switch without an MPN).
- **Manufacturers** tab content: `<div x-data="manufacturers" x-html="html()">` (single
  `x-data`, no doubled nesting — the old markup had `x-data="suppliers"` nested inside another
  `x-data="suppliers"`).
- **Suppliers** tab content: `<div x-data="suppliers" x-html="html()">`, gated by
  `x-if="suppliers != null && selectedMpn"`; shows a hint line when no MPN is selected.
- Remove the old `manufacturer`/`suppliers` block and the "Is Manufacturer" checkbox markup.

### 14.5 Verification

- `node --check` on `Parts.js`; `php -l` on the two new service files + `PlmMgrService.php` +
  `init.php`.
- Manual: open a part, switch to **Manufacturers**, create a manufacturer/MPN row; the row lists
  with its MPN. Switch to **Suppliers** (now enabled), create a supplier/SPN row under that MPN.
  Edit + delete both. Confirm deleting the MPN row cascades its suppliers in the DB.
- Confirm no SCSS change is required: the tabs reuse the existing `.navigation` / `.tabcontent`
  classes already styled for the Revisions/Sourcing tabs; the tables reuse the existing
  `ItemContainer` table styles. (If a disabled-tab style is desired it is a nice-to-have, not
  required for correctness.)

### 14.6 Files touched (summary)

| File | Change |
|------|--------|
| `src/service/PlmMgrPartManufacturer.php` | **new** — part-scoped MPN link service |
| `src/service/PlmMgrPartSupplier.php` | **new** — mpn-scoped SPN link service |
| `src/service/PlmMgrService.php` | add `partmanu` / `partsup` registry cases |
| `init.php` | `require_once` the two new services |
| `res/js/plm/Parts.js` | rebuild Sourcing area; drop `isPartManufacturer`/`manufacturerSelect` |
| `res/html/parts.html` | two tabs (Manufacturers/Suppliers); fix doubled `x-data`; drop "Is Manufacturer" |

## 15. Round 6 — BOM detail pane, revision logo, ItemContainer focus-edit (noted 2026-12-04; **Tasks 1 + 2 implemented 2026-12-05; Task 3 re-implemented 2026-12-07, committed 2026-12-08**)

Marker: the tasks below were written down for the next round. Task 1 (§15.1) and
Task 2 (§15.2) are implemented (2026-12-05, committed); Task 3 (§15.3) was
attempted, rolled back (2026-12-07), re-implemented the same day with the
settled design documented in §15.3, and committed 2026-12-08 (`2ba32f2`)
together with the user-adopted button styling.

Working-tree note (uncommitted at the time of writing — since committed in
`8f5e221`, which also added the Round 6 plan section and the Companies sub-tab):
- `ItemContainer.js`: the editor now closes after a successful save/submit
  (`doSubmit` sets `editing = false` after `save()`); on a failed save the editor
  stays open.
- The **Companies** view was moved into Master Data as a sub-tab: the container is
  built in `Masterdata.js` (reusing `companyTypes.items` for the type dropdown),
  `masterdata.html` gained the sub-tab, the main nav button, the `PlmManager`
  `companies` case, `script.js` entry, `Companies.js` and `companies.html` were
  removed. The backend `content/companies` route is unchanged (still used by the
  sub-tab and by `Parts.js`).

### 15.1 Task 1 — Professional BOM detail side pane for a part revision — **implemented 2026-12-05 (committed `085f0bb`, pushed)**

Goal: the **BOM Details** view on the BOM macro page (`res/html/bommain.html`) shall
show **all details available for a part revision** in the (already started) side
pane. Sections to show:

1. **Part data** — ipn, description, category, … (the `plm_part` row of the
   revision's part).
2. **Revision data** — revisionTag, status, revision ID, … (the
   `plm_part_revision` row; the `reference` column was dropped in Task 2).
3. **Manufacturer data** — the `plm_manufacturer_part` rows for the part (MPN per
   manufacturer, company name).
4. **Supplier data** — the `plm_supplier_part` rows scoped to the MPN rows
   (SPN per supplier, company name).
5. **Documents** — the uploaded documents of the revision (section already
   present in the pane, backed by `nodeDetails.documents`).
   (Task 2 added the **Logo** display: a "Logo" section with the file-name
   caption + Manage link, shown when a logo is attached; the logo *image*
   itself sits in the panel header, top right — see the 2026-12-05 UI
   follow-up at the end of this section.)

In addition, **editing the revision or the part shall be possible**, as currently
done for the revision only (today: a "Open Revision Editor" link to the admin
page, `view=revision&revisionId=…`). The part-editing path does not exist yet.

Relevant starting points (verified 2026-12-04):
- `bommain.html`: side pane is `<div class="bom-details">` rendered when
  `nodeDetails != null`; currently a flat "Node Details" table (Revision-ID,
  Name, Revision Tag, IPN, Part-ID, Category, Status, Quantity, Designators,
  Variant-IDs), a **Documents** section (`nodeDetails.documents` → `doc.url`/
  `doc.title`), and a **Links** section (revision editor link).
- `BomControl.js`: `setNodeDetails(node)` receives the node from the
  `@node-details` custom event fired by the BOM tree (`BomNode`); helpers
  `getCategoryName`/`getStatusName` resolve enum names; `adminPage` from
  `config['admin-page']`.
- The node payload currently only carries the BOM join data (part_ipn,
  part_description, part_id, part_categoryId, statusId, quantity, designators,
  variantIDs, documents) — the pane needs the full part and revision rows plus
  the MPN/SPN links, so the detail data source (event payload vs. fetching by
  revision id) is a design decision to make in the planning phase.
- Open questions: layout of the five sections (accordions vs. stacked blocks),
  whether the part/revision editors open in the admin page (new view links, like
  the existing revision one) or inline in the pane, and how BOM join-only data
  (quantity, designators, variantIDs) is displayed alongside the part/revision
  data.

**Implementation decisions (2026-12-05):**
- Data source: the part and revision master data are already in the node payload
  (`buildRevisionData` prefixes part fields `part_id`/`part_ipn`/
  `part_description`/`part_categoryId` and carries the revision's `id`/
  `revisionTag`/`statusId`/`reference`), so no extra fetch is needed for them.
  The BOM-join-only fields (quantity, designators, variantIDs) live only in the
  node payload. Therefore `setNodeDetails()` fetches *only* the three pieces
  that are not in the payload — manufacturers
  (`content/partmanu?partId=…`), suppliers per MPN (`content/partsup?mpnId=…`)
  and documents (`documents/<revisionId>`) — in parallel, into a `detail`
  state object `{ loading, manufacturers, documents }`; the pane keeps
  `nodeDetails` for part/revision/BOM-join data.
- Layout: five stacked `.section` blocks (Part / Revision / Usage in BOM /
  Manufacturers / Documents), not accordions. The "Usage in BOM" block holds
  the BOM-join-only fields (quantity, designators, variantIDs) and is hidden
  when the node is the top-level part. Suppliers are rendered as a nested
  `.supplier-block` under each manufacturer row (matching the MPN-scoped data
  model from Round 5). Empty states use an italic `.empty` note.
- Editors: both editors open in the admin SPA, mirroring the existing revision
  link. A new **"Open Part Editor"** link targets
  `doku.php?id=<admin-page>&view=parts&partId=…`. To make that link focus the
  part, `PlmManager.viewParams` gained `'parts': ['partId']` and `Parts` was
  changed to read `context['partId']` (the SPA passes the whole context object,
  which `Parts` previously mistook for a scalar id) and auto-selects the part
  in `setup()`.

**UI refinements (2026-12-05, after first verification):**
- **Compact, panel-style pane:** `.bom-details` is now a card (light background,
  1px border, 6px radius, subtle shadow, inner padding) so the pane reads as a
  single panel. Inside, every `.section` gained a flex `.section-header` row
  (uppercase small-caps `h4` + optional action link on the right) and the tables
  were tightened (cell padding 8px/16px → 4px/8px, smaller th, light table
  background) to cut the vertical footprint.
- **Persistent tree selection:** `BomControl` records
  `selectedNodeId` in `setNodeDetails()`; `bomnode.html` marks the node with
  class `node-selected`, styled orange/bold/underlined (same selection color
  as the ItemContainer tables). The rule is scoped to
  `.node-selected > .name .anchor` — a bare descendant selector would have
  highlighted the whole subtree of a selected assembly, because child nodes
  are nested inside the selected node's own `.subnode-list`.
- **Variant names instead of IDs:** `BomControl.init()` additionally fetches
  all variants (`content/variants` → `variantList`); the "Usage in BOM" section
  now shows `variantNames(nodeDetails.variantIDs)` (comma-joined names, raw id
  as fallback for unknown ids).
- **Links moved into their sections:** the old "Links" section was removed.
  The Part Editor link sits in the Part section header, the Revision Editor in
  the Revision section header, and a new "Manage" link (icon
  `fa-cloud-upload`) in the Documents section header opens the revision
  editor directly on the Documents tab — `revisionDocsUrl()` appends
  `&tab=documents`, forwarded by `PlmManager.viewParams`
  (`'revision': ['revisionId', 'tab']`) and honored by `Revision.setup()`
  (only the known values `documents`/`structure` are accepted).
- **Manufacturers/Suppliers manage link (2026-12-05):** a "Manage" link
  (icon `fa-industry`) in the Manufacturers section header opens the part
  editor directly on the Manufacturers tab — `partManuUrl()` appends
  `&tab=manufacturers`; `PlmManager.viewParams['parts']` now forwards
  `['partId', 'tab']` and `Parts.setup()` applies the tab after the
  auto-selected part reset (known values `revisions`/`manufacturers`/
  `suppliers`, with `setTab()` still guarding the MPN-scoped Suppliers
  tab). Suppliers stay managed per MPN row in that tab, per the data
  model.
 - **Smooth node switching, no flicker (2026-12-05, plugin `20f747e`):**
   selecting another tree node used to blank the pane — `setNodeDetails()`
   set `detail.loading = true` immediately, the `x-show="detail.loading
   == false"` guards hid every section, the pane collapsed to its header,
   then re-expanded when the fetch finished (the visible flicker). Now
   `setNodeDetails()` keeps the previous node's content on screen: it sets a
   `switching` flag (rendered as the `switching` class on `.bom-details`,
   dimmed to `opacity: 0.55` with a 0.15s transition in
   `07-plugin-plm.scss`) and fetches the detail object in a new
   `fetchDetail()`; only when it resolves are `nodeDetails`/`detail`/
   `switching` updated together, so the swap is atomic. A generation
   counter (`this._gen`) discards stale responses if another node is clicked
   mid-fetch; a fetch failure degrades to an empty detail (previous
   behavior) and the pane still switches. The `detail.loading` state and all
   its `x-show` guards (incl. the "Loading details…" paragraph) are gone;
   Manufacturers/Documents are always rendered, showing their "no data" rows
   when empty.

### 15.2 Task 2 — Revision logo — **implemented 2026-12-05**

Goal: part revisions shall provide the possibility to **attach a logo**
(similar to documents). When the revision is selected in the BOM tree, the logo
shall be shown in the details box (the side pane from Task 1).

**Design decisions taken:**
- **Dedicated `plm_revision_logo` table** (not reusing `plm_documents`): one row
  per revision (`revision_id` UNIQUE, `ON DELETE CASCADE`), replace-on-reupload
  semantics. Reusing `plm_documents` would need a type/flag + uniqueness hack and
  would pollute the per-revision document list with the logo.
- **Mirrors the document-upload pattern**: files under the DokuWiki media folder
  `<wiki>/data/media/plm/logos/revision/<revisionId>/<random-hex>.<ext>`; only
  metadata + the relative `media_path` stored; the original upload name kept in
  `file_name`; bytes served only through the authed + traversal-guarded download
  route (never a direct URL). Only image extensions accepted
  (png/jpg/jpeg/gif/webp/svg/bmp, MIME map drives the `Content-Type`); 5 MB
  fallback cap. No `migrateLayout` — brand-new layout.

**Implementation:**
- `db/update0005.sql`: creates `plm_revision_logo` and drops the now-unused
  `reference` column (see below). Bumped `db/latest.version` 4→5; migration
  applied to the live install (now at `dbversion=5`).
- `src/persist/RevisionLogo.php` (DAO: `byPK`, `byRevisionId`, `createNew`,
  `fileName()`, `save`, `delete`), `src/service/PlmMgrRevisionLogo.php`
  (`getData`/`create`/`delete` + `download()` returning `{headers, body}` with a
  traversal-guarded `resolve()`, image-only validation, replace-on-reupload),
  `src/api/LogoApi.php` (route `logo/…`: `GET logo/<id>` reader → object or
  `null`, `POST logo/<id>` author multipart `file`, `DELETE logo/<id>` author,
  `GET logo/<id>/download` reader → inline image bytes; `PUT` →
  methodNotAllowed). Wired into `PlmMgrService` (`case 'revisionlogo'`,
  `downloadLogo()`), `AbstractApi::handleRequest` (`case 'logo'`), and `init.php`.
- **Front-end:** the Revision view (`revision.html` + `Revision.js`) treats the
  logo as a **dedicated "Logo" tab** in the top navigation, alongside Documents
  and Children. **Documents is the default tab** (was Children/structure); the
  `tab` URL param now also honors `logo`. The tab order was later re-sequenced
  to **Documents, Children, Logo** (Logo last) — 2026-12-06, plugin `0ae318a`;
  only the button order in `revision.html`'s nav changed, the `tab` param
  handling is untouched. The Logo tab holds a single always-present hidden file input
  driving both "Choose Image…" (no-logo state, with a drag-drop canvas) and
  "Replace…" (attached state, with a preview `<img>`, file name,
  size/uploader/date meta, and Remove). `BomControl.setNodeDetails()` fetches
  the logo in the existing `Promise.all` (a logo failure is swallowed to `null`
  so it cannot take the pane down). In the BOM detail pane the logo **image**
  sits in the panel header, top right (`.details-header` flex row: part
  description left, logo right) — with an `@error` fallback that drops to the
  placeholder if the bytes fail. When **no** logo is attached, a default
  "profile image" placeholder is shown: a bordered box with a `fa-user` glyph
  (the wiki ships Font Awesome **4.5.0**, so `fa-user-circle-o` from 4.7+ is
  **not available** — verified against `lib/styles/font-awesome`), linking to
  the editor's Logo tab via `revisionLogoUrl()`. A residual "Logo" section
  under the Revision section holds only the file-name caption (download link)
  + Manage link; the image is not duplicated there.
- Styles added to `07-plugin-plm.scss` (`.details-header`, `.bom-logo-link` /
  `.bom-logo` (96×72 header box), `.bom-logo-default` placeholder,
  `.logo-caption` (caption link) in the BOM pane; `.cat-canvas.logo-canvas`,
  `.logo-attached`, `.logo-preview*`, `.logo-meta`, `.logo-actions`,
  `.btn-remove-logo` in the Logo tab); CSS rebuilt with the synthhead-tools
  compile script.

**Reference column removed** (same change): the `reference` field was dropped
from the revision object entirely — `db/update0005.sql` (`ALTER TABLE
plm_part_revision DROP COLUMN reference`), `src/persist/Revision.php` (prop,
`assign()`, `createNew()` arity, INSERT/UPDATE), `src/service/PlmMgrVersions.php`
(no longer reads `reference`; `createNew` arity), `src/service/WebObjectsFactory.php`
(`reference` key removed from `buildRevisionData`, which covers both the BOM node
payload and the revision editor), and the UI (`revision.html` details table,
`bommain.html` pane, `Parts.js` defaults + revisions container, `Revision.js`
childList hidden field). `db/update0001.sql` left untouched (historical schema).
Safe to drop: the live install had 28 revisions, 26 with `reference` non-NULL but
**all empty strings** — no data lost.

### 15.3 Task 3 — ItemContainer focus-edit mode

Goal: enhance `ItemContainer` so that when an item is selected (via the **edit**
action or via a selectable column), the **table shrinks to the selected row
only**, so the editor appears directly underneath the selected item. A
**Return/Back/List/Cancel** button returns to the whole table view. In that case
**any selection is taken away** so that custom editors or anything else driven by
the selection disappears. **Create/Submit** in the edit view automatically
returns to the list view.

#### Design (settled 2026-12-07 after the first attempt was rolled back)

The first attempt (extra `focused` flag + separate `doBack()` state bookkeeping
in every state-mutating path) was rolled back (both repos reset to `0ae318a`
/ wiki baseline; patch preserved in the session log) because it broke all
table rendering. The rework keeps it minimal: **`current` is the focus
indicator** — a non-null `current` means "focus/edit mode", no second flag.

- **Row filter (`ItemContainer.html`):** each row's `x-show` becomes
  `(current == null || (current.id === i.id)) && softFilter(i)`. This works for
  all three ways `current` is set:
  - edit action (`doEdit` → `itemAction` sets `current` to the row) → row
    visible, editor directly beneath it;
  - selectable column (`doSelect(item, field)`) → row shrinks, and — new — a
    **Back to list** button (`x-if="current != null && !editing"`) restores the
    full table;
  - **Create** (`doCreate` sets `current` from `defaultData`, `id` null) →
    no row matches, header + empty body, editor beneath. This is intentional:
    a "create new item" button inside the single-row focus view would be
    misleading, so the button is hidden while `current != null` (condition
    `!current` tightened to `current == null`).
- **Back button → `doBack()`** in `ItemContainer.js`, implemented as
  `doSelect(null, null)`: clears `current`/`editing` **and** fires
  `selectCallback(null, null)`, so selection-driven custom editors close with
  it (contract: null = "selection cleared" — `selectManufacturer(null)` in
  `Parts.js` is a deliberate no-op, `editVariants(null)` clears the variant
  panel, `selectPart(null)` clears the details pane; all verified safe).
- **Editor Cancel** already routes through `doSelect(null)` (unchanged).
- **Submit/Create success:** `doSubmit('save'/'submit')` now does
  `await this.save(); this.current = null; this.editing = false;` — a successful
  save returns to the full list (the old "keep saved row as current" comment
  is replaced); a backend rejection throws in `save()`, so `current` stays set
  and the editor remains open for correction. `save()`'s internal
  `loadItems(true)` refresh keeps the reloaded rows in sync.
- **No consumer conflicts** (all 15 containers audited): the only
  cross-view state reads of `.current` are `Parts.doFilter` /
  `Revision.childFilter` (both call `doSelect(null, null)` when the category
  radio hides the current row — identical to the null-select path, so
  `selectedMpn`/variant-panel state keeps working) and
  `selectVariantEntry` (reads `childList.current`, which is unchanged by this
  feature). `loadFiltered()` already clears `current`/`editing` on hard-filter
  changes.

Styling history (two rounds on 2026-12-07, then user-adopted):
1. The "Back to list" button was first styled as a standalone
   `.plm-app .plm-module .back-list` rule (flat, blue hover) — but the
   `border-bottom: 0px` copied from `.navigation button` left it with no bottom
   edge (in `.navigation` the container, not the buttons, draws the blue line).
2. Round 2: a **shared** `.plm-app .plm-module button` rule styled **every
   non-navigation PLM button** identically — flat `$textcolor_light` background
   and blue (`$logo_color_blue`) text + borders on `:hover`/`:focus` — covering
   Back to list, Create new item, the editor buttons (Cancel/Clear/Submit/
   Create) and the revision upload buttons (`.btn-file-choose`, `.btn-upload`,
   `.btn-remove`, `.btn-remove-logo`), whose old individual border/color/hover
   rules were removed (only layout: padding, margins, `:disabled` remain).
3. **Final state as committed (2026-12-08, wiki `dbadb77`):** the user adopted
   the approach with two refinements —
   - the base border is **uniform 1px `$textcolor_darker` (gray) on all four
     sides** (no blue bottom border in the base state; the blue bottom accent
     from round 2 was dropped);
   - `.navigation button` now sets `border: 0 !important` (not a plain
     `border: 0`): `.plm-app .navigation button` and `.plm-app .plm-module
     button` have the **same specificity (0,3,1)**, and the shared rule comes
     later in the compiled CSS, so the tab exception only wins via
     `!important` — without it, the tabs would have gained a gray border;
   - the tab buttons' `&:focus` was split out from `&:active, &:focus` and now
     resets color/background to the flat tab look (`!important`), so the
     shared rule's blue `:focus` state does not leak onto tabs.
   The tabs' flat look otherwise keeps working because the `.navigation`
   container's blue underline remains the tab row's bottom edge. The
   readthedokus theme base button is flat (no gradient), so no
   `background-image` override is needed. No DB migration needed for this
   task.

Implementation (2026-12-07): `res/html/ItemContainer.html` (row `x-show`,
back button, create-button condition), `res/js/plm/ItemContainer.js` (`doBack()`,
save-success clearing), SCSS/CSS as above. `node --check` passes; fragment and
JS verified byte-identical on the live Apache vhost.

**Committed 2026-12-08** (pushed, wiki commit rewritten same day): plugin
`2ba32f2` (fragment, JS, and this plan's §15.3/§15.4 write-up) + wiki
`dbadb77` (submodule bump, `scss/userall/07-plugin-plm.scss` as adopted above,
`conf/userall.css` rebuilt with the synthhead-tools compile script). The wiki
commit originally also contained two live test uploads under
`data/media/plm/documents/revision/17/` — committed by accident because
`data/media/` was not gitignored — and was rewritten (force-pushed, same
message, hash `ecf72af`) to drop them; `data/media/plm/` was added to
`.gitignore` (`b05bea0`) so PLM uploads are never tracked again. The
documents themselves remain on disk and in `plm_documents` (app data, still
downloadable).


### 15.4 Planning notes (to fill in the next round) 

- **Round 6 is complete and committed (2026-12-08):** Task 3 (ItemContainer
  focus-edit, §15.3) was re-implemented 2026-12-07 after the rolled-back first
  attempt, verified in the browser, and committed 2026-12-08 (plugin `2ba32f2`,
  wiki `dbadb77`) together with the user-adopted button-conformity styling
  (final state documented in §15.3). Also shipped with it: the Revision tab
  order re-sequencing (Documents, Children, Logo — `0ae318a`). All Round 6
  tasks (1–3) are implemented, committed and pushed.
- DB migrations: Task 3 needs **no** migration (pure front-end). The next
  feature that touches the schema will use `db/update0006.sql` — `latest.version`
  and the live install currently sit at `dbversion=5` (Task 2's
  `update0005.sql`), following the version-gating rules in AGENTS.md §3.5.
- Style: the pane/sections reuse the `.section`/table styles from
  `07-plugin-plm.scss`; new logo styles were added in the same change and the
  CSS rebuilt with the synthhead-tools compile script.

---

## 16. Round 7 — Professional BOM tree design (noted 2026-12-09)

The detail pane (Round 6) is settled, but the **tree half** of the BOM view is
still a bare list: plain links, no rows, no indentation structure, no depth
affordance. Goal: a professional, "bill-of-material"-grade tree that matches
the detail pane's card design language.

### 16.1 Current design (verified 2026-12-09, plugin at `506b085`)

- `bommain.html`: the tree column is a `<div class="bom-tree">` (floated
  `width: 60%`) holding a bare `Variant: <name>` paragraph and the root
  `<div x-data="partNode">`. The detail pane floats the other 40%.
- `bomnode.html` (recursive fragment, one per node):
  - `.name` row: a `.icons` pair — a `.toggle` link (`fa-angle-down` /
    `fa-angle-right`, only for composites) + a type glyph (`fa-gears`
    composite / `fa-gear` leaf — both FA5-era names that *do* exist in the
    shipped FA 4.5.0 css), or a 16px `.spacer` for leaves — then one
    `<a class="anchor">` with the part description and, for children, a
    trailing ` (2x)` suffix.
  - `.subnode-list` indented 15px (CSS margin), each child wrapped in a
    `.subnode` div; expanded by `x-show="open"`.
- `BomNode.js`: state is `{ revision, subnodes, open, control, isComposite }`.
  Lazy children: `acquireSubNodes()` fetches `content/bom/<revisionId>?variantId=…`
  on first open. `openClose()` is **destructive**: collapsing sets
  `subnodes = null`, so a collapse/re-expand refetches.
- `BomControl.js`: `init()` loads categories, statuses, variants and the
  variant's root revision (`content/variants?variantName=…` → `revisionId`)
  into `partNode = new BomNode(true, this)` (root starts open). Selection
  state `selectedNodeId` drives the `.node-selected` class (orange bold
  underlined anchor). No expand-all / collapse-all, no search.
- Node payload per child (verified `WebObjectsFactory::buildBOMNodeData`):
  `id, revisionTag, statusId, part_id, part_ipn, part_description,
  part_categoryId, parentId, quantity, designators, variantIDs`.
- **Latent bug:** `BomNode.acquireSubNodes()` iterates the fetch result with
  `for (var c of children)` — if the API ever returned `null` for a composite
  (empty BOM), this throws. The root node is also created `open = true` before
  its children load, so the root's `x-show="open"` shows an empty list until
  the fetch lands.
- Layout note: the tree and the detail pane sit side by side at 60/40. The
  tree column has no inner scroll, so long BOMs stretch the page.
- Styles live in the wiki-level `scss/userall/07-plugin-plm.scss` (`.plm-bom .bom-tree …`),
  compiled via `synthhead-tools/web/scss-compile.py` into the wiki's `conf/userall.css`.
  Colors from the wiki-level `scss/_colors.scss` (`$logo_color_blue #579DFF`,
  `$logo_color_orange #ED830D`, `$page_background_*`, `$textcolor_*`).
- Font Awesome is **4.5.0** (694 icons in `lib/styles/font-awesome`).
  Verified available for this task: `fa-folder`, `fa-cube`, `fa-angle-right`,
  `fa-angle-down`, `fa-spinner`, `fa-search`, `fa-search-plus`, `fa-search-minus`,
  `fa-compress`, `fa-list-ul`, `fa-leaf`, `fa-tasks`, `fa-cog`, `fa-sitemap`,
  `fa-inbox`. (Icon names must stay in this set — 4.7+ names like
  `fa-folder-open` do not exist.)

### 16.2 Options

#### Option A — "Refined list" (keep the current DOM, restyle only)

Keep the existing recursive `bomnode.html` DOM (`.name` / `.anchor` /
`.icons` / `.subnode-list`) and upgrade it purely with CSS + a couple of
class tweaks: row hover background, chevron toggle styling, a subtle
per-depth left border (indent guide) via descendant selectors, a selected-row
background instead of the orange underlined link.

| Pros | Cons |
|---|---|
| Smallest possible diff (SCSS only, ~1 fragment tweak) | No row geometry → quantity stays glued to the text, no right-aligned meta, no badges |
| Zero behavioral risk | No tree toolbar (expand/collapse-all, search, stats) without new markup |
| | Still reads as a "nicer list" more than a professional BOM tree |

#### Option B — "Professional BOM tree" (structured tree UI, lazy data kept) ✔ **chosen**

Replace the tree half with a structured, app-grade tree while keeping the
existing lazy data flow (`BomNode`, `content/bom/…`, variant-scoped children)
and the Alpine provider pattern:

**Visual design**
- The tree lives in its own **card** (same card language as the detail pane:
  light background, 1px border, 6px radius, subtle shadow) with a **toolbar
  header**:
  *(→ §17: card chrome adjusted — transparent background, thin blue border,
  no shadow. Shipped Round 7b.)*
  - left: `fa-sitemap` glyph + "Bill of Materials" title and a variant-name
    subtitle line;
  - right: a small **search box** (filter by description or IPN —
    expand/highlight matches, hide non-matches; empty query restores) and
    three flat icon buttons **Expand all** (`fa-search-plus`) /
    **Collapse all** (`fa-search-minus`) / **Toggle** (`fa-compress`).
- Each node is a **row** (grid: chevron | type glyph | name | right-aligned
  meta):
  - chevron in a 20×20 round hit area, rotating smoothly (CSS transform);
  - type glyph: `fa-folder` (assembly, blue) / `fa-cube` (component, gray) —
    replaces the FA5-era gear pair. *(→ §17: `fa-sitemap` / `fa-file-o`, both
    blue — shipped Round 7b.)*
  - name: description + a muted small **IPN** next to it (new data, already in
    the payload — never rendered in the tree before);
  - meta: a bordered pill with the quantity (`2×`) and a muted designators
    line beneath it (`R1, R2`). The root part shows no meta (it is the
    variant itself, quantity is `0`/null in the payload).
- **Connectors:** every nested `.subnode-list` draws a 1px vertical left
  line (border-left) + a 12px horizontal tick at each row (pseudo-element),
  so depth is visible at a glance.
- **Rows are full-width, single-line (ellipsis), hoverable** (light fill,
  blue text); the selected node gets a **tinted blue row** (left accent bar,
  blue text) instead of the orange underlined link — the detail pane is
  always next to the tree, so the highlight only needs to be *findable*.
  (Hover accent stays blue to match the app; orange is reserved for the
  editor-table selection state used everywhere else.)
  *(→ §17: hover and selection are **orange**-tinted — selected name orange
  + underlined — with the row's left accent bar also orange; the detail pane
  is still always next to the tree, so the highlight only needs to be
  findable. Shipped Round 7b.)*
- **Loading affordance:** while a node's children are being fetched, a
  small centered `fa-spinner fa-spin` shows inside the indented area (new
  `childLoading` flag on the node — the current UX silently shows nothing).
- **Empty composites** show a muted italic "no children" note (guarded —
  see 16.3/5).
- **Root badge:** a small "TOP" pill on the root row (mirrors the "TOP"
  column convention of classical BOM reports) and a part-count line in the
  card footer ("N parts in tree" — counts rendered rows, live).
- The tree card scrolls internally (max-height ≈ viewport, thin scrollbar)
  instead of stretching the page; the 60/40 split is kept.
  *(→ §17: no internal scroll — the card grows with the tree and the page
  scrolls; split is 58% tree / 2% gutter / 40% pane. Shipped Round 7b.)*

**Behavior**
- Expand/collapse stays **lazy** (no tree materialization): same
  `acquireSubNodes()` on first open; collapsing now **caches** the children
  (`open = false` only, `subnodes` kept) instead of dropping them, so a
  re-expand is instant.
- **Expand all:** DFS over `open == false` nodes, reusing `openClose()`;
  **Collapse all:** `open = false` for every node except the root (DFS over
  the cached structure).
- **Search:** DFS match (description or `part_ipn`, case-insensitive); a
  node is visible iff it or any descendant matches; all ancestors of a match
  are expanded. While the query is non-empty, `BomControl` records
  `searching = true`, `bomnode.html` switches the subtree visibility rule
  from `open` to `searchVisible`, and matching rows get a yellow marker;
  clearing the query restores `open`-based visibility without touching the
  cached tree.
- **Keyboard:** the anchor stays a link (Enter/Space native), Escape blurs.
  (Optional future: ArrowUp/Down navigation — noted, not implemented.)

| Pros | Cons |
|---|---|
| Reads as a professional BOM tree: rows, depth guides, meta pills, badges, toolbar | Bigger diff (fragment + JS + SCSS) |
| Toolbar (search/expand/collapse) is the standard "pro tree" toolkit | Search/expand-all only ever see *loaded* nodes (lazy tree) — acceptable, documented |
| Cached collapse + loading spinner fix two current rough edges | Selected-row color changes from orange underline to blue row tint (aesthetic decision, reversible) |
| Keeps the architecture (providers, lazy `content/bom/…` fetches, Alpine v3) | |
| All new classes added to `07-plugin-plm.scss`; no other PLM view is affected | |

**Decision:** Option B (per user request "really professional and beautiful
looking bill-of-material tree"; Option A left as the minimal fallback).
Chosen 2026-12-09, **implemented 2026-12-09** (plugin commits `8d272b9` +
`5749cdc`; wiki CSS rebuild `10a3eaf` + `2f8b0bd`) — see 16.5.

### 16.3 Implementation plan (Option B)

| # | File | Change |
|---|---|---|
| 1 | `res/html/bommain.html` | Replace the bare `.bom-tree` column with a `.bom-tree-card`: toolbar header (title, variant subtitle, search input, 3 toolbar buttons) + `.bom-tree` scroll area containing the root node provider + `.bom-tree-foot` (part count). Detail pane markup untouched. |
| 2 | `res/html/bomnode.html` | New row structure: `.node-row` grid (`.node-toggle` chevron / `.node-type` glyph / `.node-label` (description + `.node-ipn`) / `.node-meta` (`.qty-pill` + `.node-designators`)); `.subnode-list` children; `.node-loading` spinner; `.node-empty` note. Visibility rule `x-show="control.searching ? searchVisible : open"`. Selected class stays `node-selected`. Root gets the `node-root` class + TOP badge. |
| 3 | `res/js/plm/BomNode.js` | Add `childLoading`, `searchVisible`, `isRoot`, `depth`; collapse keeps `subnodes` (cache); `acquireSubNodes()` guards a `null` response (empty list, no throw); new `matchSearch(q)` (self/descendant, case-insensitive on description + `part_ipn`), `applySearch(q)` (expand ancestors of matches, mark `searchVisible`), `clearSearch()`, `toggleAll(open)`, `countNodes()`. |
| 4 | `res/js/plm/BomControl.js` | Constructor: `searchQuery = ''`, `searching = false`. New methods `setSearch()` (debounce-less, runs `partNode.applySearch` / `clearSearch`), `expandAll()`, `collapseAll()`, `toggleAll()`, `partCount()` (root → `countNodes() - 1` + root = total, rendered by the footer). `init()` sets `partNode.isRoot = true`, `depth = 0` and propagates `depth` to children in `assign()` (via `BomNode`). `setNodeDetails()` unchanged. |
| 5 | `scss/userall/07-plugin-plm.scss` | New `.bom-tree-card` block (toolbar, search box, toolbar buttons, footer) and full re-style of `.bom-tree` rows (grid rows, hover, selection, connectors, pills, badges, spinner, empty note, internal scroll). Old `.name/.anchor/.icons/.spacer` rules removed (they no longer exist in the fragment). Colors from `_colors.scss` only. |
| 6 | wiki `conf/userall.css` | Rebuilt with `synthhead-tools/web/scss-compile.py` (never edited by hand). |

Constraints honored: no backend / schema / migration change; no new JS file or
provider; FA 4.5.0 icon set only; `bomnode.html` fragment still loaded once
via `pages/bomnode`; recursion depth handled by the existing per-node
`x-data` providers; `node-selected` scoping rule (`.node-selected > .node-row …`)
replaces the old `.name .anchor` scoping (same subtree-nesting reason).

Rollback: the change is self-contained in 5 files + the generated CSS; a
revert of both commits restores the old tree exactly (no data/schema impact).

### 16.4 Verification

- `node --check` on `BomNode.js`, `BomControl.js`; fragment diff reviewed.
- Manual (BOM page of a populated variant): rows render with chevron /
  glyph / name / IPN / qty pill / designators; expand shows the spinner
  briefly then the children with connector lines; collapse caches (re-expand
  instant, no network); selection highlights the row (not the whole subtree);
  detail pane still swaps smoothly on node click; Expand all / Collapse all
  work; searching "R1" (description or IPN substring) filters + auto-expands,
  matches are marked, clearing restores the previous expand state; empty
  composite shows the "no children" note; part-count footer matches the
  rendered rows; long BOM scrolls inside the card, detail pane stays put.
- Other PLM views (admin, masterdata, parts, revision) unaffected — the
  SCSS rules are scoped under `.plm-bom`.

### 16.5 Implementation status

**Implemented 2026-12-09** (plugin repo + wiki CSS rebuild). Fragment,
`BomNode.js`, `BomControl.js` and the `07-plugin-plm.scss` tree rules were
shipped together; `conf/userall.css` regenerated with
`synthhead-tools/web/scss-compile.py`.

Deviations from the plan above:

- **Grid columns:** the plan sketched "chevron | type glyph | name |
  right-aligned meta". The shipped row is `chevron | glyph | label | meta`
  where the **label** column is a flex line holding the **TOP badge (root
  only) + name + IPN**. Keeping the badge inside the label column (instead of
  a dedicated grid column) is what keeps the grid column-aligned across every
  row — a standalone badge column would collapse to `auto` on non-root rows
  and shift the name column. The badge uses `x-show` (not `x-if`) so the
  flex line stays structurally identical on all rows.
- **Empty composite:** `acquireSubNodes()` now stores `[]` (not `null`) when
  the API returns `null` for a composite, so the `.node-empty` "no children in
  this variant" note renders (the §16.3/5 guard). Previously it stored `null`
  and the note's `subnodes.length == 0` test could not fire.
- **`depth` is set but unused for rendering:** per the plan every node carries
  `depth` (root 0, +1 per level, propagated in `acquireSubNodes()`), but the
  shipped indentation is pure CSS nesting (each `.subnode-list` indents its
  own level), so no per-node depth padding is applied. The field is kept as a
  documented hook for depth-dependent styling, not dead state left by accident.
- **Search "dim" vs. hide:** while a search is active, a node whose *row* is
  rendered (because its parent is on the path to a match) but which neither
  matches nor contains a match is **dimmed** (`.node-search-dim`) rather than
  removed, so a match stays visible in its neighborhood. The hard-hiding the
  plan described is applied at the *subtree* level (`.subnode-list` is shown
  only when `searchVisible`), so non-matching *branches* do disappear. This is
  the natural consequence of controlling visibility per-`subnode-list` and
  reads better than isolating a bare match.
- **Misc:** dropped an unused `node-toggle-active` class binding from the
  fragment (no CSS rule referenced it); the `.node-selected` scoping moved from
  the old `.name .anchor` to `> .node-row` (same subtree-nesting reason the
  plan already noted).
- **Subtree visibility is `x-show`, not a `:class` toggle:** the first
  implementation bound `.subnode-visible` via `:class` and hid the list in
  CSS (`display: none` until that class was present). In the shipped fragment
  the lists stayed hidden (only the root row rendered, tree collapsed to a
  tiny height), so the visibility was moved back to the proven directive
  `x-show="control.searching ? searchVisible : open"` and the CSS no longer
  hides the list by default. (The `:class` binding that styles the selected
  node in Round 6 does work in this fragment, so the exact reason the
  `subnode-visible` toggle did not is not pinned down — the `x-show` fix
  makes the question moot.)

Verification (per §16.4): `node --check` clean on `BomNode.js` /
`BomControl.js`; all new rules scoped under `.plm-bom`; FA glyphs limited to
the shipped 4.5.0 set (`fa-sitemap`, `fa-search`, `fa-times`,
`fa-search-plus`, `fa-search-minus`, `fa-compress`, `fa-angle-down`,
`fa-file-o`, `fa-spinner`, `fa-leaf` — the assembly glyph is the
toolbar's `fa-sitemap`; `fa-folder` / `fa-cube` were replaced by
`fa-sitemap` / `fa-file-o` in Round 7b, §17). Manual browser pass on a
populated variant **confirmed by the user 2026-12-16 — Round 7 closed.**

---

## 17. Round 7b — BOM tree design tweaks + docs sync (noted 2026-12-10)

After the Round 7 implementation the user adjusted the shipped design in the working
tree (plugin repo: `bomnode.html` + this file; wiki repo: `07-plugin-plm.scss` +
rebuilt `conf/userall.css` — all uncommitted as of 2026-12-10). This section records
the tweaked design as the new spec, and plans the doc sync (§16 retro-edits +
`AGENTS.md` fixes in both repos).

### 17.1 Observed changes (verified 2026-12-10, working tree)

**Plugin repo (`lib/plugins/plm`):**

- `res/html/bomnode.html` — type glyphs `fa-folder` / `fa-cube` →
  **`fa-sitemap` (assembly) / `fa-file-o` (component)** (both exist in the shipped
  FA 4.5.0 — verified in `lib/styles/font-awesome/css/font-awesome.min.css`).
- `plm-enhancements-plan.md` — §16.5 wording refinement of the x-show fix
  (the user's own note; already reflected).

**Wiki repo:**

- `scss/userall/07-plugin-plm.scss` (+ regenerated `conf/userall.css`):
  - Tree card: `width: 60%` → **58%**, `margin: 0 2% 20px 0` (explicit 2% gutter);
    the `display: flex` / `flex-direction: column` / `max-height` block and the
    `.bom-tree` inner scroll are **gone** — the card grows with the tree and the
    page scrolls (SCSS comment updated accordingly).
  - Card chrome: `background-color: transparent` (was `$page_background_light`),
    border `1px solid rgba($logo_color_blue, 0.35)` (was medium gray), `box-shadow`
    **commented out** on both `.bom-tree-card` and `.bom-details`.
  - New `.plm-bom { margin-bottom: 15px; }` at the top level.
  - Row states: **hover and selection now use `$logo_color_orange`** (hover
    `rgba(…, 0.08)`, selection `rgba(…, 0.14)`); the selected name is
    **orange + underlined** (was: blue tint, bold, no underline). The selected
    row's **left accent bar stays blue** (`border-left-color: $logo_color_blue`)
    *— superseded after this observation: the approved Option B (17.3) unifies
    it to orange; see 17.6.*
  - `.node-type`: the assembly/component color split is gone — **all type
    glyphs blue** (`$logo_color_blue`), matching the new icon pair.
  - `.qty-pill`: now an **orange pill** (text + border `#ED830D`, background
    `rgba($logo_color_orange, 0.2)`, was neutral gray on light).
  - `.node-badge` (TOP pill): slightly larger (`2px 6px` padding, 11px font,
    right margin dropped). `.node-name`: `font-size: 0.9em`.
- No fragment/JS/PHP/backend change beyond the icon swap; no data/schema impact.

### 17.2 The tweaked design (new spec — supersedes the marked §16.2 bullets)

The Round 7 structure (card + toolbar + row grid + lazy cached data + search +
part-count footer) is unchanged; only the visual treatment changed:

- **Card:** transparent background, thin blue border (`rgba($logo_color_blue, 0.35)`),
  no shadow, 58% width with a 2% gutter to the 40% detail pane; **no internal
  scroll** — the tree grows and the page scrolls.
- **Type glyphs:** `fa-sitemap` (assembly) / `fa-file-o` (component), **both blue**.
- **Row states:** hover = orange tint + orange name; selection = orange tint
  (0.14) + orange underlined name + **orange left accent bar** (the user's
  working-tree edit kept the bar blue; the approved Option B unifies it —
  see 17.3).
- **Quantity pill:** orange outline/fill.
- Everything else in §16.2/§16.3 (toolbar, search dim/hide, expand/collapse
  caching, loading spinner, empty note, TOP badge, connectors, row grid) is
  unchanged.

### 17.3 Options (for the doc-sync work below)

#### Option A — "docs only: record the shipped tweak"

Update the documentation to match what is actually shipped (17.4 items 1–11).
No CSS change. The blue-accent-bar / orange-body selection row is documented as
shipped, with the consistency question noted for a future round.

| Pros | Cons |
|---|---|
| Smallest diff; the design is the user's call, the docs catch up | Mixed accent stays in the UI until someone decides on it |
| Plan + AGENTS.md become trustworthy again | |

#### Option B — "docs + unify the selection accent" ✔ **chosen 2026-12-10**

Option A **plus** a one-line SCSS change: selected row's `border-left-color`
→ `$logo_color_orange` (selection becomes fully orange), then CSS rebuild.

| Pros | Cons |
|---|---|
| Consistent selection language (all orange) | Extra CSS change beyond the documented tweak; touches generated CSS again |

### 17.4 Planned edits

**A. `plm-enhancements-plan.md` (this file):**

1. Status banner (top): add the Round 7 line (implemented 2026-12-09, plugin
   commits `8d272b9` / `5749cdc` / `d756b91`) + Round 7b recorded here 2026-12-10.
2. §16.2 Option B "Visual design": mark the superseded bullets with `→ §17`
   cross-refs — type glyphs (folder/cube → sitemap/file-o, both blue),
   hover/selection color (blue → orange tint + underline, accent bar orange),
   internal scroll (removed; the page scrolls), card chrome (light bg + shadow
   → transparent, blue border, no shadow).
3. §16.5 verification line: FA glyph list `fa-folder`, `fa-cube` →
   `fa-sitemap`, `fa-file-o`; keep "manual browser pass … to be confirmed by
   the user".
4. §17.6: fill in the implementation status.

**B. `lib/plugins/plm/AGENTS.md`:**

5. Complete the truncated §9.5 — the file currently ends mid-sentence at the
   "- Never expose" bullet (truncation predates the current session, present
   since at least commit `0130040`).
6. §3.8: add `partmanu` + `partsup` to the sub-service list (verified in
   `PlmMgrService::getSubService`; added in Round 5, plugin `beb558c`).
7. New §3.11 "BOM view — tree card (Round 7/7b)": `bommain.html` layout (58%
   tree card / 40% detail pane, page scroll, no inner scroll), recursive
   `bomnode.html` fragment served via `pages/bomnode`, the
   `x-show="control.searching ? searchVisible : open"` visibility rule, the FA
   4.5.0 glyphs in use (`fa-sitemap`, `fa-file-o`, `fa-angle-down`,
   `fa-spinner`, `fa-leaf`, `fa-search`, `fa-times`, `fa-search-plus`,
   `fa-search-minus`, `fa-compress`), and the design tokens (transparent card,
   blue border/glyphs/badge accents, orange hover/selection/qty-pill,
   **orange** selected-row accent bar — Option B supersedes the
   blue-bar wording here). Pointer to §16/§17 for the full history.
8. §4.2 + §4.4: replace the stale class table with the actual `res/js/plm`
   files (`PlmManager`, `Application`, `Parts`, `Products`, `Companies`,
   `Masterdata`, `Revision`, `BomControl`, `BomNode`, `ItemContainer`,
   `PageFragment`, `Api`, `init.js`) and drop the now-unneeded "out of date"
   caveat.

**C. `/AGENTS.md` (wiki root):**

9. Fix the agent detail links `./agents/…` → `.agents/…` (the directory is
   `.agents/`; it has been since the 2026-10-12 "freeze before cleanup" commit).
10. "Current focus": add the PLM living-plan pointer
    `lib/plugins/plm/.agents/plans/plm-enhancements-plan.md` (rounds 1–7b;
    path updated 2026-12-10 when the plan moved to `.agents/plans/`).
11. Bump "Last updated" to 2026-12-10.

### 17.5 Verification

- Option A: `git diff --stat` after execution shows **only** the files in 17.4
  (plan file, two AGENTS.md files) — no code, no SCSS, no CSS. Option B adds
  exactly one SCSS line + the regenerated `conf/userall.css`
  (`synthhead-tools/web/scss-compile.py`).
- Every updated doc statement cross-checked against the working-tree source
  (icon names in the FA css, colors in `scss/_colors.scss`, sub-service list in
  `PlmMgrService.php`, agent files under `.agents/`, class list in `res/js/plm`).

### 17.6 Implementation status

**In progress (as of 2026-12-10):**

- **Option B SCSS change: done in the working tree.** `.node-selected`'s
  `border-left-color` is now `$logo_color_orange` (selection fully orange) —
  applied after the §17.1 observation, so the working-tree SCSS already shows
  the unified accent while the generated CSS still had the blue bar at the
  time §17.1 was written (19:19 SCSS edit vs. 18:23 last CSS rebuild).
- **`conf/userall.css`: rebuilt** with `synthhead-tools/web/scss-compile.py`
  (2026-12-10) — the generated CSS now matches the SCSS, including
  `border-left-color: #ED830D` on the selected row (verified).
- **§17.4 item 1** (status banner), **2** (the §16.2 `→ §17` cross-refs)
  and **3** (FA glyph list) are done — see the banner at the top, the
  cross-reference notes under the affected §16.2 bullets, and the §16.5
  verification line.
- **§17.4 items 5–11: done** (plugin `AGENTS.md`: §9.5 completed, §3.8
  sub-service list gained `partmanu` + `partsup`, new §3.11 "BOM view —
  tree card", §4 tables refreshed to the actual `res/js/plm` file list;
  wiki root `AGENTS.md`: `.agents/` links fixed, living-plan pointer added,
  date bumped to 2026-12-10).
- **Plan relocated (2026-12-10):** this file moved from the plugin root to
  `.agents/plans/plm-enhancements-plan.md` (via `git mv`, history preserved),
  so future per-round plan files live in the same directory. All references
  updated: plugin `AGENTS.md` (header note + the section pointers), wiki root
  `AGENTS.md` ("Living plan" path), and the in-file `../scss/…` /
  `../conf/userall.css` paths, which were rewritten as wiki-root-relative
  descriptions (e.g. "the wiki-level `scss/userall/07-plugin-plm.scss`") so
  they no longer depend on the file's location.
- **Closed 2026-12-10:** all working-tree changes committed and pushed —
  plugin `d2ad792` (bomnode glyph swap) + `c1cd8d8` (docs + plan move; also
  carried the previously un-pushed Round 7 commits `8d272b9`/`5749cdc`/
  `d756b91` to remote), wiki `09d9e32` (Round 7b SCSS + regenerated CSS) +
  `58a2b0f` (AGENTS.md + submodule bump `d756b91` → `c1cd8d8`). **Round 7b
  closed.** Next: Round 8 (§18).

---

## 18. Round 8 — BOM tree toolbar: remove toggle, add refresh, fix expand-all (noted 2026-12-10)

> Status: **IMPLEMENTED (2026-12-10) — all three items done + tested** (see
> §18.8/§18.9). Expand-all fix: option **B1**, sequential per **C1**. Refresh:
> option **A1**, with a state-carrying refinement beyond the §18.4.3 sketch
> (see §18.9). Toggle removed. Approved verbally in two steps ("implement the
> expand-all fix first", then "remove the [+/-] button and replace it with a
> [refresh] button"). Front-end only, except the one optional backend note in
> §18.3. All facts verified against the working tree (plugin `c1cd8d8`).

### 18.1 Requirements

1. **Remove the Toggle button entirely** (`fa-compress`, `@click.prevent="toggleAll()"`).
2. **Add a Refresh button** that **reloads the subnodes that are already loaded**
   (refetch each composite node's children that has been fetched at least once),
   without collapsing the tree and without touching nodes the user has never opened.
3. **Fix Expand-all.** Today `expandAll()` → `partNode.toggleAll(true)` only flips
   the `open` flag on nodes whose `subnodes` are *already fetched*. Unloaded
   composites therefore just open an **empty slot** (the subnode list is there but
   `subnodes` is still `null`/never populated), because `acquireSubNodes()` runs only
   on the individual first-open (`BomNode.openClose()`). Expand-all must make the
   whole tree populated and open.

### 18.2 Ground truth (verified)

- Toolbar (`res/html/bommain.html` lines 26–44): three flat `.bom-tree-btn` anchors —
  `fa-search-plus` (Expand all), `fa-search-minus` (Collapse all), `fa-compress`
  (Toggle) — after the search box, inside `.bom-tree-actions`.
- `BomControl.js`: `expandAll()` (L99) / `collapseAll()` (L104, keeps root open) /
  `toggleAll()` (L113) / `partCount()` (L120). Toolbar state `searchQuery`,
  `searching` (L26–27).
- `BomNode.js`: `acquireSubNodes()` (L21) fetches `content/bom/<revisionId>?variantId=…`
  **only when `subnodes` is not yet present** is *not* the guard — the guard is the
  caller. `openClose()` (L79) calls `acquireSubNodes()` on first open, then sets
  `open=true`; collapse just sets `open=false` and **keeps** `subnodes` (cache).
  `toggleAll(open)` (L177) recursively flips `open` on this node + loaded descendants
  only. `subnodes === null` ⇔ "never fetched"; `[]` ⇔ fetched, empty (the
  null→`[]` guard at L51 distinguishes "no children" from "not loaded").
- The tree renders recursively from `partNode` via `bomnode.html`'s `subnode-list`
  (`x-for="sn in subnodes"`), gated by `x-show="control.searching ? searchVisible : open"`.
- **FA 4.5.0 glyphs available for the new button** (verified against the shipped css):
  `fa-refresh` **and** `fa-spinner`/`fa-rotate-right` exist; `fa-redo` does **not**.
  Use **`fa-refresh`** (matches the "reload" meaning; consistent with the existing
  `fa-search-plus`/`fa-search-minus` flat-button style).
- Data model behind the tree: `plm_part_item` (`parent_version_id`,
  `child_version_id`, `quantity`, `designators`) + `plm_part_item_variant`
  (variant filter) — one `content/bom/<id>` call per composite node returns that
  node's direct children only (no recursion server-side).

### 18.3 Options (decision required — ≥2 per area)

#### A. Refresh semantics

| | **A1 — Refetch only already-loaded composites (recommended)** | **A2 — Full tree reload** (re-run `partNode.load()` from the variant root, discarding all state) |
|---|---|---|
| What | Walk the node tree; for every node with `subnodes !== null` (i.e. fetched before) call `acquireSubNodes()` again and replace its cached children. Never-touched nodes stay untouched. | Forget `partNode`, rebuild from scratch as `init()` does. |
| Pros | Exactly the requested behavior ("reload subnodes that are already loaded"); preserves the user's open/close state and selection; cheap (one request per previously-opened node); no flicker on the whole card. | Trivially correct; guarantees a fully consistent tree if the data diverged a lot. |
| Cons | Never-opened composites keep their stale/empty state — but that is what "already loaded" means, so this is a non-issue for the stated requirement. | **Collapses the whole tree to root**, drops the current selection and any in-flight detail fetch; far heavier than asked; poor UX for a toolbar "refresh". |
| Re-entrancy | Each node sets `childLoading` during its fetch; a concurrent Refresh should be **no-op while a refresh is in flight** (guard flag on `BomControl`). | Same guard applies to avoid a mid-load rebuild. |

**Recommendation: A1.** It is the literal requirement and the least disruptive.
`A1` keeps `acquireSubNodes()` as the single fetch path (no new API route), and
"already loaded" maps cleanly to the existing `subnodes !== null` invariant.

#### B. Expand-all fix strategy

| | **B1 — Client-side: fetch-all-then-open, bottom-up (recommended)** | **B2 — New backend route that returns the full subtree in one call** |
|---|---|---|
| What | `expandAll()` becomes `await partNode.expandAll()`: recursively, for each composite with `subnodes === null` call `acquireSubNodes()`, recurse into children (which are now real nodes), then set every node `open=true`. Sequential or bounded-concurrency fetches. | Add `content/bom/tree/<revisionId>?variantId=…` (or `content/bom/<id>?full=1`) that server-side walks `plm_part_item` and returns a nested structure; the client assigns the whole tree at once. |
| Pros | No backend change; reuses the exact per-node payload the UI already renders; incremental — deep trees can still fetch node-by-node; trivially respects the variant filter (same call as today). | One request instead of N; fastest for very deep/wide trees. |
| Cons | N HTTP round-trips (N = number of composites). For typical PCB BOMs (dozens–low hundreds of parts, shallow depth) this is fine; the UI already shows per-node spinners so progress is visible. Bounded concurrency (e.g. 4 in flight) keeps it snappy without flooding the single SQLite writer. | New route + new service method + a second node-payload shape to maintain; the per-node lazy model (§3.11 data flow) is the established pattern — a bulk endpoint is a *new* convention (§7: "do not create new API conventions when an established pattern already exists"). Also must replicate the `variantId`/null-filter logic of `buildBOMNodeData` at every recursion level. |
| Risk | Worst-case latency on a pathological tree; mitigated by concurrency cap + it runs once per click. | Scope creep; touches `PlmMgrBOM` + `WebObjectsFactory` + a new `AbstractApi` case + `init.php` — the largest blast radius of anything in this round. |

**Recommendation: B1.** It fixes the bug with the smallest, pattern-consistent
change and stays inside the existing lazy architecture. B2 is noted for the future
only if profiling ever shows the tree is too deep for per-node fetches.

#### C. Concurrency shape of the expand-all fetch loop (sub-option of B1)

| | **C1 — Sequential (recommended)** | **C2 — Bounded concurrency (4 in flight)** |
|---|---|---|
| Pros | Dead simple; SQLite is single-writer anyway so no write contention to exploit; deterministic ordering matches the visual top-down reveal. | ~2–4× faster on wide trees. |
| Cons | A 20-composite tree at ~50 ms/req ≈ 1 s — acceptable for a toolbar action. | Adds a small concurrency helper; responses can arrive out of order (must assign by node identity, not by arrival — `BomNode` instances are already identity-stable, so this is safe but needs care). |

**Recommendation: C1** unless measurement says otherwise; C2 is a drop-in
optimization if a future tree is large.

### 18.4 Planned edits (front-end only, for B1/A1/C1)

1. **`res/html/bommain.html`** — replace the Toggle anchor (lines 41–43) with a
   Refresh anchor:
   ```html
   <a class="bom-tree-btn" href="#" @click.prevent="refreshAll()"
      :title="refreshing ? 'Refreshing…' : 'Reload loaded branches'">
       <i class="fa" :class="refreshing ? 'fa-spinner fa-spin' : 'fa-refresh'"></i>
   </a>
   ```
   (Expand/Collapse stay as-is; the button row keeps the existing flat style.)
2. **`res/js/plm/BomControl.js`**:
   - Add `this.refreshing = false;` to the constructor state block.
   - **`refreshAll()`** (A1): guard `if (this.refreshing || !this.partNode) return;`
     set `refreshing=true`; `await this.partNode.refreshLoaded();` then
     `refreshing=false` in a `finally`. (Reuses the existing `BomNode` fetch path.)
   - **Replace `expandAll()`** with an async version delegating to
     `partNode.expandAll()` (B1). `collapseAll()` and the removal of `toggleAll()`
     happen here too (see §18.5).
3. **`res/js/plm/BomNode.js`**:
   - **`async expandAll()`** (B1): `if (this.isComposite && this.subnodes == null)
     await this.acquireSubNodes();` then `this.open = true;` then recurse into
     `this.subnodes` (each `await n.expandAll()`). Leaves just set `open=true`
     (no-op visually, harmless). This is the fix: it **fetches** before opening,
     bottom-up so a parent's children exist when it recurses.
   - **`async refreshLoaded()`** (A1): `if (this.isComposite && this.subnodes !=
     null) await this.acquireSubNodes();` then recurse into `this.subnodes`
     (`await n.refreshLoaded()`). Nodes with `subnodes === null` are skipped
     ("never loaded" — left alone per the requirement).
   - `toggleAll(open)` is **kept** (still used by `collapseAll()`) — only the
     *toolbar Toggle button* and its controller method go away, not the recursive
     helper. (Clarification so implementers don't over-delete.)
4. **`res/js/plm/BomControl.js`** — remove the `toggleAll()` controller method
   (L113–117) and its call site (the removed anchor). Keep `BomNode.toggleAll`.

### 18.5 Implementation checklist (execute only after approval)

- [x] **Expand-all fix (done 2026-12-10, approved):** `BomNode.js`: add async
      `expandAll()` (§18.4.3) — implemented exactly as specified, plus an
      `expandBusy` re-entrancy guard on the controller; `BomControl.js`:
      `expandAll()` is now async and delegates to `partNode.expandAll()`;
      `bommain.html`: the Expand-all button shows a spinner while the fetch
      loop runs. Verified with `.agents/plans/expandtest/test-expandall.js`
      (runs the real `BomNode.js` against stubbed `Api`/`PageFragment`).
- [x] `bommain.html`: swap Toggle → Refresh anchor (exact snippet §18.4.1) — done.
- [x] `BomControl.js`: add `refreshing` state; add `refreshAll()`; remove
      `toggleAll()` method — done (guard order `partNode == null || refreshing`,
      `finally` block per §18.4.2).
- [x] `BomNode.js`: add `refreshLoaded()` (§18.4.3) — done, **with a
      refinement** (state snapshot carried across the node rebuild; §18.9).
- [x] No SCSS change required (the Refresh button reuses `.bom-tree-btn` +
      `fa-refresh`); CSS not rebuilt (no SCSS touched).
- [x] Docs: plugin `AGENTS.md` §3.11 updated (toolbar is now Expand / Collapse /
      Refresh; Toggle gone; expand-all fetches; refresh preserves state). §18
      marked implemented + closed here.

### 18.6 Verification

- **Expand-all on an unopened tree:** with only the root loaded, click Expand all →
  every composite fetches (spinners visible per node), the tree fully populates,
  all nodes open, and `partCount()` reflects the real total (previously it read
  the pre-fetch count).
- **Expand-all idempotent:** a second click performs no new fetches (all
  `subnodes` already non-null) and leaves the tree open.
- **Refresh:** open one composite, change a quantity/designator for a child in the
  DB (or re-point a part item), click Refresh → that branch's children update in
  place; a *different*, never-opened composite is unchanged; open/close state of
  other branches is preserved; the current selection is preserved (no flicker of
  the detail pane).
- **Refresh no-op guard:** clicking Refresh twice fast issues one logical refresh
  (second click ignored while `refreshing` is true).
- **Collapse-all still works** (root stays open, others close) and the removed
  Toggle button is gone from the DOM (grep `fa-compress` / `toggleAll` in
  `bommain.html` → zero hits).
- **Search interplay:** after expand-all, run a search (snapshots open state),
  clear it — the tree restores to the fully-open state (search-state save/restore
  path, §16.5, still consistent with the new `open` values).
- Manual regression: detail pane, selection styling, TOP badge, quantity pills,
  "No children in this variant" notes all unchanged.

### 18.7 Risks

| Risk | Mitigation |
|---|---|
| Deep tree → many sequential requests on expand-all (B1/C1) | per-node spinner already communicates progress; C2 is the documented drop-in if a tree is ever large; no backend change needed to adopt C2. |
| Refresh replaces a node's `subnodes` while the user has one expanded → Alpine re-renders that branch | `acquireSubNodes()` already builds fresh `BomNode` children; identity-stable re-assignment keeps DOM churn local to the refreshed branch. Selection id is a revision id (stable across refetch), so `selectedNodeId` survives. |
| Over-deletion of `toggleAll` | §18.4.3/§18.5 explicitly keep `BomNode.toggleAll` (used by `collapseAll`) and remove only the controller method + button. |
| `fa-refresh` availability | verified present in the shipped FA 4.5.0 css (§18.2); `fa-redo`/`fa-redo-alt` are not. |


### 18.8 Expand-all fix — implementation status (done 2026-12-10)

Option **B1** (client-side fetch-then-open, bottom-up) with **C1** (sequential)
was approved and implemented:

- `res/js/plm/BomNode.js` — new `async expandAll()`: fetches this node's
  children when `subnodes == null`, sets `open = true`, recurses into the
  (now present) subnodes. `toggleAll(open)` is **kept** for `collapseAll()`.
- `res/js/plm/BomControl.js` — `expandAll()` is now async, guarded by a new
  `expandBusy` flag (double-click no-op), delegates to `partNode.expandAll()`.
- `res/html/bommain.html` — Expand-all button shows `fa-spinner fa-spin` +
  "Expanding…" title while the fetch loop runs (`expandBusy`).
- **Deliberate deviation from §18.4.3 draft:** the implemented `expandAll()`
  does *not* call `saveSearchState()`. Snapshotting the *pre*-expand state
  would let a later search-clear restore the pre-expand (partially closed)
  tree — the snapshot only has meaning when taken by `setSearch()` itself,
  which already snapshots on every search start (post-expand state is then
  what gets restored). Verified by test scenario 4.
- **Test:** `.agents/plans/expandtest/test-expandall.js` — runs the *real*
  `BomNode.js` (stubbed `Api`/`PageFragment`, tree root→composite→leaf):
  - expand-all on the real app state (root auto-loaded by `assign()`, deeper
    composite closed + unloaded) fetches exactly the one unloaded composite,
    opens the whole tree, `countNodes()` = full total;
  - a second click fetches nothing (idempotent);
  - leaves are never fetched (`subnodes` stays `null`);
  - reproduces the old bug: `toggleAll(true)` leaves the unloaded composite
    open-but-empty;
  - search interplay: expand during an active search → clear keeps the tree
    open; a later new search snapshots the post-expand state and restores it.
  - `node .agents/plans/expandtest/test-expandall.js` → **ALL PASS**.

Refresh + Toggle removal: see §18.9 (done 2026-12-10).

### 18.9 Refresh + Toggle removal — implementation status (done 2026-12-10)

Option **A1** was approved and implemented:

- `res/html/bommain.html` — Toggle anchor (`fa-compress`) replaced by the
  Refresh anchor exactly per §18.4.1 (`fa-refresh`, `fa-spinner fa-spin` while
  `refreshing`, title "Refreshing…" / "Reload loaded branches").
- `res/js/plm/BomControl.js` — `refreshing` state in the constructor; new
  `async refreshAll()` (guard `partNode == null || refreshing`, `try/finally`
  around `partNode.refreshLoaded()`); the `toggleAll()` controller method is
  **removed**. `BomNode.toggleAll(open)` is **kept** (still used by
  `collapseAll()`), per §18.4.4.
- `res/js/plm/BomNode.js` — new `refreshLoaded(snapshot)` + helper
  `_snapshot()`.

**Deliberate deviation from the §18.4.3 sketch:** the sketch said "refetch
when `subnodes != null`, then recurse into `this.subnodes`". As written that
is wrong in two ways, both caught by tests (scenarios 5/6):

1. `acquireSubNodes()` rebuilds the child nodes as **fresh** `BomNode`
   objects (`open=false`, `subnodes=null`). A plain "recurse into the new
   subnodes" therefore (a) loses the user's open/close arrangement — refresh
   would collapse the tree — and (b) stops recursing one level down, because
   the fresh children all look "never loaded", so already-loaded
   grandchildren are never refetched.
2. A per-level open-flag map (refetch parent → map children by id → recurse)
   still fails (b): at a parent's refetch time its fresh children have no
   children of their own, so the grandchild state is simply unknown there.

The implementation instead takes a **deep snapshot** of the whole loaded
subtree (`_snapshot()`: `{open, loaded, children: {id: snapshot}}`) *before*
the root refetch and passes each child's snapshot down while refetching: a
child is refetched only if its snapshot says `loaded` (and it is a
composite), and its `open` flag is restored on the fresh object. Never-loaded
nodes (`subnodes == null` at snapshot time) are left exactly as before.
Known limitation (documented in the method): a part appearing twice in the
same BOM is keyed by revision id, so the second occurrence inherits the last
one's open/loaded state.

**Tests** (same file, `.agents/plans/expandtest/test-expandall.js`):
- scenario 5 (2-level): refresh refetches exactly the loaded composites
  (1+2), never the closed unloaded composite n5, open flags preserved across
  the rebuild, stable across repeated refreshes, and a branch opened *after*
  a refresh survives the next refresh;
- scenario 6 (3-level): refresh refetches 1+2+5 — the naive §18.4.3 sketch
  refetched only 1+2 (verified failing before the fix); n5's open flag is
  carried two levels down and its grandchild is rebuilt.

**Test-harness note:** the stub `Api` class must not be named `Api` at the
module top level — the `eval()`'d `BomNode.js` resolves bare identifiers
through the module scope chain, so a module-level `Api` shadows `global.Api`
and silently feeds stale payloads to later scenarios (this masked the deep
refresh bug during development). Renamed to `Api1`/`Api2`/`Api3` with a
comment explaining why.

**§18 is now fully implemented** (expand-all §18.8, refresh §18.9). Remaining
before closing Round 8: commit + push.

## 19. Round 9 — Server-side BOM part count + any-match variant filter (noted 2026-12-11)

> Status: **IMPLEMENTED (2026-12-11) — user approved Option A; all edits done + verified**
> (harness running the *real* `PartItemRef::countBOM` + `PlmMgrBOM::getData`
> against the live DB: 23 / 23, unfiltered 28, unknown variant → 0, children
> route unchanged). One bug found + fixed during verification: when the CTE
> string was split into the three `$q` parts in `PartItemRef::countBOM`, the
> closing `)` of the CTE body was dropped (the 19.4 sketch is balanced; the
> first implementation was not — `near "SELECT": syntax error` until the extra
> `)` was added). Two independent-but-linked changes:
> (1) replace the drifting client-side "N parts in tree" counter with a
> server-side SQL count of the full variant BOM, re-fetched on init + Refresh;
> (2) change the per-node variant filter from "all variant rows must match"
> to "at least one variant row matches" (user requirement, 2026-12-11). Both
> share the same variant semantics, so they land as one round. All SQL below
> was **tested against the live DB** (`data/meta/plmdb.sqlite3`) via scratch
> PDO scripts before this section was written.

### 19.1 Requirements

1. **Remove all client-side node counting.** `BomNode.countNodes()` and the
   client-walk behind `BomControl.partCount()` go away.
2. **Server-side SQL count** of the full BOM for the variant, so the footer
   shows the complete number even when most of the tree is collapsed.
3. **Refresh button updates the counter** (in addition to page load / init).
4. **Variant filter fix (new, user requirement):** a BOM item row that has
   *multiple* variant assignments is shown if *at least one* assignment
   matches the selected variant. Today it is dropped unless *every*
   assignment matches. Applies to both the tree child-fetch and the new
   SQL count (user decision: "Fix both"), so counter and visible tree can
   never diverge.

### 19.2 Verified current state (facts that shape the design)

- **Root cause of the drift:** `BomControl.partCount()`
  (`res/js/plm/BomControl.js:142`) → `BomNode.countNodes()`
  (`res/js/plm/BomNode.js:92`) only walks `subnodes != null` (loaded)
  branches. Collapsing caches children; `acquireSubNodes()`/
  `refreshLoaded()` rebuild fresh node objects — so the rendered number
  depends on which composites the user ever opened, not on the BOM.
- **Footer markup:** `res/html/bommain.html:52`
  `x-text="`${partCount()} parts in tree`"` inside the `plmCreateBom` x-data.
  `partCount` is the *only* client call site (`countNodes` has no other
  references — grep-verified).
- **Client data available:** `BomControl.init()` already resolves
  `this.variant` via `content/variants?variantName=…` → single object with
  `id` (variant PK), `revisionId` (top revision), `name`.
- **Variant filter today** (`src/service/WebObjectsFactory.php:89-97`):
  for each variant row of the item, `if ($variantId !== null && $var->pk !==
  $variantId) return null;` — i.e. **any** non-matching row kills the node
  (all-match semantics). `PlmMgrBOM::getChildren()` (L61-62) skips `null`
  nodes. The no-variant-rows case is correctly kept.
- **DAO already has the right primitive (unused):** `PartItemRef::
  appliesToVariant()` (`src/persist/PartItemRef.php:161`) counts rows
  `part_item_id = :pk AND variant_id = :variant` — i.e. any-match. Defined,
  never called (grep-verified).
- **Routing:** `GET content/bom` → `ContentApi::handleRead` →
  `PlmMgrService::getData('bom', params)` → `PlmMgrBOM::getData`. Dispatch is
  param-driven: `id` (path) → children; `parentId` → assignable revisions;
  neither → `getAll()`. Query params arrive as strings; `PlmMgrBOM::
  getChildren(int, ?int)` already relies on coercive-mode int conversion of
  `variantId`.
- **Recursive CTEs work** (used by `PartItemRef::getAncestors`, L251).
  **Caveat found:** its cycle guard `path NOT LIKE '%' || id || '%'` is a
  *substring* guard and mis-prunes when one id is a substring of another
  (e.g. 3 vs 30). On the live data it undercounts (20/21 vs 23). The new
  count query therefore uses a **delimited, token-exact** guard
  (`',' || id || ','`), and we deliberately do **not** touch
  `getAncestors` (out of scope — no observed misbehavior in its usage).
- **Live-DB test results** (root revision 30, variants 1 and 2):
  - unfiltered full tree: **28** occurrences;
  - any-match variant filter, delimited guard: **23** (v1) / **23** (v2);
  - all-match (current) semantics, delimited guard: also 23/23 on today's
    data (every variant-assigned item row has exactly one assignment) →
    the filter fix changes *no* currently visible tree, it only makes
    multi-variant rows behave as specified;
  - distinct revisions for v1: 18 (not used — user chose occurrence count);
  - synthetic tests: two item rows with the same parent+child count as 2
    (occurrence semantics ✓); a 2-cycle terminates (path guard ✓); a child
    whose id is a substring of another's (1 → 10) is **not** wrongly pruned
    (delimited guard ✓).

### 19.3 Count endpoint — options

The query itself is the same in both options (19.4). The options differ
only in *where it is exposed*.

**Option A — extend the existing `bom` sub-service (recommended).**
`GET content/bom?variantId=<variantPk>` (no path id) returns
`{"count": <int>}`. `PlmMgrBOM::getData()` gains one dispatch branch: no
`id`, no `parentId`, but `variantId` present → `countBOM($db, $variantId)`,
which resolves the variant's top revision (`Variant::byPk` → `revisionId`)
and runs the CTE. The client calls
`new Api('content/bom').all({variantId: …})` — same Api base the tree
already uses.

- Pros: minimal diff (no new class, no `PlmMgrService` case, no `init.php`
  line); one BOM-related service owns all BOM reads; client-side zero new
  route strings.
- Cons: `content/bom` gains a third meaning (no params = `getAll`,
  variantId-only = count) — dispatch stays param-driven like today, but
  the route semantics are slightly magic.

**Option B — dedicated `bomcount` sub-service.** New
`src/service/PlmMgrBOMCount.php`, `case 'bomcount'` in `PlmMgrService`,
`require_once` in `init.php`; route `GET content/bomcount/<variantPk>`
(path id → variant PK).

- Pros: self-documenting route, no overload of `bom`.
- Cons: three more registration points for a single read-only query
  (the standard extension pattern of §3.8, but heavier than needed);
  two classes both touching `plm_part_item`/variant logic.

### 19.4 Design (Option A unless user prefers B)

**A. Variant filter fix — `WebObjectsFactory::buildBOMNodeData()` (L84-97)**

Replace the "return null on first non-matching row" loop with:
```php
$variants = $itemRef->fetchVariants($db);   // ?Variant[], null when none
$variantIDs = [];
$match = false;
foreach ($variants ?? [] as $var) {
    $variantIDs[] = $var->pk;
    if ((int)$var->pk === $variantId) $match = true;
}
if ($variantId !== null && count($variantIDs) > 0 && !$match) {
    return null; // assigned to other variant(s) only
}
```
No-assignment rows stay visible; the `variantIDs` payload for the detail
pane is unchanged. (`appliesToVariant()` already had these any-match
semantics; we compute from the already-fetched rows instead of issuing its
extra query per node.)

**B. Count query — new `PartItemRef::countBOM(PlmDB $db, int $rootRevisionId, ?int $variantId)`**
(persistence layer, next to `getAncestors`; SQL as tested in 19.2):
```sql
WITH RECURSIVE bom(node_id, rev_id, path) AS (
    SELECT :root, :root, ',' || :root || ','
    UNION
    SELECT i.id, i.child_version_id, b.path || i.child_version_id || ','
    FROM bom b
    JOIN plm_part_item i ON i.parent_version_id = b.rev_id
    WHERE b.path NOT LIKE '%,' || i.child_version_id || ','
      AND (
          NOT EXISTS (SELECT 1 FROM plm_part_item_variant v WHERE v.part_item_id = i.id)
          OR EXISTS (SELECT 1 FROM plm_part_item_variant v
                     WHERE v.part_item_id = i.id AND v.variant_id = :variant)
      )
)
SELECT count(*) FROM bom;
```
`node_id` carries the `plm_part_item` row id so a part used twice (two
rows, same child revision) counts twice — occurrence semantics (user
choice). The root row is included, matching "N parts in tree". Same
any-match filter as A, so the count and the rendered tree agree by
construction. `?int $variantId`: when null (should not happen from the
BOM view), the variant clauses reduce to the unfiltered count.

**C. Service dispatch — `PlmMgrBOM::getData()`**

```php
$variantId = $params['variantId'] ?? null;
if ($pid !== null)            return $this->getChildren($db, $pid, $variantId);
elseif ($key !== null)         return $this->getAssignableRevisions($db, $key);
elseif ($variantId !== null)   return $this->countBOM($db, (int)$variantId);
else                           return $this->getAll($db);
```
`countBOM()`: `Variant::byPk($db, $variantId)` → null → return
`['count' => 0]`; else `['count' => PartItemRef::countBOM($db,
$v->revisionId, $variantId)]`. Returns an associative array (JSON
`{"count": N}`) — `ContentApi` json-encodes whatever `getData` returns,
so no API-layer change is needed.

**D. Front-end — `BomControl.js`**

- New property `this.partCountValue = 0` (kept server value) and method
  `async fetchPartCount()`: `new Api('content/bom').all({variantId:
  this.getVariantId()})` → stores `res.count ?? 0`.
- `partCount()` (L142) becomes a pure getter returning
  `this.partCountValue` — the footer markup (`partCount()`) needs **no
  change**.
- `init()`: `await this.fetchPartCount()` after `this.variant` is resolved
  (variant may be null → guard, count stays 0).
- `refreshAll()`: `await this.fetchPartCount()` after `refreshLoaded()`.
  (User decision: re-fetch on **init + Refresh only** — the value is the
  full-BOM count, so it never changes with open/close state anyway.)
- `BomNode.countNodes()` **removed** (L88-100, its only caller is
  `partCount()`).

### 19.5 Files touched

| File | Change |
|---|---|
| `src/service/WebObjectsFactory.php` | any-match variant filter (A) |
| `src/persist/PartItemRef.php` | new `countBOM()` (B) |
| `src/service/PlmMgrBOM.php` | dispatch branch + `countBOM()` (C) |
| `res/js/plm/BomControl.js` | `fetchPartCount()`, getter, init + refresh wiring (D) |
| `res/js/plm/BomNode.js` | remove `countNodes()` |
| `AGENTS.md` §3.11 | update the "BomControl holds … partCount" line (server-side count, init+refresh) |
| this plan file | status + implementation notes on approval |

No new JS file, no SCSS, no schema change, no `script.js`/`init.php` change
(Option A).

### 19.6 Security (AGENTS.md §9)

- Read-only endpoint, **no new authorization surface**: it rides on the
  existing `content/bom` route, which — like all `content/*` reads — is
  served without an explicit `requireRole` call (only `documents`/`logo`
  API classes enforce roles today). Same exposure as the tree fetch itself.
- Input: `variantId` cast to `int` before use; variant PK validated via
  `Variant::byPk` (unknown → count 0, no error). No new query params
  surface beyond `variantId`, which `content/bom` already accepts.
- No user data in the SQL; fully parameterized (`:root`, `:variant`).
- CTE termination: delimited path guard (tested with a 2-cycle); SQLite's
  recursion cap (1000 steps) is a backstop.

### 19.7 Verification checklist

1. `php -l` on the three touched PHP files.
2. Scratch-PDO script (already written & passing during design) re-run
   against the live DB: expect **23** for both variants.
3. Live: open the BOM view (`MC1210F-CLASSIC`) → footer reads
   "23 parts in tree" **with the tree fully collapsed**.
4. Expand/collapse arbitrary nodes → footer number does not change.
5. Press **Refresh** → footer re-fetches (network tab: one
   `content/bom?variantId=1` request) and stays at 23.
6. Detail pane variant-assignment line (variantIDs → names) unchanged.
7. `getAssignableRevisions` (Revision view, "Children" tab) unaffected —
   it calls `buildBOMNodeData` without `variantId` (filter inactive).
8. `grep -rn countNodes lib/plugins/plm/res` → no matches.

### 19.8 Open notes

- **RESOLVED 2026-12-16** — `PartItemRef::getAncestors()` now matches the
  child id as a WHOLE element of the delimited path (`NOT LIKE '%,' || id
  || ',' || '%'`), the same guard as `countBOM()`. Verified A/B with a
  scratch harness (real method, only the `PlmDB`/PDO boundary stubbed) on
  synthetic DBs + a live-DB copy:
  - **substring-id collision** (chain 7→30→3→9): the old substring guard
    returned `[30,3]` — the `3` inside the path element `30` matched
    `%3%`, silently dropping ancestor 9; the element-wise guard returns
    the full `[30,3,9]`.
  - **3-cycle** (1→2→3→1): both guards terminate with the identical result
    `[2,3,1]` (self-inclusive: the guard stops the recursion one edge
    before the start node re-enters the path); no depth cap needed.
  - **14-level chain**: the old `depth < 10` cap truncated the list to
    11 ancestors; the guard-alone version returns all 13.
  - **live-DB copy**: old and new identical for every sampled child — no
    regression.
  **Root-cause correction (2026-12-16):** the note above described the
  defect as a substring undercount — true, but verifying the fix revealed
  a second, more serious defect in the *delimited* guard as first written
  for `countBOM()` in Round 9 (commit `6442454`): `NOT LIKE '%,' || id ||
  ','` builds the pattern `%,id,` **without the trailing `%`** —
  end-anchored, so it almost never fires and the recursion does NOT
  terminate on cyclic data. `countBOM()` has no depth cap, so a cyclic BOM
  would hang the `partCount` fetch; latent because the live data is
  acyclic (and the Round 9 §19.7 verification only exercised acyclic
  counts). The working guard form is `NOT LIKE '%,' || id || ',' || '%'`;
  the trailing wildcard is documented in both docblocks so it is not
  "simplified" away. The former `depth < 10` cap in `getAncestors()` was
  removed with the fix (it silently truncated ancestor lists deeper than
  10 levels).
- Occurrence vs. distinct count (23 vs 18 on live data): user chose
  **occurrences**. If "unique parts" ever gets requested, the same CTE
  with `count(DISTINCT rev_id)` is a one-word change.

### 19.9 Implementation notes (2026-12-11)

- **Checklist items 1, 2, 8 done** in this session: `php -l` clean on all
  three PHP files, `node --check` clean on both JS files, and the real
  `PartItemRef::countBOM` + `PlmMgrBOM::getData` executed against the live
  DB via a scratch harness (only the `PlmDB`/PDO boundary stubbed; the
  persistence + service classes are the real files): v1 = 23, v2 = 23,
  unfiltered = 28, unknown variant 999 → `{"count":0}`, and the existing
  children route (`id=30&variantId=1`) still returns its 6 children.
  Items 3–7 are the browser-side checks (footer shows 23 collapsed, stable
  across expand/collapse, one `content/bom?variantId=…` request on
  Refresh) — **confirmed by the user 2026-12-16 in the running wiki;
  checklist complete, Round 9 closed.**
- **Bug found during verification:** the first implementation of
  `PartItemRef::countBOM` dropped the closing `)` of the CTE body when the
  §19.4 query was split into the three `$q` string parts — every call
  failed with `near "SELECT": syntax error`. The scratch design script had
  the balanced query, so this slipped past the pre-implementation tests;
  the harness running the *real method* caught it. Fixed: the final `$q .=`
  now closes the filter group **and** the CTE before the `SELECT count(*)`.

## 20. Round 10 — BOM: Refresh breaks Expand/Collapse-all (noted 2026-12-11, IMPLEMENTED 2026-12-11)

> **Status:** A1 + B1 approved by the user and implemented (see 20.9).
> A2 (server occurrence id) and A3 (key-bust re-render) were documented as
> alternatives and rejected for this round.

### 20.1 Symptom

After pressing the **Refresh** toolbar button, the **Expand all [+]** and
**Collapse all [-]** buttons no longer work. Clicking them does nothing.
The per-row expand/collapse chevrons are reported unaffected.

### 20.2 Root cause (verified against the shipped Alpine 3.17.4 bundle)

`BomNode.refreshLoaded()` refetches children via `acquireSubNodes()`, which
replaces the parent's `subnodes` array with **fresh `BomNode` objects**.
Alpine's `x-for` (in `bomnode.html`) keeps the old child row elements for
known keys and merely *copies the new item's enumerable own properties into
the existing row-scope object* (`_x_refreshXForScope` in alpine.min.js:
`Object.entries(t).forEach(([r,n]) => { e[r] = n })` — a shallow, one-way
property copy, not an object swap).

Consequence: after a refresh, each child **row element** is bound to a scope
holding the *old* (pre-refresh) node's properties, while the controller's
tree graph points at the *fresh* node objects. `Expand all` / `Collapse all`
(`BomControl.expandAll()` → `BomNode.expandAll()` / `toggleAll()`) mutate
`open`/`subnodes` on the fresh objects — but the rows render the stale
copies, so nothing visibly happens. The per-row chevrons still work because
each row's `@click="openClose()"` mutates *its own row scope*, which the row
itself renders — the stale copy. The bug is therefore invisible on a single
node (its row is still functional) but breaks anything that walks the graph
object: Expand all, Collapse all. (Search likewise mutates `searchHit`/
`searchVisible` on fresh objects the rows no longer render — same class of
bug, same fix. Not user-reported; included because it shares the mechanism.)

The root node is never refreshed by the toolbar (its children *are* rebuilt,
but the root scope object itself keeps its identity), which is why the row
for the top part keeps working.

**Design flaw:** a `BomNode` instance is both the data model and the Alpine
scope. `acquireSubNodes()` breaks the "one scope per row" invariant by
replacing scope objects.

### 20.3 Options

#### Area A — fix the scope-identity break in `BomNode`

**A1 (recommended): reuse child scope objects, don't rebuild them.**
In `acquireSubNodes()`: after fetching, for each server child find an existing
`BomNode` in the old `subnodes` by **occurrence index** (occurrence identity
— a part appearing twice in the same parent stays two distinct slots). If
found: mutate it in place (`this.revision = payload; re-run the composite
check; if open, refetch its own children recursively — i.e. replace the old
"rebuild + snapshot replay" with in-place mutation). Only for children with
no counterpart at the same index (BOM grew) create a new `BomNode`; remove
trailing surplus. In-place mutation of an existing scope object is exactly
what Alpine observes and renders, so the row keeps working and the graph
object is the rendered object — one object, no copy. `refreshLoaded()`
collapses to `acquireSubNodes()` (the snapshot machinery becomes unnecessary
— the fresh-object problem it exists to paper over is gone); `expandAll()`,
`toggleAll()`, search methods are untouched.
- Pros: minimal diff; keeps `acquireSubNodes()` as the single mutation
  point; snapshot code deleted, not kept as dead weight; fix covers
  refresh, expand, search, and any future refetch path at once.
- Cons: in-place reuse means a re-fetched child keeps any stray properties
  (none currently exist besides model fields); occurrence-index keying is a
  semantic choice (see 20.4).

**A2: server-unique occurrence ids.** Add an occurrence key (e.g.
`plm_part_item.id` of the join row) to `buildBOMNodeData`, key `x-for` on it,
and match children by that id on reuse.
- Pros: occurrence identity from the DB — robust to reordered BOMs.
- Cons: PHP change (service + transform) for a problem the index keying
  already solves for this data shape (children order is stable — it is the
  same query before and after refresh); larger blast radius. Deferred.

**A3: force full re-render (clear `subnodes` → repopulate, or a key-bust
counter).**
- Pros: trivial.
- Cons: the old row elements are torn down and rebuilt — Alpine re-runs
  `x-data`/`x-html` per row, causing visible flicker and re-fetch of the
  fragment html() per node (it is cached, but DOM churn is real); also does
  nothing about the graph/scope split if any object identity assumptions
  remain. Rejected.

#### Area B — regression coverage

**B1 (recommended): repair + extend the existing harness**
`.agents/plans/expandtest/test-expandall.js`.
- Fix the pre-existing breakage: it still asserts
  `root.countNodes() === 4` (line 77) — a Round 9 leftover, the method was
  removed; the test currently exits `root.countNodes is not a function`.
  Delete the line (server-side count is covered by the PHP harness
  `harness_round9.php`).
- New scenario 7 (the reported bug, as a unit test): build a loaded, open
  tree; call `refreshLoaded()`; then `expandAll()` / `collapseAll()` on the
  controller-side graph; assert the **node objects the controller holds are
  the same objects that would be rendered** — i.e. after refresh,
  `root.subnodes[i]` is `===` the object that existed before the refresh
  (identity preserved), which is the property Alpine's row scope reflects.
  Assert open/close flags on those same objects propagate (collapse-all
  flips them, expand-all opens a previously-unloaded composite under an
  existing node).
- Pros: real BomNode source, zero new infrastructure (pattern already
  established in Round 8).
- Cons: none material.

**B2: new standalone test file for the refresh scenarios only.**
- Pros: isolation.
- Cons: duplication of the existing harness scaffolding for the same
  source file. Not worth it.

**B3: no JS test; manual browser check only.**
- Pros: fastest.
- Cons: this exact bug class (scope identity) is invisible in a browser
  without deliberate DOM inspection; the harness is the only way to pin the
  identity invariant. Rejected.

### 20.4 Occurrence-identity note (design decision for A1)

A part may appear multiple times in the same BOM (different quantities /
designators) — as children of the same parent *or* under different parents.
The current snapshot-based `refreshLoaded()` keys state by **revision id**,
so a same-parent duplicate inherits the last one's state (documented in the
method's docblock). A1 keys reuse by **position within the parent's child
list**, which gives each occurrence its own slot — strictly better and
simpler. Cross-parent duplicates remain distinct objects by construction
(fresh parent slot or reused at its own index). No data on the live DB
currently exercises this, but the rule is now well-defined either way.

### 20.5 Planned edits (A1 + B1)

1. `res/js/plm/BomNode.js`
   - `acquireSubNodes()`: replace "build fresh nodes" with in-place reuse by
     index (20.3 A1): keep existing node at the same index, update its
     revision/composite state from the payload, recurse into open composites;
     append new nodes only for surplus payload entries; trim the array to
     the payload length.
   - `refreshLoaded(snapshot)`: collapse to `await this.acquireSubNodes()`
     (state now survives by identity, no snapshot needed); delete
     `_snapshot()` and the snapshot parameter/plumbing.
   - Update docblocks (Round 8's snapshot rationale is obsolete; cite §20).
   - Everything else (`openClose`, `expandAll`, `toggleAll`, search methods)
     unchanged.
2. `.agents/plans/expandtest/test-expandall.js`
   - Remove the stale `countNodes()` assertion (line 77).
   - Add scenario 7 (scope-identity invariant + expand/collapse-after-refresh
     per 20.3 B1).
3. `.agents/plans/plm-enhancements-plan.md` — this section; status flipped
   on approval + implementation.
4. `AGENTS.md` §3.11 — one sentence: child reuse on refetch (scope identity,
   §20).

   (Note: A2 was approved at the question stage but the user then explicitly
   requested "please run A1 + B1" — A1 + B1 is what was implemented. A2
   remains the documented upgrade path if BOM reordering support becomes a
   requirement.)

Files NOT touched: `BomControl.js` (its `refreshAll`/`expandAll`/
`collapseAll` remain correct — they already operate on the graph objects;
after A1 those are the rendered objects), `bommain.html`, `bomnode.html`,
all PHP.

### 20.6 Security

Front-end only, no new routes/parameters. AGENTS.md §9 not implicated.

### 20.7 Verification

1. `node .agents/plans/expandtest/test-expandall.js` → all scenarios pass
   (existing 1–6 + new 7).
2. `node --check` on the touched JS.
3. Browser (live wiki, per §19.7 style): open BOM → expand two levels →
   press Refresh → [+] / [-] must work immediately afterwards; per-row
   chevrons still work; open/close arrangement preserved across refresh;
   footer count unchanged (23) and re-fetched once.
4. `grep -rn _snapshot\|countNodes res/` → no matches.

### 20.8 Risks

- A1 changes what "refresh" does for a child whose payload identity is
  unchanged: it no longer creates a new object. Any code relying on
  `subnodes` reference churn would notice — none exists (grep: only
  `refreshLoaded`/`_snapshot` referenced them).
- The `x-for` key is `sn.revision ? sn.revision.id : null`; two null keys
  (unfetched slots) already coexist today, so in-place reuse does not change
  key behavior.
- If the user later wants BOM-reorder-aware refresh (A2), the index keying
  is a one-method change; noted for traceability.

### 20.9 Implementation notes (2026-12-11)

- **A1 + B1 implemented.** `res/js/plm/BomNode.js`: `acquireSubNodes()` now
  reuses existing child `BomNode` objects in place (occurrence-index match,
  per 20.3 A1 / 20.4) instead of rebuilding them; a reused, still-loaded
  composite is re-fetched recursively — which is what gives
  `refreshLoaded()` its "refetch every loaded level" semantics. `BomNode.js`
  docblocks updated (Round 8 snapshot rationale obsolete, cited §20).
- `refreshLoaded()` collapsed to the `!isComposite || subnodes == null`
  guard + `await acquireSubNodes()`; `_snapshot()` and the snapshot
  parameter/plumbing deleted (dead code — nothing referenced them after the
  Round 9 amend).
- **Test harness (`test-expandall.js`) repaired + extended (B1):** removed the
  stale `root.countNodes() === 4` assertion (a Round 9 leftover — the method
  was deleted; server-side count is covered by the PHP harness
  `harness_round9.php`). Scenario 5's "fresh objects" expectation updated to
  the identity-preserving one. New **Scenario 7** pins the scope-identity
  invariant after refresh and exercises the reported dead buttons
  (Expand all / Collapse all / search) via the controller-side graph — the
  exact code path that was diverging from the rows.
- **Verification (§20.7):** `node --check` clean on the touched JS;
  `node .agents/plans/expandtest/test-expandall.js` → all scenarios pass
  (existing 1–6 + new 7). Item 3 (browser) is the live check to confirm
  in the running wiki (see below).
- **One assertion self-corrected during B1:** Scenario 7 initially expected
  a post-collapse refresh to refetch only the still-open composite (`1`).
  That was wrong on the test, not the code: collapse keeps the children
  *cached* (by design), so the collapsed branch is still "loaded" and gets
  refetched — matching the old snapshot-based `refreshLoaded()` semantics.
  The assertion now reflects loaded-state (not open-state) refresh:
  refetches `1,2`.

**Browser verification (§20.7 item 3, still to confirm):** open BOM →
expand two levels → press **Refresh** → **[+] / [-] must work immediately
afterwards**; per-row chevrons still work; the open/close arrangement is
preserved across refresh; footer count unchanged (23) and re-fetched once.
The unit harness (Scenario 7) proves the controller-side graph and the
rendered rows hold the *same objects* after a refresh, which is the property
the dead buttons were missing — but the live DOM re-render on Alpine's
`x-for` reconciliation is the final confirmation.

---

## 21. Round 11 — BOM detail pane: uniform first-column width for attribute names (noted 2026-12-11)

### 21.1 Requirement

In the `plmbom2` detail pane (`.bom-details`, `res/html/bommain.html`), the
**attribute-name column (column 1) must have the same width in every table**,
sized to the **optimal width for all attribute names** — i.e. wide enough for
the longest name, applied identically to all detail-pane tables.

### 21.2 Ground truth (verified)

- All detail-pane tables live in `.bom-details .section`; every one of them
  renders its attribute name as a `<th>` in the **first cell of each row**:
  - Part: `IPN`, `Description`, `Category`, `Part-ID`
  - Revision: `Revision Tag`, `Status`, `Revision-ID`
  - Usage in BOM: `Quantity`, `Designators`, `Variants`
  - Manufacturers: `Manufacturer`, `MPN`, `Description`; nested supplier table:
    `Supplier`, `SPN`
  - Documents: `Document`, `Category`, `Size` (header row)
- The `th` style (07-plugin-plm.scss, `.bom-details .section table`):
  `font-size: 11px`, `text-transform: uppercase`, `letter-spacing: 0.03em`,
  `padding: 4px 8px`. Longest label by count: `MANUFACTURER` / `REVISION TAG`
  (12 chars). All labels are **static markup** — never generated from data.
- Tables are `width: 100%`, auto layout; in auto layout a column width acts as
  a minimum, so a fixed `width` on the first `<th>` sets the column uniformly
  across all tables while value cells may still grow.
- `th:first-child` matches the attribute-name column in **all** of these
  tables (verified in the markup, incl. the supplier and documents header rows).

### 21.3 Options

**Option A — single CSS constant (recommended)**
Measure the longest label's rendered width once (canvas `measureText` with the
exact th font: 11px uppercase + 0.03em letter-spacing + 16px horizontal
padding) and hard-code it as one SCSS value:

```scss
.bom-details .section table th:first-child {
    width: Npx;
    min-width: Npx;
}
```

- Pros: zero JS, zero runtime cost, no layout shift on node switching; one
  rule covers all six tables; trivially reviewable; the labels are static
  markup, so a compile-time constant is *exactly* the requested "calculate the
  optimal width for all attribute names".
- Cons: if a label were ever lengthened, the constant must be re-measured (a
  dev-time step, same as any other SCSS tweak).

**Option B — runtime measurement in `BomControl`**
On `init()`, render a hidden probe `<th>` per label (or canvas-measure the
longest) and write a CSS custom property (`--bom-detail-label-w`) consumed by
`th:first-child { width: var(--bom-detail-label-w) }`.

- Pros: self-adjusting if labels change; "calculated" in the literal sense at
  runtime.
- Cons: more code for a static input set; canvas measurement of letter-spacing
  and text-transform is an approximation (real probe needed for exactness,
  i.e. even more DOM); adds an init-time side effect to a controller that is
  currently pure state + data fetching; benefit is hypothetical since labels
  are hard-coded.

**Option C — per-table `<colgroup>` markup**
Add `<colgroup><col style="width:…"><col>` to each of the six tables.

- Pros: most explicit per table.
- Cons: six duplicated markup edits for one rule, same constant in each; more
  invasive change to the fragment; `th:first-child` in CSS is strictly less
  code for the same result.

### 21.4 Decisions

- **D1: mechanism** → A1 = Option A, A2 = Option B, A3 = Option C.
  **Recommendation: A1.** **Approved by the user (2026-12-11): A1.**
- **D2: measurement** (if A1): measure with a one-shot script at
  implementation time using the exact rendered font, round **up**
  to the nearest px. **Recommendation: as described.**

### 21.5 Implementation checklist (executed only after approval)

- [x] `scss/userall/07-plugin-plm.scss`: add `th:first-child { width: Npx; min-width: Npx; }`
      inside `.bom-details .section table`.
- [x] Rebuild `conf/userall.css` via `python3 …/synthhead-tools/web/scss-compile.py <wiki-root> userall`;
      review the diff.
- [x] Verify in the BOM view: identical column-1 width across Part / Revision /
      Usage in BOM / Manufacturers (incl. supplier) / Documents tables; longest
      label ("MANUFACTURER") fits without wrapping.
- [x] Update `AGENTS.md` §3.11 (detail pane description) with the fixed column
      width; record implementation in this section.

### 21.6 Implementation record (2026-12-11)

Measured with a one-shot PIL script against the site's actual font
(`assets/fonts/opensans/OpenSans-{Regular,Bold}-webfont.ttf`, 11px) for all
16 static attribute names. Longest label: **`MANUFACTURER`** — 94.43px text
in **bold** (the UA stylesheet renders `<th>` bold; the SCSS only sets
`font-size`/`text-transform`/`letter-spacing`, no weight), + 16px horizontal
padding = **110.43px**. The detail-pane tables are content-box (no
`box-sizing: border-box` is set on them), so padding is added to the width —
the chosen constant is **112px** (rounded up + ~1.5px safety margin):

```scss
.bom-details .section table th:first-child {
    width: 112px;
    min-width: 112px;
}
```

`conf/userall.css` rebuilt; the diff is exactly the one new rule
(`.plm-bom .bom-details .section table th:first-child`). No JS, no markup,
no backend change. `AGENTS.md` §3.11 updated.

### 21.7 Risks

- A slightly off constant either clips the longest label (visible, fixable by
  re-measuring) or wastes a few px — no data risk, no behavioral coupling.
- `th:first-child` is specific enough (scoped to `.bom-details .section table`);
  it cannot leak into the ItemContainer module tables, which live under
  `.plm-app .plm-module`, not `.bom-details`.

---

## 22. Round 11b — Bug: Alpine expression error on BOM node click (noted 2026-12-11)

### 22.1 Symptom

Clicking any node in the plmbom2 tree throws, uncaught:

```
Alpine Expression Error: Cannot read properties of null (reading 'url')
Expression: "detail.logo.url"
    <a class="logo-caption" :href="detail.logo.url" target="_blank"
       x-text="detail.logo.fileName">…</a>
```

### 22.2 Root cause (verified)

`bommain.html:140` — the Logo section uses **`x-show="detail.logo != null"`**.
`x-show` only toggles `display`; the element and its Alpine bindings **stay
live**, so `:href="detail.logo.url"` and `x-text="detail.logo.fileName"` on
the caption (`bommain.html:147`) are evaluated whenever `detail.logo` is
`null` — i.e. every node without a logo, plus the runtime case where
`@error="detail.logo = null"` (line 67) nulls it after an image 404. The
header image (lines 65–67) is correctly wrapped in
`<template x-if="detail.logo != null">`; the caption was missed when the
section was added (Round 6, §15).

### 22.3 Options

**Option A — wrap the caption in `template x-if` (recommended)**
```html
<div class="section logo" x-show="detail.logo != null">
    …
    <template x-if="detail.logo != null">
        <a class="logo-caption" :href="detail.logo.url" target="_blank"
           x-text="detail.logo.fileName"></a>
    </template>
</div>
```
- Pros: minimal (one wrapper), exactly mirrors the existing header-image
  pattern two lines above; `x-show` on the section is preserved (identical
  visible behavior).
- Cons: the section div still exists (hidden) when there is no logo — same as
  today, no behavior change.

**Option B — switch the section from `x-show` to `x-if`**
- Pros: no dead nodes at all.
- Cons: larger semantic change to a section whose `x-show` was chosen in
  Round 6 as part of the no-flicker pane design; the caption would still need
  no extra guard, but the diff touches the section semantics (element
  created/destroyed on every node switch).

### 22.4 Decisions

- **D1:** A1 = Option A (caption `x-if`), A2 = Option B (section `x-if`).
  **Recommendation: A1.** **Approved by the user (2026-12-11): A1.**

### 22.5 Checklist (executed only after approval)

- [x] Apply the chosen fix in `res/html/bommain.html`.
- [x] `node --check` n/a (markup); verify no other unguarded `detail.logo.*`
      references remain (grep).
- [x] Record implementation + tick checklist.

### 22.6 Implementation record (2026-12-11)

The caption link in the Logo section of `bommain.html` is now wrapped in
`<template x-if="detail.logo != null">` (mirroring the header-image guard),
so the `:href`/`x-text` bindings are only compiled when the logo object
exists. The section's `x-show` is unchanged. Grep-verified: every `detail.*`
reference in the fragment is guarded (logo by `x-if`, manufacturers/documents
by `&&`/`!` boolean conditions). Markup-only, one wrapper.

## 23. Round 12 — RoHS/REACH compliance: revision status, category requirements, BOM aggregation (noted 2026-12-16, implemented 2026-12-16)

Approved plan (single source of truth for decisions):
`~/AI/plans/2026-12-16-plm-rohs-reach-compliance.md` (freigegeben 2026-12-16).

### 23.1 Goal

Track RoHS (2011/65/EU) and REACH (EC 1907/2006) compliance per part
revision, derive a BOM-wide aggregate from the per-revision statuses and
the per-category "regulation applies" flags, and let the
`plm-kicad-export` / `plm-parts-import` skill pair feed automatic
findings into the PLM without ever overwriting a manual review.

### 23.2 Locked decisions (all confirmed 2026-12-16)

- **Status enum per revision** (per regulation, two independent columns):
  `unknown` / `auto_conform` / `reviewed_conform` / `non_conform`.
  `reviewed_conform` and `non_conform` always require a comment (JS +
  backend validation). `non_conform` is **never** set automatically.
- **Category requirements:** `plm_categories.rohs_required` /
  `reach_required` (default **1/1** for both — switch off via the Master
  Data UI where they don't apply, e.g. MAT → REACH only).
- **Aggregation (recursive over the BOM, Pairs-CTE with cycle guard,
  same any-match variant filter as `countBOM`):** only nodes whose
  category requires the regulation count; no such node → `not_applicable`;
  one `non_conform` → `non_conform`; else one `unknown` → `unknown`;
  else `conform`. Aggregate values: `not_applicable` / `non_conform` /
  `unknown` / `conform`.
- **Display:** the *calculated* aggregate is BOM-view only (not stored);
  both the calculated and the manual status are shown (plmbom2 tree dots
  + detail-pane section). Tab order in the Revision view:
  **Documents / Children / Compliance / Logo**.
- **Auto source priority:** (1) provider structured data (Mouser
  `ROHSStatus`/`REACH-SVHC`, Farnell `rohsStatusCode` + SVHC attribute),
  (2) document text parsing (skill only, `pdftotext`), (3) manual.
  The import **never** overwrites `reviewed_conform` / `non_conform` (and
  re-imports never touch an existing `auto_conform` either).
- **No new sub-service, no new API route, no CSRF change** — everything
  goes through the existing `PUT content/versions/<id>` (ContentApi).
- PHP parses no PDFs in v1 (document text analysis lives in the export
  skill only, which runs on the same machine with `pdftotext`).

### 23.3 WP1 — Schema + backend (plugin repo)

- `db/update0007.sql` (**new file**, `db/latest.version` → 7):
  `plm_part_revision`: `rohs_status` / `reach_status` (TEXT NOT NULL
  DEFAULT 'unknown'), `rohs_comment` / `reach_comment` (TEXT NULL);
  `plm_categories`: `rohs_required` / `reach_required` (INTEGER NOT NULL
  DEFAULT 1). Existing rows take the column defaults via SQLite
  `ALTER TABLE … ADD COLUMN`.
- `src/persist/Revision.php`, `src/persist/Category.php`: new properties +
  load/save (mirror of the existing column pattern).
- `src/service/WebObjectsFactory::buildRevisionData()`: the four revision
  fields are part of the `content/versions` payload (BOM aggregates are
  attached separately by `PlmMgrBOM`, never here).
- `src/service/PlmMgrVersions::update()` (~L113–133): enum validation
  (`unknown`/`auto_conform`/`reviewed_conform`/`non_conform`), comment
  trim (empty → NULL), and the comment-required rule for
  `reviewed_conform`/`non_conform`. Partial PUTs (compliance fields only)
  work: `ContentApi::handleUpdate` sets `inputData['id']` from the URL
  path; `$attrNames` is null for `content/versions/<id>`.
- `src/service/PlmMgrCategories.php`: the two requirement flags in the
  category CRUD (`rohsRequired`/`reachRequired`, 1/0).
- `src/persist/PartItemRef::compliancePairs()` (new, ~L405): recursive
  Pairs-CTE over the BOM from the root revision (cycle guard, any-match
  variant filter mirroring `countBOM`/`buildBOMNodeData`), one
  `MAX(CASE …)` per regulation counting required nodes by status;
  `combineCompliance()` maps the counts to the aggregate value.
- `src/service/PlmMgrBOM.php`: `countBOM()` now answers
  `{"count": N, "rohsAgg": …, "reachAgg": …}`; `getChildren()` attaches
  `rohsAgg`/`reachAgg` to every child node (one query per fetch).

### 23.4 WP2 — Revision "Compliance" tab

- `res/html/revision.html`: new **Compliance** tab (Documents / Children /
  **Compliance** / Logo). Per regulation: requirement indicator (from the
  cached category payload), status dropdown (Auto / Reviewed per
  regulation → the four enum values), comment field, "calculated"
  read-only aggregate for the part's BOM context.
- `res/js/plm/Revision.js`: state `compliance` + helpers
  `regRequired(reg)`, `commentRequired(reg)`, `saveCompliance()` →
  `PUT content/versions/<id>` with `rohsStatus/rohsComment/
  reachStatus/reachComment` only (JS mirrors the backend's comment rule).

### 23.5 WP3 — plmbom2: tree dots + detail-pane section

- `res/js/plm/BomNode.js`: `complianceDots()` — per node the manual
  status (from the node payload) + the calculated aggregate
  (`rohsAgg`/`reachAgg`), each as a dot with tooltip.
- `res/js/plm/BomControl.js`: toolbar-level `rootCompliance` (from the
  `countBOM` response; the root part itself is not a BOM node, so its
  aggregate comes from the count call), `complianceRequired/Manual/Agg/
  StatusLabel/BadgeClass/Deviation()` for the detail pane; deviation
  colors: orange warn vs. red bad (e.g. calculated non-conform while the
  manual status says conform); a deep link into the Revision compliance
  tab (`?view=revision&revisionId=…&tab=compliance`).
- `res/html/bommain.html`: **Compliance** section in the detail pane
  (manual + calculated status per regulation, badges).
- `res/html/bomnode.html`: `.node-compliance` span with the per-node dots
  (after the type glyph column, markup-only — the Round 10 in-place child
  reuse is unaffected).

### 23.6 WP4 — Master Data: category requirement flags

- `res/js/plm/Masterdata.js`: two checkbox fields on the Categories tab
  (`rohsRequired`/`reachRequired`, default both on) — the only place to
  switch a regulation off per category.

### 23.7 WP5 — plm-kicad-export: RoHS/REACH findings (skill)

`.agents/skills/plm-kicad-export/plm_kicad_export.py`:

- **Provider structured data (primary):** `_search_mouser` reads
  `ROHSStatus` / `REACH-SVHC` / `ProductCompliance`; `_search_farnell`
  reads `rohsStatusCode` + the SVHC attribute (e.g. "No SVHC (21-Jan-2025)"
  → date parsed); `_scrape` (Reichelt/Völkner) best-effort, low
  confidence. Provider hits override scrapes (Mouser before Farnell).
- **Document text parsing (fallback):** `classify_text_compliance()` /
  `classify_compliance()` (via `pdftotext`) over the downloaded datasheet
  — positive RoHS/REACH signal patterns (`ROHS_POSITIVE`/`REACH_POSITIVE`,
  may span line breaks: `[\s\S]{0,120}?`), negation detection via
  `_negated()` ⇒ an explicit negative statement yields `non_conform`
  (review note only — never auto). `--no-fetch` ⇒ no compliance data at
  all (both null).
- **Contract:** per row `compliance: {"rohs": {"signal":
  "conform|non_conform|mention", "source", "value", "date"} or null,
  "reach": …}` + a top-level `compliance_notes` array.
- **Regex decisions (2026-12-16, after real-PDF tests):** the `0.1 %` bar
  was removed from `REACH_MENTION` (false positives on resistor E-series
  values); SVHC phrasing stays covered via `svhc`/`candidate list`.
  Asymmetry accepted: a missed negation only produces a review note; a
  false-positive auto-set is what the heuristics must avoid.
- **Verified end-to-end with real PDFs:** 08051A220JAT2A → rohs
  `non_conform` (negated statement), C0805C104K5RAC7210 → both conform,
  1N4148W-TP → rohs conform.
- Mouser/Farnell `ROHSStatus`/`REACH-SVHC` *string values* are still
  unverified — parsed defensively; the value mapping must be documented
  on the first live fetch.
- `SKILL.md` / `README.md` updated (new "RoHS/REACH compliance" section,
  `pdftotext` requirement, `--no-fetch` semantics).

### 23.8 WP6 — plm-parts-import: auto-conform push (skill)

`.agents/skills/plm-parts-import/plm_parts_import.py`:

- `read_export()` passes the per-row `compliance` object through.
- `plan_compliance()` (new): only an explicit `conform` signal becomes a
  plan target `{"target": "auto_conform", "comment": "Auto: <source>[,
  <date>]: <value>"}`; `non_conform`/`mention` become review notes only.
  The plan row carries a `compliance` block; `print_plan` shows a
  `compliance:rohs[+reach]` marker; `dry_run_plan` prints
  `would set compliance (…) → auto_conform …`.
- `apply_plan()`: after the docs/logo step, a single
  `PUT content/versions/<revId>` with **only** the compliance fields —
  per regulation, only when the live stored status is still `unknown`
  (read from the `content/versions?partId=` payload fetched for the
  revision). Anything else (`reviewed_conform`, `non_conform`, an
  existing `auto_conform`) is skipped and reported per row:
  `compliance: übersprungen (… — manueller Status vorhanden)`. The result
  JSON rows carry `compliance` / `compliance_skipped`.
- Unit + stub-apply tests green (unknown → PUT issued with exactly the
  compliance payload; reviewed/auto → no PUT, skip reported).
- `SKILL.md` / `README.md` updated (new "RoHS/REACH compliance" section,
  apply/dry-run behavior, rules).

### 23.9 CSS + verification status

- SCSS in the **wiki repo**: `scss/userall/07-plugin-plm.scss` (tab badges,
  compliance dots in the tree, `.node-compliance`, detail-pane section,
  category checkboxes context) — `conf/userall.css` rebuilt once with
  `scss-compile.py` (+145 lines). Generated files, not hand-edited.
- Verified: `py_compile` (both skills), `node --check` (all JS), PHP
  syntax (all touched classes), stub/unit tests for the skill logic,
  real-PDF roundtrip (WP5), backend contract read-through
  (`ContentApi::handleUpdate` partial PUT, `PlmMgrVersions::update`
  validation, `WebObjectsFactory` payload).
- **Not verified:** the live UI (wiki not reachable from this machine) —
  tab rendering, dots, badges and the BOM footer need a visual check on
  the running system. The DB migration (`update0007.sql`) runs on the
  next request (version-gated, additive only).

### 23.10 Provider string-value mapping (documented 2026-12-16, first live fetch)

First real provider fetch (MC1210F keys BOM, 4 MPNs probed raw):

- **Mouser** (`search/partnumber`, `partSearchOptions: Exact`):
  - `ROHSStatus` (string): `"RoHS Compliant"` → conform (observed:
    C0805C104K5RAC, 1N4148W-TP, ATMEGA8A-AU); `"RoHS Compliant By
    Exemption"` → mention (observed: RC0805FR-0710KL, RC0805FR-0722RL —
    resistors, RoHS-exempt; deliberately review, not auto-set). The
    defensive `_map_rohs_status` exact-set matches both correctly.
  - `REACH-SVHC`: **key absent** from partnumber responses (only
    `ProductCompliance` / `ROHSStatus` / `TradeCompliance` present) →
    Mouser provides **no REACH info at all**; REACH always falls through
    to Farnell (SVHC attribute) or the doc fallback.
  - `ProductCompliance` is a tariff/ECCN entry list, not compliance
    text — it only lands in the low-confidence keyword pool, harmless.
- **Farnell/Element14** (`catalog/products`, `manuPartNum:`,
  `responseGroup: large`):
  - `rohsStatusCode`: `"YES"` → conform (observed: C0805C104K5RAC,
    ATMEGA8A-AU); `"Y-EX"` → mention (observed: RC0805FR-0710KL —
    "yes, by exemption"; consistent with the Mouser exemption handling).
  - `rohsPhthalatesCompliant` (top level): null in observed responses
    (the flag lives inside `attributes` instead).
  - `attributes`: **a list of `{"attributeLabel", "attributeValue"}`**
    (observed), containing `rohsCompliant` ("YES"/"Y-EX"),
    `rohsPhthalatesCompliant` ("YES") and `SVHC`
    ("No SVHC (04-Feb-2026)" → conform + date via `_parse_svhc`).
- **Bug found & fixed in this pass:** `_farnell_attribute()` matched
  list entries by `name`/`attributeName` only — the live shape is
  `attributeLabel`, so the Farnell SVHC read failed silently and Farnell
  could never contribute REACH (only the doc fallback ran, with its
  false-positive risk — see the U1/ATMEGA8A "the power to reach a stable
  level" mention in the first export). Fix: `attributeLabel` added to the
  name candidates (value candidate `attributeValue` already covered).

### 23.11 Open notes

- `pdftotext` layout quirks: table-based compliance statements may parse
  oddly — the heuristics are intentionally conservative (mention → review
  note, never auto). The bare-English-word "reach" false positive
  (ATMEGA8A-AU datasheet) is a known cost of the doc fallback; the
  Farnell SVHC attribute (post-fix) resolves REACH for most stocked parts
  before the doc is consulted.
- The revision "calculated" aggregate in the Compliance tab is
  context-dependent (a part can sit in several BOMs); the BOM view
  remains the source for the per-BOM aggregate.

## 24. Round 12a — Bug: Alpine null-deref on BOM node click when part has manufacturers (noted + fixed 2026-12-16)

### 24.1 Symptom

Clicking a part with ≥1 manufacturer in plmbom2 (e.g. "Filament PETG
Black") throws, uncaught, asynchronously (nextTick):

```
Uncaught TypeError: Cannot read properties of undefined (reading 'children')
    at alpine.min.js:5:46261 …
```

Parts **without** manufacturers never trigger it (the broken directive
lives behind `x-if="detail.manufacturers && …length > 0"`).

### 24.2 Root cause (verified)

`bommain.html` (Manufacturers section, introduced in Round 6 Task 1,
commit `08d3338`) used **`x-for` on a `<div>`**:

```html
<template x-if="detail.manufacturers && detail.manufacturers.length > 0">
    <div x-for="m in detail.manufacturers" :key="m.id"> …
```

Alpine's `x-for` requires a **`<template>`** element — the implementation
reads `element.content` (`e.content.children.length > 1` in
`alpine.min.js` offset ~46261). On a `<div>` `.content` is `undefined` →
the TypeError. The effect runs at structural priority inside
`nextTick`, hence the Alpine-only stack trace. Latent since Round 6;
first hit now because a manufacturer-carrying part was clicked.

### 24.3 Fix (markup only, `res/html/bommain.html`)

`<div x-for>` → `<template x-for>`; the two content blocks (manufacturer
`<table>` + `.supplier-block`) wrapped in **one** classless root
`<div>` — an x-for template must have exactly **one** root element
(Alpine imports only the first and warns). Inner content re-indented
+4. Tag balance of the whole fragment verified with an HTML parser
(no mismatches, no unclosed tags). No JS/SCSS change, no CSS rebuild.

## 25. Round 12b — Bug: Masterdata page throws ReferenceError for icon filenames (noted + fixed 2026-12-16)

### 25.1 Symptom

Master Data page (categories tab, a row with an uploaded icon) throws in
Alpine at page load:

```
Uncaught ReferenceError: elp is not defined
    at [Alpine] elp.svg (eval at <anonymous> (alpine.min.js:5:742), …)
```

The icon in question was uploaded as `elp.svg` — the error is in the
**filename**, not a variable that was ever declared.

### 25.2 Root cause (verified)

`Masterdata.js::iconRowHtml()` (category-icons feature, §3.12) interpolated
the icon's original filename into **`x-bind` directives**:

```js
const name = esc(item.iconName || 'icon');   // e.g. "elp.svg"
...
<a ... :title="${name}">                     // → :title="elp.svg"
<img ... :alt="${name}">                     // → :alt="elp.svg"
```

`x-bind` values are **JavaScript expressions** — Alpine evaluated `elp.svg`
as a property access on an undefined `elp` → ReferenceError. Every filename
containing a `.` triggers it, so the very first icon upload broke the page.
`escapeHtml()` does not help: the value sits in expression context, not HTML
context. Both branches were affected (reader, attached; 4 occurrences).

All other interpolation sites are safe (checked): `x-text` template literals
embed data inside a JS string, and `categoryCellHtml` (Parts/Products/
Revision) already used plain `title="…"` attributes.

### 25.3 Fix (JS only, `res/js/plm/Masterdata.js`)

`iconRowHtml()`, both branches: `:title="${name}"` → `title="${name}"`,
`:alt="${name}"` → `alt="${name}"` (plain HTML attributes). The name is
static per row render (the row's HTML is regenerated on every icon change
via `loadItems(true)`), so no binding is needed; `name` is already
`escapeHtml`-ed (`"` → `&quot;`) and thus safe in a double-quoted attribute.
`:src`/`:href="iconUrl(${id})"` are genuine method-call expressions and stay
as x-bind. Now matches the `categoryCellHtml` pattern.

Verified: `node --check`, grep (no `:title`/`:alt` with `${…}` interpolation
left in `res/`), live UI check by the user.
