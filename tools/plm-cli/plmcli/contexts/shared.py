"""Helpers shared by the context modules (plan 2026-12-30 Phase A).

Everything in here used to live in a `cmd/` module and is used by more
than one context (or by both a cmd dispatch stub and a context): the
listing emitter, the path-segment builders, the `set` parsing helpers,
the location rewrite/announce pair, the company/status resolvers and the
create finisher. The cmd modules import them from here; the cmd modules
must NOT be imported from a context (AGENTS.md §3) — the copies that
still live in `cmd/list.py`, `cmd/set.py`, `cmd/assign.py`,
`cmd/delete.py` and `cmd/create.py` are removed as the kind logic moves
into the context modules (Phase A commits 2-5).

The `_seg` name collision is resolved here: the BOM-node segment builder
keeps the name `_seg` (it is the hot path), the delete.py name-segment
builder (which returns None instead of raising) is `_seg_or_none`.

Import law: the `..session` names below are all defined ABOVE the
registry-assembly line in session.py (the same law as the cmd package).
"""

from dataclasses import dataclass

from ..api import ApiError
from ..display import render_table
from ..location import (
    UNCAT,
    Location,
    ModelError,
    NotFound,
    composite_segment,
    sanitize_segment,
)
from ..model import match_name
from ..session import emit, _refresh_resolved
from ..cmd.errors import NotFoundError, UsageError

# The master-data subfolder descriptions (sub token, description) — the
# order is the display order at /masterdata (list, create, delete
# overviews share it).
MD_SUB_DESC = [
    ("pcats", "part categories"),
    ("firms", "companies (manufacturers + suppliers)"),
    ("ctypes", "company types"),
    ("dcats", "document categories"),
    ("stats", "revision statuses"),
]


# -- listing -------------------------------------------------------------------


def _emit_listing(sess, long, names, headers, rows, json_data,
                  footer=None, empty="no entries", prefix=None):
    """Render one listing in both modes (the round-5 `list` rework).

    Standard mode: one cd-able target name per line (no table).
    `-l`/`--long` mode: the detail table — first column `NAME` is the
    cd-able target name (never the full path), `prefix` (a KV summary,
    when the context has one) is shown above it.

    `names` and `rows` carry the same entries in the same order; the row's
    first cell is the cd name (blue)."""
    pal = sess.pal
    if long:
        text = (prefix + "\n\n") if prefix else ""
        text += render_table(pal, headers, rows) if rows else pal.dim(empty)
    else:
        text = (
            "\n".join(pal.blue(n) for n in names)
            if names
            else pal.dim(empty)
        )
    if footer:
        text += "\n" + pal.dim(footer)
    emit(sess, text, json_data=json_data)


# -- path segments ----------------------------------------------------------------


def _seg(node):
    """The composite BOM-node segment of a revision-like node (sanitized)."""
    return composite_segment(
        str(node.get("part_ipn") or ""), str(node.get("revisionTag") or "")
    )


def _seg_or_none(name):
    """Sanitized path segment for a display name (None when not derivable —
    e.g. a name of only whitespace or '/'). (delete.py's `_seg`; renamed
    here because `_seg` is the BOM-node builder above.)"""
    try:
        return sanitize_segment(str(name))
    except ModelError:
        return None


def _cat_seg(category):
    """The cd-able path segment of a part category (sanitized name)."""
    return sanitize_segment(str(category.get("name") or ""))


def _mpn_seg(m):
    """The MPN path segment: sanitized MPN, numeric row ID as fallback."""
    try:
        return sanitize_segment(str(m.get("mpn") or ""))
    except ModelError:
        return str(m.get("id"))


def _spn_seg(s):
    """The SPN path segment (display-only, rows are not addressable):
    sanitized SPN or '-'."""
    try:
        return sanitize_segment(str(s.get("spn") or ""))
    except ModelError:
        return "-"


