"""The 'set' command: change one attribute of the current object — part,
revision, document, product, variant, BOM node, MPN row or master-data
enum entry (round 3 write commands, plan 2026-12-26 §set; round 4
Step 4, plan 2026-12-28 §6.2: master-data enums; plan A2
2026-12-29 §commit-3: MPN rows).

The subcommands depend on the current object (sess.location.kind):

  part     /parts/<cat>/<ipn>              set desc <text> | ipn=<new> | category=<name|id>
  revision /parts/<cat>/<ipn>/revs/<tag>   set rohs|reach status=<s> [comment=<c>] | tag=<t> | status=<name|id>
  document …/revs/<tag>/docs/<cat>/<doc>   set category=<name|id> | fileName=<name>
  product  /products/<name>                set desc <text> | name=<new>
  variant  /products/<prod>/<variant>      set desc <text> | name=<new>
  bom      /bom/<root>/<child>[/...]       set qty=<n> | designators=<D1,D2> | variants=<NAME,...>
                                      (the attributes of the BOM link to
                                      the node you stand on; the parent is
                                      the node above it in the path)
  mpn      /parts/<cat>/<ipn>/mparts/<mpn>  set desc <text> | url=<url> | mpn=<new> | company=<name|id>
                                      (the manufacturer part row itself;
                                      its supplier rows live below at /sparts)
  masterdata-entry /masterdata/<sub>/<name>  set name=<new> | desc <text> | active=0|1 | sortorder=<n>
                                      (part categories also: composite=0|1,
                                      rohsRequired=0|1, reachRequired=0|1;
                                      companies have no active/sortorder)

PUT semantics (verified against the plugin): the part, product and
company PUTs are NOT partial - the live object is GET-ted first and the
full payload is sent; the revision, document, variant, MPN and
master-data enum PUTs are partial
(only the changed keys — the enum services guard every field with
isset(), the category service reads `name` unguarded, so the live name
rides along unchanged to keep the payload notice-free; the MPN PUT
always carries the (possibly unchanged) mpn number because the server
reads it unguarded and requires a non-empty value). tag=/ipn=/category=
(part), name= (product/variant/master-data entry) and mpn= (MPN row)
rewrite the session location to the new (sanitized) path; every
successful write clears the session caches (AGENTS.md §6).
"""

from ..api import ApiError
from ..location import (
    MASTERDATA_SUBS,
    UNCAT,
    Location,
    ModelError,
    NotFound,
    sanitize_segment,
)
from ..model import match_name
from ..session import (
    COMPLIANCE_STATUSES,
    _put_with_confirm,
    _refresh_resolved,
    emit,
)
from .assign import _node_label, _resolve_variant
from .command import Command
from .errors import UsageError

# The valid subcommands per context (named in the usage errors).
_PART_SUBS = ("desc", "ipn", "category")
_REV_SUBS = ("rohs", "reach", "tag", "status")
_DOC_SUBS = ("category", "fileName")
_PROD_SUBS = ("desc", "name")
_VAR_SUBS = ("desc", "name")
_BOM_SUBS = ("qty", "designators", "variants")
_MPN_SUBS = ("desc", "url", "mpn", "company")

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


# -- parsing helpers ----------------------------------------------------------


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


# -- the three context handlers ------------------------------------------------


