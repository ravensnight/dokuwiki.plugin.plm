"""The 'create' command: new parts, revisions, products, variants,
companies, MPN/SPN links and master-data enums (round 4 creation, plan
2026-12-28 §3).

One command with a kind dispatch (precedent: `set`); the KINDS table below
is the single source of truth for the handlers, the context-dependent
overview (bare `create`) and the static `help create` detail — none of them
can drift from the others.

Short form (plan 2026-12-29 `plm-cli-create-shortform`): besides the
explicit `create <kind> …` form there is `-o/--object <kind>` and a
location-derived kind — `create CLI-PART` inside `/parts/<cat>` creates a
part, `create tag=Rev. B` inside `…/revs` creates a revision. A first token
that is exactly a kind name is ALWAYS a kind token (so `create product Foo`
inside a product creates a product, never a variant named "product");
`-o` together with a differing kind token is a conflict (exit 1).

All creates go through `POST content/<view>` with a JSON body (ContentApi
strips any `id` key). Required attributes are checked client-side (exit 1
with the syntax), names are resolved against the loaded master data
(`Model.find_*`, exit 3 with candidates on a miss), and omitted optional
attributes fall back to the documented defaults — notably `active=1` for
the enum kinds (the server would default to inactive) and revision status
id 1 (In Progress, like the plugin's auto revision).

After a successful create: caches are cleared, the context is refreshed and
— where the new object has a path — the location is rewritten to it
('location now: …', no back-stack push; frozen §6 AGENTS.md). `create part`
additionally reports the server-side auto-created initial revision 'Rev. A'
(the location stays on the part, not on the auto revision).
"""

from dataclasses import dataclass

from ..location import UNCAT, ModelError, NotFound, composite_segment, sanitize_segment
from ..session import (
    _post_json_with_confirm,
    _refresh_resolved,
    emit,
)
from .command import Command
from .errors import UsageError
from .set import _announce_move, _find_status, _rewrite_location


# -- the kind table (single source of truth: handlers + help) ------------------


@dataclass(frozen=True)
class Kind:
    name: str
    syntax: str  # exact command syntax (help + bare-create overview)
    where: str  # preferred context (help)
    defaults: str  # omitted-attribute defaults (help)


