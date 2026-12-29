"""The 'delete' command: removes created objects (round 4, plan
2026-12-28 §3.4).

Mirrors `create` 1:1 — the same kind table shape, the same context
derivation, the same resolver conventions (exit 1 with the syntax for
missing attributes, exit 3 with candidates on a name miss). The target is
always resolved to its numeric id first; the delete itself is
`DELETE content/<view>/<id>` (the server answers null).

Because a delete is destructive and irreversible, single-shot runs
require the `--yes` flag (exit 1 with a hint otherwise); in the REPL the
command confirms with a question naming the object and any cascade
(`Proceed? [y/N]`), which `--yes` also skips.

Server-side cascade behaviour (verified 2026-12-29 against the plugin
source; SQLite foreign-key enforcement is OFF, so only the explicit PHP
cascades apply):
- part  → all of its revisions are deleted first (PlmMgrParts::delete);
  revisions that root a variant leave a rootless variant row (server
  behaviour, not a CLI fix).
- mpn   → its SPN rows are deleted first (PlmMgrPartManufacturer::delete).
- product / company / category / enums → the server does NOT cascade:
  variant rows of a deleted product, MPN/SPN rows referencing a deleted
  company and parts in a deleted category are left behind (server
  behaviour; the CLI warns where the count is known).

After a successful delete: caches are cleared; when the current location
pointed at the deleted object (or below it) the location is rewritten to
the parent ('location now: …', validated, no back-stack push — frozen
§6 AGENTS.md), otherwise the context is refreshed in place.
"""

from dataclasses import dataclass

from ..location import ModelError, NotFound, sanitize_segment
from ..session import (
    _delete_with_confirm,
    _refresh_resolved,
    emit,
)
from .command import Command
from .create import _find_company, _find_company_type
from .errors import UsageError
from .set import _announce_move, _find_status, _rewrite_location


# -- the kind table (single source of truth: handlers + help) ------------------


@dataclass(frozen=True)
class Kind:
    name: str
    syntax: str  # exact command syntax (help + bare-delete overview)
    where: str  # preferred context (help)
    note: str  # cascade / limitation (help)


KINDS = (
    Kind(
        name="part",
        syntax="delete part <ipn> [category=<name|id>]",
        where="/parts/<category> (category auto) — or anywhere with "
        "category=<name|id>",
        note="deletes all of the part's revisions; a revision that roots a "
        "variant leaves a rootless variant row (server behaviour)",
    ),
    Kind(
        name="revision",
        syntax="delete revision [tag]",
        where="inside a part or revision — partId auto; [tag] defaults to "
        "the current revision",
        note="deletes only the revision",
    ),
    Kind(
        name="product",
        syntax="delete product <name>",
        where="anywhere (e.g. / or /products)",
        note="the server does NOT delete the product's variant rows "
        "(they become orphans)",
    ),
    Kind(
        name="variant",
        syntax="delete variant [name]",
        where="inside a product (/products/<name>) — productId auto; "
        "[name] defaults to the current variant",
        note="deletes only the variant",
    ),
    Kind(
        name="company",
        syntax="delete company <name>",
        where="anywhere (e.g. /masterdata/firms)",
        note="the server does NOT delete the MPN/SPN rows referencing the "
        "company",
    ),
    Kind(
        name="mpn",
        syntax="delete mpn <mpn>",
        where="inside a part (/parts/<cat>/<ipn> or …/mparts) — partId auto",
        note="deletes the MPN row and its SPN rows",
    ),
    Kind(
        name="spn",
        syntax="delete spn <spn>",
        where="inside an MPN (…/mparts/<mpn>) — mpnId auto",
        note="deletes only the SPN row",
    ),
    Kind(
        name="category",
        syntax="delete category <name>",
        where="anywhere (e.g. /masterdata/part-cats)",
        note="the server does NOT re-categorise the parts in the category",
    ),
    Kind(
        name="status",
        syntax="delete status <name>",
        where="anywhere (e.g. /masterdata/stats)",
        note="deletes the enum row",
    ),
    Kind(
        name="company-type",
        syntax="delete company-type <name>",
        where="anywhere (e.g. /masterdata/firms)",
        note="the server does NOT re-type the companies of this type",
    ),
    Kind(
        name="doc-category",
        syntax="delete doc-category <name>",
        where="anywhere (e.g. /masterdata/doc-cats)",
        note="deletes the enum row",
    ),
)