def _set_part(sess, args):
    model, pal = sess.model, sess.pal
    sub, rest = _subcommand(_normalize(args, _PART_SUBS), _PART_SUBS, "a part")
    part = sess.resolved["part"]
    part_id = part.get("id")

    if sub == "desc":
        text = " ".join(rest).strip()
        if not text:
            raise UsageError("set desc needs text", "e.g. set desc 10k resistor 1%")
        changes = {"description": text}
    else:
        value = _single_value(sub, rest)
        if not value.strip():
            raise UsageError("set %s needs a value" % sub)
        if sub == "ipn":
            changes = {"ipn": value}
        else:  # category
            if value == UNCAT or not value.strip():
                raise UsageError(
                    "the category cannot be cleared via the API",
                    "set it to an existing category instead "
                    "(empty values are rejected)",
                )
            cat = model.find_category(value)  # NotFound -> exit 3
            changes = {"categoryId": cat["id"]}

    # The part PUT is NOT partial (PlmMgrParts::update always writes ipn,
    # description and categoryId): GET the live part and send the full
    # payload with the changed field.
    live = model.client.get("content/parts/%s" % part_id)
    payload = {
        "id": part_id,
        "ipn": live.get("ipn"),
        "description": live.get("description") or "",
        "categoryId": live.get("categoryId"),
    }
    payload.update(changes)
    result = _put_with_confirm(sess, "content/parts/%s" % part_id, payload)
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated ")
        + pal.blue(str(payload["ipn"]))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in changes.items())
    )
    if "ipn" in changes or "categoryId" in changes:
        new = None
        cat = model.category_by_id(payload["categoryId"])
        cat_name = (cat or {}).get("name")
        if cat_name:
            try:
                new = _rewrite_location(
                    sess,
                    "/parts/%s/%s"
                    % (
                        sanitize_segment(cat_name),
                        sanitize_segment(str(payload["ipn"])),
                    ),
                )
            except ModelError:
                new = None
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)


def _set_revision(sess, args):
    model, pal = sess.model, sess.pal
    sub, rest = _subcommand(_normalize(args, _REV_SUBS), _REV_SUBS, "a revision")
    rev = sess.resolved["revision"]
    payload = {}
    new_tag = None

    if sub in ("rohs", "reach"):
        kv = _kv(rest, ("status", "comment"), sub)
        if not kv:
            raise UsageError(
                "'set %s' needs at least one of status=, comment=" % sub,
                "e.g. set %s status=reviewed_conform comment=checked" % sub,
            )
        status = kv.get("status")
        if status is not None:
            if status not in COMPLIANCE_STATUSES:
                raise UsageError(
                    "invalid status '%s'" % status,
                    "valid: %s" % ", ".join(COMPLIANCE_STATUSES),
                )
            payload[sub + "Status"] = status
        if "comment" in kv:
            payload[sub + "Comment"] = kv["comment"]
        # reviewed_conform/non_conform require a comment - the server
        # enforces that (exit 4 with its message), no client pre-check.
    elif sub == "tag":
        value = _single_value(sub, rest)
        if not value.strip():
            raise UsageError("the revision tag must not be empty")
        if "/" in value:
            raise UsageError(
                "the revision tag must not contain '/'",
                "path-addressing convention (the server rejects it too)",
            )
        payload = {"revisionTag": value}
        new_tag = value
    else:  # status
        value = _single_value(sub, rest)
        if not value.strip():
            raise UsageError("set status needs a name or id")
        status = _find_status(model, value)  # NotFound -> exit 3
        payload = {"statusId": status["id"]}

    # The revision PUT is partial: only the changed keys are sent.
    result = _put_with_confirm(
        sess, "content/versions/%s" % rev.get("id"), payload
    )
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated ")
        + pal.blue("%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag")))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in payload.items())
    )
    if new_tag is not None:
        new = None
        try:
            new = _rewrite_location(
                sess,
                "/parts/%s/%s/revs/%s"
                % (
                    sess.location.category,
                    sess.location.part_ipn,
                    sanitize_segment(new_tag),
                ),
            )
        except ModelError:
            new = None
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)


def _set_document(sess, args):
    model, pal = sess.model, sess.pal
    sub, rest = _subcommand(_normalize(args, _DOC_SUBS), _DOC_SUBS, "a document")
    rev = sess.resolved["revision"]
    doc = sess.resolved["document"]
    value = _single_value(sub, rest)

    if sub == "category":
        if value == UNCAT or not value.strip():
            raise UsageError(
                "the category cannot be cleared via the API",
                "set it to an existing category instead "
                "(empty values are rejected)",
            )
        cat = model.find_doc_category(value)  # NotFound -> exit 3
        payload = {"categoryId": cat["id"]}
    else:  # fileName
        if not value.strip():
            raise UsageError("fileName must not be empty")
        payload = {"fileName": value}

    # The document PUT is partial: only the changed keys are sent.
    result = _put_with_confirm(
        sess,
        "documents/%s/%s" % (rev.get("id"), doc.get("id")),
        payload,
    )
    model.client.clear_caches()
    _refresh_resolved(sess)
    emit(
        sess,
        pal.green("updated ")
        + pal.blue(str(doc.get("fileName")))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in payload.items()),
        json_data=result,
    )