KINDS = (
    Kind(
        name="part",
        syntax="create part <ipn> [desc=…] [category=<name|id>]",
        where="/parts/<category> (category auto) — or anywhere with "
        "category=<name|id>",
        defaults="description=''",
    ),
    Kind(
        name="revision",
        syntax="create revision tag=<tag> [status=<name|id>]",
        where="inside a part (/parts/<cat>/<ipn>[/revs]) — partId auto",
        defaults="tag required; status=1 (In Progress)",
    ),
    Kind(
        name="product",
        syntax="create product <name> [desc=…]",
        where="anywhere (e.g. / or /products)",
        defaults="description=''",
    ),
    Kind(
        name="variant",
        syntax="create variant <name> [desc=…] [root=<segment|<ipn>/<tag>>]",
        where="inside a product (/products/<name>) — productId auto",
        defaults="description=''; root=null (no root revision)",
    ),
    Kind(
        name="company",
        syntax="create company <name> type=<name|id> [desc=…]",
        where="anywhere (e.g. /masterdata/firms)",
        defaults="type required; description=''",
    ),
    Kind(
        name="mpn",
        syntax="create mpn <company-name> <mpn> [desc=…] [url=…]",
        where="inside a part (/parts/<cat>/<ipn> or …/mparts) — partId auto",
        defaults="description=''; url=null",
    ),
    Kind(
        name="spn",
        syntax="create spn <supplier-name> <spn> [desc=…] [url=…]",
        where="inside an MPN (…/mparts/<mpn>) — mpnId auto",
        defaults="description=''; url=null",
    ),
    Kind(
        name="category",
        syntax="create category <name> [desc=…] [active=0|1] [composite=0|1]",
        where="anywhere (e.g. /masterdata/pcats)",
        defaults="description=''; active=1; composite=0; sortorder=0",
    ),
    Kind(
        name="status",
        syntax="create status <name> [desc=…] [active=0|1]",
        where="anywhere (e.g. /masterdata/stats)",
        defaults="description=''; active=1; sortorder=0",
    ),
    Kind(
        name="company-type",
        syntax="create company-type <name> [desc=…] [active=0|1]",
        where="anywhere (e.g. /masterdata/firms)",
        defaults="description=''; active=1; sortorder=0",
    ),
    Kind(
        name="doc-category",
        syntax="create doc-category <name> [desc=…] [active=0|1]",
        where="anywhere (e.g. /masterdata/dcats)",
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


# -- parsing helpers -----------------------------------------------------------


def _positional(tokens, count, kind, syntax):
    """Take `count` positional values (the leading tokens without '=');
    everything after them must be KEY=VALUE. Returns
    (pos1, …, posN, rest)."""
    pos = []
    rest = []
    done = False
    for tok in tokens:
        if not done and len(pos) < count and "=" not in tok:
            pos.append(tok)
            continue
        done = True
        rest.append(tok)
    if len(pos) < count:
        raise UsageError(
            "create %s is missing a positional value" % kind,
            "syntax: %s" % syntax,
        )
    return tuple(pos) + (rest,)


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


def _required(value, what, kind):
    if not value or not value.strip():
        raise UsageError(
            "create %s needs %s" % (kind, what),
            "syntax: %s" % dict((k.name, k.syntax) for k in KINDS)[kind],
        )
    return value.strip()


def _flag01(value, key, kind):
    """A 0/1 flag value (active=, composite=); anything else is exit 1."""
    if value not in ("0", "1"):
        raise UsageError(
            "create %s %s= must be 0 or 1" % (kind, key),
            "e.g. create %s %s=1" % (kind, key),
        )
    return int(value)


# -- name resolvers (exit 3 with candidates on a miss) -------------------------


def _find_company(model, ref):
    """Resolve a company (manufacturer/supplier): name (casefolded) or
    numeric ID."""
    companies = model.companies()
    hits = [
        c
        for c in companies
        if str(c.get("name") or "").casefold() == ref.casefold()
    ]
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
    """Resolve a company type: name (casefolded) or numeric ID."""
    types = model.company_types()
    hits = [
        t
        for t in types
        if str(t.get("name") or "").casefold() == ref.casefold()
    ]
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


# -- the kind handlers ---------------------------------------------------------


def _create_part(sess, kind, rest):
    model = sess.model
    ipn, rest = _positional(rest, 1, "part", kind.syntax)
    kv = _parse_kv(rest, ("desc", "category"), "part")
    ipn = _required(ipn, "an IPN", "part")

    # User decision 2026-12-28: parts are NEVER created without a category
    # — from the context (/parts/<cat>) or explicitly via category=; no
    # _uncategorized path, no silent default.
    cat_ref = kv.get("category")
    if cat_ref is not None:
        if not cat_ref.strip() or cat_ref.strip() == UNCAT:
            raise UsageError(
                "create part needs a real category",
                "empty values are rejected - parts are never created "
                "without a category",
            )
        category = model.find_category(cat_ref)  # NotFound -> exit 3
    else:
        category = (sess.resolved or {}).get("category")
        if category is None:
            raise UsageError(
                "create part needs a category",
                "cd into /parts/<category> or pass category=<name|id> - "
                "parts are never created without a category",
            )

    payload = {
        "ipn": ipn,
        "categoryId": category["id"],
        "description": kv.get("desc", ""),
    }
    result = _post_json_with_confirm(sess, "content/parts", payload)
    _finish(
        sess,
        "part",
        str((result or {}).get("ipn") or ipn),
        result,
        note="the server created the initial revision 'Rev. A' "
        "(status: In Progress)",
        rewrite_path="/parts/%s/%s"
        % (
            sanitize_segment(str(category.get("name"))),
            sanitize_segment(ipn),
        ),
    )


def _create_revision(sess, kind, rest):
    model = sess.model
    part = (sess.resolved or {}).get("part")
    if part is None:
        raise UsageError(
            "'create revision' needs a part context",
            "cd into a part (/parts/<category>/<ipn>) or its revs/ folder first",
        )
    kv = _parse_kv(rest, ("tag", "status"), "revision")

    # User decision 2026-12-28: tag= is required - there is no safe default
    # (the next letter could collide with an existing revision).
    if "tag" not in kv:
        raise UsageError(
            "create revision needs tag=<tag>",
            "there is no safe default tag (a collision is possible)",
        )
    tag = kv["tag"].strip()
    if not tag:
        raise UsageError("the revision tag must not be empty")
    if "/" in tag:
        raise UsageError(
            "the revision tag must not contain '/'",
            "path-addressing convention (the server rejects it too)",
        )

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
            sess.location.category,
            sess.location.part_ipn,
            sanitize_segment(tag),
        ),
    )


