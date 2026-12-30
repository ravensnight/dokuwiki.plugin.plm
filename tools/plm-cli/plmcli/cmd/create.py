"""The 'create' command: new parts, revisions, products, variants,
companies, MPN/SPN links and master-data enums (round 5 rework, plan
2026-12-29 `plm-cli-create-shortform` R2 — strict mkdir semantics).

`create <target> [key=value …]` behaves like mkdir:

- the target path's LAST SEGMENT is the new object's name;
- the PARENT FOLDER is the context and decides the kind (it must exist —
  a missing parent exits 3 like every lookup);
- there is NO kind parameter of any form (no kind token, no `-o`, no
  `-k`) — the old forms fail naturally (K4: no migration help);
- relative targets resolve against the current location (REPL); a
  single-shot run starts at / (absolute targets work everywhere).

All creates go through `POST content/<view>` with a JSON body (ContentApi
strips any `id` key). Mandatory attributes the context cannot derive
(`category=` for a part outside /parts/<cat>, `company=` for an MPN,
`supplier=` for an SPN, `type=` for a company) are checked client-side
before any network round (exit 1 with the kind's exact syntax); names
are resolved against the loaded master data (`Model.find_*`, exit 3
with candidates on a miss); omitted optional attributes fall back to
the documented defaults — notably `active=1` for the enum kinds (the
server would default to inactive) and revision status id 1 (In
Progress, like the plugin's auto revision).

Keyword guards keep objects addressable: a revision tag `bom`/`docs`/
`used-in` and an MPN number `sparts` would collide with sub-paths and
are rejected (exit 1). The guards compare the RAW name (casefolded).

Quoted names (R3 Change 4): a shell-quoted target segment carrying
whitespace is taken VERBATIM as the name (IPN, tag, product/variant/
company/enum/MPN/SPN name include the spaces) — `create /parts/MAN
"CLI Test Part"` and `create "/parts/MAN/CLI Test Part"` both work; the
leading positional tokens are joined into the target, the last one is
the name. A clean name keeps the sanitized-segment convention.

After a successful create: caches are cleared, the context is refreshed
and — where the new object has a path — the location is rewritten to it
('location now: …', no back-stack push; frozen §6 AGENTS.md). `create
part` additionally reports the server-side auto-created initial
revision 'Rev. A' (the location stays on the part, not on the auto
revision).
"""

from dataclasses import dataclass

from ..contexts.shared import _announce_move, _find_status, _rewrite_location
from ..location import (
    UNCAT,
    Location,
    ModelError,
    NotFound,
    composite_segment,
    join_path,
    sanitize_segment,
)
from ..model import match_name
from ..session import (
    _post_json_with_confirm,
    _refresh_resolved,
    emit,
)
from .command import Command
from .errors import UsageError


# -- the kind table (single source of truth: handlers + help) ------------------


@dataclass(frozen=True)
class Kind:
    name: str
    syntax: str  # exact command syntax (help + bare-create overview)
    where: str  # parent folder (help)
    defaults: str  # omitted-attribute defaults (help)


