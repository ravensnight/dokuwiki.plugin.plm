"""The masterdata context (plan 2026-12-30 `plm-cli-unified-revision-contexts`
Phase A, commit 4).

One module per object type; this one owns the **master-data workspaces**:
the enum overview (`/masterdata`, kind `masterdata`), a single enum
folder (`/masterdata/<sub>`, kind `masterdata-sub`) and one enum row
(`/masterdata/<sub>/<name>`, kind `masterdata-entry`). The enum ROWS are
also deletable through the parts tree (`/parts/<cat>` is the category
object, `…/docs/<doc-cat>` the doc-category object) — the delete-info
builder for those lives here too (the object kind follows from the target
location, not from the listing module).

Phase A is a behaviour-neutral move: the per-kind logic that used to live
in `cmd/list.py`, `cmd/get.py`, `cmd/set.py` and `cmd/delete.py` is copied
here verbatim and the `cmd/` modules dispatch to these hooks. The hooks
map to the plan §3.2 contract (the `children`/`render_get` names arrive
in Phase B, when the handlers start returning structured data instead of
rendering directly):

    list_content(sess, long)      # the `list` renderer for this context's kinds
    current_json(sess)            # the `get` data object (cmd/get.py renders it)
    do_set(sess, args, flags)     # the `set` handler
    delete_info(sess, loc, tctx)  # the `delete` Target (contract: delete_info)

Import rules (AGENTS.md §3.1): `..session` names only from above the
registry-assembly line; `..model`/`..location`/`..display`/`cmd.errors`
are fine; never a `cmd/` module except the self-contained `cmd.errors`;
cross-context helpers come from `.shared`.
"""

from ..location import (
    MASTERDATA_SUBS,
    ModelError,
    NotFound,
    path_segment,
    quote_segment,
)
from ..model import match_name
from ..session import (
    _post_json_with_confirm,
    _put_with_confirm,
    _refresh_resolved,
    emit,
)
from ..cmd.errors import UsageError
from .shared import (
    MD_SUB_DESC,
    Target,
    _DELETE_ROUTE,
    _MD_SUB_KIND,
    _announce_move,
    _current_refs_object,
    _emit_listing,
    _find_company_type,
    _finish,
    _md_rows,
    _normalize,
    _rewrite_location,
    _single_value,
    _subcommand,
)

# R3 Change 3 (plan 2026-12-29-plm-cli-delete-set-quoting): master-data
# entries are set AT their entry location (/masterdata/<sub>/<name>, kind
# `masterdata-entry`); the old kind-token form (set category <name> … at
# a masterdata-sub folder) is gone. The table maps the resolved enum
# (sess.resolved["masterdata_sub"], long form) to its settable fields:
# companies have no active/sortorder column; the composite/
# rohsRequired/reachRequired flags belong to part categories only
# (wrong flag on wrong enum -> exit 1 with a hint).
_MD_ENTRY_FIELDS = {
    "categories": (
        "name",
        "desc",
        "active",
        "sortorder",
        "composite",
        "rohsRequired",
        "reachRequired",
    ),
    "companies": ("name", "desc"),
    "companytypes": ("name", "desc", "active", "sortorder"),
    "documentcategories": ("name", "desc", "active", "sortorder"),
    "status": ("name", "desc", "active", "sortorder"),
}
_MD_CAT_ONLY = ("composite", "rohsRequired", "reachRequired")


# -- list (cmd/list.py) ----------------------------------------------------------


def _list_masterdata(sess, long):
    pal, model = sess.pal, sess.model
    counts = {
        "pcats": len(model.categories()),
        "firms": len(model.companies()),
        "ctypes": len(model.company_types()),
        "dcats": len(model.doc_categories()),
        "stats": len(model.statuses()),
    }
    names = ["%s/" % sub for sub, _desc in MD_SUB_DESC]
    rows = [
        [pal.for_kind("folder", "%s/" % sub), desc, str(counts[sub])]
        for sub, desc in MD_SUB_DESC
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "CONTENTS", "ROWS"],
        rows,
        [{"name": s, "count": counts[s]} for s, _d in MD_SUB_DESC],
        empty="no entries",
    )