def _create_product(sess, kind, rest):
    name, rest = _positional(rest, 1, "product", kind.syntax)
    kv = _parse_kv(rest, ("desc",), "product")
    name = _required(name, "a name", "product")
    payload = {"name": name, "description": kv.get("desc", "")}
    result = _post_json_with_confirm(sess, "content/products", payload)
    _finish(
        sess,
        "product",
        name,
        result,
        rewrite_path="/products/%s" % sanitize_segment(name),
    )


def _create_variant(sess, kind, rest):
    model = sess.model
    product = (sess.resolved or {}).get("product")
    if product is None:
        raise UsageError(
            "'create variant' needs a product context",
            "cd into a product (/products/<name>) first",
        )
    name, rest = _positional(rest, 1, "variant", kind.syntax)
    kv = _parse_kv(rest, ("desc", "root"), "variant")
    name = _required(name, "a name", "variant")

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
            sanitize_segment(name),
        ),
    )


def _create_company(sess, kind, rest):
    model = sess.model
    name, rest = _positional(rest, 1, "company", kind.syntax)
    kv = _parse_kv(rest, ("type", "desc"), "company")
    name = _required(name, "a name", "company")
    if "type" not in kv or not kv["type"].strip():
        raise UsageError(
            "create company needs type=<name|id>",
            "the known types are listed under /masterdata/firms "
            "(e.g. type=MAN)",
        )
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


def _create_mpn(sess, kind, rest):
    model = sess.model
    part = (sess.resolved or {}).get("part")
    if part is None:
        raise UsageError(
            "'create mpn' needs a part context",
            "cd into a part (/parts/<category>/<ipn>) or its /mparts "
            "folder first",
        )
    company_ref, mpn, rest = _positional(rest, 2, "mpn", kind.syntax)
    kv = _parse_kv(rest, ("desc", "url"), "mpn")
    mpn = _required(mpn, "an MPN number", "mpn")
    company = _find_company(model, company_ref)  # NotFound -> exit 3
    payload = {
        "partId": part["id"],
        "manufacturerId": company["id"],
        "mpn": mpn,
        "description": kv.get("desc", ""),
        "url": kv.get("url"),
    }
    result = _post_json_with_confirm(sess, "content/partmanu", payload)
    _finish(
        sess,
        "mpn",
        mpn,
        result,
        rewrite_path="/parts/%s/%s/mparts/%s"
        % (
            sess.location.category,
            sess.location.part_ipn,
            sanitize_segment(mpn),
        ),
    )


def _create_spn(sess, kind, rest):
    model = sess.model
    mpn = (sess.resolved or {}).get("mpn")
    if mpn is None:
        raise UsageError(
            "'create spn' needs an MPN context",
            "cd into /parts/<category>/<ipn>/mparts/<mpn> first",
        )
    supplier_ref, spn, rest = _positional(rest, 2, "spn", kind.syntax)
    kv = _parse_kv(rest, ("desc", "url"), "spn")
    spn = _required(spn, "an SPN number", "spn")
    supplier = _find_company(model, supplier_ref)  # NotFound -> exit 3
    payload = {
        "mpnId": mpn["id"],
        "supplierId": supplier["id"],
        "spn": spn,
        "description": kv.get("desc", ""),
        "url": kv.get("url"),
    }
    result = _post_json_with_confirm(sess, "content/partsup", payload)
    # No location rewrite: SPN rows live under the MPN's sparts/ listing
    # (plan §3.4a).
    _finish(sess, "spn", spn, result)


