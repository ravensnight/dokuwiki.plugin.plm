# Page Integration

🔵 The plugin is embedded into wiki pages through **container macros** of the
form `<!plm:…!>`.

> Badge legend: 🔵 info · 🟠 note/warning · ✅ verified · ⚠️ quirk · 🔴 blocker

## 1. The syntax — container form, *not* `{{plm:…}}`

The syntax plugin (`syntax.php`) is a **container** plugin
(`getType() = 'container'`, `getPType() = 'block'`, sort 155) with entry
pattern `<!plm:` and exit pattern `!>`. The classic DokuWiki double-brace
form `{{plm:…}}` does **not** work.

```text
<!plm:<type>
<optional second part: a JSON object>
!>
```

The container content is parsed by `RenderContext::parse()`:

- **first line** (trimmed) → the component `type`
- **rest of the container** → `json_decode(…, true)`; a missing or invalid
  JSON yields `null` config (an empty object is used at runtime)

🟠 The macro docblocks in `src/macro/PlmAdmin.php` / `PlmBom2.php` still
show the stale `{{plm:manager}}` form — the docblocks are wrong, the
container syntax above is the real one (this is the single known stale
comment in the code; see [08-troubleshooting.md §5](08-troubleshooting.md)).

## 2. Supported types

| Type | Macro class | Renders |
|---|---|---|
| `manager` | `PlmAdmin` | the full manager SPA (Products / Parts / Revision / Master Data) |
| `bom2` | `PlmBom2` | the read-only BOM explorer for one product variant |

| Unknown type | — | the macro renders `<div class="error">Unknown PLM component: &lt;type&gt;</div>` |
|---|---|---|

## 3. `bom2` parameters

| Key | Required | Meaning |
|---|---|---|
| `variant` | in practice yes | variant name (`variant_id`), e.g. `"EXAMPLE-PRODUCT-A"`; resolved via `content/variants`, its `revisionId` becomes the BOM root |
| `admin-page` | no | page ID of the manager SPA, for the "open in manager" deep links (see §5) |

Example for a BOM page (`plm:bom:example-a`):

```text
<!plm:bom2
{
   "variant" : "EXAMPLE-PRODUCT-A",
   "admin-page" : "plm:admin"
}
!>
~~NOCACHE~~
```

🟠 `admin-page` is simply the page ID of the manager SPA — any existing
DokuWiki page. Keep the value in sync if you move the manager page.

## 4. `manager` parameters

None — the manager takes no JSON config. Its state is 100 % URL-driven:
`view` / `partId` / `revisionId` / `tab` (see
[04-configuration.md §2](04-configuration.md)). The manager page
(e.g. `plm:admin`) is literally:

```text
<!plm:manager!>
```

## 5. Deep links

`bom2` builds manager deep links from `admin-page`:

| Target | URL pattern |
|---|---|
| part overview | `doku.php?id=<admin-page>&view=parts&partId=<partId>` |
| part → manufacturers/suppliers tab | `…&tab=manufacturers` |
| revision editor | `doku.php?id=<admin-page>&view=revision&revisionId=<revisionId>` |
| revision → compliance tab | `…&tab=compliance` |

If `admin-page` is not set, the links are absent (not broken).

## 6. What the macro does at render time

1. `requireReadAccess` — without `plm_read`, render
   `<p class="plm-not-authorized">PLM not authorized.</p>` and stop.
2. Build the context JSON `{config, params, permissions, csrf}`
   (`params` = `$_GET` minus `id`, `do`, `rev`, `sectok`).
3. Load the shell fragment (`res/html/plmadmin.html` for `manager`,
   `res/html/bommain.html` for `bom2`) and inject the context at the
   literal placeholder `${context}`.
4. The fragment carries `x-data="plmCreateAdmin(<context>)"` /
   `x-data="plmCreateBom(<context>)"` — Alpine initializes the SPA exactly
   when the fragment is rendered.

## 7. Error behavior

| Condition | What the page shows | What the log shows |
|---|---|---|
| unknown type | `<div class="error">Unknown PLM component: <type></div>` | — |
| macro init throws (`Exception`) | `<div class="error">PLM Macro Initialization failed. <msg></div>` | — |
| any other `Throwable` | `<div class="error">PLM Error: <msg></div>` | the trace via `error_log` (**never rendered into the page**) |

🟠 The page always renders *something* — a broken macro never blanks the
page. If you see the `PLM Error:` box, check the PHP error log for the trace.