def _list_masterdata_sub(sess, sub, rows, long):
    pal = sess.pal
    # a categories entry IS a part category (category color); every other
    # master-data entry is plain md (plan 2026-12-30 object-colors)
    key = "category" if sub == "categories" else "md"
    if sub == "categories":
        items = sorted(rows, key=lambda c: str(c.get("name") or "").casefold())
        names = [str(c.get("name") or "") for c in items]
        table = [
            [pal.for_kind(key, quote_segment(str(c.get("name") or "")))]
            for c in items
        ]
        headers = ["NAME"]
        json_data = [
            {"name": c.get("name"), "iconUrl": c.get("iconUrl")} for c in items
        ]
    elif sub == "companies":
        types = {
            t.get("id"): t.get("name")
            for t in sess.model.company_types()
        }
        items = sorted(rows, key=lambda c: str(c.get("name") or "").casefold())
        names = [str(c.get("name") or "") for c in items]
        table = [
            [
                pal.for_kind(key, quote_segment(str(c.get("name") or ""))),
                types.get(c.get("typeId"), c.get("typeId") or ""),
            ]
            for c in items
        ]
        headers = ["NAME", "TYPE"]
        json_data = [
            {"name": c.get("name"), "type": types.get(c.get("typeId"))}
            for c in items
        ]
    elif sub == "documentcategories":
        items = sorted(rows, key=lambda c: str(c.get("name") or "").casefold())
        names = [str(c.get("name") or "") for c in items]
        table = [
            [pal.for_kind(key, quote_segment(str(c.get("name") or "")))]
            for c in items
        ]
        headers = ["NAME"]
        json_data = [{"name": c.get("name")} for c in items]
    else:  # status, companytypes (same NAME/DESCRIPTION shape)
        items = sorted(rows, key=lambda s: str(s.get("name") or "").casefold())
        names = [str(s.get("name") or "") for s in items]
        table = [
            [
                pal.for_kind(key, quote_segment(str(s.get("name") or ""))),
                s.get("description") or "",
            ]
            for s in items
        ]
        headers = ["NAME", "DESCRIPTION"]
        json_data = [
            {"name": s.get("name"), "description": s.get("description")}
            for s in items
        ]
    _emit_listing(
        sess,
        long,
        names,
        headers,
        table,
        json_data,
        empty="no rows",
    )


def list_content(sess, long):
    """The `list` hook: render the current masterdata-context location
    (masterdata / masterdata-sub)."""
    kind = sess.location.kind
    if kind == "masterdata":
        _list_masterdata(sess, long)
    elif kind == "masterdata-sub":
        sub = sess.resolved["masterdata_sub"]
        rows = {
            "categories": sess.model.categories(),
            "companies": sess.model.companies(),
            "companytypes": sess.model.company_types(),
            "documentcategories": sess.model.doc_categories(),
            "status": sess.model.statuses(),
        }[sub]
        _list_masterdata_sub(sess, sub, rows, long)
    else:
        raise UsageError("list is not supported here")


# -- get (cmd/get.py) -------------------------------------------------------------


def current_json(sess):
    """The `get` hook: the full JSON object of the current masterdata-context
    location. cmd/get.py renders it (key-value table / count line)."""
    model, resolved = sess.model, sess.resolved
    kind = sess.location.kind
    if kind == "masterdata-entry":
        return resolved["md_entry"]
    if kind == "masterdata-sub":
        return {
            "categories": model.categories(),
            "companies": model.companies(),
            "companytypes": model.company_types(),
            "documentcategories": model.doc_categories(),
            "status": model.statuses(),
        }[resolved["masterdata_sub"]]
    raise UsageError("get is not supported here")


# -- set (cmd/set.py) -------------------------------------------------------------


