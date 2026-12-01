# revision.html "Documents" tab — upload implementation plan

> Status: **Steps 1–8 implemented (2026-12-01), user verification in progress.**
> All "verified" facts below were checked against the code in this repo + the wiki root
> before writing this plan.
>
> **⚠️ Open issues (user-reported, not yet documented): there are additional problems found
> during verification — see §10.3 "Open issues" — fill these in before continuing.**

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
styled in `../scss/userall/07-plugin-plm.scss`. **No SCSS / CSS build work is needed** for this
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
| 9 | Verification (§7 checklist) | 🔄 in progress — user is testing |

All PHP files pass `php -l`; JS passes `node --check`. Nothing committed yet (held for verification).

**Design deviations from the original plan (intentional):**
- Column `stored_path` renamed to **`media_path`** and the separate **`file_name` column was dropped** — the original name is recovered as `basename(media_path)` (see `Document::fileName()`). The API transform still exposes `fileName` (computed) and a `url`.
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

Both reported by the user on 2026-12-01 after the DB fix. Neither is root-caused yet — the notes
below are starting points for tomorrow, not confirmed diagnoses.

1. **Upload fails: `Upload failed: 400 Bad Request`** (surfaced by `Api.upload()`'s XHR `onload`
   reject on a non-2xx). The request is `POST /doku.php?plm=/api/v1/documents/<rid>` as
   `multipart/form-data` with field `file`. Likely suspects to check (in order):
     - **CSRF ticket** — DokuWiki may reject an unticketed state-changing POST before it even reaches
       `DocumentsApi::handleCreate`. Confirm whether the other POST routes (e.g. content create) send a
       `_ticket` / how `action.php` handles CSRF for `/api/v1/`.
     - **`$_FILES['file']` not populated** — a wrong `Content-Type` from the XHR, or the body being
       consumed, would leave `$_FILES` empty → our `create()` throws "No file uploaded" → 400 via
       `AbstractApi::handle`'s catch.
     - **Which 400 it is** — a 400 emitted by our own `terminate(400, ...)` carries a JSON
       `{status,message,trace}` body; a 400 from DokuWiki/PHP does not. Read the response **body**
       (DevTools → Response) to tell them apart before chasing the wrong layer.
     - Server size caps (`upload_max_filesize` / `post_max_size`) that would silently drop the file.
2. **Drag-and-drop does nothing; dropping a file opens a new browser window/tab instead.** Classic
   missing drag events: the drop zone in `res/html/revision.html` has **no** `@dragover.prevent` /
   `@drop.prevent` handlers, so the browser's default behavior (navigate to the dropped file) runs.
   Fix: add `@dragover.prevent` (required to allow drop) and `@drop.prevent` on the `.file-drop-zone`
   that pushes `e.dataTransfer.files` into `selectedFiles` via the same path `onFileChosen` uses.
   No backend change involved.

