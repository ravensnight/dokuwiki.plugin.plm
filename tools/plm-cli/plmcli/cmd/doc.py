"""The 'doc import' command: upload local files or http(s) URLs as documents."""

import os
import tempfile
import urllib.error

from ..commands import (
    Command,
    UsageError,
    _post_with_confirm,
    _require_revision,
    _resolve_doc_category,
    _size,
    emit,
)


def cmd_doc_import(sess, args, flags):
    if not args:
        raise UsageError("usage: doc import <src>… [--category NAME|ID]")
    rev = _require_revision(sess)
    pal, model = sess.pal, sess.model
    category_id = None
    if flags.get("category"):
        category_id = _resolve_doc_category(model, str(flags["category"]))
    revision_id = rev.get("id")
    uploaded = []
    for src in args:
        tmp_path = None
        display_name = os.path.basename(src)
        try:
            if src.startswith(("http://", "https://")):
                try:
                    data, display_name = model.client.fetch_file(src)
                except urllib.error.URLError as exc:
                    # URLError covers connection refused/reset and HTTP
                    # error responses (HTTPError is a subclass)
                    reason = getattr(exc, "reason", None) or str(exc)
                    raise UsageError("cannot fetch %s: %s" % (src, reason))
                suffix = os.path.splitext(display_name)[1]
                tmp = tempfile.NamedTemporaryFile(
                    prefix="plmcli-", suffix=suffix, delete=False
                )
                try:
                    tmp.write(data)
                finally:
                    tmp.close()
                tmp_path = tmp.name
            else:
                if not os.path.isfile(src):
                    raise UsageError("file not found: %s" % src)
                tmp_path = src
            fields = (
                {"category": str(category_id)} if category_id is not None else None
            )
            uploaded.append(
                _post_with_confirm(
                    sess, "documents/%s" % revision_id, tmp_path, fields, display_name
                )
            )
        finally:
            if tmp_path is not None and tmp_path != src and os.path.exists(tmp_path):
                os.unlink(tmp_path)
    text = pal.green("imported %d document(s) to " % len(uploaded)) + pal.blue(
        "%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag"))
    )
    for doc in uploaded:
        text += (
            "\n  "
            + pal.blue(doc.get("fileName") or "?")
            + "  "
            + pal.dim(
                "%s, %s, category: %s"
                % (
                    doc.get("mimeType") or "?",
                    _size(doc.get("size")),
                    doc.get("categoryName") or "(server default)",
                )
            )
        )
    emit(sess, text, json_data=uploaded)


COMMANDS = [
    Command(
        name="doc import",
        handler=cmd_doc_import,
        description="import a document (local file or http(s) URL) into the current revision",
        usage="doc import <src>... [--category NAME|ID]",
        path_first=True,
        write=True,
        example="doc import datasheet.pdf --category 'Datasheet'",
        detail=(
            "Uploads the given local files / URLs as documents of the current "
            "revision (multipart POST). --category takes a category name "
            "(resolved client-side; unknown names are an error with the list "
            "of available categories) or a numeric id; without the flag the "
            "server default applies. Confirmed before the POST in the "
            "interactive shell."
        ),
        flags=(("category", True, None),),
        context="revision",
    ),
]
