class BomNode extends PageFragment {

    constructor(open, control) {
        super('pages/bomnode');
        this.revision = null;
        this.subnodes = null;
        this.open = open;
        this.control = control;
        this.isComposite = false;
        // Tree-design state (Round 7): isRoot marks the variant's top-level
        // part (renders the TOP badge, no meta), depth is the visual indent
        // level, childLoading is set while acquireSubNodes() is fetching, and
        // searchVisible/searchHit drive the search filter rendering.
        this.isRoot = false;
        this.depth = 0;
        this.childLoading = false;
        this.searchVisible = true;
        this.searchHit = false;
    }

    /**
     * Fetch this node's children and make them available as BomNode objects
     * in this.subnodes.
     *
     * Round 10 (§20.3 A1): existing child nodes are REUSED IN PLACE instead
     * of being rebuilt as fresh BomNode objects. Each child is also the
     * Alpine x-data scope of its row (bomnode.html binds x-data="sn" once at
     * row init, and Alpine's x-for keeps the row element for a known key
     * without re-evaluating x-data), so replacing a child with a fresh object
     * left the row rendering the stale copy while the controller's graph
     * pointed at the new one — Expand all / Collapse all (and search)
     * appeared dead after a Refresh. Matching is by occurrence index, so a
     * part appearing twice under the same parent keeps two distinct slots.
     * A reused child that is still a composite with loaded children is
     * re-fetched recursively, which is what gives refreshLoaded() its
     * "refetch every loaded level" semantics.
     */
    async acquireSubNodes() {
        if (this.revision == null || !this.isComposite) {
            this.subnodes = null;
            return;
        }

        var bomApi = new Api('content/bom');
        this.childLoading = true;
        var children;
        try {
            children = await bomApi.get(this.revision.id, {
                'variantId': this.control.getVariantId()
            });
        } finally {
            this.childLoading = false;
        }

        var nodes = null;
        if (children != null) {
            nodes = [];
            var prev = (this.subnodes != null) ? this.subnodes : [];
            for (var i = 0; i < children.length; i++) {
                var n = (i < prev.length) ? prev[i] : new BomNode(false, this.control);
                n.depth = this.depth + 1;
                n.revision = children[i];
                n.isComposite = await this.control.isComposite(n.revision.part_categoryId);
                if (!n.isComposite) {
                    // A reused node that lost its composite status: drop its
                    // stale open/children state.
                    n.open = false;
                    n.subnodes = null;
                } else if (n.open && n.subnodes == null) {
                    // A reused open node whose children are not loaded: it
                    // used to be an open leaf (leaves may carry open=true).
                    // A fresh node would have started closed — match that so
                    // a category change does not leave an open-but-empty
                    // slot that no refetch will fill.
                    n.open = false;
                }
                nodes.push(n);
                // Reused, still-loaded composite: refetch its children in
                // place (fresh nodes are never loaded, so only reuse triggers
                // the recursion).
                if (i < prev.length && n.isComposite && n.subnodes != null) {
                    await n.acquireSubNodes();
                }
            }
        }

        // A null response means "composite without children in this variant"
        // — store an empty list (not null) so the fragment can show the
        // "no children" note instead of an empty, indistinguishable area.
        this.subnodes = nodes == null ? [] : nodes;
    }

    async load(revisionId) {
        if (revisionId == null) {
            this.revision = null;
            return;
        }

        var revApi = new Api('content/versions');
        var rev = await revApi.get(revisionId);

        await this.assign(rev);
    }

    async assign(revision) {
        this.revision = revision;
        this.isComposite = await this.control.isComposite(this.revision.part_categoryId);

        if (this.isComposite && this.open) {
            await this.acquireSubNodes();
        }
    }

    /**
     * Toggle the node open/closed. Collapsing keeps the already-loaded
     * children (cache) so a re-expand is instant instead of refetching.
     */
    async openClose() {
        if (!this.open) {
            await this.acquireSubNodes();
            this.open = true;
        } else {
            this.open = false;
        }
    }

    /**
     * Does this node itself (description or IPN, case-insensitive) match the
     * query? An empty query matches nothing (the search UI then shows
     * everything, no highlighting).
     */
    matchesSearch(query) {
        if (query == null || query.length == 0) return false;
        if (this.revision == null) return false;

        var q = query.toLowerCase();
        var desc = (this.revision.part_description || '').toLowerCase();
        var ipn = (this.revision.part_ipn || '').toLowerCase();
        return desc.includes(q) || ipn.includes(q);
    }

    /**
     * Snapshot the current open/close state of this node and all loaded
     * descendants. Called once when a search starts, so the tree can be
     * restored after the query is cleared.
     */
    saveSearchState() {
        this._preSearchOpen = this.open;
        if (this.subnodes != null) {
            for (var n of this.subnodes) {
                n.saveSearchState();
            }
        }
    }