def _parts_prefix(ctx):
    """The '/parts/<category>/<ipn>' prefix of the current part (the
    _uncategorized form when the part has no category)."""
    cat_name = (ctx.get("category") or {}).get("name") or UNCAT
    return "/parts/%s/%s" % (sanitize_segment(str(cat_name)), ctx["part"].get("ipn"))


def _bom_target_path(model, node):
    """The canonical cd-able target path of a BOM node (the used-in view):
    '/bom/<seg>...' for standalone nodes, '/products/<name>/<variant>/<seg>...'
    for variant-assigned nodes (all variants -> the first one)."""
    seg = _seg(node)
    variant_ids = node.get("variantIDs") or []
    if variant_ids:
        variant = model.variant_by_id(variant_ids[0])
        product_name = None
        if variant is not None:
            product = model.product_by_id(variant.get("productId"))
            if product is not None:
                product_name = product.get("name")
        if variant is not None and product_name:
            return "/products/%s/%s/%s" % (
                product_name,
                variant.get("name"),
                seg,
            )
    return "/bom/%s" % seg


# -- node labels / variant resolution (assign.py) --------------------------------


def _node_label(node):
    """The composite display segment of a BOM node payload ('<ipn> - <tag>')."""
    return composite_segment(
        str(node.get("part_ipn") or "?"), str(node.get("revisionTag") or "?")
    )


def _resolve_variant(model, name):
    """Variant name -> id (casefolded, global over all variants; the
    assign command does not know a product scope). Ambiguity and misses
    are NotFound-based errors with candidates."""
    variants = model.all_variants()
    hits = [
        v
        for v in variants
        if str(v.get("name") or "").casefold() == name.casefold()
    ]
    if len(hits) == 1:
        return hits[0].get("id")
    if len(hits) > 1:
        raise NotFoundError(
            "variant '%s' is ambiguous (candidates: %s)"
            % (
                name,
                ", ".join(
                    "%s (id %s)" % (v.get("name"), v.get("id")) for v in hits
                ),
            )
        )
    raise NotFoundError(
        "no variant named '%s' (known: %s)"
        % (
            name,
            ", ".join(str(v.get("name")) for v in variants) or "-",
        )
    )


# -- set parsing (set.py) ---------------------------------------------------------


def _normalize(args, allowed):
    """Accept the documented single-token form `sub=<value>` next to the
    two-token forms `sub <value>` (desc) and `sub sub=<value>`: when the
    first token carries '=' and its key is a known subcommand, split it
    into [key, key=<value>, ...] so _subcommand/_single_value see the
    canonical shape. (Found by the live round-3 test: `set ipn=NEW` was
    rejected as an unknown subcommand although help documents it.)
    `desc` is exempt: it takes free text, not a KEY=VALUE token, so
    `set desc=...` stays an unknown-subcommand error (help: set desc <text>)."""
    if args and "=" in args[0]:
        key = args[0].split("=", 1)[0]
        if key in allowed and key != "desc":
            return [key, args[0]] + list(args[1:])
    return args


def _subcommand(args, allowed, what):
    """The subcommand token (first positional) or a context-specific usage
    error naming the valid subcommands of this object type."""
    if not args:
        raise UsageError(
            "usage: set <subcommand> [KEY=VALUE ...]",
            "%s: %s" % (what, ", ".join(allowed)),
        )
    sub = args[0]
    if sub not in allowed:
        raise UsageError(
            "unknown subcommand '%s' for %s" % (sub, what),
            "valid: %s" % ", ".join(allowed),
        )
    return sub, args[1:]


def _single_value(sub, rest):
    """Exactly one `<sub>=<value>` token (the setter syntax of set)."""
    if len(rest) != 1 or not rest[0].startswith(sub + "="):
        raise UsageError(
            "usage: set %s <value>" % sub,
            "e.g. set %s=<value>" % sub,
        )
    return rest[0].split("=", 1)[1]


