"""The 'get' command: the data of the current location. Human-readable by
default (key-value for single objects, a count line for collections - use
'list' for tables), raw JSON with --json."""

import json

from ..commands import Command, UsageError, emit
from ..display import kv_table
from ..location import ROOT_ENTRIES


def _current_json(sess):
    """The full JSON object for the current location."""
    model, loc, resolved = sess.model, sess.location, sess.resolved
    kind = loc.kind
    if kind == "root":
        return [{"name": n, "description": d} for n, d in ROOT_ENTRIES]
    if kind == "parts":
        return model.parts()
    if kind == "category":
        cat = resolved["category"]
        cat_id = cat.get("id") if cat else None
        return [
            p
            for p in model.parts()
            if (cat_id is None and p.get("categoryId") is None)
            or p.get("categoryId") == cat_id
        ]
    if kind == "part":
        return resolved["part"]
    if kind in ("revision", "rev-bom"):
        rev = resolved["revision"]
        manufs = model.part_manufacturers(rev.get("part_id"))
        data = dict(rev)
        data["manufacturers"] = manufs
        data["suppliers"] = [
            s for m in manufs for s in model.mpn_suppliers(m.get("id"))
        ]
        data["documents"] = model.documents(rev.get("id"))
        data["logo"] = model.logo(rev.get("id"))
        return data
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
    if kind == "bom":
        variant_id = resolved["variant_id"]
        parent_id = (
            resolved["bom_node"]["id"]
            if resolved["bom_node"] is not None
            else resolved["root_revision_id"]
        )
        node = (
            resolved["bom_node"]
            if resolved["bom_node"] is not None
            else model.revision_by_id(parent_id)
        )
        return {
            "node": node,
            "children": model.bom_children(parent_id, variant_id),
            "variantId": variant_id,
        }
    if kind == "mparts":
        return model.part_manufacturers(resolved["part"].get("id"))
    if kind == "mpn":
        return model.mpn_suppliers(resolved["mpn"].get("id"))
    if kind == "sparts":
        return model.mpn_suppliers(resolved["mpn"].get("id"))
    if kind == "docs":
        return model.documents(resolved["revision"].get("id"))
    if kind == "docs-cat":
        cat = resolved["doc_category"]
        docs = model.documents(resolved["revision"].get("id"))
        return [
            d
            for d in docs
            if (cat is None and d.get("categoryId") is None)
            or (cat is not None and str(d.get("categoryId")) == str(cat.get("id")))
        ]
    if kind == "document":
        docs = model.documents(resolved["revision"].get("id"))
        doc = resolved["document"]
        return next((d for d in docs if d.get("id") == doc.get("id")), doc)
    if kind == "used-in":
        return model.used_in(resolved["revision"].get("id"))
    if kind == "masterdata-sub":
        return {
            "categories": model.categories(),
            "companies": model.companies(),
            "documentcategories": model.doc_categories(),
            "status": model.statuses(),
        }[resolved["masterdata_sub"]]
    raise UsageError("get is not supported here")


def _human(sess, data):
    """A human-readable line for the current location. Single objects get
    a key-value table, collections a count line (the tables live in
    'list')."""
    pal, loc = sess.pal, sess.location
    if isinstance(data, dict):
        keys = [
            k
            for k in (
                "id",
                "ipn",
                "part_ipn",
                "description",
                "part_description",
                "name",
                "revisionTag",
                "status",
                "rohsStatus",
                "reachStatus",
                "manufacturer",
                "mpn",
                "spn",
                "url",
                "fileName",
                "mimeType",
                "size",
                "quantity",
                "designators",
                "variantIDs",
            )
            if data.get(k) not in (None, "", [])
        ]
        rows = [[k, data.get(k)] for k in keys]
        return kv_table(pal, rows) if rows else pal.dim("(empty)")
    if isinstance(data, list):
        return "%d entries - run 'list' for the table" % len(data)
    return str(data)


def cmd_get(sess, args, flags):
    data = _current_json(sess)
    if not args:
        emit(sess, _human(sess, data), json_data=data)
        return
    if not isinstance(data, dict):
        raise UsageError(
            "field selection only works in single-object contexts "
            "(part, revision, category, product, variant, BOM node, "
            "MPN/SPN row, document)"
        )
    missing = [key for key in args if key not in data]
    if missing:
        raise UsageError(
            "unknown field(s): %s" % ", ".join(missing),
            "available: %s" % ", ".join(sorted(data)),
        )
    if len(args) == 1:
        value = data[args[0]]
        if isinstance(value, (dict, list)):
            print(json.dumps(value, indent=2, ensure_ascii=False))
        else:
            print(value)
    else:
        print(json.dumps({key: data[key] for key in args}, indent=2, ensure_ascii=False))


COMMANDS = [
    Command(
        name="get",
        handler=cmd_get,
        description="show the data of the current location (JSON with --json)",
        usage="get [field ...]",
        path_first=True,
        example="get  ...  get part_ipn description",
        detail=(
            "Without arguments: human-readable - a key-value table for "
            "single objects (part, revision, category, product, variant, "
            "BOM node, MPN/SPN row, document) and a count line for "
            "collections (use 'list' for tables). With --json: the "
            "complete raw JSON object of the current location. With field "
            "names: only those fields (single-object contexts only)."
        ),
        context="any",
    ),
]
