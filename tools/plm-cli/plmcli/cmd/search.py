"""The 'search' command: client-side substring search over parts and products."""

from ..commands import Command, UsageError, emit
from ..display import render_table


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
            rows.append([pal.blue("/parts/" + part.get("ipn")), "part", part.get("description") or ""])
    for product in model.products():
        haystack = " ".join(
            [product.get("name") or "", product.get("description") or ""]
        ).casefold()
        if needle in haystack:
            rows.append([pal.blue("/products/" + product.get("name")), "product", product.get("description") or ""])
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
            "and product names. Results are cd-able paths."
        ),
        context="any",
    ),
]
