class Revision  {

    /**
     * 
     * @param {*} appControl 
     * @param {*} context 
     */
    constructor(appControl, context) {        
        this.baseuri = `content/bom`;
        this.appControl = appControl;
        this.context = context;
        this.permissions = appControl.permissions ?? [];
        this.breadcrumbs = [];
        this.statusList = null;
        this.categories = null;
        this.revision = null;
        this.variantList = null;
        this.selectedChild = null;
        this.tab = 'documents'

        // Document / upload state
        this.selectedFiles = [];   // [{ file, name, type, size, categoryId, status, progress, error }]
        this.docList = null;       // ItemContainer of server-backed attached documents
        this.docCategories = [];   // [{id, name, ...}] masterdata document categories
        this.uploading = false;
        this.activeUpload = null;  // { fileName, progress } for the progress bar
        this.uploadError = null;
        this.dragCat = {};         // per-category drag highlight { catId: { over, depth } }

        // Revision logo state
        this.logo = null;          // { id, fileName, size, uploadedBy, created, url } | null
        this.logoLoading = false;
        this.logoFile = null;      // File chosen via the file picker
        this.logoUploading = false;
        this.logoError = null;

        // RoHS/REACH compliance state (manual status per revision,
        // update0007.sql). Synced from the revision payload in setup().
        this.compliance = {
            rohs: { status: 'unknown', comment: '' },
            reach: { status: 'unknown', comment: '' }
        };
        this.complianceSaving = false;
        this.complianceError = null;
        this.complianceSaved = false;
    }

    /** Whether the current user has the 'plm_write' permission */
    get canWrite() {
        return this.permissions.includes('plm_write');
    }

