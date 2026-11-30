# revision.html — "Documents / Upload" Findings & Plan

> Status: **investigation only. No implementation changes made.**
> All statements below were verified against the code in this repo + the wiki root.

---

## 1. The two reported symptoms

| # | Symptom | Root cause |
|---|---------|-----------|
| 1 | "Drop-in box is not visible" | **No CSS exists** for `.file-drop-zone` / `.file-drop-content`. The drop zone has no border / background / min-height, so it collapses to the size of its content (just the button). It looks like a button, not a drop area. |
| 2 | "Choose File button visible twice" | The native `<input type="file">` is *meant* to be hidden by class `file-input-hidden`, but **no CSS rule defines `.file-input-hidden`**. So the browser's native "Choose File" control renders **and** the custom `<button class="btn-file-choose">` renders → two buttons. |

**Key point:** both symptoms share **one** root cause — the SCSS for the upload UI was never written.

Verified absence of any upload styling:
- SCSS source `../scss/userall/07-plugin-plm.scss` (wiki root) — contains **no** upload rules.
- Built CSS `../conf/userall.css` — contains **no** upload rules.
- `.file-input-hidden` appears **nowhere** except in `revision.html` itself (not in DokuWiki core, not in the theme).

Missing classes referenced by the fragment (all unstyled):
`.file-drop-zone`, `.file-input-hidden`, `.upload-section`, `.upload-form`, `.file-drop-content`, `.btn-file-choose`, `.file-preview-area`, `.upload-table`, `.status-badge` (+ `-queued/-upload/-success/-error`), `.progress-area`, `.progress-bar-container`, `.progress-fill`, `.upload-actions`, `.btn-primary`, `.btn-upload`, `.btn-remove`, `.documents-list`, `.doc-list`, `.doc-item`, `.doc-icon` (+ variants), `.doc-link`, `.empty-state`, `.explanation`.

---

## 2. Bigger picture: the whole Documents feature is unimplemented

The two visual bugs are the least of it. The entire upload/Documents section is **markup with no backing code**. Verified absent from the project:

- Alpine data providers **`uploadArea()`** (on `x-data="uploadArea()"` at the section) and **`documentUpload()`** (on `x-data="documentUpload()"` at the form) — **defined nowhere**.
- **`$wireModel`** (used 6×) — not an Alpine magic and **defined nowhere**.
- Helpers **`getFileTypeName`, `formatFileSize`, `removeFile`, `isDocumentPdf`, `isDocumentDoc`, `isDocumentXls`, `getDocumentUrl`** — **defined nowhere** in any JS.
- **Backend:** no upload endpoint (no `case 'upload'` / `case 'documents'` in `src/service/PlmMgrService.php`, no upload PHP, no document table in `db/`).
- A stray Vue-style **`ref="fileInput"`** attribute (line 105) sits next to the correct Alpine **`x-ref="fileInput"`** (line 106) — a no-op leftover that should be removed.

**Consequence of a CSS-only fix:** the drop box becomes visible and the duplicate button disappears, **but the tab stays non-functional** — clicking "Choose File" throws (no `documentUpload` scope → `$refs.fileInput` is `undefined`), no documents can load, and nothing receives an upload. **CSS-only is cosmetic.**

---

## 3. How the fragment actually runs (context for the fix)

- The SPA shell `plmadmin.html` uses `x-data='plmCreateAdmin(${context})'`.
- Controllers are registered as Alpine providers in `res/js/plm/init.js` via `Alpine.data('plmCreateAdmin'|'plmCreateBom', ...)`.
- `PlmManager.loadView()` fetches `res/html/<view>.html` through `PagesApi` and injects it with `x-html="html"`; Alpine initializes the fragment's directives **at injection time**.
- Anything a fragment references (`uploadArea()`, `documentUpload()`, `$wireModel`, helpers) must be **globally available** at that moment — there is no module scope in this SPA.

---

## 4. What we can change (options)

### Option A — Fix only the two visual bugs (minimal, cosmetic)
Add a block to `scss/userall/07-plugin-plm.scss` under `.plm-app .plm-module`, then rebuild `conf/userall.css`:
- `.file-input-hidden` — visually hide the native input but keep it **programmatically clickable** (so `$refs.fileInput.click()` still works): `position:absolute; width:1px; height:1px; opacity:0; pointer-events:none;`
- `.file-drop-zone` — give it a real drop-target look: dashed border, padding, `min-height`, subtle background.
- Styling for `.btn-file-choose`, `.upload-table`, `.status-badge`, `.progress-*`, `.doc-list`, `.doc-icon`, `.empty-state`, etc.
- Rebuild CSS: `conf/userall.css` is **auto-rebuilt by a VS Code on-save task** that runs the official compile script. Outside that setup, run the same script: `python3 <synthhead-tools>/web/scss-compile.py <wiki-root> userall` (details in AGENTS.md §3.7 — note the script also regenerates the `userall.scss` manifest and compiles with python-sass, not Dart Sass).
- **Caveat:** the tab remains non-functional. Only ship this together with Option C.

### Option B — Make the feature actually work (recommended)
1. **JS** (new `res/js/plm/Documents.js`, registered in `script.js`; providers in `res/js/plm/init.js`):
   - `documentUpload()` provider: file-list state, `getFileTypeName`, `formatFileSize`, `removeFile`, progress state, and an upload handler that POSTs to the new endpoint.
   - `uploadArea()` provider: `documents` list, `isDocumentPdf/Doc/Xls`, `getDocumentUrl`.
   - Replace `$wireModel` (invalid) with a real property or a registered `Alpine.magic('wireModel', ...)`.
2. **HTML** (`revision.html`):
   - Remove the stray `ref="fileInput"` (keep `x-ref="fileInput"` so the custom button can trigger the input).
3. **PHP** (new upload sub-service):
   - Add `PlmMgrDocuments` (or `PlmMgrUpload`); register `case 'documents'` / `case 'upload'` in `PlmMgrService`.
   - Add persistence + a document-attachment table (`db/update*.sql`), following the DB guidelines.
   - Enforce security per AGENTS.md §9: DokuWiki auth + ACL, CSRF for state-changing requests, file-type/size validation, no path traversal.
4. **CSS** as in Option A.

### Option C — De-scope until B is ready
Hide or disable the "Documents" tab (drop the tab button, or render a "not available" placeholder) so we don't ship a broken-looking half-feature. Pair with Option A's CSS only when B lands.

---

## 5. Suggested recommendation
- If uploads are **not** ready yet → do **C** now (clean, honest UI) and track **B** as a proper task.
- If uploads **are** intended to ship → do **B** end-to-end (CSS + JS + PHP). A CSS-only **A** alone leaves a non-functional tab.

---

## 6. Files involved

| Concern | File |
|---------|------|
| Fragment (markup) | `res/html/revision.html` |
| Controller (no upload logic today) | `res/js/plm/Revision.js` |
| New JS (Option B) | `res/js/plm/Documents.js` (new) + register in `script.js` + providers in `res/js/plm/init.js` |
| PHP routing | `src/service/PlmMgrService.php` (add sub-service), new `src/service/PlmMgrDocuments.php` |
| Persistence / schema | `src/persist/*` (new DAO), `db/update*.sql` (new) |
| CSS source | `../scss/userall/07-plugin-plm.scss` (wiki root) → rebuild `../conf/userall.css` |
