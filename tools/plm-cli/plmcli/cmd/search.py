"""The 'search' command: client-side substring search over parts and products."""

from ..session import emit
from .command import Command
from .errors import UsageError
from ..display import render_table
from ..location import UNCAT, sanitize_segment


def cmd_search(sess, args, flags):
    if not args:
        raise UsageError("search needs a text argument")
    needle = args[0].casefold()
    pal, model = sess.pal, sess.model
    rows = []
    for part in model.parts():
        haystack = " ".join(
            [part.get("ipn") or "", part.get("description") or ""]
        ).casefold()
        if needle in haystack:
            cat = model.category_by_id(part.get("categoryId"))
            cat_name = (cat or {}).get("name") or UNCAT
            path = "/parts/%s/%s" % (sanitize_segment(str(cat_name)), part.get("ipn"))
            rows.append([pal.blue(path), "part", part.get("description") or ""])
    for product in model.products():
        haystack = " ".join(
            [product.get("name") or "", product.get("description") or ""]
        ).casefold()
        if needle in haystack:
            path = "/products/" + sanitize_segment(str(product.get("name") or ""))
            rows.append([pal.blue(path), "product", product.get("description") or ""])
    if not rows:
        emit(sess, pal.dim("no match for '%s'" % args[0]), json_data=[])
        return
    emit(
        sess,
        render_table(pal, ["PATH", "KIND", "DESCRIPTION"], rows),
        json_data=[{"path": r[0], "kind": r[1], "description": r[2]} for r in rows],
    )


COMMANDS = [
    Command(
        name="search",
        handler=cmd_search,
        description="search parts and products by IPN/name/description",
        usage="search <text>",
        example="search capacitor",
        detail=(
            "Client-side substring search over all part IPNs/descriptions "
            "and product names/descriptions. Results are cd-able paths "
            "(/parts/<category>/<ipn>, /products/<name>)."
        ),
        context="any",
    ),
]