def _kv(tokens, allowed, sub):
    """Parse KEY=VALUE tokens (the set rohs/reach syntax)."""
    out = {}
    for tok in tokens:
        if "=" not in tok:
            raise UsageError(
                "expected KEY=VALUE, got '%s'" % tok,
                "set %s takes: %s"
                % (sub, ", ".join("%s=<value>" % k for k in allowed)),
            )
        key, value = tok.split("=", 1)
        if key not in allowed:
            raise UsageError(
                "unknown key '%s' for 'set %s'" % (key, sub),
                "valid keys: %s" % ", ".join(allowed),
            )
        if key in out:
            raise UsageError("duplicate key '%s'" % key)
        out[key] = value
    return out


# -- resolvers (set.py) -------------------------------------------------------------


def _find_status(model, ref):
    """Resolve a revision status: name (raw or sanitized segment form,
    casefolded) or numeric ID."""
    statuses = model.statuses()
    hits = [s for s in statuses if match_name(ref, s.get("name"))]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise NotFound(
            "revision status '%s' is ambiguous (candidates: %s)"
            % (
                ref,
                ", ".join(
                    "%s (id %s)" % (s.get("name"), s.get("id")) for s in hits
                ),
            )
        )
    if ref.isdigit():
        for s in statuses:
            if str(s.get("id")) == ref:
                return s
    raise NotFound(
        "no revision status '%s' (known: %s)"
        % (ref, ", ".join(str(s.get("name")) for s in statuses) or "-")
    )


def _find_company(model, ref):
    """Resolve a company (manufacturer/supplier): name (raw or sanitized
    segment form, casefolded) or numeric ID. (Shared copy — the contexts
    must not import each other's cmd modules; set.py and create.py used
    to keep identical local copies.)"""
    companies = model.companies()
    hits = [c for c in companies if match_name(ref, c.get("name"))]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise NotFound(
            "company '%s' is ambiguous (candidates: %s)"
            % (
                ref,
                ", ".join(
                    "%s (id %s)" % (c.get("name"), c.get("id")) for c in hits
                ),
            )
        )
    if ref.isdigit():
        for c in companies:
            if str(c.get("id")) == ref:
                return c
    raise NotFound(
        "no company named '%s' (known: %s)"
        % (ref, ", ".join(str(c.get("name")) for c in companies) or "-")
    )


def _find_company_type(model, ref):
    """Resolve a company type: name (raw or sanitized segment form,
    casefolded) or numeric ID. (Moved from cmd/create.py with the create
    handlers — the contexts must not import cmd modules.)"""
    types = model.company_types()
    hits = [t for t in types if match_name(ref, t.get("name"))]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise NotFound(
            "company type '%s' is ambiguous (candidates: %s)"
            % (
                ref,
                ", ".join("%s (id %s)" % (t.get("name"), t.get("id")) for t in hits),
            )
        )
    if ref.isdigit():
        for t in types:
            if str(t.get("id")) == ref:
                return t
    raise NotFound(
        "no company type named '%s' (known: %s)"
        % (ref, ", ".join(str(t.get("name")) for t in types) or "-")
    )


