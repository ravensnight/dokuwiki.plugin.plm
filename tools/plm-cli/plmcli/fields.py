"""Which attributes of each single-object kind `set` can change.

Flat module with no imports (no circular-import risk, unlike a map that
lived in cmd/). It maps a Location `kind` to the set of fields that
belong directly to the object and are editable via `set` — everything
else `get` shows for that kind (id, inherited names like part_ipn,
derived/technical fields like mimeType/size) is inherited/read-only and
rendered in italic by `get` (plan A2, commit 4).

Kinds not listed here (collections, …) render without
any styling — the italic distinction is only defined for the object
kinds that have a `set` handler from plan A2 (plus master-data entries,
added by R3 Change 3).
"""

EDITABLE_FIELDS = {
    "part": {"ipn", "description", "categoryId"},
    "revision": {
        "revisionTag",
        "status",
        "rohsStatus",
        "reachStatus",
        "rohsComment",
        "reachComment",
    },
    "document": {"fileName", "categoryId"},
    "product": {"name", "description"},
    "variant": {"name", "description"},
    "mpn": {"mpn", "description", "url", "manufacturerId", "manufacturerName"},
    "masterdata-entry": {
        "name",
        "description",
        "active",
        "sortorder",
        "composite",
        "rohsRequired",
        "reachRequired",
    },
}

# The BOM EDGE attributes (plan 2026-12-30 §2.5/§4.3): they belong to a
# parent->child link, not to a revision — editable only where the current
# location resolves an edge context (`resolved["edge"]` set, i.e. a
# `<parent>/assigned/<child>` or `<child>/used-in/<parent>` node). The
# kind `bom` that carried them in EDITABLE_FIELDS is gone.
EDGE_FIELDS = {"quantity", "designators", "variantIDs"}