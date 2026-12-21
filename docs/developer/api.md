# Developer Guide — REST API

🔵 This chapter is the complete REST API reference: routing, authentication &
CSRF, the generic `content/*` CRUD with all 15 sub-services, the special file
and fragment routes, and the error format.

> Badge legend used across all docs:
> 🔵 core concept / info · 🟠 note / warning · ✅ verified against code ·
> ⚠️ quirk / discrepancy · 🔴 error / blocker

---

## 1. Base URL and routing

🔵 Every API request is a GET to DokuWiki with the route in the `plm`
parameter:

```
/doku.php?plm=/api/v1/<apiName>/<...>&<query params>
```

✅ Dispatch chain (all in `action.php` + `AbstractApi`):

1. `action_plugin_plm::handleAjax` (hook `DOKUWIKI_STARTED`) matches routes
   starting with `/api/v1/`, stops DokuWiki's normal processing, parses the
   path into segments, parses the query string into `$params`, and calls
   `AbstractApi::handleRequest($segments, $params)`.
2. `handleRequest` selects the API class by the **first** segment and
   dispatches by HTTP method:

| `apiName` (segment 1) | Class | Purpose |
|---|---|---|
| `content` | `ContentApi` | generic CRUD for all 15 sub-services (§3) |
| `documents` | `DocumentsApi` | revision document upload/download (§4.1) |
| `logo` | `LogoApi` | per-revision logo (§4.2) |
| `categoryicon` | `CategoryIconApi` | per-category icon (§4.3) |
| `pages` | `PagesApi` | HTML fragments for the SPA (§4.4) |
| *(anything else)* | — | `404 {"status":404,"message":"PLM API not found: <apiName>","trace":null}` |

The remaining segments become `$nodePath`; the query string becomes
`$params` (used for filters and — in `content` — the id).

---

## 2. Authentication & authorization

🔵 Two independent checks, in this order:

1. **Authentication** — `requireAuthentication()` checks the server variable
   `REMOTE_USER` (DokuWiki's auth, usually HTTP Basic). Missing →
   `401 {"status":401,"message":"Authentication required"}`.
2. **Authorization** — `requireRole('reader'|'author')` maps the role to a
   PLM permission (`reader` → `plm_read`, `author` → `plm_write`) and
   checks it via `PlmAuth` (group mapping lives exclusively in
   `PlmAuth::GROUP_PERMISSIONS`). Missing permission →
   `403 {"status":403,"message":"Forbidden"}`.

✅ **Every** route is gated — including `content/*` and `pages/*`. Typical
assignment:

| Route group | GET | POST / PUT / DELETE |
|---|---|---|
| `content/*`, `pages/*` | reader | author |
| `documents/<rev>` (list) | reader | — |
| `documents/<rev>` (upload) / `<docId>` (update, delete) | — | author |
| `documents/<rev>/<docId>/download` | reader | — |
| `logo/<rev>`, `logo/<rev>/download` | reader | — |
| `logo/<rev>` upload/delete, `categoryicon/*` same | — | author |

---

## 3. The `content/*` CRUD and the 15 sub-services

🔵 `ContentApi` is one generic CRUD endpoint; the first path segment after
`content/` names the **sub-service**, which is resolved by
`PlmMgrService::getSubService()`:

| Method + path | Role | Behavior |
|---|---|---|
| `GET content/<subservice>` | reader | list; query params become filters (e.g. `?partId=5`) |
| `GET content/<subservice>/<id>` | reader | single object; `<id>` is injected as `params.id` |
| `POST content/<subservice>` | author | create; JSON body from `php://input` (an `id` in the body is stripped) |
| `PUT content/<subservice>/<id>` | author | update; JSON body, `<id>` injected as `inputData.id`; optional trailing segment selects attribute names |
| `DELETE content/<subservice>/<id>` | author | delete |

The 15 registered sub-services:

`parts` · `versions` · `products` · `variants` · `companies` · `status` ·
`companytypes` · `categories` · `documents` · `documentcategories` ·
`partmanu` · `partsup` · `bom` · `revisionlogo` · `categoryicon`

Notes:

- 🔵 `bom` dispatches on its query params and PUT body:

  | Method | Query / body | Meaning |
  |---|---|---|
  | GET | `?id=<revisionId>` | children of that revision node (the lazy tree fetch) |
  | GET | `?parentId=<revisionId>` | revisions assignable to that parent (all revisions except the parent and its ancestors — the cycle guard) |
  | GET | `?variantId=<variantPk>` | full-BOM stats: `{"count": N, "rohsAgg": "…", "reachAgg": "…"}` (tree footer) |
  | GET | *(no params)* | all BOM rows |
  | PUT | `<childId>` + body `{parentId, quantity?, designators?, variantIDs?}` | add or update an edge: `quantity > 0` → `addChild`; `quantity` ≤ 0 → `removeChild`; `quantity` omitted + `designators` → update designators only |

- ⚠️ `revisionlogo` and `categoryicon` are *also* reachable as sub-services
  (`getData` works via `content/…`), but upload/delete must use the
  dedicated routes in §4.2/§4.3 (those read `$_FILES`, not `php://input`).
- 🟠 An unknown sub-service throws `SubService not defined: <name>` →
  surfaces as a 400 with that message (see §6).
- Per-sub-service payload shapes and validation: [services.md](services.md).

---

## 4. Special routes

### 4.1 Documents (per revision)

| Method | Path | Role | Body |
|---|---|---|---|
| GET | `documents/<revisionId>` | reader | — (JSON list) |
| POST | `documents/<revisionId>` | author | **multipart**, field `file` (optional field `category` = document category id) |
| PUT | `documents/<revisionId>/<docId>` | author | JSON `{fileName, categoryId}` |
| DELETE | `documents/<revisionId>/<docId>` | author | — (deletes row + file) |
| GET | `documents/<revisionId>/<docId>/download` | reader | — (streams `application/octet-stream` + stored file headers) |

Response shape of list/upload: `{id, revisionId, fileName, mimeType, size,
created, uploadedBy, categoryId, categoryName, url}` — `url` is the download
route; the on-disk path is never exposed.

### 4.2 Revision logo

| Method | Path | Role | Body |
|---|---|---|---|
| GET | `logo/<revisionId>` | reader | — (JSON object or `null`) |
| POST | `logo/<revisionId>` | author | **multipart**, field `file` (replaces the existing logo) |
| PUT | `logo/<revisionId>` | — | **405** — logos are replaced, never edited in place |
| DELETE | `logo/<revisionId>` | author | — |
| GET | `logo/<revisionId>/download` | reader | — (inline image bytes; `Content-Type` from the stored MIME) |

### 4.3 Category icon

Identical shape to §4.2 with `<categoryId>` instead of `<revisionId>`:
`GET categoryicon/<categoryId>` (reader, object or `null`),
`POST categoryicon/<categoryId>` (author, multipart `file`, replace),
`DELETE categoryicon/<categoryId>` (author),
`GET categoryicon/<categoryId>/download` (reader, inline image bytes).
`PUT` → 405.

### 4.4 Pages (SPA fragments)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `pages/<view>` | reader | serves `res/html/<view>.html` verbatim with `Content-Type: text/html; charset=utf-8` |

✅ The fragment name is used **directly as a file name** — there is no
further path handling, so no traversal is possible. Unknown fragment →
404. The recursive BOM tree needs exactly one of these fetches
(`pages/bomnode`) because each node row renders itself.

---

## 5. CSRF protection

🔵 State-changing requests (`POST`/`PUT`/`DELETE`) are protected by a
session-bound token; the DokuWiki core ships no CSRF protection, so the
plugin implements its own (`src/util/PlmCsrf.php`).

- **Minting:** a 32-byte hex token is created during `DOKUWIKI_STARTED`
  (hook in `action.php`) for every user with read permission — deliberately
  *before* DokuWiki closes the session, because a token minted later would
  never reach the session file and every subsequent API request would 403.
- **Verification:** `AbstractApi::handle()` verifies **before** create/update/
  delete: the client must send the token in the request header
  `**X-Plm-Csrf**` (the browser client sets it on every state-changing
  request; the token is handed to the JS via the SPA context). Missing or
  invalid → `403 {"status":403,"message":"CSRF token missing or invalid"}`.
  Authentication runs first, so an unauthenticated request still gets 401.
- **Basic-auth exemption:** requests carrying an `Authorization: Basic`
  header (curl, scripts, the PLM import skills) skip verification — a
  browser cannot send Basic auth cross-site, so CSRF is structurally
  impossible for those transports.
- ⚠️ The header name arrives upper-cased in
  `$_SERVER['HTTP_X_PLM_CSRF']` under Apache; the code checks the upper-case
  key.

🟠 Debugging a 403 "CSRF token missing or invalid" step by step:
[08-troubleshooting.md §3](../08-troubleshooting.md).

---

## 6. Error format and status codes

🔵 Every error response is a JSON body of exactly this shape (written by
`AbstractApi::halt()`):

```json
{
  "status": 400,
  "message": "Version not found for id: 42",
  "trace": null
}
```

- The `trace` field is **always `null`** in the HTTP response — the stack
  trace is written to `error_log` only, never returned to the client.
- HTTP status codes in use:

| Code | Meaning |
|---|---|
| 200 | success (body: JSON payload, fragment HTML, or file bytes) |
| 400 | validation error / unhandled exception (message from the exception) |
| 401 | not authenticated |
| 403 | forbidden (role) or CSRF failure |
| 404 | unknown `apiName`, unknown fragment, invalid path |
| 405 | method not allowed (e.g. `PUT` on logo/categoryicon) |
| 500 | unexpected error in the dispatch layer (logged, generic message) |

- The response `Content-Type` is `application/json; charset=utf-8` by
  default (`ResponseWriter`); `pages/*` sets `text/html; charset=utf-8`;
  download routes set `application/octet-stream` (documents) or the stored
  image MIME (logo/icon) plus their stored file headers. A duplicate
  `Content-Type` header is suppressed in `ResponseWriter::flush()` — the
  `$contentType` property is the single source of truth.
- 🟠 The front-end `Api.js` surfaces `message` from error bodies to the
  user (it parses the JSON body even when the transport reports the generic
  text/html content type).

---

## 7. curl examples

```bash
# List parts (session cookie from the wiki login, or Basic auth)
curl -s "http://<wiki>/doku.php?plm=/api/v1/content/parts" -u user:pass | jq

# Create a part
curl -s "http://<wiki>/doku.php?plm=/api/v1/content/parts" -u user:pass \
     -H 'Content-Type: application/json' \
     -d '{"ipn":"R1","description":"Resistor 1 kΩ","categoryId":3}' | jq

# Update one field (partial PUTs are fine for most sub-services)
curl -s "http://<wiki>/doku.php?plm=/api/v1/content/parts/7" -u user:pass \
     -H 'Content-Type: application/json' -d '{"description":"updated"}' | jq

# Upload a document (multipart; Basic auth ⇒ CSRF exempt)
curl -s "http://<wiki>/doku.php?plm=/api/v1/documents/12" -u user:pass \
     -F "file=@datasheet.pdf" -F "category=1" | jq

# Download a logo (bytes)
curl -s "http://<wiki>/doku.php?plm=/api/v1/logo/12/download" -u user:pass -o logo.png
```