def _find_revision_ref(model, ref):
    """Resolve a part revision reference for variant root=: `<ipn>/<tag>`,
    a composite BOM segment `<IPN> - <Tag>` or a numeric revision ID.
    (Moved from cmd/create.py with the create handlers.)"""
    ref = ref.strip()
    if not ref:
        raise UsageError(
            "root= needs a revision reference",
            "e.g. root=<ipn>/<tag> or root=<IPN> - <Tag>",
        )
    if "/" in ref:
        ipn, _, tag = ref.partition("/")
        part = model.find_part(ipn.strip())
        # find_revision matches against the sanitized tag (the same
        # convention model.resolve uses for a path segment), so the
        # user may type the display form ("Rev. A") or the segment.
        return model.find_revision(part["id"], sanitize_segment(tag.strip()))
    if ref.isdigit():
        return model.revision_by_id(int(ref))
    # composite BOM segment: the display form "<IPN> - <Tag>" and the
    # sanitized segment form are both accepted (computed vs. computed,
    # the same convention as model.find_bom_node).
    ref_seg = sanitize_segment(ref).casefold()
    hits = [
        r
        for r in model.versions()
        if composite_segment(
            str(r.get("part_ipn") or ""), str(r.get("revisionTag") or "")
        ).casefold()
        == ref_seg
    ]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise NotFound(
            "revision '%s' is ambiguous (candidates: %s)"
            % (ref, ", ".join("%s (id %s)" % (r.get("revisionTag"), r.get("id")) for r in hits))
        )
    raise NotFound("no revision '%s'" % ref)


def _md_rows(model, long_sub):
    """The enum list of a resolved master-data sub (long form)."""
    return {
        "categories": model.categories,
        "companies": model.companies,
        "companytypes": model.company_types,
        "documentcategories": model.doc_categories,
        "status": model.statuses,
    }[long_sub]()


# -- location rewrite (set.py) ------------------------------------------------------


def _rewrite_location(sess, new_path):
    """Point the session at the new path (validated via Location.parse +
    model.resolve first; the old location is kept when the new one cannot be
    derived or resolved). Returns the new path or None. No back-stack push
    (it is not a cd; single-shot has no stack)."""
    try:
        loc = Location.parse(new_path)
        ctx = sess.model.resolve(loc)
    except (ModelError, ApiError):
        return None
    sess.location = loc
    sess.resolved = ctx
    return loc.path


def _announce_move(text, pal, new):
    if new:
        return text + "\n" + "location now: %s" % new
    return text + "\n" + pal.orange(
        "location unchanged (the new path could not be derived)"
    )


# -- create finisher (create handlers in the context modules) ---------------------


def _finish(sess, kind_name, label, result, note=None, rewrite_path=None):
    """Post-write finish for every kind: clear the caches, refresh the
    context, rewrite the location to the new object (validated first;
    'location unchanged' when it cannot be derived) and emit the success
    message. (Moved from cmd/create.py with the create handlers.)"""
    model, pal = sess.model, sess.pal
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = pal.green("created %s " % kind_name) + pal.blue("'%s'" % label)
    new_id = result.get("id") if isinstance(result, dict) else None
    if new_id is not None:
        text += pal.dim(" (id %s)" % new_id)
    if note:
        text += "\n" + pal.dim(note)

    new = None
    if rewrite_path is not None:
        try:
            new = _rewrite_location(sess, rewrite_path)
        except ModelError:
            new = None
    if rewrite_path is not None:
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)


def _target_segment(name):
    """The path segment for a location rewrite after create (R3 Change 4):
    a name carrying whitespace stays VERBATIM (the quoted-name convention -
    the resolver matches the raw display form, `model.match_name`); a clean
    name keeps the sanitized-segment convention. (Moved from cmd/create.py
    with the create handlers.)"""
    if any(c.isspace() for c in name):
        return name
    return sanitize_segment(name)


# -- delete helpers (delete.py) -------------------------------------------------------

# masterdata-entry subfolder -> the object kind it addresses (cmd/delete.py's
# `_delete_kind_for` and contexts/masterdata.py's `delete_info` share it).
_MD_SUB_KIND = {
    "pcats": "category",
    "firms": "company",
    "ctypes": "company-type",
    "dcats": "doc-category",
    "stats": "status",
}


def _refs(obj, target):
    """True when two resolved payloads are the same object (by id)."""
    return (
        obj is not None
        and target is not None
        and obj.get("id") is not None
        and obj.get("id") == target.get("id")
    )