    async setup() {

        // Initial tab from the URL (e.g. the BOM pane's "Manage documents"
        // link opens the editor directly on the Documents tab). Only known
        // tab values are honored; anything else keeps the default.
        if (this.context && ['documents', 'logo', 'structure', 'compliance'].includes(this.context['tab'])) {
            this.tab = this.context['tab'];
        }

        if (this.statusList == null) {
            var api = new Api('content/status');
            this.statusList = await api.all();
        }

        if (this.categories == null) {
            var api = new Api('content/categories');
            this.categories = await api.all();
        }

        // Document categories (drop canvases); loaded once.
        if ((this.docCategories == null) || (this.docCategories.length === 0)) {
            var api = new Api('content/documentcategories');
            this.docCategories = await api.all();
        }


        // Assign Context to revision... now statusList is loaded.
        var revisionId = this.context['revisionId'];
        if (revisionId) {
            var api = new Api('content/versions');
            this.revision = await api.get(revisionId);
        } else {
            this.revision = null;
        }

        // Sync the compliance tab's local state from the stored status.
        this.syncCompliance();

        if (this.revision) {            

            // load attached logo + documents
            await this.loadLogo();
            this.docList = this.buildDocumentList();
            await this.docList.loadItems(true);

            // build breadcrumbs
            if (this.context['parentPath'] != null) {
                this.breadcrumbs.push(...this.context.parentPath);
            }

            if (this.breadcrumbs.length >= 5) {
                this.breadcrumbs.splice(0, (this.breadcrumbs.length - 4)); // remove the first
            }

            this.breadcrumbs.push({
                'id' : this.revision.id,
                'name' : this.revision.part_ipn + ' - ' + this.revision.revisionTag
            });

            // check composite feature
            if (!this.hasChildren(this.revision.part_categoryId)) {
                this.childList = null;
                return;
            }
        }

        this.childList = new ItemContainer(
            this.baseuri,
            {
                "title": null, // title is set in html
                'select': (item, field) => this.childSelect(item, field),
                'actions': {
                    "edit" : {
                        'icon': 'fa fa-pencil-square-o',
                        'callback' : (item) => this.doEdit(item)
                    },
                    "details" : {
                        'icon': 'fa fa-cog',
                        'title': 'Open revision',
                        'visibleToReaders': true,
                        'noRefresh': true,
                        'callback': (item) => this.appControl.loadView('revision', {
                            'revisionId' : item.id,
                            'parentPath': this.breadcrumbs
                        })
                    }
                },
                "fields": [
                    {
                        "name": "id",
                        "label": "ID",
                    },
                    {
                        "name": "parentId",
                        "label": "Parent ID",
                        "hidden" : true
                    },
                    {
                        "name": "revisionTag",
                        "label": "Revision",
                        // Not selectable: plain-text cell, no link, no
                        // click behavior — navigation to the revision view
                        // is the "details" action in the Action column.
                        "select": false,
                        "html": (item) => { return `<span>${item.part_description}</span><span class='small' >${item.part_ipn} - ${item.revisionTag}</span>` }
                    },
                    {
                        "name" : "part_categoryId",
                        "label" : "Category",
                        "choice" : this.categories,
                        // Header dropdown filter over the category enum
                        // (replaces the old radio-choice list).
                        "filter" : true,
                        // Table cell: <icon> <name> (the editor dropdown is
                        // untouched — "html" only affects the table).
                        "html": (item) => this.categoryCellHtml(item, 'part_categoryId')
                    },
                    {
                        "name": "quantity",
                        "label": "Quantity",
                        "editable" : true
                    },
                    {
                        "name": "variantIDs",
                        "label": "Variants",
                        "editable" : false,
                        // Editing the variant assignment is a write operation.
                        "select" : this.canWrite,
                        // Unlike the checkbox columns this one enters focus
                        // mode: clicking collapses the table to the row and
                        // "Back to list" closes the variant panel via
                        // childSelect(null) → editVariants(null).
                        "value" : (item) => { return this.getVariantsField(item); }
                    },
                    {
                        "name": "statusId",
                        "label": "Status",
                        "choice": this.statusList,
                    },
                    {
                        "name": "isChild",
                        "label": "Is Child",
                        // Toggling the child flag is a write operation.
                        "select" : this.canWrite,
                        // Checkbox-style column: the click performs the write
                        // but must not collapse the table into focus mode.
                        "noFocus" : true,
                        // Filter by child state (checkbox dropdown: Selected
                        // / Not selected), mirroring the check-icon logic.
                        "selectFilter" : true,
                        "selectState": (item, f) => { return item.quantity > 0; },
                        "value": (item) => { return item.quantity > 0 ? 'true' : 'false'; },
                        "html": (item) => { return (item.quantity > 0) ? "<i class='fa fa-check-square-o' >" : "<i class='fa fa-square-o' >"; }
                    },
                    {
                        "name": "designators",
                        "label": "Designators",
                        "editable": true
                    }
                ]
            },
            null,
            this.permissions
        );

        if (this.revision !== null) {
            await this.childList.loadFiltered({'parentId': this.revision.id});
        }
        else {
            await this.childList.loadItems(true);            
        }        
    }

    hasChildren(categoryId) {
        if (this.categories == null) return false;

        const found = this.categories.find(entry => entry.id == categoryId);
        // console.log("hasChildten: " + found.composite);
        return found.composite;
    }

    async getCategoryName(categoryId) {
        if (this.categories == null) return categoryId;

        const found = this.categories.find(entry => entry.id == categoryId);
        return found.name;
    }

    /**
     * Table cell for a category field: `<icon> <name>`. The icon is the
     * category's own image from the cached content/categories payload
     * (iconUrl/iconName — the authed download-route URL only, never a
     * filesystem path). Falls back to the plain name when the category has no
     * icon, and '' when the row has no/unknown category.
     */
    categoryCellHtml(item, key) {
        const categoryId = item[key];
        if (this.categories == null || categoryId == null) return '';

        const found = this.categories.find(entry => entry.id == categoryId);
        if (found == null) return '';

        const name = this.escapeHtml(found.name || '');
        if (found.iconUrl == null) return name;

        const title = this.escapeHtml(found.iconName || found.name || 'icon');
        return `<img class="part-cat-icon" src="${found.iconUrl}" title="${title}" alt="">${name}`;
    }

    async getStatusName(statusId) {
        if (this.statusList == null) return statusId;

        const found = this.statusList.find(entry => entry.id == statusId);
        return found.name;
    }

    async getVariantsField(bomItem) {
        var res = null;

        for (var entry of bomItem.variantIDs) {
            if (res == null) {
                res = `${entry}`;
            } 
            else {
                res = `${res}, ${entry}`;
            }
        }

        if (res == null) res = 'any';
        // console.log(JSON.stringify(bomItem));

        return res;
    }

