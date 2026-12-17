class BomControl extends Application {

    constructor(context) {
        super();

        this.config = context['config'];
        this.params = context['params'];
        this.permissions = context['permissions'] ?? [];
        this.csrf = context['csrf'] ?? null;

        this.loading = false;
        this.error = null;
        this.variant = null;
        this.partNode = null;
        this.nodeDetails = null;
        this.selectedNodeId = null;
        this.switching = false;
        this.detail = { manufacturers: null, documents: null, logo: null };
        this.nodeApi = new Api('content/versions');
        this.categories = null;
        this.statusList = null;
        this.variantList = null;
        this.adminPage = null;

        // Tree toolbar state (Round 7): the search query and whether a search
        // is currently active (the node fragments switch their subtree
        // visibility rule from open to searchVisible while true).
        this.searchQuery = '';
        this.searching = false;
        this.expandBusy = false;
        this.refreshing = false;

        // Round 9: the "N parts in tree" footer is fed by a server-side SQL
        // count of the FULL variant BOM (not a client-side walk of the loaded
        // nodes, which drifted with open/close/refresh state). Fetched once
        // on init and again by the "Refresh" button.
        this.partCountValue = 0;

        // RoHS/REACH: variant-level aggregate of the whole BOM, for the
        // ROOT node. The root's payload comes from the BOM-independent
        // content/versions endpoint (no rohsAgg/reachAgg), so the view reads
        // the root's calculated status from here (fetched with the part
        // count in fetchPartCount()).
        this.rootCompliance = { rohsAgg: 'unknown', reachAgg: 'unknown' };

    }

    /** Whether the current user has the 'plm_write' permission */
    get canWrite() {
        return this.permissions.includes('plm_write');
    }

    /** initialize */
    async init() {
        this.loading = true;

        // This is the BOM SPA's own shell (plmCreateBom), separate from the
        // admin SPA (plmCreateAdmin): both must fill the shared CSRF token
        // holder from their own context. The token is session-stable, so
        // setting it twice is harmless.
        Api.csrfToken = this.csrf;

        if (this.categories == null) {
            var cat = new Api('content/categories');
            this.categories = await cat.all();
        }

        if (this.statusList == null) {
            var stat = new Api('content/status');
            this.statusList = await stat.all();
        }

        // All variants, for resolving the node's variantIDs to variant names.
        if (this.variantList == null) {
            var varAll = new Api('content/variants');
            this.variantList = await varAll.all();
        }

        var name = this.config['variant'];
        var api = new Api('content/variants');
        
        this.variant = await api.all({'variantName' : name});

        if (this.variant != null) {

            this.partNode = new BomNode(true, this);
            this.partNode.isRoot = true; // TOP badge, no qty meta
            this.partNode.depth = 0;
            await this.partNode.load(this.variant.revisionId);

            // Round 9: load the full-BOM part count (server-side) for the
            // footer. Independent of the tree load — the value is the
            // complete BOM size, not the number of currently rendered nodes.
            await this.fetchPartCount();
        }


        this.adminPage = this.config['admin-page'];
        this.loading = false;
    }

    getVariantId() {
        return this.variant == null ? null : this.variant.id;
    }

    /**
     * Tree toolbar (Round 7): run or clear the tree search. While active,
     * node fragments render their subtree visibility from searchVisible
     * instead of open, and every visible ancestor of a match is revealed —
     * the previous expand state is snapshotted per node so clearing the
     * query restores the tree exactly as it was.
     */
    setSearch(value) {
        this.searchQuery = (value == null) ? '' : String(value).trim();

        if (this.partNode == null) return;

        if (this.searchQuery.length == 0) {
            this.partNode.clearSearch();
            this.searching = false;
            return;
        }

        if (!this.searching) {
            this.partNode.saveSearchState();
        }
        this.partNode.applySearch(this.searchQuery);
        this.searching = true;
    }

    /**
     * "Expand all" (Round 8, §18.3 B1) — fetches every not-yet-loaded
     * composite bottom-up, then opens the whole tree. Previously this only
     * toggled `open` on already-loaded nodes, leaving unloaded composites as
     * empty slots.
     */
    async expandAll() {
        if (this.partNode == null || this.expandBusy) return;
        this.expandBusy = true;
        try {
            await this.partNode.expandAll();
        } finally {
            this.expandBusy = false;
        }
    }

    /** "Collapse all" — collapses every loaded node except the root. */
    collapseAll() {
        if (this.partNode == null) return;
        this.partNode.open = true; // the root stays open (it is the top part)
        if (this.partNode.subnodes != null) {
            this.partNode.subnodes.forEach(n => n.toggleAll(false));
        }
    }

    /**
     * "Refresh" (Round 8, §18.3 A1) — reloads the subnodes that are already
     * loaded: refetches the children of every composite that has been fetched
     * at least once, without touching nodes the user has never opened and
     * without collapsing the tree. No-op while a refresh is in flight.
     */
    async refreshAll() {
        if (this.partNode == null || this.refreshing) return;
        this.refreshing = true;
        try {
            await this.partNode.refreshLoaded();
            // Round 9: the footer count comes from the server, so "Refresh"
            // re-fetches it too (the value only changes when the BOM data
            // itself changes — not with open/close state).
            await this.fetchPartCount();
        } finally {
            this.refreshing = false;
        }
    }

    /**
     * "N parts in tree" (Round 9): pure getter for the server-side count
     * stored in partCountValue by fetchPartCount(). The old client-side
     * node walk (BomNode.countNodes) is gone — it only counted loaded
     * nodes, so the number changed whenever the user opened/closed or
     * refreshed the tree.
     */
    partCount() {
        return this.partCountValue;
    }

    /**
     * Round 9: fetch the full-BOM part count from the server
     * (GET content/bom?variantId=<pk> -> {"count": N}) and store it in
     * partCountValue. A fetch failure keeps the previous value (0 on the
     * first load) instead of blanking the footer with an error.
     */
    async fetchPartCount() {
        if (this.variant == null) {
            this.partCountValue = 0;
            return;
        }

        try {
            var api = new Api('content/bom');
            var res = await api.all({ 'variantId': this.getVariantId() });
            if (res != null) {
                this.partCountValue = res.count != null ? res.count : 0;
                // Root-node aggregate (the response carries it since the
                // compliance feature; keep the previous value on failure).
                if (res.rohsAgg != null) this.rootCompliance.rohsAgg = res.rohsAgg;
                if (res.reachAgg != null) this.rootCompliance.reachAgg = res.reachAgg;
            }
        } catch (e) {
            // keep the previous count on failure
        }
    }

    /**
     * Set the currently selected BOM node and fetch the detail data for its
     * part revision.
     *
     * The node payload already carries the part row (prefixed `part_*`) and the
     * revision row, plus the BOM join fields (quantity, designators, variantIDs).
     * What it does not carry is the manufacturer/supplier links and the uploaded
     * documents, so those are fetched by id into `this.detail`.
     *
     * To keep the pane smooth when switching between nodes, the previous node's
     * content is kept visible (dimmed via `switching`) until the new data is
     * ready, then swapped atomically. A generation counter discards stale
     * responses if the user clicks another node before the current fetch
     * finishes. If the fetch itself fails, the pane still switches to the new
     * node and degrades to an empty detail (same as before this change).
     */
    async setNodeDetails(node) {
        // Remember the selection so the tree entry can be styled (focus on a
        // link would be lost on any click away).
        this.selectedNodeId = node.id;
        // Keep the previous content on screen, dimmed, while the new data
        // loads; the swap below reveals the new node in one step.
        this.switching = true;
        this._gen = (this._gen || 0) + 1;
        const gen = this._gen;

        let detail = null;
        try {
            detail = await this.fetchDetail(node);
        } catch (e) {
            detail = null; // degrade to an empty detail (see below)
        }
        if (gen !== this._gen) return; // a newer selection superseded this one

        this.nodeDetails = node;
        this.detail = detail == null
            ? { manufacturers: null, documents: null, logo: null }
            : detail;
        this.switching = false;
    }

    /**
     * Fetch the manufacturer/supplier links, uploaded documents and logo for a
     * revision. Resolves to a complete detail object; a missing or failing logo
     * degrades to null so one problem cannot blank the pane. May reject if a
     * fetch fails outright, which setNodeDetails() handles by degrading to an
     * empty detail.
     */
    async fetchDetail(node) {
        const [manufacturers, documents, logo] = await Promise.all([
            this.fetchManufacturers(node.part_id),
            this.fetchDocuments(node.id),
            this.fetchLogo(node.id)
        ]);

        return {
            manufacturers: manufacturers,
            documents: documents,
            logo: logo
        };
    }

    /**
     * Fetch the manufacturer part rows for a part. Each row carries its own
     * supplier rows (fetched per MPN) under the `suppliers` key.
     */
    async fetchManufacturers(partId) {
        if (partId == null) return [];

        var api = new Api('content/partmanu');
        const manufacturers = await api.all({ 'partId': partId });
        if (manufacturers == null) return [];

        await Promise.all(manufacturers.map(async (m) => {
            m.suppliers = await this.fetchSuppliers(m.id);
        }));

        return manufacturers;
    }

    /**
     * Fetch the supplier part rows for a single manufacturer part (MPN) row.
     */
    async fetchSuppliers(mpnId) {
        if (mpnId == null) return [];

        var api = new Api('content/partsup');
        const suppliers = await api.all({ 'mpnId': mpnId });
        return suppliers == null ? [] : suppliers;
    }

    /**
     * Fetch the uploaded documents for a revision. The list route is path-based
     * (documents/<revisionId>), matching how the Revision view loads its own
     * document list.
     */
    async fetchDocuments(revisionId) {
        if (revisionId == null) return [];

        var api = new Api(`documents/${revisionId}`);
        const documents = await api.all();
        return documents == null ? [] : documents;
    }

    /**
     * Fetch the attached logo for a revision (or null when none is set).
     * The logo route returns a JSON null for "no logo", so the result is
     * the metadata object or null. A fetch failure is treated as no logo
     * so a logo problem cannot take the whole detail pane down.
     */
    async fetchLogo(revisionId) {
        if (revisionId == null) return null;

        var api = new Api(`logo/${revisionId}`);
        try {
            const logo = await api.all();
            return logo == null ? null : logo;
        } catch (e) {
            return null;
        }
    }

    /**
     * URL to the admin SPA parts view focused on the given part.
     */
    partEditUrl(partId) {
        if (this.adminPage == null || partId == null) return null;
        return `doku.php?id=${this.adminPage}&view=parts&partId=${partId}`;
    }

    /**
     * URL to the parts view already on the Manufacturers tab, so the
     * manufacturer/supplier "manage" link from the BOM pane lands directly
     * on the MPN/SPN maintenance (suppliers are edited there per MPN row).
     */
    partManuUrl(partId) {
        if (this.adminPage == null || partId == null) return null;
        return `doku.php?id=${this.adminPage}&view=parts&partId=${partId}&tab=manufacturers`;
    }

    /**
     * URL to the admin SPA revision editor for the given revision.
     */
    revisionEditUrl(revisionId) {
        if (this.adminPage == null || revisionId == null) return null;
        return `doku.php?id=${this.adminPage}&view=revision&revisionId=${revisionId}`;
    }

    /**
     * URL to the revision editor already switched to the Documents tab, so
     * the document "manage" link lands directly on the upload area.
     */
    revisionDocsUrl(revisionId) {
        if (this.adminPage == null || revisionId == null) return null;
        return `doku.php?id=${this.adminPage}&view=revision&revisionId=${revisionId}&tab=documents`;
    }

    /**
     * URL to the revision editor already switched to the Logo tab, so the
     * logo "Manage" link lands directly on the logo upload area.
     */
    revisionLogoUrl(revisionId) {
        if (this.adminPage == null || revisionId == null) return null;
        return `doku.php?id=${this.adminPage}&view=revision&revisionId=${revisionId}&tab=logo`;
    }

    /**
     * Resolve a node's variantIDs (int[] from the BOM join) to their variant
     * names, comma separated. Falls back to the raw id when a variant is
     * unknown, so no entry is silently lost.
     */
    variantNames(variantIDs) {
        if (!variantIDs || variantIDs.length == 0) return '';

        const names = variantIDs.map(id => {
            const found = (this.variantList || []).find(v => v.id == id);
            return found ? found.name : id;
        });

        return names.join(', ');
    }

    /**
     * Download URL for an uploaded document.
     */
    documentUrl(doc) {
        if (this.nodeDetails == null || doc == null) return '#';
        return new Api('documents').downloadUrl(this.nodeDetails.id, doc.id);
    }

    isDocumentPdf(doc) {
        return this.isDocType(doc, ['application/pdf'], ['pdf']);
    }

    isDocumentDoc(doc) {
        return this.isDocType(doc, [
            'application/msword',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        ], ['doc', 'docx']);
    }

    isDocumentXls(doc) {
        return this.isDocType(doc, [
            'application/vnd.ms-excel',
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        ], ['xls', 'xlsx']);
    }

    isDocType(doc, mimes, exts) {
        if (doc == null) return false;
        const mime = (doc.mimeType || '').toLowerCase();
        if (mimes.includes(mime)) return true;

        const name = (doc.fileName || '').toLowerCase();
        const dot = name.lastIndexOf('.');
        if (dot >= 0 && exts.includes(name.substring(dot + 1))) return true;

        return false;
    }

    documentIcon(doc) {
        if (this.isDocumentPdf(doc)) return '<i class="fa fa-file-pdf doc-icon doc-icon-pdf"></i>';
        if (this.isDocumentDoc(doc)) return '<i class="fa fa-file-word doc-icon doc-icon-doc"></i>';
        if (this.isDocumentXls(doc)) return '<i class="fa fa-file-excel doc-icon doc-icon-xls"></i>';
        return '<i class="fa fa-file doc-icon doc-icon-generic"></i>';
    }

    formatFileSize(bytes) {
        if (bytes == null) return '';
        if (bytes < 1024) return `${bytes} B`;
        if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
        return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    }

    async isComposite(categoryId) {
        if (this.categories == null) return false;

        const found = this.categories.find(entry => entry.id == categoryId);
        return found.composite;
    }

    getCategoryName(categoryId) {
        if (this.categories == null) return categoryId;

        const found = this.categories.find(entry => entry.id == categoryId);
        return found ? found.name : categoryId;
    }

    /**
     * Download URL of the category's icon image, or null when the category
     * has no icon (or its data is not loaded yet). The categories list is
     * fetched once at view init and carries `iconUrl` per row (Step 5).
     */
    getCategoryIcon(categoryId) {
        if (this.categories == null) return null;

        const found = this.categories.find(entry => entry.id == categoryId);
        return (found != null && found.iconUrl != null) ? found.iconUrl : null;
    }

    getStatusName(statusId) {
        if (this.statusList == null) return statusId;

        const found = this.statusList.find(entry => entry.id == statusId);
        return found ? found.name : statusId;
    }

    // ---------------------------------------------------------------------
    // RoHS / REACH compliance (detail pane + tree dots)
    // ---------------------------------------------------------------------

    /** "RoHS" / "REACH" — same labels the revision Compliance tab uses. */
    regLabel(reg) {
        return reg === 'rohs' ? 'RoHS' : 'REACH';
    }

    /**
     * Synchronous composite check for template bindings (the async
     * isComposite() is the one BomNode uses with await).
     */
    isCompositeCategory(categoryId) {
        if (this.categories == null) return false;

        const found = this.categories.find(entry => entry.id == categoryId);
        return found != null && !!found.composite;
    }

    /**
     * Does the given category require the regulation? Unknown/missing
     * category defaults to "required" (fail-safe: the part is counted in
     * the aggregation).
     */
    categoryRequires(categoryId, reg) {
        if (this.categories == null) return true;

        const found = this.categories.find(entry => entry.id == categoryId);
        if (found == null) return true;
        return found[reg + 'Required'] ? true : false;
    }

    /** Does the SELECTED node's category require the regulation? */
    complianceRequired(reg) {
        if (this.nodeDetails == null) return true;
        return this.categoryRequires(this.nodeDetails.part_categoryId, reg);
    }

    /** Manual status stored on the revision (buildRevisionData payload). */
    complianceManual(reg) {
        if (this.nodeDetails == null) return 'unknown';
        const value = this.nodeDetails[reg + 'Status'];
        return value == null ? 'unknown' : value;
    }

    /**
     * Calculated (subtree) status of the selected node. Child nodes carry
     * their aggregate in the BOM payload (rohsAgg/reachAgg); the root node
     * does not, so for it the variant-level aggregate from fetchPartCount()
     * is used instead.
     */
    complianceAgg(reg) {
        if (this.nodeDetails == null) return 'unknown';

        const key = reg + 'Agg';
        if (this.nodeDetails[key] != null) return this.nodeDetails[key];

        if (this.partNode != null && this.partNode.revision != null
                && this.nodeDetails.id == this.partNode.revision.id) {
            return this.rootCompliance[key] != null ? this.rootCompliance[key] : 'unknown';
        }

        return 'unknown';
    }

    /** Display label for a manual status or aggregate value. */
    complianceStatusLabel(value) {
        switch (value) {
            case 'unknown':          return 'Unknown';
            case 'auto_conform':     return 'Auto - conform';
            case 'reviewed_conform': return 'Reviewed - conform';
            case 'non_conform':      return 'Non-conform';
            case 'conform':          return 'Conform';
            case 'not_applicable':   return 'N/A';
            default:                 return value;
        }
    }

    /**
     * Badge color class for a manual status or aggregate value:
     * non_conform = red, unknown = orange, auto_conform = light green,
     * reviewed_conform (and the legacy aggregate 'conform') = dark green.
     */
    complianceBadgeClass(value) {
        if (value == null || value === 'not_applicable') return 'compliance-badge-na';
        if (value === 'non_conform') return 'compliance-badge-bad';
        if (value === 'auto_conform') return 'compliance-badge-auto';
        if (value === 'conform' || value === 'reviewed_conform') return 'compliance-badge-ok';
        return 'compliance-badge-unknown';
    }

    /**
     * Manual-vs-calculated divergence for a REQUIRED regulation: '' (none),
     * 'compliance-warn' (orange) or 'compliance-bad' (red). The aggregate is
     * the worst status of the subtree (which includes the node itself), so
     * it is never better than the manual status — a divergence exists only
     * when the aggregate is WORSE (higher severity rank):
     * reviewed_conform(0) < auto_conform(1) < unknown(2) < non_conform(3).
     * A non_conform aggregate is red, any other worsening is orange.
     */
    complianceDeviation(reg) {
        if (!this.complianceRequired(reg)) return '';

        const agg = this.complianceAgg(reg);
        if (agg === 'not_applicable') return '';

        const rank = { reviewed_conform: 0, conform: 0, auto_conform: 1, unknown: 2, non_conform: 3 };
        const manual = this.complianceManual(reg);
        if (rank[agg] == null || rank[manual] == null || rank[agg] <= rank[manual]) return '';

        if (agg === 'non_conform') return 'compliance-bad';
        return 'compliance-warn';
    }

    /**
     * URL to the revision editor already switched to the Compliance tab, so
     * the "Manage" link from the BOM pane lands directly on the status form.
     */
    revisionComplianceUrl(revisionId) {
        if (this.adminPage == null || revisionId == null) return null;
        return `doku.php?id=${this.adminPage}&view=revision&revisionId=${revisionId}&tab=compliance`;
    }

}
