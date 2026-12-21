# Configuration

🔵 The plugin registers **no DokuWiki configuration options** — there is no
entry in the DokuWiki configuration manager and no `conf/` directory in the
plugin (grep-verified; the only `$conf[...]` reads in `src/` are the DokuWiki
globals `$conf['mediadir']` for file storage and `$conf['metadir']` for the
database). All configuration happens at three levels:

> Badge legend: 🔵 info · 🟠 note/warning · ✅ verified · ⚠️ quirk · 🔴 blocker

1. **Macro JSON config** (per macro use, in the wiki page)
2. **URL parameters** (per page load / deep link)
3. **Theme variables** (CSS custom properties, in SCSS)

## 1. Macro JSON config

The second line of a macro (when present) is parsed as a JSON object by
`RenderContext::parse()`. Non-JSON or missing lines yield an empty config.

### `<!plm:manager!>`

No config keys are read by the manager SPA. The macro always renders the SPA
shell (`res/html/plmadmin.html`); all state is driven by URL parameters
(§2). The line is therefore optional and can be omitted:

```text
<!plm:manager!>
```

### `<!plm:bom2 …!>`

| Key | Type | Required | Effect |
|---|---|---|---|
| `variant` | string | yes (in practice) | the **variant name** (`variant_id` of `plm_product_variant`) whose BOM is rendered. `BomControl` resolves it via `GET content/variants?variantName=…`; when it resolves, its `revisionId` becomes the BOM root. Missing/unknown name → the tree stays empty |
| `admin-page` | string | no | DokuWiki page ID (e.g. `plm:admin`) of the manager SPA, for the "open in manager" deep link in the BOM UI |

```text
<!plm:bom2
{"variant": "EXAMPLE-PRODUCT-A", "admin-page": "plm:admin"}
!>
```

⚠️ Unknown JSON keys are silently ignored (the config object is passed
through to the Alpine context as-is; only the keys a controller reads have an
effect).

## 2. URL parameters (manager SPA)

All `$_GET` parameters except DokuWiki's reserved `id`, `do`, `rev`, `sectok`
are passed into the SPA as `params`. The manager reads:

| Param | Used by | Meaning |
|---|---|---|
| `view` | `PlmManager.init` | initial view: `products` (default), `parts`, `revision`, `masterdata` |
| `partId` | `parts` view | select this part on load (forwarded to the `Parts` controller) |
| `tab` | `parts` / `revision` view | initial tab (e.g. `revisions`, `manufacturers`, `documents`, `structure`, `compliance`, `logo`) |
| `revisionId` | `revision` view | select this revision on load (deep-link only — the nav bar does not link to it directly) |

Examples:

```text
…/doku.php?id=plm:admin&view=parts&partId=42&tab=manufacturers
…/doku.php?id=plm:admin&view=revision&revisionId=17&tab=compliance
```

🟠 Parameter names are **camelCase** (`partId`, `revisionId`). The `view`
value is a view name, not a page ID.

## 3. Theme variables (`--plm-*`)

All plugin colors are CSS custom properties defined in
`scss/_plm-theme.scss` (`:root` defaults). The wiki-level file
`scss/userall/07-plugin-plm.scss` re-declares the same properties with the
wiki palette and — loading later — wins per cascade.

| Property | Default | Purpose |
|---|---|---|
| `--plm-blue` | `#579DFF` | primary: links, card borders, type glyphs, TOP badge |
| `--plm-orange` | `#ED830D` | accent: hover/selection, quantity pill, warnings |
| `--plm-bg-dark` / `-10` / `-35` | `#0F0F0F` + alphas | dark backgrounds |
| `--plm-bg-medium` `-15…-50` | `#383838` + alphas | mid-tone backgrounds/overlays |
| `--plm-bg-light` | `#EFEFEF` | light background |
| `--plm-text-light` | `#F7F7F7` | main text |
| `--plm-text-darker` / `-40` / `--plm-text-dark` | `#808080` / `#383838` | muted text |

🟠 **One property per (color, alpha) pair** — the compiled CSS must not
contain `rgba(var(--x), a)` (DokuWiki's CSS post-processor mangles it).
Adding a new tint means adding a new `--plm-*` property, not a new
`rgba(var(…))` expression. Compliance-badge colors (`#2E7D32`, `#66BB6A`, …)
are deliberate literals in the SCSS, not theme variables.

The compiled output is `style.css` (generated — see
[developer/frontend.md §7](developer/frontend.md)); the wiki `:root` override
and the plugin `style.css` must be deployed together.

## 4. What is *not* configurable

- The REST API base path (`/doku.php?plm=/api/v1/…`) — fixed in `action.php`.
- The document upload size limit — `PlmMgrDocuments::DEFAULT_MAX_SIZE`
  (20 MB) is a class constant, not a config option.
- The CSRF mechanism — always on for session-authenticated clients; the only
  exemption is Basic auth (see [05-permissions.md §3](05-permissions.md)).