def _set_product(sess, args):
    model, pal = sess.model, sess.pal
    sub, rest = _subcommand(_normalize(args, _PROD_SUBS), _PROD_SUBS, "a product")
    product = sess.resolved["product"]
    product_id = product.get("id")

    if sub == "desc":
        text = " ".join(rest).strip()
        if not text:
            raise UsageError(
                "set desc needs text",
                "e.g. set desc a bench power supply",
            )
        changes = {"description": text}
    else:  # name
        value = _single_value(sub, rest)
        if not value.strip():
            raise UsageError("set name needs a value")
        changes = {"name": value}

    # The product PUT is NOT partial (PlmMgrProducts::update always writes
    # name + description): GET the live product and send the full payload
    # with the changed field (same pattern as the part PUT).
    live = model.client.get("content/products/%s" % product_id)
    payload = {
        "id": product_id,
        "name": live.get("name"),
        "description": live.get("description") or "",
    }
    payload.update(changes)
    result = _put_with_confirm(
        sess, "content/products/%s" % product_id, payload
    )
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated ")
        + pal.blue(str(payload["name"]))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in changes.items())
    )
    if "name" in changes:
        try:
            new = _rewrite_location(
                sess, "/products/%s" % sanitize_segment(str(payload["name"]))
            )
        except ModelError:
            new = None
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)


def _set_variant(sess, args):
    model, pal = sess.model, sess.pal
    sub, rest = _subcommand(_normalize(args, _VAR_SUBS), _VAR_SUBS, "a variant")
    variant = sess.resolved["variant"]
    variant_id = variant.get("id")

    if sub == "desc":
        text = " ".join(rest).strip()
        if not text:
            raise UsageError(
                "set desc needs text",
                "e.g. set desc the Euro mains variant",
            )
        payload = {"description": text}
    else:  # name
        value = _single_value(sub, rest)
        if not value.strip():
            raise UsageError("set name needs a value")
        payload = {"name": value}

    # The variant PUT is partial (PlmMgrVariants::update guards every key
    # with isset()): only the changed keys are sent.
    result = _put_with_confirm(
        sess, "content/variants/%s" % variant_id, payload
    )
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated ")
        + pal.blue(str(payload.get("name") or variant.get("name")))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in payload.items())
    )
    if "name" in payload:
        try:
            new = _rewrite_location(
                sess,
                "/products/%s/%s"
                % (
                    sess.location.product_name,
                    sanitize_segment(str(payload["name"])),
                ),
            )
        except ModelError:
            new = None
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)


def _bom_parent_and_node(sess):
    """The (parent, node) pair of the current BOM location: the path link
    whose parent is the node above it in the path. UsageError at the BOM
    root — there the current object IS the revision (its attributes are
    set on the revision path), the BOM link attributes live one level
    down. A node with several parents is edited on the link to the PATH
    parent (/bom/<root>/<A>/<B> → the A→B link)."""
    loc, model, ctx = sess.location, sess.model, sess.resolved
    node = ctx.get("bom_node")
    if node is None:
        raise UsageError(
            "the BOM root node has no BOM link attributes to set",
            "cd below the root (…/<root>/<child>) to set quantity, "
            "designators or variants of that link — at the root the "
            "current object is the revision itself",
        )
    parent = ctx.get("bom_root_node")
    parent_id = ctx["root_revision_id"]
    for seg in loc.bom_path[1:-1]:
        parent = model.find_bom_node(parent_id, ctx["variant_id"], seg)
        parent_id = parent.get("id")
    if parent is None or node.get("id") is None:
        raise UsageError(
            "the BOM node has no revision id",
            "the node payload is incomplete — try 'refresh'",
        )
    return parent, node