def _current_refs_object(sess, obj, kind_name):
    """True when the CURRENT location references the object being deleted —
    it IS the object or hangs below it (so its location must be rewritten
    after the delete). Kind-aware to avoid cross-kind id collisions."""
    cur = sess.resolved or {}
    loc = sess.location
    direct = {
        "part": "part",
        "revision": "revision",
        "mpn": "mpn",
        "spn": "spn",
        "product": "product",
        "variant": "variant",
        "document": "document",
    }
    if kind_name in direct:
        return _refs(cur.get(direct[kind_name]), obj)
    if kind_name == "category":
        if _refs(cur.get("category"), obj):
            return True
        return (
            loc.kind == "masterdata-entry"
            and loc.masterdata_sub == "pcats"
            and _refs(cur.get("md_entry"), obj)
        )
    if kind_name == "doc-category":
        if _refs(cur.get("doc_category"), obj):
            return True
        return (
            loc.kind == "masterdata-entry"
            and loc.masterdata_sub == "dcats"
            and _refs(cur.get("md_entry"), obj)
        )
    # company / company-type / status: an md-entry of the matching subfolder
    sub_for = {"company": "firms", "company-type": "ctypes", "status": "stats"}
    return (
        loc.kind == "masterdata-entry"
        and loc.masterdata_sub == sub_for[kind_name]
        and _refs(cur.get("md_entry"), obj)
    )


def _part_path(cur):
    """'/parts/<cat>/<ipn>' from a resolved context (None when the context
    carries no category/part)."""
    cat, part = cur.get("category"), cur.get("part")
    if cat is None or part is None:
        return None
    c, i = _seg_or_none(cat.get("name")), _seg_or_none(part.get("ipn"))
    if not c or not i:
        return None
    return "/parts/%s/%s" % (c, i)


# -- the delete target (delete.py) -----------------------------------------------------

# The DELETE route per object kind (the documents route is not under
# content/ and carries the revision id as well). The per-kind delete
# handlers (in the context modules and, until they move, in delete.py)
# build a Target from it; cmd/delete.py consumes the Target.


@dataclass
class Target:
    kind_name: str  # object kind (messages / json)
    delete_path: str  # the DELETE route (content/<view>/<id> or documents/<rev>/<doc>)
    id: object
    label: str
    prompt_suffix: str = ""  # appended to the REPL question (cascade note)
    note: str = None  # success-message addendum (dim)
    fallback_path: str = None  # location rewrite after the delete


_DELETE_ROUTE = {
    "part": "content/parts",
    "revision": "content/versions",
    "mpn": "content/partmanu",
    "spn": "content/partsup",
    "product": "content/products",
    "variant": "content/variants",
    "company": "content/companies",
    "company-type": "content/companytypes",
    "category": "content/categories",
    "status": "content/status",
    "doc-category": "content/documentcategories",
}


# -- create helpers (create.py) --------------------------------------------------------


def _target_segment(name):
    """The path segment for a location rewrite after create (R3 Change 4):
    a name carrying whitespace stays VERBATIM (the quoted-name convention -
    the resolver matches the raw display form, `model.match_name`); a clean
    name keeps the sanitized-segment convention."""
    if any(c.isspace() for c in name):
        return name
    return sanitize_segment(name)


def _finish(sess, kind_name, label, result, note=None, rewrite_path=None):
    """Post-write finish for every kind: clear the caches, refresh the
    context, rewrite the location to the new object (validated first;
    'location unchanged' when it cannot be derived) and emit the success
    message."""
    model, pal = sess.model, sess.pal
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = pal.green("created %s " % kind_name) + pal.blue("'%s'" % label)
    new_id = result.get("id") if isinstance(result, dict) else None
    if new_id is not None:
        text += pal.dim(" (id %s)" % new_id)
    if note:
        text += "\n" + pal.dim(note)

    new = None
    if rewrite_path is not None:
        try:
            new = _rewrite_location(sess, rewrite_path)
        except ModelError:
            new = None
    if rewrite_path is not None:
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)