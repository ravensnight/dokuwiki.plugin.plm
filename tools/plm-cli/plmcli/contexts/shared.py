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
from ..display import child_color_key, render_table
from ..location import (
    MASTERDATA_SUBS,
    ROOT_ENTRIES,
    UNCAT,
    Location,
    ModelError,
    NotFound,
    composite_segment,
    join_path,
    path_segment,
    quote_segment,
)
from ..model import match_name
from ..session import emit, _refresh_resolved
from ..cmd.errors import NotFoundError, UsageError, raise_from_api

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
                  footer=None, empty="no entries", prefix=None,
                  color_key=None):
    """Render one listing in both modes (the round-5 `list` rework).

    Standard mode: one cd-able target name per line (no table).
    `-l`/`--long` mode: the detail table — first column `NAME` is the
    cd-able target name (never the full path), `prefix` (a KV summary,
    when the context has one) is shown above it.

    `names` and `rows` carry the same entries in the same order; the row's
    first cell is the cd name (pre-colored by the caller, in the object
    kind's color). The plain-mode names take `color_key` (a KIND_COLORS
    group); when omitted it is derived from the current location — the
    entries below a location are one uniform kind (plan 2026-12-30
    object-colors). Plain-mode entries are rendered in their `ls` display
    form (a name carrying whitespace is double-quoted — `quote_segment`)."""
    pal = sess.pal
    if color_key is None:
        color_key = child_color_key(
            sess.location.kind, sess.location.masterdata_sub
        )
    if long:
        text = (prefix + "\n\n") if prefix else ""
        text += render_table(pal, headers, rows) if rows else pal.dim(empty)
    else:
        text = (
            "\n".join(pal.for_kind(color_key, quote_segment(n)) for n in names)
            if names
            else pal.dim(empty)
        )
    if footer:
        text += "\n" + pal.dim(footer)
    emit(sess, text, json_data=json_data)


# -- path segments ----------------------------------------------------------------


def _seg(node):
    """The composite BOM-node segment of a revision-like node (raw)."""
    return composite_segment(
        str(node.get("part_ipn") or ""), str(node.get("revisionTag") or "")
    )


def _seg_or_id(obj, field):
    """The raw path segment of an object's `field` value, numeric ID as
    fallback: a name that cannot be a segment (carrying '/', empty, '.')
    is not path-addressable, and the resolvers accept the numeric ID."""
    try:
        return path_segment(str(obj.get(field) or ""))
    except ModelError:
        return str(obj.get("id"))


def _seg_or_none(name):
    """Raw path segment for a display name (None when it cannot be a
    segment — e.g. a name carrying '/' or only whitespace). (delete.py's
    `_seg`; renamed here because `_seg` is the BOM-node builder above.)"""
    try:
        return path_segment(str(name))
    except ModelError:
        return None


def _cat_seg(category):
    """The cd-able path segment of a part category (raw name, numeric ID
    as fallback)."""
    return _seg_or_id(category, "name")


def _mpn_seg(m):
    """The MPN path segment: raw MPN, numeric row ID as fallback."""
    return _seg_or_id(m, "mpn")


def _spn_seg(s):
    """The SPN path segment (display-only, rows are not addressable):
    raw SPN or the numeric row ID as fallback."""
    return _seg_or_id(s, "spn")


def _parts_prefix(ctx):
    """The '/parts/<category>/<ipn>' prefix of the current part (the
    _uncategorized form when the part has no category)."""
    cat = ctx.get("category")
    if not cat or not cat.get("name"):
        cat_seg = UNCAT
    else:
        cat_seg = _seg_or_id(cat, "name")
    return "/parts/%s/%s" % (cat_seg, ctx["part"].get("ipn"))