KINDS = (
    Kind(
        name="part",
        syntax="create <ipn> [desc=…] [category=<name|id>]",
        where="/parts/<category> (category auto) — or /parts with "
        "category=<name|id>",
        defaults="description=''",
    ),
    Kind(
        name="revision",
        syntax="create <tag> [status=<name|id>]",
        where="inside a part's revs/ folder (/parts/<cat>/<ipn>/revs) — "
        "the tag is the target's last segment (a quoted tag keeps its "
        "spaces verbatim)",
        defaults="status=1 (In Progress)",
    ),
    Kind(
        name="product",
        syntax="create <name> [desc=…]",
        where="/products (the product's name is the target)",
        defaults="description=''",
    ),
    Kind(
        name="variant",
        syntax="create <name> [desc=…] [root=<segment|<ipn>/<tag>>]",
        where="inside a product (/products/<name>) — product auto",
        defaults="description=''; root=null (no root revision)",
    ),
    Kind(
        name="company",
        syntax="create <name> type=<name|id> [desc=…]",
        where="/masterdata/firms (the company's name is the target)",
        defaults="type required; description=''",
    ),
    Kind(
        name="mpn",
        syntax="create <mpn> company=<name|id> [desc=…] [url=…]",
        where="inside a part's mparts/ folder (/parts/<cat>/<ipn>/mparts)",
        defaults="company required; description=''; url=null",
    ),
    Kind(
        name="spn",
        syntax="create <spn> supplier=<name|id> [desc=…] [url=…]",
        where="inside an MPN's sparts/ folder (.../mparts/<mpn>/sparts)",
        defaults="supplier required; description=''; url=null",
    ),
    Kind(
        name="category",
        syntax="create <name> [desc=…] [active=0|1] [composite=0|1]",
        where="/masterdata/pcats (the entry's name is the target)",
        defaults="description=''; active=1; composite=0; sortorder=0",
    ),
    Kind(
        name="status",
        syntax="create <name> [desc=…] [active=0|1]",
        where="/masterdata/stats (the entry's name is the target)",
        defaults="description=''; active=1; sortorder=0",
    ),
    Kind(
        name="company-type",
        syntax="create <name> [desc=…] [active=0|1]",
        where="/masterdata/ctypes (the entry's name is the target)",
        defaults="description=''; active=1; sortorder=0",
    ),
    Kind(
        name="doc-category",
        syntax="create <name> [desc=…] [active=0|1]",
        where="/masterdata/dcats (the entry's name is the target)",
        defaults="description=''; active=1; sortorder=0",
    ),
)

# The enum kinds share one builder: (content view, has composite flag).
_ENUM_VIEWS = {
    "category": ("content/categories", True),
    "status": ("content/status", False),
    "company-type": ("content/companytypes", False),
    "doc-category": ("content/documentcategories", False),
}

# Allowed KEY=VALUE tokens per kind. The name comes from the target's last
# segment, so it is never a KV (C1: a revision takes no tag= — the tag IS
# the target; C2: mpn/spn take company=/supplier= as mandatory KVs).
_KV_KEYS = {
    "part": ("desc", "category"),
    "revision": ("status",),
    "product": ("desc",),
    "variant": ("desc", "root"),
    "company": ("type", "desc"),
    "mpn": ("company", "desc", "url"),
    "spn": ("supplier", "desc", "url"),
    "category": ("desc", "active", "composite"),
    "status": ("desc", "active"),
    "company-type": ("desc", "active"),
    "doc-category": ("desc", "active"),
}

# Help/rendering table: (parent folder, kind, last-segment meaning,
# mandatory KVs) — the derivation contract in one place (plan R2, K2).
_DERIVE_TABLE = (
    ("/parts, /parts/<cat>", "part", "IPN", "category= (outside /parts/<cat>)"),
    (".../<ipn>/revs", "revision", "tag", "- (part auto)"),
    (".../<ipn>/mparts", "mpn", "MPN number", "company="),
    (".../mparts/<mpn>/sparts", "spn", "SPN number", "supplier="),
    ("/products", "product", "name", "-"),
    ("/products/<name>", "variant", "name", "- (product auto)"),
    ("/masterdata/pcats", "category", "name", "-"),
    ("/masterdata/firms", "company", "name", "type="),
    ("/masterdata/ctypes", "company-type", "name", "-"),
    ("/masterdata/dcats", "doc-category", "name", "-"),
    ("/masterdata/stats", "status", "name", "-"),
)


# -- parsing helpers -----------------------------------------------------------