# The enum kinds share one DELETE view.
_ENUM_VIEWS = {
    "category": "content/categories",
    "status": "content/status",
    "company-type": "content/companytypes",
    "doc-category": "content/documentcategories",
}


# -- parsing helpers (delete wording; create's are verb-bound) -----------------


def _one_positional(tokens, kind, required):
    """Take at most one positional value; everything after the first KEY=
    token is `rest`. Returns (positional_or_None, rest)."""
    pos = []
    rest = []
    done = False
    for tok in tokens:
        if not done and "=" not in tok:
            pos.append(tok)
            continue
        done = True
        rest.append(tok)
    if len(pos) > 1:
        raise UsageError(
            "delete %s takes at most one positional value" % kind.name,
            "syntax: %s" % kind.syntax,
        )
    if not pos and required:
        raise UsageError(
            "delete %s is missing a positional value" % kind.name,
            "syntax: %s" % kind.syntax,
        )
    return (pos[0] if pos else None), rest


def _parse_kv(tokens, allowed, kind):
    """Parse KEY=VALUE tokens; unknown/duplicate keys and bare tokens are
    usage errors (exit 1)."""
    out = {}
    for tok in tokens:
        if "=" not in tok:
            raise UsageError(
                "expected KEY=VALUE, got '%s'" % tok,
                "delete %s takes: %s"
                % (kind.name, ", ".join("%s=…" % k for k in allowed) or "nothing"),
            )
        key, value = tok.split("=", 1)
        if key not in allowed:
            raise UsageError(
                "unknown key '%s' for 'delete %s'" % (key, kind.name),
                "valid keys: %s" % ", ".join(allowed),
            )
        if key in out:
            raise UsageError("duplicate key '%s'" % key)
        out[key] = value
    return out


def _reject_kv(tokens, kind):
    if tokens:
        raise UsageError(
            "delete %s takes no KEY=VALUE arguments" % kind.name,
            "syntax: %s" % kind.syntax,
        )


# -- name resolvers -------------------------------------------------------------


def _find_spn(rows, ref):
    """Resolve an SPN row of an MPN: the SPN number is primary, the numeric
    row ID the fallback (mirrors Model.find_mpn, which matches the 'mpn'
    field)."""
    hits = [s for s in rows if str(s.get("spn") or "").casefold() == ref.casefold()]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise NotFound(
            "SPN '%s' is ambiguous (candidates: %s)"
            % (
                ref,
                ", ".join("%s (id %s)" % (s.get("spn"), s.get("id")) for s in hits),
            )
        )
    if ref.isdigit():
        for s in rows:
            if str(s.get("id")) == ref:
                return s
        raise NotFound("no SPN row with id %s" % ref)
    raise NotFound(
        "no SPN '%s' (known: %s)"
        % (ref, ", ".join(str(s.get("spn")) for s in rows) or "-")
    )


# -- the delete target ----------------------------------------------------------


@dataclass
class Target:
    view: str  # content view for the DELETE route (content/<view>/<id>)
    id: object
    label: str
    prompt_suffix: str = ""  # appended to the REPL question (cascade note)
    note: str = None  # success-message addendum (dim)
    fallback_path: str = None  # location rewrite after the delete


# -- the kind handlers ----------------------------------------------------------