    async doEdit(childItem) {
        return await this.childList.doEdit(childItem);  
    }

    async openPart(partId) {
        if (partId == null) return;
        await this.appControl.loadView('parts', partId);
    }

    async openParent(parentId) {
        var idx = this.breadcrumbs.findIndex(item => item.id === parentId);

        if ((idx >= 0) && (idx < this.breadcrumbs.length)) {
            this.breadcrumbs.splice(idx, this.breadcrumbs.length - idx);

            // console.log("new parents: " + JSON.stringify(this.breadcrumbs));

            this.appControl.loadView('revision', {
                'revisionId' : parentId,
                'parentPath' : this.breadcrumbs
            });            
        }

        return;
    }

    async setTab(tab) {
        this.tab = tab;
    }

    // ------------------------------------------------------------------
    // Documents
    // ------------------------------------------------------------------

    /**
     * Build the ItemContainer that lists the documents attached to this
     * revision. The container fetches its own rows from
     * GET documents/<revisionId> and re-loads after actions.
     */
    buildDocumentList() {
        if (this.revision == null) return null;

        return new ItemContainer(`documents/${this.revision.id}`, {
            "title": null, // heading is rendered by the fragment
            "actions": {
                "edit": {
                    'icon': 'fa fa-pencil-square-o',
                    'callback': (item) => this.editDocument(item)
                },
                "delete": {
                    'icon': 'fa fa-trash-o',
                    'callback': (item) => this.deleteDocument(item)
                }
            },
            "fields": [
                {
                    "name": "id",
                    "label": "ID",
                    "hidden": true
                },
                {
                    "name": "revisionId",
                    "label": "Revision",
                    "hidden": true
                },
                {
                    "name": "fileName",
                    "label": "File name",
                    // Editable in the editor (free text). The table cell keeps the
                    // download link + type icon via "html" (html only affects the
                    // table; the editor renders a text input bound to fileName).
                    "editable": true,
                    "html": (item) => {
                        const icon = this.documentIcon(item);
                        const url = this.getDocumentUrl(item);
                        const name = this.escapeHtml(item.fileName || '');
                        return `<a href="${url}" target="_blank" class="doc-link">${icon}<span class="doc-name">${name}</span></a>`;
                    }
                },
                {
                    "name": "type",
                    "label": "Type",
                    "value": (item) => this.getFileTypeName(item.mimeType)
                },
                {
                    "name": "categoryId",
                    "label": "Category",
                    // Editable dropdown in the editor, bound to the real categoryId
                    // data field so the PUT sends an integer id. The table cell
                    // shows the display name (html takes priority over the choice
                    // lookup, so a legacy uncategorised row renders as "—").
                    "editable": true,
                    "choice": this.docCategories,
                    "html": (item) => this.escapeHtml(item.categoryName || '—')
                },
                {
                    "name": "size",
                    "label": "Size",
                    "value": (item) => this.formatFileSize(item.size)
                },
                {
                    "name": "uploadedBy",
                    "label": "Uploaded by",
                    "value": (item) => this.escapeHtml(item.uploadedBy || '—')
                },
                {
                    "name": "created",
                    "label": "Uploaded on",
                    "value": (item) => this.formatDate(item.created)
                }
            ]
        }, null, this.permissions);
    }

    /**
     * Font icon for a stored document based on its type.
     */
    documentIcon(doc) {
        if (this.isDocumentPdf(doc)) return '<i class="fa fa-file-pdf doc-icon doc-icon-pdf"></i>';
        if (this.isDocumentDoc(doc)) return '<i class="fa fa-file-word doc-icon doc-icon-doc"></i>';
        if (this.isDocumentXls(doc)) return '<i class="fa fa-file-excel doc-icon doc-icon-xls"></i>';
        return '<i class="fa fa-file doc-icon doc-icon-generic"></i>';
    }

    /**
     * Open the editor for a stored document's editable fields (name + category).
     * Delegates to the container's doEdit (sets editing + returns the item) so
     * the editor is shown; saving it issues the PUT handled by
     * DocumentsApi::handleUpdate.
     */
    async editDocument(doc) {
        if (!this.canWrite) return null;

        if ((this.revision == null) || (doc == null)) return null;
        return await this.docList.doEdit(doc);
    }