def _parse_kv(tokens, allowed, kind):
    """Parse KEY=VALUE tokens; unknown/duplicate keys and bare tokens are
    usage errors (exit 1)."""
    out = {}
    for tok in tokens:
        if "=" not in tok:
            raise UsageError(
                "expected KEY=VALUE, got '%s'" % tok,
                "create %s takes: %s"
                % (kind, ", ".join("%s=…" % k for k in allowed)),
            )
        key, value = tok.split("=", 1)
        if key not in allowed:
            raise UsageError(
                "unknown key '%s' for 'create %s'" % (key, kind),
                "valid keys: %s" % ", ".join(allowed),
            )
        if key in out:
            raise UsageError("duplicate key '%s'" % key)
        out[key] = value
    return out


def _flag01(value, key, kind):
    """A 0/1 flag value (active=, composite=); anything else is exit 1."""
    if value not in ("0", "1"):
        raise UsageError(
            "create %s %s= must be 0 or 1" % (kind, key),
            "e.g. create %s %s=1" % (kind, key),
        )
    return int(value)


def _check_mandatory(kind, kind_name, parent, kv):
    """The mandatory attributes the context cannot derive, checked BEFORE
    any network round (plan R2); the error carries the kind's exact
    syntax. Revision/variant need no check — the derivation guarantees
    the part/product context."""
    if kind_name == "part":
        if parent.kind != "category" and not (kv.get("category") or "").strip():
            raise UsageError(
                "create part needs a category",
                "syntax: %s — create inside /parts/<category> or pass "
                "category=<name|id> (parts are never created without a "
                "category)" % kind.syntax,
            )
    elif kind_name == "mpn" and not (kv.get("company") or "").strip():
        raise UsageError(
            "create mpn needs company=<name|id>",
            "syntax: %s" % kind.syntax,
        )
    elif kind_name == "spn" and not (kv.get("supplier") or "").strip():
        raise UsageError(
            "create spn needs supplier=<name|id>",
            "syntax: %s" % kind.syntax,
        )
    elif kind_name == "company" and not (kv.get("type") or "").strip():
        raise UsageError(
            "create company needs type=<name|id>",
            "syntax: %s — the known types are listed under "
            "/masterdata/ctypes (e.g. type=MAN)" % kind.syntax,
        )


# -- name resolvers (exit 3 with candidates on a miss) -------------------------