def _delete_part(sess, kind, rest):
    model = sess.model
    ipn, rest = _one_positional(rest, kind, required=True)
    kv = _parse_kv(rest, ("category",), kind)
    ipn = ipn.strip()
    if not ipn:
        raise UsageError("delete part needs an IPN", "syntax: %s" % kind.syntax)

    # Same category derivation as create: explicit category= or the context
    # (/parts/<cat>); nowhere else — a part is always found by (cat, ipn).
    cat_ref = kv.get("category")
    if cat_ref is not None:
        category = model.find_category(cat_ref)  # NotFound -> exit 3
        if category is None:
            raise UsageError(
                "delete part needs a real category",
                "empty values are rejected",
            )
    else:
        category = (sess.resolved or {}).get("category")
    if category is None:
        raise UsageError(
            "delete part needs a category",
            "cd into /parts/<category> or pass category=<name|id>",
        )

    part = model.find_part_in_category(category["id"], ipn)  # NotFound -> 3
    revs = [r for r in model.versions() if r.get("part_id") == part["id"]]
    suffix = ""
    note = None
    if revs:
        suffix = " — this also deletes its %d revision(s)" % len(revs)
        note = "all %d revision(s) were deleted with it" % len(revs)

    fallback = None
    ctx_part = (sess.resolved or {}).get("part")
    if ctx_part is not None and ctx_part.get("id") == part["id"]:
        fallback = "/parts/%s" % sanitize_segment(str(category.get("name")))

    return Target(
        "content/parts",
        part["id"],
        str(part.get("ipn") or ipn),
        suffix,
        note,
        fallback,
    )


def _delete_revision(sess, kind, rest):
    model = sess.model
    ctx = sess.resolved or {}
    part = ctx.get("part")
    if part is None:
        raise UsageError(
            "'delete revision' needs a part context",
            "cd into a part (/parts/<category>/<ipn>) or the revision "
            "first",
        )
    tag, rest = _one_positional(rest, kind, required=False)
    _reject_kv(rest, kind)

    revision = ctx.get("revision")
    if tag is not None:
        tag = tag.strip()
        if not tag:
            raise UsageError("the revision tag must not be empty")
        if "/" in tag:
            raise UsageError(
                "the revision tag must not contain '/'",
                "path-addressing convention (the server rejects it too)",
            )
        # find_revision matches against the sanitized tag (the same
        # convention model.resolve uses), so the display form ("Rev. A")
        # and the segment form both work.
        revision = model.find_revision(part["id"], sanitize_segment(tag))
    elif revision is None:
        raise UsageError(
            "delete revision needs a tag",
            "syntax: delete revision <tag> — or cd into the revision first",
        )

    label = "%s/%s" % (part.get("ipn"), revision.get("revisionTag"))
    fallback = None
    if ctx.get("revision") is not None and ctx["revision"].get("id") == revision["id"]:
        fallback = "/parts/%s/%s" % (sess.location.category, sess.location.part_ipn)
    return Target("content/versions", revision["id"], label, "", None, fallback)


def _delete_product(sess, kind, rest):
    model = sess.model
    name, rest = _one_positional(rest, kind, required=True)
    _reject_kv(rest, kind)
    product = model.find_product(name.strip())  # NotFound -> exit 3

    vcount = len(model.variants_for_product(product["id"]))
    suffix = ""
    note = None
    if vcount:
        suffix = " — this does NOT delete its %d variant row(s) " \
                 "(server behaviour)" % vcount
        note = "%d variant row(s) were left behind (server behaviour)" % vcount

    fallback = None
    ctx_product = (sess.resolved or {}).get("product")
    if ctx_product is not None and ctx_product.get("id") == product["id"]:
        fallback = "/products"
    return Target(
        "content/products", product["id"], str(product.get("name") or name),
        suffix, note, fallback,
    )


def _delete_variant(sess, kind, rest):
    model = sess.model
    ctx = sess.resolved or {}
    product = ctx.get("product")
    if product is None:
        raise UsageError(
            "'delete variant' needs a product context",
            "cd into a product (/products/<name>) first",
        )
    name, rest = _one_positional(rest, kind, required=False)
    _reject_kv(rest, kind)

    variant = ctx.get("variant")
    if name is not None:
        variant = model.find_variant(product["id"], name.strip())  # NotFound -> 3
    elif variant is None:
        raise UsageError(
            "delete variant needs a name",
            "syntax: delete variant <name> — or cd into the variant first",
        )

    label = "%s/%s" % (product.get("name"), variant.get("name"))
    fallback = None
    if ctx.get("variant") is not None and ctx["variant"].get("id") == variant["id"]:
        fallback = "/products/%s" % sanitize_segment(str(product.get("name")))
    return Target("content/variants", variant["id"], label, "", None, fallback)