def _bom_target_path(model, node):
    """The canonical cd-able target path of a BOM node (the used-in view):
    '/bom/<seg>' always (every revision is addressable there, unfiltered),
    and the '/products/<name>/<variant>/<seg>' tree path ONLY when the node
    IS that variant's root revision — the product tree accepts exactly its
    root segment directly below the variant (model._resolve_product_tree's
    root-mismatch check), so any other product path would not resolve."""
    seg = _seg(node)
    variant_ids = node.get("variantIDs") or []
    if variant_ids:
        variant = model.variant_by_id(variant_ids[0])
        if variant is not None:
            product = model.product_by_id(variant.get("productId"))
            product_name = product.get("name") if product is not None else None
            root = model.revision_by_id(variant.get("revisionId"))
            root_seg = composite_segment(
                str(root.get("part_ipn") or ""), str(root.get("revisionTag") or "")
            )
            if product_name and root_seg.casefold() == seg.casefold():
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
    """Resolve a revision status: name (casefolded, raw) or numeric ID."""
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
    """Resolve a company (manufacturer/supplier): name (raw, casefolded)
    or numeric ID. (Shared copy — the contexts must not import each
    other's cmd modules; set.py and create.py used to keep identical
    local copies.)"""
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
    """Resolve a company type: name (raw, casefolded) or numeric ID.
    (Moved from cmd/create.py with the create handlers — the contexts
    must not import cmd modules.)"""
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
        # find_revision matches the tag raw (the same convention
        # model.resolve uses for a path segment), so the user types the
        # display form ("Rev. A").
        return model.find_revision(part["id"], tag.strip())
    if ref.isdigit():
        return model.revision_by_id(int(ref))
    # composite BOM segment: the display form "<IPN> - <Tag>" (computed
    # vs. computed, the same convention as model.find_bom_node).
    ref_seg = ref.casefold()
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
    """The path segment for a location rewrite after create: RAW — the
    name IS the segment (hard cut 2026-12-31; the resolver matches the
    raw display form, `model.match_name`). The rewrite validates the
    result ('location unchanged' when it cannot be derived or
    resolved). (Moved from cmd/create.py with the create handlers.)"""
    return str(name)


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
    delete_path: str  # the DELETE route (content/<view>/<id> or docs/<rev>/<doc>)
    id: object
    label: str
    prompt_suffix: str = ""  # appended to the REPL question (cascade note)
    note: str = None  # success-message addendum (dim)
    fallback_path: str = None  # location rewrite after the delete


_DELETE_ROUTE = {
    "part": "content/parts",
    "revision": "content/revs",
    "mpn": "content/mparts",
    "spn": "content/sparts",
    "product": "content/products",
    "variant": "content/variants",
    "company": "content/firms",
    "company-type": "content/ctypes",
    "category": "content/pcats",
    "status": "content/stats",
    "doc-category": "content/dcats",
}


# -- listing targets (ls/get <target> and ls *, plan 2026-12-30
#    `plm-cli-ls-targets`) -------------------------------------------------------


def _resolve_target(sess, target):
    """Resolve a peek target (`ls <target>` / `get <target>`) against the
    CURRENT location (absolute targets win, like in `cd`). Returns
    (Location, context). The error mapping mirrors cli.py's single-shot
    `_resolve_target`, with the listing vocabulary in the hint."""
    try:
        path = join_path(sess.location.path, target)
        loc = Location.parse(path)
        return loc, sess.model.resolve(loc)
    except ApiError as exc:
        raise_from_api(exc)
    except NotFound as exc:
        raise NotFoundError(str(exc))
    except ModelError as exc:
        raise UsageError(
            str(exc),
            "targets are paths below the current location "
            "(see 'list *' for the sub-directories here)",
        )