    async deleteDocument(doc) {
        if (!this.canWrite) return;

        if ((this.revision == null) || (doc == null)) return;

        const name = doc.fileName || doc.id;
        if (!confirm(`Delete document "${name}"? The stored file and its record will be removed.`)) {
            return;
        }

        var api = new Api(`documents/${this.revision.id}`);
        try {
            await api.delete(doc.id);
        } catch (e) {
            this.uploadError = e.message;
        }
        // ItemContainer.itemAction re-loads items after the callback returns.
    }

    formatDate(value) {
        if (value == null) return '';
        const d = new Date(value);
        if (isNaN(d.getTime())) return value;
        return d.toLocaleString();
    }

    /**
     * Minimal HTML escaping for user-supplied strings rendered via x-html.
     */
    escapeHtml(value) {
        if (value == null) return '';
        return String(value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    onFileChosen($event) {
        // The upload area is only rendered for writers.
        if (!this.canWrite) return;

        const input = $event.target;
        // Picked files get the default category (the row named "Other").
        this.addFiles(input.files, this.defaultCategoryId());

        // Reset so re-picking the same file re-fires change.
        input.value = '';
    }

    /**
     * The default category for files that did not land on a specific
     * drop canvas (i.e. picked via the file chooser). Resolves the row
     * named "Other"; null when it does not exist (upload then stores no
     * category).
     */
    defaultCategoryId() {
        if ((this.docCategories == null) || (this.docCategories.length === 0)) return null;
        const def = this.docCategories.find((c) => (c.name || '') === 'Other');
        return (def != null) ? def.id : null;
    }

    // Shared path for files arriving from the picker or drag-and-drop.
    addFiles(fileList, categoryId = null) {
        for (const file of Array.from(fileList)) {
            this.selectedFiles.push({
                file: file,
                name: file.name,
                type: file.type,
                size: file.size,
                categoryId: categoryId,
                status: 'queued',
                progress: 0,
                error: null
            });
        }
    }

    /**
     * Display name for a pending file's assigned category id.
     */
    categoryName(id) {
        if (id == null) return '—';
        const c = (this.docCategories || []).find((e) => (e.id == id));
        return (c != null) ? c.name : String(id);
    }

    // --- Per-category drop canvas -------------------------------------

    // Drag-over highlight state per category. dragenter/dragleave also fire
    // on child elements, so a depth counter keeps the highlight stable
    // while inside a canvas.
    catDragState(catId) {
        if (this.dragCat[catId] == null) {
            this.dragCat[catId] = { over: false, depth: 0 };
        }
        return this.dragCat[catId];
    }

    onCatDragEnter(catId) {
        const s = this.catDragState(catId);
        s.depth++;
        s.over = true;
    }

    // Must keep firing while the pointer moves for the drop to stay allowed.
    onCatDragOver(catId, $event) {
        $event.preventDefault();
        const s = this.catDragState(catId);
        s.over = true;
    }

    onCatDragLeave(catId) {
        const s = this.catDragState(catId);
        s.depth = Math.max(0, s.depth - 1);
        if (s.depth === 0) {
            s.over = false;
        }
    }

    // The canvas receives the drop; the dropped files take this category.
    onCatDrop(catId, $event) {
        $event.preventDefault();
        // The drop canvases are only rendered for writers.
        if (this.canWrite) {
            const files = ($event.dataTransfer != null) ? $event.dataTransfer.files : null;
            if (files != null) {
                this.addFiles(files, catId);
            }
        }
        // The drag finished on the canvas — reset its highlight state.
        this.dragCat[catId] = { over: false, depth: 0 };
    }

    removeFile(index) {
        this.selectedFiles.splice(index, 1);
    }

    async uploadFiles($event) {
        $event.preventDefault();

        // Uploading documents is a write operation.
        if (!this.canWrite) return;

        if ((this.revision == null) || this.uploading || (this.selectedFiles.length === 0)) return;

        this.uploading = true;
        this.uploadError = null;

        const api = new Api(`documents/${this.revision.id}`);

        // Upload the current set; files are removed from the drop box as they
        // succeed so they cannot be re-uploaded by a later submit. Failed files
        // are kept (flagged) so the user can retry or remove them.
        const pending = this.selectedFiles.slice();
        for (const entry of pending) {
            entry.status = 'uploading';
            entry.progress = 0;
            this.activeUpload = { fileName: entry.name, progress: 0 };

            try {
                await api.upload(entry.file, (p) => {
                    entry.progress = p;
                    if (this.activeUpload) this.activeUpload.progress = p;
                }, entry.categoryId);
                entry.status = 'success';
                // Drop the just-uploaded file from the drop box.
                const idx = this.selectedFiles.indexOf(entry);
                if (idx >= 0) {
                    this.selectedFiles.splice(idx, 1);
                }
                // Refresh the attached-documents table with the new row.
                await this.docList.loadItems(true);
            } catch (e) {
                entry.status = 'error';
                entry.error = e.message;
                this.uploadError = e.message;
            }
        }

        this.activeUpload = null;
        this.uploading = false;
    }

    async removeDocument(doc) {
        if (!this.canWrite) return;

        if (this.revision == null) return;
        var api = new Api(`documents/${this.revision.id}`);
        try {
            await api.delete(doc.id);
            this.documents = await this.loadDocuments();
        } catch (e) {
            this.uploadError = e.message;
        }
    }

    getDocumentUrl(doc) {
        if ((this.revision == null) || (doc == null)) return '#';
        return new Api('documents').downloadUrl(this.revision.id, doc.id);
    }

    // ------------------------------------------------------------------
    // RoHS / REACH compliance (manual status per revision)
    // ------------------------------------------------------------------

    /** Status enum + display labels (backend-validated in PlmMgrVersions). */
    get complianceStatusOptions() {
        return [
            { value: 'unknown',          label: 'Unknown' },
            { value: 'auto_conform',     label: 'Auto - conform' },
            { value: 'reviewed_conform', label: 'Reviewed - conform' },
            { value: 'non_conform',      label: 'Non-conform' }
        ];
    }

    /** Display name for a regulation key ('rohs' | 'reach'). */
    regLabel(reg) {
        return reg === 'rohs' ? 'RoHS' : 'REACH';
    }

    /**
     * Whether the part's category requires the regulation. Drives the N/A
     * badge only — the status stays editable either way (a part may
     * document compliance even though the category is not counted in the
     * BOM aggregation). Unknown/missing category defaults to "required".
     */
    regRequired(reg) {
        if ((this.revision == null) || (this.categories == null)) return true;
        const found = this.categories.find(entry => entry.id == this.revision.part_categoryId);
        if (found == null) return true;
        const flag = (reg === 'rohs') ? found.rohsRequired : found.reachRequired;
        return (flag === undefined) ? true : (flag == 1);
    }

    /**
     * Comment is mandatory for the manual statuses 'reviewed_conform' and
     * 'non_conform' (enforced client-side here and on the backend in
     * PlmMgrVersions::update()).
     */
    commentRequired(reg) {
        const s = this.compliance[reg].status;
        return (s === 'reviewed_conform') || (s === 'non_conform');
    }

    /** Comment placeholder with the agreed comment convention. */
    regCommentPlaceholder(reg) {
        return (reg === 'rohs')
            ? 'e.g. "Auto: Mouser, 2026-01-01: RoHS conform" or "Reviewed 2026-12-16 (user): no lead found"'
            : 'e.g. "Auto: Farnell, 2026-01-01: SVHC list 2025-12-31, no candidate found" or "Reviewed 2026-12-16 (user): Art. 33 statement"';
    }

    /** Copy the stored (server-side) status into the local form state. */
    syncCompliance() {
        if (this.revision == null) return;
        this.compliance.rohs.status  = this.revision.rohsStatus  || 'unknown';
        this.compliance.reach.status = this.revision.reachStatus || 'unknown';
        this.compliance.rohs.comment  = this.revision.rohsComment  || '';
        this.compliance.reach.comment = this.revision.reachComment || '';
    }

    /**
     * Save the manual RoHS/REACH status of this revision via
     * PUT content/versions/<id>. The calculated (subtree) status is never
     * stored — it is derived per variant in the BOM view.
     */
    async saveCompliance() {
        // Saving the compliance status is a write operation.
        if (!this.canWrite) return;

        if ((this.revision == null) || this.complianceSaving) return;

        // Client-side validation of the comment-required rule (the backend
        // enforces the same rule and will reject otherwise).
        for (const reg of ['rohs', 'reach']) {
            if (this.commentRequired(reg) && ((this.compliance[reg].comment) || '').trim() === '') {
                this.complianceError =
                    `${this.regLabel(reg)}: a comment is required when the status is ` +
                    `"Reviewed - conform" or "Non-conform".`;
                this.complianceSaved = false;
                return;
            }
        }

        this.complianceSaving = true;
        this.complianceError = null;
        this.complianceSaved = false;

        try {
            var api = new Api('content/versions');
            const res = await api.put(this.revision.id, {
                rohsStatus:  this.compliance.rohs.status,
                rohsComment:  this.compliance.rohs.comment,
                reachStatus:  this.compliance.reach.status,
                reachComment: this.compliance.reach.comment
            });

            // Re-sync from the server response so the form always reflects
            // the stored value (e.g. a trimmed-away comment).
            if (res != null) {
                this.revision.rohsStatus  = res.rohsStatus;
                this.revision.reachStatus = res.reachStatus;
                this.revision.rohsComment  = res.rohsComment;
                this.revision.reachComment = res.reachComment;
                this.syncCompliance();
            }
            this.complianceSaved = true;
        } catch (e) {
            this.complianceError = e.message;
        }
        this.complianceSaving = false;
    }

    // ------------------------------------------------------------------
    // Revision logo
    // ------------------------------------------------------------------

    /**
     * Fetch the attached logo for this revision (or null). A 404-free design:
     * the route returns a JSON null when no logo is set, so any non-null
     * result is the logo metadata.
     */
    async loadLogo() {
        if (this.revision == null) {
            this.logo = null;
            return;
        }
        this.logoLoading = true;
        try {
            var api = new Api(`logo/${this.revision.id}`);
            this.logo = await api.all();
        } catch (e) {
            this.logo = null;
        }
        this.logoLoading = false;
    }

    onLogoChosen($event) {
        const input = $event.target;
        if (input.files && input.files.length > 0) {
            this.logoFile = input.files[0];
            this.logoError = null;
        }
        input.value = '';
    }

    onLogoDragOver($event) {
        $event.preventDefault();
    }

    onLogoDrop($event) {
        $event.preventDefault();
        const files = ($event.dataTransfer != null) ? $event.dataTransfer.files : null;
        if (files && files.length > 0) {
            this.logoFile = files[0];
            this.logoError = null;
        }
    }

    async uploadLogo($event) {
        if ($event && $event.preventDefault) $event.preventDefault();

        // Uploading the logo is a write operation.
        if (!this.canWrite) return;

        if ((this.revision == null) || this.logoUploading || (this.logoFile == null)) return;

        this.logoUploading = true;
        this.logoError = null;

        try {
            var api = new Api(`logo/${this.revision.id}`);
            this.logo = await api.upload(this.logoFile, null, null);
            this.logoFile = null;
        } catch (e) {
            this.logoError = e.message;
        }
        this.logoUploading = false;
    }

    async deleteLogo() {
        // Removing the logo is a write operation.
        if (!this.canWrite) return;

        if ((this.revision == null) || (this.logo == null)) return;

        if (!confirm('Remove the logo from this revision? The stored image and its record will be deleted.')) {
            return;
        }

        try {
            var api = new Api('logo');
            await api.delete(this.revision.id);
            this.logo = null;
            this.logoError = null;
        } catch (e) {
            this.logoError = e.message;
        }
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

    getFileTypeName(mime) {
        const map = {
            'application/pdf': 'PDF',
            'application/msword': 'Word',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'Word',
            'application/vnd.ms-excel': 'Excel',
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'Excel',
            'text/plain': 'Text',
            'image/png': 'PNG',
            'image/jpeg': 'JPEG',
            'image/gif': 'GIF',
            'application/zip': 'Zip',
            'application/x-rar-compressed': 'RAR',
            'application/vnd.rar': 'RAR'
        };
        return map[mime] || 'Generic';
    }

    formatFileSize(bytes) {
        if ((bytes == null) || isNaN(bytes)) return '';
        if (bytes < 1024) return `${bytes} B`;
        if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
        return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    }
        
    async childSelect(childItem, field) {
        if (childItem != null) {
            switch (field) {
                case 'isChild':
                    this.childAddRemove(childItem);
                    return;

                case 'variantIDs':
                    this.editVariants(childItem);
                    return;

                default:
                    console.log("Selected " + JSON.stringify(childItem));
                    return;
            }
        } else {
            this.editVariants(null);
        }
    }

    async childAddRemove(childItem) {
        if (!this.canWrite) return;

        if ((this.revision === null) || (this.childList === null)) {
            return;
        } 

        if (childItem.quantity > 0) {
            childItem.quantity = 0;
        } else {
            childItem.quantity = 1;
        }

        var api = new Api(this.baseuri);
        await api.put(childItem.id, {
            'parentId' : this.revision.id,
            'quantity' : childItem.quantity
        })

        this.childList.loadItems(true);
    }

    async editVariants(childItem) {
        if (childItem == null) {
            this.selectedChild = null;
            this.variantList = null;
            return;
        }

        // The variant editor only exists to assign variants (a write
        // operation) — readers never get the panel.
        if (!this.canWrite) return;

        if (this.variantList == null) {
            this.variantList = new ItemContainer('content/variants', {
                "title" : "Child Item Variants",
                "actions" : {},
                "select" : (item) => this.selectVariantEntry(item),
                'fields': [
                    {
                        'name': 'id',
                        'label': 'ID',
                    },
                    {
                        'name': 'name',
                        'label': 'Name',
                        // Selecting a variant assigns/removes it on the child
                        // (a write operation).
                        'select': this.canWrite,
                        'editable': true,
                    },
                    {
                        'name': 'description',
                        'label': 'Description',
                        'editable': true,
                    },
                    {
                        'name': 'productId',
                        'label': 'Product ID',
                        'hidden': true
                    },
                    {
                        'name': 'revisionTag',
                        'label': 'Root Part',
                    },
                    {
                        'name' : 'assigned',
                        'label' : 'Applies to Variant',
                        // Filter by assignment state of the currently
                        // selected child (checkbox dropdown: Selected /
                        // Not selected), mirroring the check-icon logic.
                        'selectFilter': true,
                        'selectState': (item, f) => { return this.selectedChild != null && this.selectedChild.variantIDs.includes(item.id); },
                        'html': (variantItem) => { return this.selectedChild.variantIDs.includes(variantItem.id) ? "<i class='fa fa-check-square-o' >" : "<i class='fa fa-square-o' >"; },
                        // Checkbox-style column: the click performs the write
                        // but must not collapse the table into focus mode.
                        'noFocus' : true,
                        'select' : this.canWrite
                    }
                ]
            },
            null,
            this.permissions);
        }

        this.selectedChild = childItem;
        await this.variantList.loadItems(true);
    }

    async selectVariantEntry(variantItem) {
        if (!this.canWrite) return;

        // The target child is tracked in `selectedChild` (set by
        // editVariants) — the variant list's own focus state (`current`) no
        // longer reflects the child, because the "Variants"/"Is Child"
        // columns are noFocus columns that never set it.
        if ((this.selectedChild == null) || (variantItem == null)) {
            return;
        }

        var variantId = variantItem.id;
        var childItem = this.selectedChild;

        if (childItem.variantIDs.includes(variantId)) {
            // remove variant id
            var index = childItem.variantIDs.indexOf(variantId);
            if (index > -1) {
                childItem.variantIDs.splice(index, 1);
            }
        } 
        else {
            // add variant id
            childItem.variantIDs.push(variantId);
        }

        var api = new Api(this.baseuri);
        await api.put(childItem.id, {
            'parentId' : this.revision.id,
            'variantIDs' : childItem.variantIDs
        });

        // The toggle mutates the row in place (no re-fetch), so re-sync the
        // checkbox filter state: the "Applies to Variant" Selected/Not
        // selected counts may have changed.
        this.variantList.syncFilters();
    }
}