def _set_bom(sess, args):
    model, pal = sess.model, sess.pal
    sub, rest = _subcommand(_normalize(args, _BOM_SUBS), _BOM_SUBS, "a BOM node")
    parent, node = _bom_parent_and_node(sess)
    parent_id = parent.get("id")
    child_id = node.get("id")

    if sub == "qty":
        value = _single_value(sub, rest)
        if not value.strip().isdigit():
            raise UsageError(
                "qty must be an integer", "got '%s'" % value
            )
        qty = int(value)
        if qty < 1:
            raise UsageError(
                "qty must be a positive integer (got %s)" % qty,
                "qty=0 would DELETE the BOM row — use 'remove <node>' "
                "instead",
            )
        # The server preserves the designators when the key is absent and
        # skips the variant processing when variantIDs is null (the key
        # itself must always be present — direct subscript; null, never
        # [], an empty list would delete all variant assignments).
        payload = {
            "parentId": parent_id,
            "quantity": qty,
            "variantIDs": None,
        }
        changes = {"quantity": qty}
    elif sub == "designators":
        value = _single_value(sub, rest)
        # Server semantics: an empty string explicitly clears the column;
        # an absent key would preserve it — so the key is always sent.
        payload = {
            "parentId": parent_id,
            "designators": value,
            "variantIDs": None,
        }
        changes = {"designators": value if value else "(cleared)"}
    else:  # variants
        value = _single_value(sub, rest)
        names = [n.strip() for n in value.split(",") if n.strip()]
        if not names:
            raise UsageError(
                "set variants needs at least one variant name",
                "e.g. set variants=Euro,US — clearing all variant "
                "assignments is not a set operation",
            )
        # Name resolution as in 'assign --variants' (casefolded, global;
        # ambiguity/miss -> exit 3 with candidates). Replace semantics on
        # the server: all current assignments of the node are removed and
        # the resolved ids are assigned.
        payload = {
            "parentId": parent_id,
            "variantIDs": [_resolve_variant(model, n) for n in names],
        }
        changes = {"variantIDs": payload["variantIDs"]}

    result = _put_with_confirm(sess, "content/bom/%s" % child_id, payload)
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated ")
        + pal.blue(_node_label(node))
        + ": "
        + ", ".join(
            "%s=%s" % (k, ",".join(str(v) for v in val) if isinstance(val, list) else val)
            for k, val in changes.items()
        )
        + pal.dim("  (link %s -> %s)"
                 % (_node_label(parent), _node_label(node)))
    )
    emit(sess, text, json_data=result)


