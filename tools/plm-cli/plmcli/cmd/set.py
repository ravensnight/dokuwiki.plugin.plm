"""The 'set' command: change one attribute of the current object — part,
revision, document, product, variant, BOM edge, MPN row or master-data
enum entry (round 3 write commands, plan 2026-12-26 §set; round 4
Step 4, plan 2026-12-28 §6.2: master-data enums; plan A2
2026-12-29 §commit-3: MPN rows).

The subcommands depend on the current object (sess.location.kind):

  part     /parts/<cat>/<ipn>              set desc <text> | ipn=<new> | category=<name|id>
  revision <rev>  (any tree)               set rohs|reach status=<s> [comment=<c>] | tag=<t> | status=<name|id>
                                       | logo <file> (multipart POST, replaces)
  edge     <parent>/assigned/<child>       set qty=<n> | designators=<D1,D2> | variants=<NAME,...>
                                       (in addition to the revision fields:
                                       the attributes of the unique BOM link
                                       you stand on)
  document …/revs/<tag>/docs/<cat>/<doc>   set category=<name|id> | fileName=<name>
  product  /products/<name>                set desc <text> | name=<new>
  variant  /products/<prod>/<variant>      set desc <text> | name=<new>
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

The per-kind logic lives in the context modules (plan 2026-12-30 Phase
A, commit 4): contexts/part.py (part, MPN), contexts/revision.py
(revision, BOM node), contexts/document.py (document),
contexts/product.py (product, variant) and contexts/masterdata.py
(master-data entry); this module keeps the dispatch + the COMMANDS
registry.
"""

from .. import contexts
from .command import Command
from .errors import UsageError


# -- dispatch -------------------------------------------------------------------


# The location kinds `set` applies to (the per-kind handlers live in the
# context modules; this set is the command's gate).
_SET_KINDS = frozenset(
    {
        "part",
        "mpn",  # part
        "revision",
        "assigned",
        "candidates",
        "used-in",  # revision (the folder kinds raise the "not settable"
        # UsageError in contexts/revision.py do_set)
        "document",  # document
        "product",
        "variant",  # product
        "masterdata-entry",  # masterdata
    }
)


def cmd_set(sess, args, flags):
    kind = sess.location.kind
    if kind not in _SET_KINDS:
        raise UsageError(
            "'set' does not apply to %s locations" % kind,
            "cd into a part (/parts/<cat>/<ipn>), a revision "
            "(\u2026/revs/<tag>, /bom/<seg> or a BOM edge "
            "<parent>/assigned/<child>), a document (below a revision's "
            "docs/), a product or variant (/products\u2026), an MPN row "
            "(/parts/<cat>/<ipn>/mparts/<mpn>) or a master-data entry "
            "(/masterdata/<sub>/<name>) first - "
            "part: desc/ipn/category \u00b7 "
            "revision: rohs/reach/tag/status/logo \u00b7 edge: qty/designators/"
            "variants \u00b7 document: category/fileName \u00b7 "
            "product/variant: desc/name \u00b7 "
            "mpn: desc/url/mpn/company \u00b7 "
            "master-data entry: name/desc/active/sortorder (categories "
            "also composite/rohsRequired/reachRequired)",
        )
    contexts.for_kind(kind).do_set(sess, args, flags)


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
            "set logo logo.png  ·  "
            "set name=Monitor-27  ·  set qty=3  ·  set variants=Euro,US"
            "  ·  set mpn=NEW-MPN  ·  set active=0  (at a master-data entry)"
        ),
        detail=(
            "Changes one attribute of the current object; the subcommands "
            "depend on what you are standing on:\n"
            "  part     (parts/<cat>/<ipn>):        set desc <text> · "
            "set ipn=<new> · set category=<name|id>\n"
            "  revision (ANY tree: /parts/<cat>/<ipn>/revs/<tag>,\n"
            "            /bom/<seg>, /products/<name>/<variant>/<seg>):\n"
            "                                       set rohs status=<s> "
            "[comment=<c>] · set reach status=<s> [comment=<c>]\n"
            "                                       set tag=<tag> · "
            "set status=<name|id> · set logo <file>\n"
            "  document (…/docs/<cat>/<doc>):       set category=<name|id> "
            "· set fileName=<name>\n"
            "  product  (/products/<name>):         set desc <text> · "
            "set name=<new>\n"
            "  variant  (/products/<prod>/<var>):   set desc <text> · "
            "set name=<new>\n"
            "  BOM edge (<parent>/assigned/<child>   or <child>/used-in/"
            "<parent>):\n"
            "                                       set qty=<n> · "
            "set designators=<D1,D2,...> · set variants=<NAME,...>\n"
            "                                       (in addition to the "
            "revision fields — the edge subcommands need the edge context)\n"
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
            "Logo: set logo <file> is a multipart POST (the one revision "
            "write that is not a PUT) - re-uploading replaces the current "
            "logo; the server accepts image extensions only.\n"
            "A revision tag must be non-empty and must not contain '/' (the "
            "server rejects it too). Categories cannot be cleared via the "
            "API - empty category values are rejected.\n"
            "Master-data entries: the old kind-token form (set <kind> <name> "
            "…) is gone — cd into the entry (/masterdata/<sub>/<name>) and "
            "set. set name= renames the entry (a duplicate is rejected, "
            "exit 3) and moves you to the new path. The enum PUTs are "
            "partial (only the changed keys); the company PUT is not.\n"
            "BOM edges: the edge subcommands (qty/designators/variants) "
            "edit the UNIQUE link you stand on (<parent>/assigned/<child> "
            "or <child>/used-in/<parent>) — the old 'several parents → the "
            "path parent' rule is gone. set qty= must be >= 1 — qty=0 would "
            "DELETE the BOM row (use 'remove <node>' for that). set "
            "designators= with an empty value clears the column. set "
            "variants= replaces the node's variant assignments (at least "
            "one name; clearing all is not a set operation). The variantIDs "
            "key is always sent (null = keep the current assignments, "
            "never an empty list).\n"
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