def _delete_company(sess, kind, rest):
    model = sess.model
    name, rest = _one_positional(rest, kind, required=True)
    _reject_kv(rest, kind)
    company = _find_company(model, name.strip())  # NotFound -> exit 3
    # No location rewrite: companies live in the flat /masterdata/firms
    # listing. The MPN/SPN rows referencing the company are NOT deleted by
    # the server (see the kind note).
    return Target("content/companies", company["id"], str(company.get("name") or name))


def _delete_mpn(sess, kind, rest):
    model = sess.model
    ctx = sess.resolved or {}
    part = ctx.get("part")
    if part is None:
        raise UsageError(
            "'delete mpn' needs a part context",
            "cd into a part (/parts/<category>/<ipn>) or its /mparts "
            "folder first",
        )
    mpn_ref, rest = _one_positional(rest, kind, required=True)
    _reject_kv(rest, kind)

    rows = model.part_manufacturers(part["id"])
    row = model.find_mpn(rows, mpn_ref.strip())  # NotFound -> exit 3
    spn_count = len(model.mpn_suppliers(row["id"]))
    suffix = ""
    note = None
    if spn_count:
        suffix = " — this also deletes its %d supplier row(s)" % spn_count
        note = "its %d supplier row(s) were deleted with it" % spn_count

    fallback = None
    if ctx.get("mpn") is not None and ctx["mpn"].get("id") == row["id"]:
        fallback = "/parts/%s/%s" % (sess.location.category, sess.location.part_ipn)
    return Target(
        "content/partmanu", row["id"], str(row.get("mpn") or mpn_ref),
        suffix, note, fallback,
    )


def _delete_spn(sess, kind, rest):
    model = sess.model
    mpn = (sess.resolved or {}).get("mpn")
    if mpn is None:
        raise UsageError(
            "'delete spn' needs an MPN context",
            "cd into /parts/<category>/<ipn>/mparts/<mpn> first",
        )
    spn_ref, rest = _one_positional(rest, kind, required=True)
    _reject_kv(rest, kind)

    rows = model.mpn_suppliers(mpn["id"])
    row = _find_spn(rows, spn_ref.strip())  # NotFound -> exit 3
    # No location rewrite: SPN rows have no location of their own (the
    # sparts listing shows them under the MPN).
    return Target("content/partsup", row["id"], str(row.get("spn") or spn_ref))


def _delete_enum(sess, kind, rest):
    """The four master-data enums (category, status, company-type,
    doc-category) share one builder."""
    model = sess.model
    name, rest = _one_positional(rest, kind, required=True)
    _reject_kv(rest, kind)
    name = name.strip()
    if not name:
        raise UsageError("delete %s needs a name" % kind.name, "syntax: %s" % kind.syntax)

    if kind.name == "category":
        obj = model.find_category(name)
        if obj is None:
            raise NotFound("no category named '%s'" % name)
    elif kind.name == "status":
        obj = _find_status(model, name)  # NotFound -> exit 3
    elif kind.name == "company-type":
        obj = _find_company_type(model, name)  # NotFound -> exit 3
    else:  # doc-category
        obj = model.find_doc_category(name)  # NotFound -> exit 3

    fallback = None
    if kind.name == "category":
        # Deleting the category the current location hangs under invalidates
        # the path (parts are NOT re-categorised by the server).
        ctx_cat = (sess.resolved or {}).get("category")
        if ctx_cat is not None and ctx_cat.get("id") == obj["id"]:
            fallback = "/parts"
    # The other enums live in flat listings (no rewrite).
    return Target(_ENUM_VIEWS[kind.name], obj["id"], str(obj.get("name") or name),
                  "", None, fallback)


# -- dispatch ------------------------------------------------------------------


_HANDLERS = {
    "part": _delete_part,
    "revision": _delete_revision,
    "product": _delete_product,
    "variant": _delete_variant,
    "company": _delete_company,
    "mpn": _delete_mpn,
    "spn": _delete_spn,
    "category": _delete_enum,
    "status": _delete_enum,
    "company-type": _delete_enum,
    "doc-category": _delete_enum,
}