def _set_mpn(sess, args):
    model, pal = sess.model, sess.pal
    sub, rest = _subcommand(_normalize(args, _MPN_SUBS), _MPN_SUBS, "an MPN row")
    mpn = sess.resolved["mpn"]
    mpn_id = mpn.get("id")
    live_mpn = str(mpn.get("mpn") or "")

    if sub == "desc":
        text = " ".join(rest).strip()
        if not text:
            raise UsageError(
                "set desc needs text",
                "e.g. set desc order code, suffix per package size",
            )
        payload = {"description": text}
        changes = ["desc=%s" % text]
    elif sub == "url":
        url = _single_value(sub, rest).strip()
        if url and not url.lower().startswith(("http://", "https://")):
            raise UsageError(
                "URL must use the http or https scheme",
                "e.g. set url=https://example.com/part/123 — "
                "set url= (empty) clears the URL",
            )
        # The server normalizes a blank URL to null (clears the column)
        # and validates a non-blank one (invalid -> server error, exit 4).
        payload = {"url": url}
        changes = ["url=%s" % (url or "(cleared)")]
    elif sub == "mpn":
        value = _single_value(sub, rest).strip()
        if not value:
            raise UsageError(
                "set mpn needs a value",
                "the MPN number cannot be cleared (it identifies the row)",
            )
        payload = {"mpn": value}
        changes = ["mpn=%s" % value]
    else:  # company
        value = _single_value(sub, rest).strip()
        if not value:
            raise UsageError("set company needs a value")
        company = _find_company(model, value)  # NotFound -> exit 3
        payload = {"manufacturerId": company["id"]}
        changes = ["company=%s" % company.get("name")]

    # The MPN PUT requires id + mpn (the server reads mpn unguarded and
    # rejects empty values; the id rides in from the URL path); the other
    # keys are isset()-guarded, so only the changed key rides along with
    # the live MPN number.
    payload.setdefault("mpn", live_mpn)
    result = _put_with_confirm(
        sess, "content/partmanu/%s" % mpn_id, payload
    )
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated MPN ")
        + pal.blue(live_mpn)
        + ": "
        + ", ".join(changes)
    )
    if sub == "mpn":
        loc = sess.location
        new = _rewrite_location(
            sess,
            "/parts/%s/%s/mparts/%s"
            % (
                loc.category,
                loc.part_ipn,
                sanitize_segment(str(payload["mpn"])),
            ),
        )
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)


def _find_company(model, ref):
    """Resolve a company (manufacturer/supplier): name (raw or sanitized
    segment form, casefolded) or numeric ID. (Local copy - set.py must not
    import from create.py, which imports set.py.)"""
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


def _md_rows(model, long_sub):
    """The enum list of a resolved master-data sub (long form)."""
    return {
        "categories": model.categories,
        "companies": model.companies,
        "companytypes": model.company_types,
        "documentcategories": model.doc_categories,
        "status": model.statuses,
    }[long_sub]()


