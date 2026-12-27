"""The 'get' command: full JSON (or selected fields) of the current location."""

import json

from ..commands import Command, UsageError, emit
from ..location import ROOT_ENTRIES


def _current_json(sess):
    """The full JSON object for the current location."""
    model, loc, resolved = sess.model, sess.location, sess.resolved
    kind = loc.kind
    if kind == "root":
        return [{"name": n, "description": d} for n, d in ROOT_ENTRIES]
    if kind == "parts":
        return model.parts()
    if kind == "part":
        return resolved["part"]
    if kind == "revision":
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
        return dict(resolved["product"], variants=model.variants_for_product(resolved["product"].get("id")))
    if kind == "variants":
        return model.variants_for_product(resolved["product"].get("id"))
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
        data = {
            "node": resolved["bom_node"]
            if resolved["bom_node"] is not None
            else model.revision_by_id(parent_id),
            "children": model.bom_children(parent_id, variant_id),
            "variantId": variant_id,
        }
        return data
    if kind == "categories":
        return model.categories()
    if kind == "companies":
        return model.companies()
    if kind == "document-categories":
        return model.doc_categories()
    if kind == "statuses":
        return model.statuses()
    raise UsageError("get is not supported here")


def cmd_get(sess, args, flags):
    data = _current_json(sess)
    if not args:
        emit(sess, None, json_data=data)
        return
    if not isinstance(data, dict):
        raise UsageError(
            "field selection only works in single-object contexts "
            "(part, revision, product, variant, BOM node)"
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
        description="show the full JSON (or selected fields) of the current location",
        usage="get [field ...]",
        path_first=True,
        example="get  ...  get part_ipn description",
        detail=(
            "Without arguments: the complete JSON object of the current "
            "location (pretty printed). With field names: only those fields "
            "(single-object contexts only: part, revision, product, variant, "
            "BOM node)."
        ),
        context="any",
    ),
]
