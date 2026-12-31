"""The document context (plan 2026-12-30 `plm-cli-unified-revision-contexts`
Phase A, commit 3).

One module per object type; this one owns the **documents** of a revision:
the document folder (`…/revs/<tag>/docs`, kind `docs`), a document
category inside it (`…/docs/<doc-category>`, kind `docs-cat`) and a single
document (`…/docs/<doc-category>/<doc>`, kind `document`).

Phase A is a behaviour-neutral move: the per-kind logic that used to live
in `cmd/list.py`, `cmd/get.py`, `cmd/set.py` and `cmd/delete.py` is copied
here verbatim and the `cmd/` modules dispatch to these hooks. The hooks
map to the plan §3.2 contract:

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
from ..location import UNCAT, quote_segment
from ..session import (
    _put_with_confirm,
    _refresh_resolved,
    _size,
    emit,
)
from ..cmd.errors import UsageError
from .shared import (
    Target,
    _current_refs_object,
    _emit_listing,
)


# -- list (cmd/list.py) ----------------------------------------------------------


def _list_docs(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev_id = ctx["revision"].get("id")
    docs = model.documents(rev_id)
    by_cat = {}
    for d in docs:
        by_cat.setdefault(d.get("categoryId"), []).append(d)
    ordered = sorted(by_cat, key=lambda c: (c is None, str(c)))
    names = []
    rows = []
    json_data = []
    for cat_id in ordered:
        cat = model.find_doc_category(
            UNCAT if cat_id is None else str(cat_id)
        )
        name = cat.get("name") if cat else UNCAT
        seg = UNCAT if cat is None else str(name or "")
        names.append(seg)
        rows.append([pal.for_kind("folder", quote_segment(seg)), str(len(by_cat[cat_id]))])
        json_data.append({"name": name or UNCAT, "count": len(by_cat[cat_id])})
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "DOCS"],
        rows,
        json_data,
        empty="no documents for this revision",
    )


def _list_docs_cat(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev_id = ctx["revision"].get("id")
    cat = ctx["doc_category"]
    docs = model.documents(rev_id)
    in_cat = [
        d
        for d in docs
        if (cat is None and d.get("categoryId") is None)
        or (cat is not None and d.get("categoryId") == cat.get("id"))
    ]
    names = [str(d.get("fileName") or "") for d in in_cat]
    rows = [
        [
            pal.for_kind("document", quote_segment(str(d.get("fileName") or ""))),
            d.get("mimeType") or "?",
            _size(d.get("size")),
        ]
        for d in in_cat
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "MIME", "SIZE"],
        rows,
        [
            {
                "fileName": d.get("fileName"),
                "mimeType": d.get("mimeType"),
                "size": d.get("size"),
            }
            for d in in_cat
        ],
        empty="no documents in this category",
    )


def _list_document(sess):
    pal, ctx = sess.pal, sess.resolved
    doc = ctx["document"]
    rev_id = ctx["revision"].get("id")
    cat = ctx["doc_category"]
    kv = [
        ("file", doc.get("fileName") or ""),
        ("category", cat.get("name") if cat else UNCAT),
        ("mime", doc.get("mimeType") or ""),
        ("size", _size(doc.get("size"))),
        ("uploaded by", doc.get("uploadedBy") or ""),
        ("uploaded", str(doc.get("created") or "")[:10]),
    ]
    url = "docs/%s/%s/download" % (rev_id, doc.get("id"))
    text = kv_table(pal, kv) + "\n" + pal.dim("download (authed): %s" % url)
    emit(sess, text, json_data=dict(doc, downloadUrl=url))


def list_content(sess, long):
    """The `list` hook: render the current document-context location
    (docs / docs-cat / document)."""
    kind = sess.location.kind
    if kind == "docs":
        _list_docs(sess, long)
    elif kind == "docs-cat":
        _list_docs_cat(sess, long)
    elif kind == "document":
        _list_document(sess)
    else:
        raise UsageError("list is not supported here")


# -- get (cmd/get.py) -------------------------------------------------------------


def current_json(sess):
    """The `get` hook: the full JSON object of the current document-context
    location. cmd/get.py renders it (key-value table / count line)."""
    model, loc, resolved = sess.model, sess.location, sess.resolved
    kind = loc.kind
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
    raise UsageError("get is not supported here")


# -- set (cmd/set.py) -------------------------------------------------------------


def _set_document(sess, kv):
    """The document fields (plan 2026-12-31 set-fields — the names `get`
    reads; the old `category` subcommand is now `categoryId`): categoryId
    / fileName in ONE partial PUT (PlmMgrDocuments::update guards both
    keys with isset(): only the changed keys are sent)."""
    model, pal = sess.model, sess.pal
    rev = sess.resolved["revision"]
    doc = sess.resolved["document"]
    payload = {}
    if "categoryId" in kv:
        value = kv["categoryId"]
        if value == UNCAT or not value.strip():
            raise UsageError(
                "the category cannot be cleared via the API",
                "set it to an existing category instead "
                "(empty values are rejected)",
            )
        cat = model.find_doc_category(value)  # NotFound -> exit 3
        payload["categoryId"] = cat["id"]
    if "fileName" in kv:
        value = kv["fileName"]
        if not value.strip():
            raise UsageError("fileName must not be empty")
        payload["fileName"] = value

    # The document PUT is partial: only the changed keys are sent.
    result = _put_with_confirm(
        sess,
        "docs/%s/%s" % (rev.get("id"), doc.get("id")),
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


def do_set(sess, fields, flags):
    """The `set` hook (contract: `do_set(sess, fields, flags)`, fields a
    dict parsed + roughly validated by cmd/set.py — plan 2026-12-31
    set-fields): change document attributes (categoryId/fileName)."""
    if sess.location.kind == "document":
        _set_document(sess, fields)
    else:
        raise UsageError(
            "'set' does not apply to %s locations" % sess.location.kind
        )


# -- delete (cmd/delete.py) -------------------------------------------------------


def _delete_document(sess, loc, tctx):
    doc = tctx["document"]
    rev = tctx["revision"]
    # the documents route carries the revision id and is not under content/
    delete_path = "docs/%s/%s" % (rev["id"], doc["id"])
    fallback = None
    if _current_refs_object(sess, doc, "document"):
        # a document has no children: the current location IS the document,
        # its parent is the docs-cat folder.
        fallback = sess.location.parent().path
    return Target(
        "document",
        delete_path,
        doc["id"],
        str(doc.get("fileName") or ""),
        "",
        None,
        fallback,
    )


def delete_info(sess, loc, tctx):
    """The `delete` hook (contract §3.2): build the Target for a document
    (the stored file is removed with the row — server-side; the location
    lands on the docs-cat folder)."""
    if loc.kind != "document":
        raise UsageError("cannot delete a %s" % loc.kind)
    return _delete_document(sess, loc, tctx)