def _set_masterdata_entry(sess, args):
    """`set <sub>=<value>` at a master-data entry location
    (/masterdata/<sub>/<name>, R3 Change 3): name=/desc/active=/
    sortorder= on every enum; composite=/rohsRequired=/reachRequired= on
    part categories only. `name=` renames the entry (the raw value - a
    quoted name keeps its spaces), checks the enum list for collisions
    (exit 3) and rewrites the location to the new sanitized segment.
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
        # enforce uniqueness): the same name in raw or sanitized segment
        # form -> exit 3 (own row excluded by id).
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
                    sanitize_segment(str(changes["name"])),
                ),
            )
        except ModelError:
            new = None
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)


# -- dispatch -------------------------------------------------------------------


def cmd_set(sess, args, flags):
    kind = sess.location.kind
    if kind == "part":
        _set_part(sess, args)
    elif kind == "revision":
        _set_revision(sess, args)
    elif kind == "document":
        _set_document(sess, args)
    elif kind == "product":
        _set_product(sess, args)
    elif kind == "variant":
        _set_variant(sess, args)
    elif kind == "bom":
        _set_bom(sess, args)
    elif kind == "mpn":
        _set_mpn(sess, args)
    elif kind == "rev-bom":
        raise UsageError(
            "'set' does not apply to the revision's BOM hard link",
            "cd into the canonical BOM path (/bom/<root>/<child>) and set "
            "qty/designators/variants there",
        )
    elif kind == "masterdata-entry":
        _set_masterdata_entry(sess, args)
    else:
        raise UsageError(
            "'set' does not apply to %s locations" % kind,
            "cd into a part (/parts/<cat>/<ipn>), a revision "
            "(…/revs/<tag>), a document (below a revision's docs/), a "
            "product or variant (/products/…), a BOM node (/bom/<root>/"
            "<child>), an MPN row (/parts/<cat>/<ipn>/mparts/<mpn>) or a "
            "master-data entry (/masterdata/<sub>/<name>) first - "
            "part: desc/ipn/category · "
            "revision: rohs/reach/tag/status · document: category/fileName · "
            "product/variant: desc/name · bom: qty/designators/variants · "
            "mpn: desc/url/mpn/company · "
            "master-data entry: name/desc/active/sortorder (categories "
            "also composite/rohsRequired/reachRequired)",
        )


COMMANDS = [
    Command(
        name="set",
        handler=cmd_set,
        description="change an attribute of the current part, revision, "
        "document, product, variant, BOM node, MPN row or master-data entry",
        usage="set <subcommand> [KEY=VALUE ...]",
        path_first=True,
        write=True,
        context="any",
        example=(
            "set desc 10k resistor 1%  ·  set ipn=NEW-IPN  ·  set tag=Rev. B"
            "  ·  set rohs status=reviewed_conform comment=checked  ·  "
            "set name=Monitor-27  ·  set qty=3  ·  set variants=Euro,US"
            "  ·  set mpn=NEW-MPN  ·  set active=0  (at a master-data entry)"
        ),
        detail=(
            "Changes one attribute of the current object; the subcommands "
            "depend on what you are standing on:\n"
            "  part     (parts/<cat>/<ipn>):        set desc <text> · "
            "set ipn=<new> · set category=<name|id>\n"
            "  revision (parts/<cat>/<ipn>/revs/<tag>):  set rohs status=<s> "
            "[comment=<c>] · set reach status=<s> [comment=<c>]\n"
            "                                       set tag=<tag> · "
            "set status=<name|id>\n"
            "  document (…/docs/<cat>/<doc>):       set category=<name|id> "
            "· set fileName=<name>\n"
            "  product  (/products/<name>):         set desc <text> · "
            "set name=<new>\n"
            "  variant  (/products/<prod>/<var>):   set desc <text> · "
            "set name=<new>\n"
            "  bom      (/bom/<root>/<child>):      set qty=<n> · "
            "set designators=<D1,D2,...> · set variants=<NAME,...>\n"
            "  mpn      (…/mparts/<mpn>):           set desc <text> · "
            "set url=<url> · set mpn=<new> · set company=<name|id>\n"
            "  masterdata entry (/masterdata/<sub>/<name>):  set desc <text> · "
            "set name=<new> · active=0|1 · sortorder=<n>\n"
            "                                       (part categories also: "
            "composite=0|1 · rohsRequired=0|1 · reachRequired=0|1; "
            "companies have no active/sortorder)\n"
            "\n"
            "Compliance statuses: unknown, auto_conform, reviewed_conform, "
            "non_conform - the last two require a comment (the server "
            "rejects them without, exit 4 with its message).\n"
            "A revision tag must be non-empty and must not contain '/' (the "
            "server rejects it too). Categories cannot be cleared via the "
            "API - empty category values are rejected.\n"
            "Master-data entries: the old kind-token form (set <kind> <name> "
            "…) is gone — cd into the entry (/masterdata/<sub>/<name>) and "
            "set. set name= renames the entry (a duplicate is rejected, "
            "exit 3) and moves you to the new path. The enum PUTs are "
            "partial (only the changed keys); the company PUT is not.\n"
            "BOM nodes: set qty= must be >= 1 — qty=0 would DELETE the BOM "
            "row (use 'remove <node>' for that). set designators= with an "
            "empty value clears the column. set variants= replaces the node's "
            "variant assignments (at least one name; clearing all is not a "
            "set operation). A node with several parents is edited on the "
            "link to the parent above it in the path. The variantIDs key is "
            "always sent (null = keep the current assignments, never an "
            "empty list).\n"
            "MPN rows: the PUT always carries the (possibly unchanged) MPN "
            "number — the server requires it. set url= with an empty value "
            "clears the URL; a non-empty URL must use http(s). MPN numbers "
            "are globally unique and a part may only carry one row per "
            "manufacturer — both are server-side checks (a duplicate is "
            "rejected, exit 4 with the server message).\n"
            "set tag=, set ipn=, set category= (on a part), set name= "
            "(product/variant/master-data entry) and set mpn= (MPN row) "
            "move you to the new path ('location now: …'); the caches are "
            "cleared after every write."
        ),
    ),
]