def _set_masterdata_entry(sess, args):
    """`set <sub>=<value>` at a master-data entry location
    (/masterdata/<sub>/<name>, R3 Change 3): name=/desc/active=/
    sortorder= on every enum; composite=/rohsRequired=/reachRequired= on
    part categories only. `name=` renames the entry (the raw value - a
    quoted name keeps its spaces), checks the enum list for collisions
    (exit 3) and rewrites the location to the new RAW segment.
    The enum PUTs are partial (every service field is isset()-guarded;
    the category service reads `name` unguarded, so the live name rides
    along); the company PUT is NOT partial (PlmMgrCompanies::update
    always writes name/description/typeId - a missing key would CLEAR
    them - so the full live payload is sent)."""
    model, pal = sess.model, sess.pal
    loc = sess.location
    long_sub = sess.resolved["masterdata_sub"]
    entry = sess.resolved["md_entry"]
    view = MASTERDATA_SUBS[loc.masterdata_sub][1]
    allowed = _MD_ENTRY_FIELDS[long_sub]

    # Friendly hints when the flag belongs to another enum (exit 1).
    if args:
        key = args[0].split("=", 1)[0]
        if key not in allowed:
            if key in _MD_CAT_ONLY:
                raise UsageError(
                    "%s= is only a part-category flag" % key,
                    "cd into /masterdata/pcats/<name> to set it",
                )
            if key in ("active", "sortorder"):
                raise UsageError(
                    "the company table has no %s column" % key,
                    "companies support name= and desc only",
                )

    sub, rest = _subcommand(
        _normalize(args, allowed), allowed, "a master-data entry"
    )

    if sub == "desc":
        # Free text (two-token form) or desc=<text> (single token), like
        # the part/document `desc` handling.
        if len(rest) == 1 and rest[0].startswith("desc="):
            text = rest[0].split("=", 1)[1]
        else:
            text = " ".join(rest).strip()
        if not text:
            raise UsageError(
                "set desc needs text",
                "e.g. set desc an electronic part",
            )
        changes = {"description": text}
    elif sub == "name":
        value = _single_value(sub, rest)
        if not value.strip():
            raise UsageError("set name needs a value")
        # Collision check against the enum list (the server does not
        # enforce uniqueness): the same name (casefolded, raw) -> exit 3
        # (own row excluded by id).
        for row in _md_rows(model, long_sub):
            if str(row.get("id")) == str(entry.get("id")):
                continue
            if match_name(value, row.get("name")):
                raise NotFound(
                    "a master-data entry named '%s' already exists (id %s)"
                    % (row.get("name"), row.get("id"))
                )
        changes = {"name": value}
    elif sub in ("active",) + _MD_CAT_ONLY:
        value = _single_value(sub, rest)
        if value not in ("0", "1"):
            raise UsageError("%s must be 0 or 1" % sub, "got '%s'" % value)
        changes = {sub: int(value)}
    else:  # sortorder
        value = _single_value(sub, rest)
        bare = value[1:] if value.startswith("-") else value
        if not bare.isdigit():
            raise UsageError(
                "sortorder must be an integer", "got '%s'" % value
            )
        changes = {"sortorder": int(value)}

    if long_sub == "companies":
        # The company PUT is NOT partial: send the full live payload
        # (name required; a missing description/typeId key would clear
        # the columns).
        payload = {
            "id": entry.get("id"),
            "name": entry.get("name"),
            "description": entry.get("description") or "",
            "typeId": entry.get("typeId"),
        }
    else:
        # The live name rides along unchanged (the category service reads
        # $inputData['name'] unguarded; the others are isset()-guarded).
        payload = {"name": entry.get("name")}
    payload.update(changes)
    result = _put_with_confirm(
        sess, "%s/%s" % (view, entry.get("id")), payload
    )
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated ")
        + pal.blue(str(changes.get("name") or entry.get("name")))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in changes.items())
    )
    if "name" in changes:
        try:
            new = _rewrite_location(
                sess,
                "/masterdata/%s/%s"
                % (
                    loc.masterdata_sub,
                    path_segment(str(changes["name"])),
                ),
            )
        except ModelError:
            new = None
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)


def do_set(sess, args, flags):
    """The `set` hook: change one attribute of a master-data entry
    (name=/desc/active=/sortorder= on every enum; categories also
    composite=/rohsRequired=/reachRequired=)."""
    kind = sess.location.kind
    if kind == "masterdata-entry":
        _set_masterdata_entry(sess, args)
    else:
        raise UsageError("'set' does not apply to %s locations" % kind)


# -- delete (cmd/delete.py) -------------------------------------------------------


