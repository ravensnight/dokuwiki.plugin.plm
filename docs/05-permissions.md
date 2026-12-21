# Permissions & Security

🔵 Access control is **defense in depth**: four independent layers, each
enforced on its own, so a failure in one layer does not open the others.

> Badge legend: 🔵 info · 🟠 note/warning · ✅ verified · ⚠️ quirk · 🔴 blocker

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#579DFF','primaryTextColor':'#F7F7F7','primaryBorderColor':'#ED830D','lineColor':'#579DFF','secondaryColor':'rgba(87,157,255,0.1)','tertiaryColor':'#0F0F0F','fontSize':'14px'}}}%%
flowchart LR
    R["Request"] --> L1["Layer 1: page ACL\n(plm:* namespace)"]
    L1 --> L2["Layer 2: macro gate\n(PlmMacro::requireReadAccess)"]
    L2 --> L3["Layer 3: API gate\n(requireAuthentication + requireRole)"]
    L3 --> L4["Layer 4: CSRF\n(state-changing requests only)"]
    L4 --> OK["Response"]
    L1 -. "denied" .-> X1["empty page / 403"]
    L2 -. "no plm_read" .-> X2["'PLM not authorized.'"]
    L3 -. "401 / 403" .-> X3["JSON error"]
    L4 -. "403" .-> X4["'CSRF token missing or invalid'"]
```

## 1. Groups → permissions (the single mapping)

`src/util/PlmAuth.php` is the **single source of truth** for the mapping from
DokuWiki groups to internal PLM permissions:

| DokuWiki group | PLM permissions | API role |
|---|---|---|
| `plm_reader` | `plm_read` | `reader` |
| `plm_author` | `plm_read`, `plm_write` | `author` (read + write + delete) |
| (none) | — | none: 401/403 on the API, no PLM content at all |

- `PlmAuth::permissions()` resolves the current user's groups from
  `$USERINFO['grps']`; unauthenticated users get an empty list.
- There is **no other** group-to-permission mapping in the codebase.
- ⚠️ Legacy groups `plm_read` / `plm_editor` / `plm_admin` were migrated out
  and are gone — they grant nothing anymore.

## 2. Layer 1 — Page ACL

The PLM pages are in the wiki's PLM namespace (e.g. `plm:*`), denied to
`@ALL` and granted to `plm_reader` (read) / `plm_author` (edit) — see
[03-installation.md §5](03-installation.md). Anonymous users never even see
the page.

## 3. Layer 2 — Macro gate

Both macros (`PlmAdmin`, `PlmBom2`) call `PlmMacro::requireReadAccess($out)`
**before rendering anything**:

- with `plm_read` → the SPA shell fragment is rendered;
- without → the macro renders only
  `<p class="plm-not-authorized">PLM not authorized.</p>` and nothing else.

The macro context (injected as JSON at `${context}` in the shell fragment)
carries the user's state:

```json
{
  "config": { "...": "the macro JSON config" },
  "params": { "...": "URL parameters (except id/do/rev/sectok)" },
  "permissions": ["plm_read", "plm_write"],
  "csrf": "64-char hex token"
}
```

## 4. Layer 3 — API gate

Every API route (all 15 content sub-services **and** `pages/*`,
`documents/*`, `logo/*`, `categoryicon/*`) is gated in
`AbstractApi` / the route classes:

- `requireAuthentication()` — reads `REMOTE_USER` from `$INPUT->server`;
  empty → **401** `{"status":401,"message":"Authentication required"}`.
- `requireRole('reader'|'author')` — maps to `PlmAuth::PERM_READ` /
  `PERM_WRITE`; missing → **403** `{"status":403,"message":"Forbidden"}`.
  (An invalid role name is a server bug → 500.)

🟠 There is **no** per-endpoint override: the role gate is uniform. Read
routes require `reader`, all state-changing routes require `author`.

## 5. Layer 4 — CSRF protection

State-changing requests (`POST`/`PUT`/`DELETE`) from **session-authenticated**
clients must carry the session CSRF token in the **`X-Plm-Csrf`** header.
(`GET` routes are not CSRF-checked.)

Mechanics (all verified):

| Step | Where | What |
|---|---|---|
| Mint | `action.php` → `ensureCsrfToken`, hook `DOKUWIKI_STARTED` / `BEFORE` | `PlmCsrf::token()` = `bin2hex(random_bytes(32))`, stored in `$_SESSION[DOKU_COOKIE]['plm']['csrf']`; only for users with `plm_read` |
| Expose | macro context JSON (`csrf` field) | the SPA hands it to `Api.csrfToken` |
| Send | `res/js/plm/Api.js` → `headers()` | attaches `X-Plm-Csrf` to every `put`/`post`/`delete`/`upload` (fetch *and* XHR) |
| Verify | `AbstractApi::handle()` | **before** `handleCreate/handleUpdate/handleDelete`; missing or mismatched (`hash_equals`) → **403** `CSRF token missing or invalid` |

🟠 **Why the mint must happen in `DOKUWIKI_STARTED`:** `doku.php` calls
`session_write_close()` right after that event. A token minted later (e.g.
during macro rendering) never reaches the session file → every subsequent
API request would 403. This is the most common "everything suddenly 403s"
root cause — see [08-troubleshooting.md §4](08-troubleshooting.md).

### 5.1 Basic-auth exemption

Requests carrying `Authorization: Basic …` (`$_SERVER['HTTP_AUTHORIZATION']`
starting with `Basic `, or — mod_php fallback — a non-empty
`$_SERVER['PHP_AUTH_USER']`) **skip CSRF verification**. Rationale: a browser
cannot attach a Basic-auth header to a cross-site request, so CSRF is
structurally impossible for that transport. This is what lets `curl` and the
`plm-parts-import` skill use the API without a browser session.

## 6. Layer 5 (front-end visibility)

The SPA hides write UI from readers:

- `PlmManager.canWrite` = `permissions` includes `plm_write`;
- `ItemContainer` receives the permission list and renders **no**
  write UI (create/edit/delete actions) without `plm_write`.

🟠 This is *visibility*, not security — the server-side gates (§4, §5) are
what actually block writes. Never rely on hidden buttons.

## 7. What users *can* do

| Capability | `plm_reader` | `plm_author` |
|---|---|---|
| open PLM pages, browse the SPA | ✅ | ✅ |
| read all API routes (including `pages/*` fragments) | ✅ | ✅ |
| download documents / logos / category icons | ✅ | ✅ |
| create / update / delete parts, revisions, products, variants, master data | — | ✅ |
| upload / replace / rename / delete documents, logos, category icons | — | ✅ |
| manage BOM edges (add/remove, quantity, designators, variant assignment) | — | ✅ |
| set RoHS/REACH status + comment | — | ✅ |
