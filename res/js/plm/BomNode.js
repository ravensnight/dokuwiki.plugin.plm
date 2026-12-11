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

    async acquireSubNodes() {
        if (this.revision == null || !this.isComposite) {
            this.subnodes = null;
            return;
        }

        var bomApi = new Api('content/bom');
        this.childLoading = true;
        try {
            var children = await bomApi.get(this.revision.id, {
                'variantId': this.control.getVariantId()
            });
        } finally {
            this.childLoading = false;
        }

        var nodes = null;
        if (children != null) {
            nodes = [];
            for (var c of children) {
                var n = new BomNode(false, this.control);
                n.depth = this.depth + 1;
                nodes.push(n);
                n.assign(c);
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
     * Snapshot this node's open/loaded state and recurse. Used by
     * refreshLoaded() so the state can be carried across the node rebuild
     * that acquireSubNodes() performs. A snapshot is a plain object
     * { open, loaded, children: { [revisionId]: snapshot } }.
     */
    _snapshot() {
        var s = { open: this.open, loaded: this.subnodes != null, children: {} };
        if (this.subnodes != null) {
            for (var n of this.subnodes) {
                if (n.revision != null) {
                    s.children[n.revision.id] = n._snapshot();
                }
            }
        }
        return s;
    }

    /**
     * Refetch this node's children when they are loaded (subnodes != null),
     * then recurse into children that were loaded. Round 8 (§18.3 A1): the
     * "Refresh" toolbar action — "reload the subnodes that are already
     * loaded". Nodes that were never fetched (subnodes == null) are left
     * alone, and the user's open/close arrangement survives.
     *
     * acquireSubNodes() rebuilds the child nodes as fresh BomNode objects
     * (open defaults to false, subnodes null), so the pre-refresh state of
     * this node's children must be captured BEFORE the refetch (snapshot)
     * and applied to the fresh objects afterwards. A plain per-level marker
     * would not work: fresh grandchildren are unknown at their parent's
     * refetch time, so each child's own snapshot has to be passed down.
     * Note: a part that appears twice in the same BOM is keyed by revision
     * id, so its second occurrence inherits the last one's state.
     *
     * @param {Object} [snapshot] pre-captured _snapshot() of this node.
     *        Omitted when called from the controller, where this node's own
     *        state is authoritative.
     */
    async refreshLoaded(snapshot) {
        if (snapshot == null) snapshot = this._snapshot();
        if (!this.isComposite || snapshot.loaded === false) return;

        await this.acquireSubNodes();
        if (this.subnodes == null) return;

        for (var n of this.subnodes) {
            if (n.revision == null) continue;
            var p = snapshot.children[n.revision.id];
            if (p == null) continue;
            n.open = p.open;
            if (p.loaded && n.isComposite) {
                await n.refreshLoaded(p);
            }
        }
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