def _delete_enum(sess, loc, tctx, kind_name):
    """The master-data enums (category, company, company-type, status,
    doc-category): the object is the resolved md-entry (or the category /
    doc-category payload when addressed through the parts tree)."""
    if kind_name == "category" and loc.kind == "category":
        obj = tctx["category"]
    elif kind_name == "doc-category" and loc.kind == "docs-cat":
        obj = tctx["doc_category"]
    else:
        obj = tctx["md_entry"]

    fallback = None
    if _current_refs_object(sess, obj, kind_name):
        if kind_name == "category":
            fallback = (
                "/masterdata/pcats"
                if sess.location.kind == "masterdata-entry"
                else "/parts"
            )
        elif kind_name == "doc-category":
            if sess.location.kind == "masterdata-entry":
                fallback = "/masterdata/dcats"
            elif sess.location.kind == "document":
                # the docs-cat folder dies with the category too - move up
                # to the revision's docs folder (the grandparent).
                fallback = sess.location.parent().parent().path
            else:  # the docs-cat folder itself
                fallback = sess.location.parent().path
        else:
            # company / company-type / status: back to the subfolder
            fallback = "/masterdata/%s" % sess.location.masterdata_sub

    return Target(
        kind_name,
        "%s/%s" % (_DELETE_ROUTE[kind_name], obj["id"]),
        obj["id"],
        str(obj.get("name") or ""),
        "",
        None,
        fallback,
    )


def delete_info(sess, loc, tctx):
    """The `delete` hook (contract §3.2) for the five master-data enum
    kinds (category, company, company-type, status, doc-category): the
    enum kind follows from the TARGET location — a masterdata-entry's
    subfolder, `/parts/<cat>` (the category object) or a revision's
    `docs/<doc-cat>` folder (the doc-category object). cmd/delete.py's
    `_HANDLERS` routes all five kinds here (contexts.module)."""
    if loc.kind == "category":
        kind_name = "category"
    elif loc.kind == "docs-cat":
        kind_name = "doc-category"
    elif loc.kind == "masterdata-entry":
        kind_name = _MD_SUB_KIND.get(loc.masterdata_sub)
    else:
        kind_name = None
    if kind_name is None:
        raise UsageError("cannot delete a %s" % loc.kind)
    return _delete_enum(sess, loc, tctx, kind_name)


# -- create (cmd/create.py) ---------------------------------------------------------

# The enum kinds share one builder: (content view, has composite flag).
_ENUM_VIEWS = {
    "category": ("content/pcats", True),
    "status": ("content/stats", False),
    "company-type": ("content/ctypes", False),
    "doc-category": ("content/dcats", False),
}


def _flag01(value, key, kind):
    """A 0/1 flag value (active=, composite=); anything else is exit 1.
    (Moved from cmd/create.py with the create handlers.)"""
    if value not in ("0", "1"):
        raise UsageError(
            "create %s %s= must be 0 or 1" % (kind, key),
            "e.g. create %s %s=1" % (kind, key),
        )
    return int(value)


def _create_enum(sess, kind, name, ctx, kv):
    """The four master-data enums (category, status, company-type,
    doc-category) share one builder. CLI default active=1 (user decision
    2026-12-28: an enum created inactive would be immediately unusable);
    the server defaults to inactive."""
    view, has_composite = _ENUM_VIEWS[kind.name]
    payload = {
        "name": name,
        "description": kv.get("desc", ""),
        "active": _flag01(kv.get("active", "1"), "active", kind.name),
        "sortorder": 0,
    }
    if has_composite:
        payload["composite"] = _flag01(kv.get("composite", "0"), "composite", kind.name)
    result = _post_json_with_confirm(sess, view, payload)
    # No location rewrite: master-data enums live in flat listings
    # (plan §3.4a).
    _finish(sess, kind.name, name, result)


def _create_company(sess, kind, name, ctx, kv):
    model = sess.model
    ctype = _find_company_type(model, kv["type"])  # NotFound -> exit 3
    payload = {
        "name": name,
        "typeId": ctype["id"],
        "description": kv.get("desc", ""),
    }
    result = _post_json_with_confirm(sess, "content/firms", payload)
    # No location rewrite: companies live in the flat /masterdata/firms
    # listing (plan §3.4a).
    _finish(sess, "company", name, result)


def do_create(sess, kind, name, ctx, kv):
    """The create hook (dispatched by cmd/create.py): masterdata.py owns
    the four enum kinds and the company kind."""
    if kind.name == "company":
        return _create_company(sess, kind, name, ctx, kv)
    if kind.name in _ENUM_VIEWS:
        return _create_enum(sess, kind, name, ctx, kv)
    raise UsageError(
        "cannot create a %s here" % kind.name,
        "the parent folder decides the kind - see 'create --help' "
        "for the derivation table",
    )