def _entries(sess, loc):
    """The cd-able targets below a location as (name, is_folder) pairs —
    the read-only source of `ls *` (plan `2026-12-30-plm-cli-ls-targets`
    §3.4, alternative B: deliberately independent of the context
    renderers so the list/get render paths stay untouched). The names are
    the bare path segments (no trailing slash); `is_folder` marks the
    targets that are containers themselves (their own listing has
    entries). Leaf kinds (mpn, sparts, spn, document, masterdata-entry,
    …) yield no entries; an unresolvable location yields [] too."""
    model = sess.model
    kind = loc.kind
    try:
        ctx = model.resolve(loc)
    except (ModelError, ApiError):
        return []
    if kind == "root":
        return [(name, True) for name, _desc in ROOT_ENTRIES]
    if kind == "parts":
        out = [(_cat_seg(c), True) for c in model.categories() if c.get("name")]
        if any(p.get("categoryId") is None for p in model.parts()):
            out.append((UNCAT, True))
        return out
    if kind == "category":
        cat_id = (ctx["category"] or {}).get("id")
        return [
            (p.get("ipn"), True)
            for p in model.parts()
            if (cat_id is None and p.get("categoryId") is None)
            or p.get("categoryId") == cat_id
        ]
    if kind in ("part", "rev-part"):
        return [("mparts", True), ("revs", True)]
    if kind == "revs":
        part = ctx["part"] or {}
        out = []
        for r in model.versions():
            if r.get("part_id") != part.get("id"):
                continue
            ref = _seg_or_none(str(r.get("revisionTag") or "")) or str(r.get("id"))
            if ref not in out:
                out.append(ref)
        return [(ref, True) for ref in out]
    if kind == "revision":
        # the sub-path vocabulary below a revision node (plan §2.1);
        # `part` is a hard link to an object, not a sub-directory
        return [
            ("assigned", True),
            ("candidates", True),
            ("used-in", True),
            ("docs", True),
            ("part", False),
        ]
    if kind in ("assigned", "candidates", "used-in"):
        rev_id = model.current_revision_id(ctx)
        if kind == "assigned":
            rows = model.bom_children(rev_id, ctx["variant_id"])
        elif kind == "candidates":
            rows = model.assignable(rev_id)
        else:  # used-in
            rows = model.used_in(rev_id)
        return [
            (_seg(c), True)
            for c in rows
            if c.get("part_ipn") and c.get("revisionTag")
        ]
    if kind == "docs":
        docs = model.documents(model.current_revision_id(ctx))
        out = []
        for d in docs:
            cid = d.get("categoryId")
            if cid is None:
                ref = UNCAT
            else:
                cat = model.find_doc_category(str(cid))
                ref = _seg_or_none(str((cat or {}).get("name") or "")) or UNCAT
            if ref not in out:
                out.append(ref)
        return [(ref, True) for ref in out]
    if kind == "docs-cat":
        docs = model.documents(model.current_revision_id(ctx))
        cat = ctx["doc_category"]
        out = []
        for d in docs:
            if (cat is None and d.get("categoryId") is None) or (
                cat is not None
                and str(d.get("categoryId")) == str(cat.get("id"))
            ):
                ref = (
                    _seg_or_none(str(d.get("fileName") or "")) or str(d.get("id"))
                )
                out.append(ref)
        return [(ref, False) for ref in out]
    if kind == "bom-root":
        return [
            (_seg(n), True)
            for n in model.bom_discovery()
            if n.get("part_ipn") and n.get("revisionTag")
        ]
    if kind == "products":
        return [
            (_seg_or_none(str(p.get("name") or "")), True)
            for p in model.products()
            if p.get("name")
        ]
    if kind == "product":
        return [
            (_seg_or_none(str(v.get("name") or "")), True)
            for v in model.variants_for_product(ctx["product"].get("id"))
            if v.get("name")
        ]
    if kind == "variant":
        root = model.revision_by_id(ctx["variant"].get("revisionId"))
        if root is None:
            return []
        return [(_seg(root), True)]
    if kind == "masterdata":
        return [(sub, True) for sub in sorted(MASTERDATA_SUBS)]
    if kind == "masterdata-sub":
        long_sub = MASTERDATA_SUBS[loc.masterdata_sub][0]
        out = []
        for row in _md_rows(model, long_sub):
            ref = _seg_or_none(str(row.get("name") or ""))
            if ref and ref not in out:
                out.append(ref)
        return [(ref, False) for ref in out]
    # leaf kinds: mpn, sparts, spn, document, masterdata-entry, …
    return []


def _list_star(sess):
    """`ls *` (plan `2026-12-30-plm-cli-ls-targets`): one section per
    sub-directory of the current location — a bold header + its one-level
    entry names (Linux-style; nested directories stay closed). `-l` is
    ignored (the output is fixed)."""
    pal = sess.pal
    folders = [
        name for name, is_folder in _entries(sess, sess.location) if is_folder
    ]
    if not folders:
        raise UsageError(
            "no sub-directories at this location",
            "'list *' lists the contents of the sub-directories here, one "
            "level each (see 'list' for the plain listing)",
        )
    blocks = []
    sections = []
    for name in folders:
        loc, _ctx = _resolve_target(sess, name)
        # the entries below the sub-directory are one uniform kind
        # (plan 2026-12-30 object-colors); the section header itself is
        # a folder -> dim gray like every other structural name. The
        # displayed names take the ls display form (whitespace -> double
        # quoted, `quote_segment`); the section JSON stays raw.
        key = child_color_key(loc.kind, loc.masterdata_sub)
        names = [n for n, _folder in _entries(sess, loc)]
        blocks.append(
            pal.for_kind("folder", quote_segment(name) + "/")
            + "\n"
            + (
                "\n".join(pal.for_kind(key, quote_segment(n)) for n in names)
                if names
                else pal.dim("(no entries)")
            )
        )
        sections.append({"name": name, "entries": names})
    emit(sess, "\n\n".join(blocks), json_data={"sections": sections})
