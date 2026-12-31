"""The product context (plan 2026-12-30 `plm-cli-unified-revision-contexts`
Phase A, commit 4).

One module per object type; this one owns the **product tree**: the
products workspace (`/products`, kind `products`), a single product
(`/products/<name>`, kind `product`) and a product variant
(`/products/<prod>/<variant>`, kind `variant`). A variant's tree below its
root revision is the variant-filtered BOM (Phase B: the variant filter
becomes a property of the tree root and passes through every `assigned`
step — plan §4).

Phase A is a behaviour-neutral move: the per-kind logic that used to live
in `cmd/list.py`, `cmd/get.py`, `cmd/set.py` and `cmd/delete.py` is copied
here verbatim and the `cmd/` modules dispatch to these hooks. The hooks
map to the plan §3.2 contract (the `children`/`render_get` names arrive
in Phase B, when the handlers start returning structured data instead of
rendering directly):

    list_content(sess, long)   # the `list` renderer for this context's kinds
    current_json(sess)         # the `get` data object (cmd/get.py renders it)
    do_set(sess, fields, flags)  # the `set` handler (fields: dict[str, str],
                                 # parsed + roughly validated by cmd/set.py)
    delete_info(sess, loc, tctx)  # the `delete` Target (contract: delete_info)

Import rules (AGENTS.md §3.1): `..session` names only from above the
registry-assembly line; `..model`/`..location`/`..display`/`cmd.errors`
are fine; never a `cmd/` module except the self-contained `cmd.errors`;
cross-context helpers come from `.shared`.
"""

from ..display import kv_table
from ..location import ModelError, path_segment, quote_segment
from ..session import (
    _post_json_with_confirm,
    _put_with_confirm,
    _refresh_resolved,
    _root_label,
    emit,
)
from ..cmd.errors import UsageError
from .shared import (
    Target,
    _DELETE_ROUTE,
    _announce_set_move,
    _current_refs_object,
    _emit_listing,
    _find_revision_ref,
    _finish,
    _seg,
    _seg_or_none,
    _target_segment,
)


# -- list (cmd/list.py) ----------------------------------------------------------


def _list_products(sess, long):
    pal, model = sess.pal, sess.model
    prods = sorted(model.products(), key=lambda p: str(p.get("name") or "").casefold())
    names = [str(p.get("name") or "") for p in prods]
    rows = [
        [
            pal.for_kind("product", quote_segment(str(p.get("name") or ""))),
            p.get("description") or "",
            str(len(model.variants_for_product(p.get("id")))),
        ]
        for p in prods
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "DESCRIPTION", "VARIANTS"],
        rows,
        [
            {"name": p.get("name"), "description": p.get("description"), "variantCount": len(model.variants_for_product(p.get("id")))}
            for p in prods
        ],
        empty="no products",
    )


def _list_product(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    product = ctx["product"]
    variants = model.variants_for_product(product.get("id"))
    kv = [
        ("name", product.get("name") or ""),
        ("description", product.get("description") or ""),
        ("variants", "%d variant(s)" % len(variants)),
    ]
    names = [str(v.get("name") or "") for v in variants]
    rows = [
        [
            pal.for_kind("variant", quote_segment(str(v.get("name") or ""))),
            _root_label(model, v),
            str((model.bom_count(v.get("id")) or {}).get("count")),
        ]
        for v in variants
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "ROOT", "BOM COUNT"],
        rows,
        dict(product, variants=variants),
        empty="no variants",
        prefix=kv_table(pal, kv),
    )