def _available(sess):
    """(kind, note) pairs deletable at the current location; note marks
    what the context derives automatically. Mirrors create's availability
    (the same contexts derive the same ids)."""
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
    """Bare `delete`: the kinds deletable at the current location with
    their exact syntax (mirrors bare `create`)."""
    pal = sess.pal
    available = _available(sess)
    lines = [pal.bold("delete - available kinds here:")]
    for kind, note in available:
        lines.append("  " + pal.blue(kind.syntax))
        if note:
            lines.append("      " + pal.dim("(%s)" % note))
    lines.append("")
    lines.append(
        pal.dim(
            "delete <kind> … — or 'help delete' for every kind "
            "(single-shot needs --yes)"
        )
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
    """Static `help delete` detail, generated from the KINDS table (it can
    never drift from the implementation)."""
    lines = [
        "Deletes an existing object. The target is resolved first (exit 1 "
        "with the syntax for a missing attribute, exit 3 with candidates on "
        "a name miss); single-shot runs require --yes (a delete is "
        "irreversible), the REPL confirms with 'Proceed? [y/N]'.",
    ]
    for kind in KINDS:
        lines.append("")
        lines.append("  " + kind.syntax)
        lines.append("    context: " + kind.where)
        lines.append("    note: " + kind.note)
    lines.append("")
    lines.append(
        "Server cascades (verified): a part delete removes all of its "
        "revisions; an MPN delete removes its SPN rows. The server does "
        "NOT cascade otherwise (SQLite FK enforcement is off): variant "
        "rows of a deleted product, MPN/SPN rows referencing a deleted "
        "company and parts in a deleted category are left behind. "
        "Deleting the object of the current location moves you to its "
        "parent ('location now: …')."
    )
    return "\n".join(lines)


def cmd_delete(sess, args, flags):
    if not args:
        _show_context_overview(sess)
        return
    name = args[0]
    kind = None
    for k in KINDS:
        if k.name == name:
            kind = k
            break
    # --yes gate BEFORE the location resolution: a single-shot delete without
    # --yes fails on the flag, never on the (possibly unreachable) server.
    # (An unknown kind surfaces through the location error first — the kind
    # is only parsed once the path is known, same as every other write
    # command.)
    confirmed = bool(flags.get("yes"))
    if sess.confirm is None and not confirmed:
        raise UsageError(
            "delete is destructive — single-shot needs --yes",
            "e.g. plm delete /parts/<category> part <ipn> --yes",
        )

    if kind is None:
        raise UsageError(
            "unknown delete kind '%s'" % name,
            "kinds: %s" % ", ".join(k.name for k in KINDS),
        )

    target = _HANDLERS[name](sess, kind, args[1:])

    prompt = None
    if sess.confirm is not None and not confirmed:
        prompt = "delete %s '%s' (id %s)%s?" % (
            kind.name,
            target.label,
            target.id,
            target.prompt_suffix,
        )

    _delete_with_confirm(sess, "%s/%s" % (target.view, target.id), prompt)

    # -- post-delete finish (frozen §6: caches + context/rewrite + output) --
    model, pal = sess.model, sess.pal
    model.client.clear_caches()

    text = pal.green("deleted %s " % kind.name) + pal.blue("'%s'" % target.label)
    text += pal.dim(" (id %s)" % target.id)
    if target.note:
        text += "\n" + pal.dim(target.note)

    if target.fallback_path is not None:
        try:
            new = _rewrite_location(sess, target.fallback_path)
        except ModelError:
            new = None
        text = _announce_move(text, pal, new)
    else:
        _refresh_resolved(sess)

    emit(
        sess,
        text,
        json_data={
            "kind": kind.name,
            "id": target.id,
            "label": target.label,
            "note": target.note,
        },
    )


COMMANDS = [
    Command(
        name="delete",
        handler=cmd_delete,
        description="delete a part, revision, product, variant, company, "
        "MPN/SPN link or master-data entry (single-shot: --yes)",
        usage="delete [path] <kind> [<segment>]",
        write=True,
        path_first=True,
        context="any",
        flags=(("yes", False, False),),
        example=(
            "delete /parts/ELP part ELP-R10k-0805-0.125W --yes  ·  "
            "delete revision Rev. B  ·  delete category ELP --yes"
        ),
        detail=_help_detail(),
    ),
]