def _create_enum(sess, kind, rest):
    """The four master-data enums (category, status, company-type,
    doc-category) share one builder. CLI default active=1 (user decision
    2026-12-28: an enum created inactive would be immediately unusable);
    the server defaults to inactive."""
    view, has_composite = _ENUM_VIEWS[kind.name]
    allowed = ("desc", "active") + (("composite",) if has_composite else ())
    name, rest = _positional(rest, 1, kind.name, kind.syntax)
    kv = _parse_kv(rest, allowed, kind.name)
    name = _required(name, "a name", kind.name)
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


def _available(sess):
    """(kind, note) pairs creatable at the current location; note marks
    what the context derives automatically (None when nothing to mark).
    The part kind is always available (category= overrides the context);
    revision/mpn need a part, variant a product, spn an MPN."""
    ctx = sess.resolved or {}
    part = ctx.get("part")
    out = []
    for kind in KINDS:
        if kind.name == "part":
            cat = ctx.get("category")
            note = (
                "category auto: %s" % cat.get("name")
                if cat
                else "category= required outside /parts/<category>"
            )
            out.append((kind, note))
        elif kind.name == "revision":
            if part is not None:
                out.append((kind, "part auto: %s" % part.get("ipn")))
        elif kind.name == "product":
            out.append((kind, None))
        elif kind.name == "variant":
            product = ctx.get("product")
            if product is not None:
                out.append((kind, "product auto: %s" % product.get("name")))
        elif kind.name == "company":
            out.append((kind, None))
        elif kind.name == "mpn":
            if part is not None:
                out.append((kind, "part auto: %s" % part.get("ipn")))
        elif kind.name == "spn":
            mpn = ctx.get("mpn")
            if mpn is not None:
                out.append((kind, "mpn auto: %s" % mpn.get("mpn")))
        else:  # the enum kinds: context-free
            out.append((kind, None))
    return out


def _show_context_overview(sess):
    """Bare `create`: the kinds available at the current location with
    their exact syntax (plan §3.5)."""
    pal = sess.pal
    available = _available(sess)
    lines = [pal.bold("create - available kinds here:")]
    for kind, note in available:
        lines.append("  " + pal.blue(kind.syntax))
        if note:
            lines.append("      " + pal.dim("(%s)" % note))
    lines.append("")
    lines.append(
        pal.dim("create <kind> … — or 'help create' for every kind")
    )
    emit(
        sess,
        "\n".join(lines),
        json_data=[
            {"kind": k.name, "syntax": k.syntax, "note": note}
            for k, note in available
        ],
    )


def _help_detail():
    """Static `help create` detail, generated from the KINDS table (plan
    §3.5: it can never drift from the implementation)."""
    lines = [
        "Creates a new object. Required attributes are checked at the "
        "command line (exit 1 with the syntax), names are resolved against "
        "the loaded master data (exit 3 with candidates on a miss) and "
        "omitted optional attributes fall back to the documented defaults."
    ]
    for kind in KINDS:
        lines.append("")
        lines.append("  " + kind.syntax)
        lines.append("    context: " + kind.where)
        lines.append("    defaults: " + kind.defaults)
    lines.append("")
    lines.append("Short form: the kind can be omitted when it is unambiguous.")
    lines.append("  -o/--object <kind>   explicit kind flag (e.g. 'create -o")
    lines.append("                       company ACME type=MAN')")
    lines.append("  derived from the current location:")
    for _loc, _kind in (
        ("/parts, /parts/<cat>", "part"),
        (".../<ipn>/revs", "revision"),
        (".../<ipn>/mparts", "mpn"),
        (".../mparts/<mpn>", "spn"),
        ("/products", "product"),
        ("/products/<name>", "variant"),
        ("/masterdata/pcats", "category"),
        ("/masterdata/firms", "company"),
        ("/masterdata/dcats", "doc-category"),
        ("/masterdata/stats", "status"),
    ):
        lines.append("    %-28s -> %s" % (_loc, _kind))
    lines.append("  e.g. 'create CLI-PART' in /parts/MAN creates a part,")
    lines.append("  'create tag=Rev. B' in .../revs creates a revision.")
    lines.append("")
    lines.append("Ambiguity rules:")
    lines.append("  - a first token that is exactly a kind name is ALWAYS a")
    lines.append("    kind token: 'create product Foo' inside /products/Monitor")
    lines.append("    creates a product, never a variant named 'product'")
    lines.append("    (use 'create variant product' for that).")
    lines.append("  - -o together with a differing kind token is a conflict")
    lines.append("    (exit 1): 'create revision -o part ...' is rejected.")
    lines.append("  - /masterdata/firms derives 'company' (not 'company-type');")
    lines.append("    company-type needs a token or -o.")
    lines.append("")
    lines.append(
        "After a successful create the caches are cleared and, where the new "
        "object has a path, the location is rewritten to it ('location now: "
        "…'). 'create part' reports the server-created initial revision "
        "'Rev. A' (the location stays on the part). Bare 'create' lists the "
        "kinds available at the current location."
    )
    return "\n".join(lines)