    /**
     * Recursively mark search state: a node is visible when it matches or any
     * descendant does (and ancestors of matches become visible too), so the
     * user always sees the path to a hit. While a search is active the
     * fragment renders visibility from searchVisible, not open, so the
     * snapshot taken in saveSearchState() stays intact.
     */
    applySearch(query) {
        var selfMatch = this.matchesSearch(query);
        var childVisible = false;

        if (this.subnodes != null) {
            for (var n of this.subnodes) {
                if (n.applySearch(query)) {
                    childVisible = true;
                }
            }
        }

        this.searchHit = selfMatch;
        this.searchVisible = selfMatch || childVisible;
        return this.searchVisible;
    }

    /**
     * Restore the open/close state snapshotted in saveSearchState() and
     * clear the per-node search marks.
     */
    clearSearch() {
        this.searchHit = false;
        this.searchVisible = true;
        if (this._preSearchOpen != null) {
            this.open = this._preSearchOpen;
            this._preSearchOpen = null;
        }
        if (this.subnodes != null) {
            for (var n of this.subnodes) {
                n.clearSearch();
            }
        }
    }

    /**
     * Thin accessors for the node's category icon (see BomControl
     * .getCategoryIcon). When the part's category carries an icon image it
     * replaces the Assembly/Component type glyph in the row; the FA glyph
     * remains the fallback.
     */
    hasCatIcon() {
        return (this.revision != null) && (this.control.getCategoryIcon(this.revision.part_categoryId) != null);
    }

    getCatIcon() {
        if (this.revision == null) return null;
        return this.control.getCategoryIcon(this.revision.part_categoryId);
    }

    getCatName() {
        if (this.revision == null) return '';
        return this.control.getCategoryName(this.revision.part_categoryId);
    }

    /**
     * RoHS/REACH status dots for the tree row: one dot per regulation the
     * part's category requires, colored by the node's calculated subtree
     * aggregate (rohsAgg/reachAgg from the BOM payload). The root node's
     * payload comes from the BOM-independent content/versions endpoint, so
     * for it the aggregate is read from the controller's variant-level
     * fetch (control.rootCompliance).
     */
    complianceDots() {
        if (this.revision == null) return [];

        const dots = [];
        for (const reg of ['rohs', 'reach']) {
            if (!this.control.categoryRequires(this.revision.part_categoryId, reg)) {
                continue;
            }

            const key = reg + 'Agg';
            let agg = this.revision[key];
            if (agg == null && this.isRoot) {
                agg = this.control.rootCompliance[key];
            }
            if (agg == null) agg = 'unknown';

            dots.push({
                title: `${this.control.regLabel(reg)}: ${this.control.complianceStatusLabel(agg)} (calculated)`,
                cls: this.control.complianceBadgeClass(agg)
            });
        }
        return dots;
    }

    /**
     * Fetch this node's children when they are not loaded yet, then open it
     * and recurse into the (now guaranteed present) subnodes. Round 8 (§18.3
     * B1): the old "Expand all" only flipped `open` on already-loaded nodes,
     * so unloaded composites opened as empty slots — this fetches first,
     * bottom-up, so the whole tree ends up populated and open.
     */
    async expandAll() {
        if (this.isComposite && this.subnodes == null) {
            await this.acquireSubNodes();
        }
        this.open = true;
        if (this.subnodes != null) {
            for (var n of this.subnodes) {
                await n.expandAll();
            }
        }
    }

    /**
     * Refetch this node's children when they are loaded (subnodes != null),
     * recursing through every loaded level. Round 8 (§18.3 A1): the
     * "Refresh" toolbar action — "reload the subnodes that are already
     * loaded". Nodes that were never fetched (subnodes == null) are left
     * alone, and the user's open/close arrangement survives.
     *
     * Round 10 (§20.3 A1): acquireSubNodes() reuses the existing child
     * objects in place (matching by occurrence index) and recursively
     * re-fetches a reused child's loaded children, so the open/close state
     * simply lives on the same objects the rows are bound to — no snapshot
     * capture/replay is needed anymore, and the controller's graph is the
     * graph the rows render (no stale-copy divergence).
     */
    async refreshLoaded() {
        if (!this.isComposite || this.subnodes == null) return;
        await this.acquireSubNodes();
    }

    /**
     * Open (or close) this node and all loaded descendants. Used by
     * "Collapse all" (the "Expand all" toolbar action now uses expandAll()
     * above, which also fetches unloaded nodes).
     */
    toggleAll(open) {
        this.open = open;
        if (this.subnodes != null) {
            for (var n of this.subnodes) {
                n.toggleAll(open);
            }
        }
    }

}