def _list_variant(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    variant = ctx["variant"]
    root = model.revision_by_id(variant.get("revisionId"))
    count = (model.bom_count(variant.get("id")) or {}).get("count")
    kv = [
        ("name", variant.get("name") or ""),
        ("root", _root_label(model, variant)),
        ("bom count", str(count)),
    ]
    seg = _seg(root)
    rows = [
        [
            pal.for_kind("revision", quote_segment(seg)),
            root.get("revisionTag") or "",
        ]
    ]
    _emit_listing(
        sess,
        long,
        [seg],
        ["NAME", "TAG"],
        rows,
        dict(variant, root=root, count=count),
        empty="no root revision",
        prefix=kv_table(pal, kv)
        + "\n\n"
        + pal.dim("entries: the variant's root revision - the tree below it is the filtered BOM"),
    )


def list_content(sess, long):
    """The `list` hook: render the current product-context location
    (products / product / variant)."""
    kind = sess.location.kind
    if kind == "products":
        _list_products(sess, long)
    elif kind == "product":
        _list_product(sess, long)
    elif kind == "variant":
        _list_variant(sess, long)
    else:
        raise UsageError("list is not supported here")


# -- get (cmd/get.py) -------------------------------------------------------------


def current_json(sess):
    """The `get` hook: the full JSON object of the current product-context
    location. cmd/get.py renders it (key-value table / count line)."""
    model, loc, resolved = sess.model, sess.location, sess.resolved
    kind = loc.kind
    if kind == "products":
        return model.products()
    if kind == "product":
        return dict(
            resolved["product"],
            variants=model.variants_for_product(resolved["product"].get("id")),
        )
    if kind == "variant":
        variant = resolved["variant"]
        count = model.bom_count(variant.get("id")) or {}
        return dict(
            variant,
            root=model.revision_by_id(variant.get("revisionId")),
            count=count,
        )
    raise UsageError("get is not supported here")


# -- set (cmd/set.py) -------------------------------------------------------------


def _set_product(sess, kv):
    """The product fields (plan 2026-12-31 set-fields — the names `get`
    reads): description / name in ONE full PUT (the product PUT is NOT
    partial — PlmMgrProducts::update always writes name + description, so
    the live product is GET-ted first and the full payload with the
    changed field is sent, same pattern as the part PUT). name= moves the
    product's path — announced peek-aware."""
    model, pal = sess.model, sess.pal
    product = sess.resolved["product"]
    product_id = product.get("id")
    changes = {}
    if "description" in kv:
        text = kv["description"].strip()
        if not text:
            raise UsageError(
                "set description needs text",
                "e.g. set description=a bench power supply",
            )
        changes["description"] = text
    if "name" in kv:
        value = kv["name"]
        if not value.strip():
            raise UsageError("set name needs a value")
        changes["name"] = value

    # The product PUT is NOT partial: GET the live product and send the
    # full payload with the changed field.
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
        derived = None
        try:
            derived = "/products/%s" % path_segment(str(payload["name"]))
        except ModelError:
            derived = None
        text = _announce_set_move(sess, text, derived)
    emit(sess, text, json_data=result)


def _set_variant(sess, kv):
    """The variant fields (plan 2026-12-31 set-fields): description / name
    in ONE partial PUT (PlmMgrVariants::update guards every key with
    isset(): only the changed keys are sent). name= moves the variant's
    path — announced peek-aware."""
    model, pal = sess.model, sess.pal
    variant = sess.resolved["variant"]
    variant_id = variant.get("id")
    payload = {}
    if "description" in kv:
        text = kv["description"].strip()
        if not text:
            raise UsageError(
                "set description needs text",
                "e.g. set description=the Euro mains variant",
            )
        payload["description"] = text
    if "name" in kv:
        value = kv["name"]
        if not value.strip():
            raise UsageError("set name needs a value")
        payload["name"] = value

    # The variant PUT is partial: only the changed keys are sent.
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
        derived = None
        try:
            derived = "/products/%s/%s" % (
                sess.location.product_name,
                path_segment(str(payload["name"])),
            )
        except ModelError:
            derived = None
        text = _announce_set_move(sess, text, derived)
    emit(sess, text, json_data=result)


def do_set(sess, fields, flags):
    """The `set` hook (contract: `do_set(sess, fields, flags)`, fields a
    dict parsed + roughly validated by cmd/set.py — plan 2026-12-31
    set-fields): product and variant take description/name (a rename is
    announced peek-aware)."""
    kind = sess.location.kind
    if kind == "product":
        _set_product(sess, fields)
    elif kind == "variant":
        _set_variant(sess, fields)
    else:
        raise UsageError("'set' does not apply to %s locations" % kind)


# -- delete (cmd/delete.py) -------------------------------------------------------


def _delete_product(sess, loc, tctx):
    product = tctx["product"]
    # The server cascades the product's variants (and their link rows) on
    # delete since 2026-12-31 (plugin plan 2026-12-31-plm-delete-cascade) —
    # the old "variant rows are left behind" warning is gone with it.
    fallback = None
    if _current_refs_object(sess, product, "product"):
        fallback = "/products"
    return Target(
        "product",
        "%s/%s" % (_DELETE_ROUTE["product"], product["id"]),
        product["id"],
        str(product.get("name") or ""),
        "",
        None,
        fallback,
    )


def _delete_variant(sess, loc, tctx):
    variant = tctx["variant"]
    product = tctx["product"]
    fallback = None
    if _current_refs_object(sess, variant, "variant"):
        p = _seg_or_none(product.get("name"))
        fallback = "/products/%s" % p if p else None
    return Target(
        "variant",
        "%s/%s" % (_DELETE_ROUTE["variant"], variant["id"]),
        variant["id"],
        "%s/%s" % (product.get("name"), variant.get("name")),
        "",
        None,
        fallback,
    )


def delete_info(sess, loc, tctx):
    """The `delete` hook (contract §3.2): build the Target for a product or
    a variant. The server cascades a product's variants (and their link
    rows) on delete since 2026-12-31 — no orphan warning anymore."""
    kind = loc.kind
    if kind == "product":
        return _delete_product(sess, loc, tctx)
    if kind == "variant":
        return _delete_variant(sess, loc, tctx)
    raise UsageError("cannot delete a %s" % kind)


# -- create (cmd/create.py) ---------------------------------------------------------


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
            path_segment(str(product.get("name"))),
            _target_segment(name),
        ),
    )


def do_create(sess, kind, name, ctx, kv):
    """The create hook (dispatched by cmd/create.py): product.py owns the
    product and variant kinds."""
    if kind.name == "product":
        return _create_product(sess, kind, name, ctx, kv)
    if kind.name == "variant":
        return _create_variant(sess, kind, name, ctx, kv)
    raise UsageError(
        "cannot create a %s here" % kind.name,
        "the parent folder decides the kind - see 'create --help' "
        "for the derivation table",
    )