_KIND_BY_NAME = {k.name: k for k in KINDS}

# location kind -> derived create kind (plan B derivation table; the four
# /masterdata/* locations are keyed by their masterdata_sub below)
_DERIVE_BY_KIND = {
    "parts": "part",
    "category": "part",
    "revs": "revision",
    "mparts": "mpn",
    "mpn": "spn",
    "products": "product",
    "product": "variant",
}

_DERIVE_BY_MD_SUB = {
    "pcats": "category",
    "firms": "company",
    "dcats": "doc-category",
    "stats": "status",
}


def _derive_kind(sess):
    """The create kind implied by the current location, or None when the
    location does not imply one (hard cut — never guess; the error message
    points at the explicit forms)."""
    loc = sess.location
    if loc.kind == "masterdata-sub":
        return _DERIVE_BY_MD_SUB.get(loc.masterdata_sub)
    return _DERIVE_BY_KIND.get(loc.kind)


def cmd_create(sess, args, flags):
    obj = flags.get("object")
    if not args and obj is None:
        _show_context_overview(sess)
        return

    # 1. kind token: a first positional that is exactly a kind name always
    #    wins (documented ambiguity rule: `create product Foo` in a product
    #    context creates a product, not a variant named "product")
    kind_name = None
    rest = args
    if args and args[0] in _KIND_BY_NAME:
        kind_name = args[0]
        rest = args[1:]

    # 2. -o/--object: validated against KINDS; a kind token that differs
    #    from -o is a conflict (the short form exists for derived kinds,
    #    not to override an explicit token)
    if obj is not None:
        if obj not in _KIND_BY_NAME:
            raise UsageError(
                "unknown create object '%s'" % obj,
                "kinds: %s" % ", ".join(k.name for k in KINDS),
            )
        if kind_name is not None and kind_name != obj:
            raise UsageError(
                "conflicting kind: token '%s' and -o %s" % (kind_name, obj),
                "use one form only: 'create %s ...' or 'create -o %s ...'"
                % (kind_name, obj),
            )
        kind_name = obj

    # 3. neither token nor -o: derive the kind from the location (all
    #    remaining args are positional/KVs); no derivation -> hard cut
    if kind_name is None:
        kind_name = _derive_kind(sess)
        if kind_name is None:
            raise UsageError(
                "no create kind derivable at %s" % sess.location.path,
                "pass the kind explicitly ('create <kind> ...') or "
                "-o <kind> (see 'help create' for the table)",
            )

    _HANDLERS[kind_name](sess, _KIND_BY_NAME[kind_name], rest)


COMMANDS = [
    Command(
        name="create",
        handler=cmd_create,
        description="create a part, revision, product, variant, company, "
        "MPN/SPN link or master-data entry",
        usage="create [path] [-o <kind>] [<kind>] …",
        write=True,
        path_first=True,
        context="any",
        flags=(("object", True, None, "o"),),
        example=(
            "create part RES-10k-0402 desc='10k 1%'  ·  "
            "create revision tag=Rev. B status=In Progress  ·  "
            "create category ELP active=1  ·  "
            "in /parts/RES: create RES-10k-0402 desc='10k 1%'  ·  "
            "create -o company ACME type=MAN"
        ),
        detail=_help_detail(),
    ),
]