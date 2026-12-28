"""The 'upload' command: upload local files or http(s) URLs as documents
of the current revision (round 3 write commands, plan 2026-12-26 §upload).

The transport is the round-1 'doc import' mechanism verbatim (local file /
http(s) URL into a temp file, multipart POST documents/<revisionId> with
the fields `file` + optional `category`); only the flag syntax is replaced
by the KEY=VALUE token syntax. The single supported key is
`category=<name|id>` - the upload endpoint accepts exactly the multipart
fields `file` and `category`, so any other KEY=VALUE is a usage error.
Re-categorise or rename afterwards on the document object (`set
category=…` / `set fileName=…`).
"""

import os
import re
import tempfile
import urllib.error

from ..location import UNCAT
from ..session import (
    _post_with_confirm,
    _refresh_resolved,
    _require_revision,
    _size,
    emit,
)
from .command import Command
from .errors import UsageError

_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")


def cmd_upload(sess, args, flags):
    """Split the tokens into the optional category= key and the <src>…
    list, then upload every source.

    A token is a KEY=VALUE token when it contains '=', its key part is an
    identifier-like name and it is not an existing file (a file literally
    named like a key, or a URL with query parameters, stays a src)."""
    category_ref = None
    srcs = []
    for tok in args:
        key = None
        if "=" in tok:
            head = tok.split("=", 1)[0]
            if _KEY_RE.fullmatch(head) and not os.path.isfile(tok):
                key = head
        if key is None:
            srcs.append(tok)
            continue
        if key != "category":
            raise UsageError(
                "unsupported key '%s' for upload" % key,
                "the only supported key is category=<name|id> "
                "(the upload endpoint accepts exactly the fields "
                "file and category)",
            )
        if category_ref is not None:
            raise UsageError("duplicate category= key")
        category_ref = tok.split("=", 1)[1]
    if not srcs:
        raise UsageError(
            "usage: upload [category=<name|id>] <src>...",
            "e.g. upload category=Datasheet https://example.com/x.pdf "
            "report.pdf",
        )
    if category_ref is not None:
        if not category_ref.strip():
            raise UsageError(
                "category= needs a name or id",
                "omit the key entirely to use the server default category",
            )
        if category_ref == UNCAT:
            raise UsageError(
                "cannot upload into '%s'" % UNCAT,
                "omit the category= key to use the server default category",
            )
        # NotFound-based lookup (exit 3 with candidates), not the
        # UsageError-raising _resolve_doc_category (AGENTS.md §6).
        category_id = sess.model.find_doc_category(category_ref)["id"]
    else:
        category_id = None

    rev = _require_revision(sess)
    pal, model = sess.pal, sess.model
    uploaded = []
    for src in srcs:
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
                    sess, "documents/%s" % rev.get("id"), tmp_path, fields, display_name
                )
            )
        finally:
            if tmp_path is not None and tmp_path != src and os.path.exists(tmp_path):
                os.unlink(tmp_path)

    model.client.clear_caches()
    _refresh_resolved(sess)
    text = pal.green("uploaded %d document(s) to " % len(uploaded)) + pal.blue(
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
        name="upload",
        handler=cmd_upload,
        description="upload a file or http(s) URL as a document of the current revision",
        usage="upload [category=<name|id>] <src>...",
        path_first=True,
        write=True,
        context="revision",
        example=(
            "upload category=Datasheet https://example.com/x.pdf report.pdf"
        ),
        detail=(
            "Uploads local files or http(s) URLs as documents of the "
            "current revision (one request per file). The optional "
            "category= key takes a document-category name or id; without "
            "it the server default applies. The upload endpoint accepts "
            "exactly the multipart fields file and category, so any other "
            "KEY=VALUE token is a usage error. Re-categorise or rename "
            "afterwards on the document object: set category=<other> / "
            "set fileName=<name>."
        ),
    ),
]