def _find_company(model, ref):
    """Resolve a company (manufacturer/supplier): name (raw or sanitized
    segment form, casefolded) or numeric ID."""
    companies = model.companies()
    hits = [c for c in companies if match_name(ref, c.get("name"))]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise NotFound(
            "company '%s' is ambiguous (candidates: %s)"
            % (
                ref,
                ", ".join("%s (id %s)" % (c.get("name"), c.get("id")) for c in hits),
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
    casefolded) or numeric ID."""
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
    a composite BOM segment `<IPN> - <Tag>` or a numeric revision ID."""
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


# -- the finisher (frozen §3.4a: caches + context + rewrite + output) ----------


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


# -- the kind handlers (name from the target, ctx = resolved parent, kv) -------


def _target_segment(name):
    """The path segment for a location rewrite after create (R3 Change 4):
    a name carrying whitespace stays VERBATIM (the quoted-name convention -
    the resolver matches the raw display form, `model.match_name`); a clean
    name keeps the sanitized-segment convention."""
    if any(c.isspace() for c in name):
        return name
    return sanitize_segment(name)


def _create_part(sess, kind, name, ctx, kv):
    model = sess.model
    cat_ref = (kv.get("category") or "").strip()
    if cat_ref:
        if cat_ref == UNCAT:
            raise UsageError(
                "create part needs a real category",
                "empty values are rejected - parts are never created "
                "without a category",
            )
        category = model.find_category(cat_ref)  # NotFound -> exit 3
    else:
        # category auto from the parent (/parts/<category>) — cmd_create
        # rejects the create earlier when neither is present
        category = ctx.get("category")
        if category is None:
            raise UsageError(
                "create part needs a category",
                "syntax: %s" % kind.syntax,
            )

    payload = {
        "ipn": name,
        "categoryId": category["id"],
        "description": kv.get("desc", ""),
    }
    result = _post_json_with_confirm(sess, "content/parts", payload)
    _finish(
        sess,
        "part",
        str((result or {}).get("ipn") or name),
        result,
        note="the server created the initial revision 'Rev. A' "
        "(status: In Progress)",
        rewrite_path="/parts/%s/%s"
        % (
            sanitize_segment(str(category.get("name"))),
            _target_segment(name),
        ),
    )


def _create_revision(sess, kind, name, ctx, kv):
    model = sess.model
    part = ctx.get("part")
    if part is None:
        raise UsageError(
            "'create revision' needs a part context",
            "create inside a part's revs/ folder "
            "(/parts/<cat>/<ipn>/revs)",
        )
    # The tag IS the target's last segment: a quoted tag keeps its spaces
    # verbatim (R3 Change 4 — `create "Rev. CLI"` stores 'Rev. CLI'); a
    # clean tag follows the sanitized-segment convention ('Rev.-B'). A
    # missing/empty tag is structurally impossible (the target must end
    # with a name segment).
    tag = name

    # User decision 2026-12-28: status default = id 1 (In Progress), the
    # same the plugin uses for its auto revision; status= overrides.
    status_id = 1
    if "status" in kv:
        status = _find_status(model, kv["status"])  # NotFound -> exit 3
        status_id = status["id"]

    payload = {
        "partId": part["id"],
        "statusId": status_id,
        "revisionTag": tag,
    }
    result = _post_json_with_confirm(sess, "content/versions", payload)
    _finish(
        sess,
        "revision",
        "%s/%s" % (part.get("ipn"), tag),
        result,
        rewrite_path="/parts/%s/%s/revs/%s"
        % (
            sanitize_segment(str((ctx.get("category") or {}).get("name"))),
            sanitize_segment(str(part.get("ipn"))),
            _target_segment(tag),
        ),
    )


def _create_product(sess, kind, name, ctx, kv):
    payload = {"name": name, "description": kv.get("desc", "")}
    result = _post_json_with_confirm(sess, "content/products", payload)
    _finish(
        sess,
        "product",
        name,
        result,
        rewrite_path="/products/%s" % _target_segment(name),
    )


def _create_variant(sess, kind, name, ctx, kv):
    model = sess.model
    product = ctx.get("product")
    if product is None:
        raise UsageError(
            "'create variant' needs a product context",
            "create inside a product (/products/<name>)",
        )

    # The root is a part REVISION id (server: Variant::createNew takes the
    # revision); null (omitted) leaves the variant without a root.
    root_id = None
    if "root" in kv:
        root = _find_revision_ref(model, kv["root"])  # NotFound -> exit 3
        root_id = root["id"]

    payload = {
        "productId": product["id"],
        "name": name,
        "description": kv.get("desc", ""),
        "revisionId": root_id,
    }
    result = _post_json_with_confirm(sess, "content/variants", payload)
    _finish(
        sess,
        "variant",
        "%s/%s" % (product.get("name"), name),
        result,
        rewrite_path="/products/%s/%s"
        % (
            sanitize_segment(str(product.get("name"))),
            _target_segment(name),
        ),
    )


def _create_company(sess, kind, name, ctx, kv):
    model = sess.model
    ctype = _find_company_type(model, kv["type"])  # NotFound -> exit 3
    payload = {
        "name": name,
        "typeId": ctype["id"],
        "description": kv.get("desc", ""),
    }
    result = _post_json_with_confirm(sess, "content/companies", payload)
    # No location rewrite: companies live in the flat /masterdata/firms
    # listing (plan §3.4a).
    _finish(sess, "company", name, result)


def _create_mpn(sess, kind, name, ctx, kv):
    model = sess.model
    part = ctx.get("part")
    if part is None:
        raise UsageError(
            "'create mpn' needs a part context",
            "create inside a part's mparts/ folder "
            "(/parts/<cat>/<ipn>/mparts)",
        )
    company = _find_company(model, kv["company"])  # NotFound -> exit 3
    payload = {
        "partId": part["id"],
        "manufacturerId": company["id"],
        "mpn": name,
        "description": kv.get("desc", ""),
        "url": kv.get("url"),
    }
    result = _post_json_with_confirm(sess, "content/partmanu", payload)
    _finish(
        sess,
        "mpn",
        name,
        result,
        rewrite_path="/parts/%s/%s/mparts/%s"
        % (
            sanitize_segment(str((ctx.get("category") or {}).get("name"))),
            sanitize_segment(str(part.get("ipn"))),
            _target_segment(name),
        ),
    )


def _create_spn(sess, kind, name, ctx, kv):
    model = sess.model
    mpn = ctx.get("mpn")
    if mpn is None:
        raise UsageError(
            "'create spn' needs an MPN context",
            "create inside an MPN's sparts/ folder "
            "(/parts/<cat>/<ipn>/mparts/<mpn>/sparts)",
        )
    supplier = _find_company(model, kv["supplier"])  # NotFound -> exit 3
    payload = {
        "mpnId": mpn["id"],
        "supplierId": supplier["id"],
        "spn": name,
        "description": kv.get("desc", ""),
        "url": kv.get("url"),
    }
    result = _post_json_with_confirm(sess, "content/partsup", payload)
    # No location rewrite: SPN rows live under the MPN's sparts/ listing
    # (plan §3.4a).
    _finish(sess, "spn", name, result)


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


# -- dispatch ------------------------------------------------------------------


_HANDLERS = {
    "part": _create_part,
    "revision": _create_revision,
    "product": _create_product,
    "variant": _create_variant,
    "company": _create_company,
    "mpn": _create_mpn,
    "spn": _create_spn,
    "category": _create_enum,
    "status": _create_enum,
    "company-type": _create_enum,
    "doc-category": _create_enum,
}


_KIND_BY_NAME = {k.name: k for k in KINDS}

# parent folder kind -> derived create kind (the parent decides the kind —
# strict mkdir semantics; the /masterdata/* folders are keyed by their
# masterdata_sub below)
_DERIVE_BY_KIND = {
    "parts": "part",
    "category": "part",
    "revs": "revision",
    "mparts": "mpn",
    "sparts": "spn",
    "products": "product",
    "product": "variant",
}

_DERIVE_BY_MD_SUB = {
    "pcats": "category",
    "firms": "company",
    "ctypes": "company-type",
    "dcats": "doc-category",
    "stats": "status",
}


def _derive_kind(parent):
    """The create kind a parent folder implies, or None when it implies
    none (hard cut — never guess; the error message points at
    'create --help')."""
    if parent.kind == "masterdata-sub":
        return _DERIVE_BY_MD_SUB.get(parent.masterdata_sub)
    return _DERIVE_BY_KIND.get(parent.kind)


def _context_note(sess, kind_name):
    """What the current location derives automatically for the kind (the
    bare-create overview's note); None when there is nothing to mark."""
    ctx = sess.resolved or {}
    if kind_name == "part":
        cat = ctx.get("category")
        return (
            "category auto: %s" % cat.get("name")
            if cat
            else "category= required at /parts"
        )
    if kind_name in ("revision", "mpn"):
        part = ctx.get("part")
        return "part auto: %s" % part.get("ipn") if part else None
    if kind_name == "variant":
        product = ctx.get("product")
        return "product auto: %s" % product.get("name") if product else None
    if kind_name == "spn":
        mpn = ctx.get("mpn")
        return "mpn auto: %s" % mpn.get("mpn") if mpn else None
    return None


def _show_context_overview(sess):
    """Bare `create` (K2): the syntax for the CURRENT location only —
    the kind derived from the location with its auto-context note.
    Locations without an implied kind point at 'create --help'."""
    pal = sess.pal
    kind_name = _derive_kind(sess.location)
    if kind_name is None:
        emit(
            sess,
            "nothing to create at %s — run 'create --help' for the "
            "derivation table (the parent folder decides the kind)"
            % sess.location.path,
            json_data={"location": sess.location.path, "derivable": False},
        )
        return
    kind = _KIND_BY_NAME[kind_name]
    note = _context_note(sess, kind_name)
    lines = [
        pal.bold("create at %s:" % sess.location.path),
        "  " + pal.blue(kind.syntax),
    ]
    if note:
        lines.append("      " + pal.dim("(%s)" % note))
    lines.append("")
    lines.append(
        pal.dim("'help create' for every context and the derivation table")
    )
    emit(
        sess,
        "\n".join(lines),
        json_data={
            "location": sess.location.path,
            "kind": kind_name,
            "syntax": kind.syntax,
            "note": note,
        },
    )


def _help_detail():
    """Static `help create` detail: the mkdir contract, the derivation
    table, per-context examples and the post-create behaviour (plan R2,
    K2). Generated from _DERIVE_TABLE + KINDS so it cannot drift."""
    lines = [
        "Creates a new object — mkdir-style: the target path's LAST SEGMENT",
        "is the new object's name and its PARENT FOLDER decides the kind.",
        "",
        "  create <target> [key=value ...]",
        "",
        "Target rules:",
        "  - the last segment is the name, the parent folder is the context",
        "    (it must exist - a missing parent exits 3 like every lookup)",
        "  - relative targets resolve against the current location (REPL);",
        "    a single-shot run starts at / (use absolute targets there)",
        "  - the target must end with a name segment: '.', '..' and a bare",
        "    'create' are rejected (exit 1)",
        "  - a name is one path segment: 'Rev.-B' (sanitized form) - or",
        "    shell-quoted with spaces, which is then taken VERBATIM:",
        '    create /parts/MAN "CLI Test Part" stores the IPN exactly as',
        "    typed (spaces included); the leading tokens are joined into",
        "    the target, the last one is the name",
        "  - KEY=VALUE tokens follow the target; unknown keys are rejected",
        "",
        "Derivation table (parent folder -> kind, last segment, required):",
    ]
    for parent, kind_name, seg, mandatory in _DERIVE_TABLE:
        lines.append(
            "  %-26s -> %-13s %-11s %s" % (parent, kind_name, seg, mandatory)
        )
    lines.append("")
    lines.append("Examples:")
    lines.append('  in /parts/MAN:        create "CLI Test Part" desc=\'10k 1%\'')
    lines.append("  in /parts/MAN:        create CLI-PART desc='10k 1%'")
    lines.append("  in .../revs:          create Rev.-B status=In Progress")
    lines.append("  in .../mparts:        create ABC-123 company=Acme")
    lines.append("  in .../mparts/<mpn>:  create SPN-99 supplier=Digi-Key")
    lines.append("  in /products:         create MC1210F-V2")
    lines.append("  in /products/<prod>:  create variant-a root=<ipn>/<tag>")
    lines.append("  in /masterdata/firms: create Acme type=MAN")
    lines.append(
        "  absolute anywhere:    create /parts/ELP/ELP-R10k-0805 desc='...'"
    )
    lines.append("")
    lines.append(
        "After a successful create the caches are cleared and, where the new "
        "object has a path (part, revision, product, variant, MPN), the "
        "location is rewritten to it ('location now: …'). 'create part' "
        "reports the server-created initial revision 'Rev. A' (the location "
        "stays on the part). Bare 'create' shows the syntax for the current "
        "location."
    )
    lines.append("")
    lines.append(
        "Changed 2026-12-29: the kind forms are gone - 'create part X', "
        "'create -o part X' and 'create revision tag=X' no longer work; the "
        "target path now carries the kind context. Reserved names: a "
        "revision tag 'bom'/'docs'/'used-in' and an MPN number 'sparts' are "
        "rejected (they would collide with sub-paths)."
    )
    return "\n".join(lines)


def cmd_create(sess, args, flags):
    # 1. bare create -> context-dependent overview (K2)
    if not args:
        _show_context_overview(sess)
        return

    # 2. the leading positional tokens form the target path; the first
    #    KEY=VALUE token starts the attribute section. A shell-quoted name
    #    with spaces is its own token (R3 Change 4): `create /parts/MAN
    #    "CLI Test Part"` joins to the target /parts/MAN/CLI Test Part and
    #    the name segment is taken verbatim (spaces included).
    tparts = []
    i = 0
    while i < len(args) and "=" not in args[i]:
        tparts.append(args[i])
        i += 1
    rest = args[i:]
    if not tparts:
        raise UsageError(
            "the first argument is the target path",
            "KEY=VALUE tokens come after the target, e.g. "
            "'create <path> desc=…'",
        )
    target = tparts[0] if len(tparts) == 1 else "/".join(tparts)

    # 3. the target must end with a name segment: '.', '..' and bare
    #    targets add no name (mkdir has nothing to create)
    tsegs = [s for s in target.split("/") if s]
    if not tsegs or tsegs[-1] in (".", ".."):
        raise UsageError(
            "the create target must end with a name segment",
            "e.g. 'create /parts/MAN/CLI-PART' or, inside /parts/MAN, "
            "'create CLI-PART'",
        )

    # 4. join onto the current location; the result is the new object's
    #    path and the parent folder decides the kind
    joined = join_path(sess.location.path, target)
    jsegs = [s for s in joined.split("/") if s]
    if not jsegs or joined == sess.location.path:
        raise UsageError(
            "the create target must name a new object",
            "'%s' resolves to the current location (%s)"
            % (target, sess.location.path),
        )
    name = jsegs[-1]
    try:
        parent = Location.parse("/" + "/".join(jsegs[:-1]))
    except ModelError as exc:
        raise UsageError(str(exc))

    kind_name = _derive_kind(parent)
    kind = _KIND_BY_NAME.get(kind_name) if kind_name else None
    if kind is None:
        raise UsageError(
            "no create kind derivable at %s" % parent.path,
            "the parent folder decides the kind - see 'create --help' "
            "for the derivation table",
        )

    # 5. keyword guards: a name that collides with a sub-path would make
    #    the object unaddressable (client-side only)
    if kind_name == "revision" and name.casefold() in ("bom", "docs", "used-in"):
        raise UsageError(
            "the revision tag '%s' is reserved" % name,
            "it would collide with the .../revs/<tag>/bom|docs|used-in "
            "sub-paths - the new revision would not be addressable",
        )
    if kind_name == "mpn" and name.casefold() == "sparts":
        raise UsageError(
            "the MPN number '%s' is reserved" % name,
            "it would collide with the .../mparts/<mpn>/sparts sub-path",
        )

    # 6. KEY=VALUE tokens (allowed keys per kind) + the mandatory
    #    attributes the context cannot derive (before any network round)
    kv = _parse_kv(rest, _KV_KEYS[kind_name], kind_name)
    _check_mandatory(kind, kind_name, parent, kv)

    # 7. the parent must exist (NotFound -> exit 3); the handlers receive
    #    (name, resolved parent context, parsed kv)
    ctx = sess.model.resolve(parent)
    _HANDLERS[kind_name](sess, kind, name, ctx, kv)


COMMANDS = [
    Command(
        name="create",
        handler=cmd_create,
        description="create a new object - mkdir-style: the target path's "
        "last segment is the name, the parent folder decides the kind",
        usage="create <target> [key=value …]",
        write=True,
        context="any",
        example=(
            "in /parts/MAN: create CLI-PART desc='10k 1%'  ·  "
            "in .../revs: create Rev.-B status=In Progress  ·  "
            "in .../mparts: create ABC-123 company=Acme  ·  "
            "absolute: create /masterdata/pcats/RES desc='resistors'"
        ),
        detail=_help_detail(),
    ),
]