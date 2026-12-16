class Masterdata {

    constructor(appControl) {
        this.appControl = appControl;
        this.permissions = appControl.permissions ?? [];
        this.categories = null;
        this.status = null;
        this.companyTypes = null;
        this.companies = null;
        this.documentCategories = null;
        this.tab = 'categories';

        // Per-row icon widget state (categories only), keyed by category id.
        // `files` is the staged (not yet uploaded) image; the attached icon
        // itself lives in the row's `iconUrl`/`iconName` fields, which the
        // categories API returns.
        this.iconFiles = {};
        this.iconUploading = {};
        this.iconErrors = {};
        this.iconDrag = {};
        // The category the single hidden file input is armed for.
        this.pendingIconId = null;
    }

    /** Whether the current user has the 'plm_write' permission */
    get canWrite() {
        return this.permissions.includes('plm_write');
    }

    async setTab(tab) {
        this.tab = tab;
    }

    /**
     * Edit action for the masterdata enum tables. Delegates to the owning
     * container's doEdit (which opens the editor). Defined generically and
     * bound to a specific container in each table's `actions.edit` callback,
     * so all four tables share one code path. There is intentionally **no
     * delete action**: enum rows are retired by toggling their Activity Status
     * to No (active=0) rather than hard-deleted, which keeps existing
     * references intact and removes the value from dropdowns.
     */
    editEnum(container, item) {
        return container.doEdit(item);
    }

    async setup() {

        const yesNo = [
            { 'id': 0, 'name': 'No', 'description': "No/False" },
            { 'id': 1, 'name': 'Yes', 'description': "Yes/True" }
        ];

        /** Load categories */
        this.categories = new ItemContainer(
            'content/categories',
            {
                'title' : "Category",
                'actions': {
                    'edit': {
                        'icon': 'fa fa-pencil-square-o',
                        'callback': (item) => this.editEnum(this.categories, item)
                    }
                },
                'fields' : [
                    {
                        'name': 'id',
                        'label': 'ID',
                        'editable': false,
                    },
                    {
                        'name': 'name',
                        'label': 'Name',
                        'editable': true,
                    },
                    {
                        // Rendered as a per-row drag-and-drop icon widget
                        // (see iconRowHtml). The icon is the category's own
                        // file, managed outside the editor (noEditor).
                        'name': 'icon',
                        'label': 'Icon',
                        'editable': false,
                        'noEditor': true,
                        'html': (item) => this.iconRowHtml(item),
                    },
                    {
                        'name': 'description',
                        'label': 'Description',
                        'editable': true,
                    },
                    {
                        'name': 'sortorder',
                        'label': 'Sort Order',
                        'editable': true,
                    },
                    {
                        'name': 'active',
                        'label': 'Activity Status',
                        'choice': yesNo,
                        'editable': true,
                    },              
                    {
                        'name': 'composite',
                        'label': 'Has Children',
                        'choice': yesNo,
                        'editable': true,
                    },
                    {
                        // RoHS/REACH: does the BOM aggregation count parts
                        // of this category for the regulation? Default on
                        // (fail-safe: unknown categories are counted).
                        'name': 'rohsRequired',
                        'label': 'RoHS Required',
                        'choice': yesNo,
                        'editable': true,
                    },
                    {
                        'name': 'reachRequired',
                        'label': 'REACH Required',
                        'choice': yesNo,
                        'editable': true,
                    },
                ]
            },
            {
                "id": null,
                "name": '',
                "description": '',
                "sortorder": 0,
                "active": 0,
                "composite": 0,
                "rohsRequired": 1,
                "reachRequired": 1
            },
            this.permissions
        );

        await this.categories.loadItems();


        const fieldList = [
            {
                'name': 'id',
                'label': 'ID',
                'editable': false,
            },
            {
                'name': 'name',
                'label': 'Name',
                'editable': true,
            },
            {
                'name': 'description',
                'label': 'Description',
                'editable': true,
            },
            {
                'name': 'sortorder',
                'label': 'Sort Order',
                'editable': true,
            },
            {
                'name': 'active',
                'label': 'Activity Status',
                'choice': yesNo,
                'editable': true,
            },
        ];

        const defaults = {
            "id": null,
            "name": '',
            "description": '',
            "sortorder": 0,
            "active": 1
        }

        /** Load status */
        this.status = new ItemContainer(
            'content/status',
            {
                'title': "Status",
                'actions': {
                    'edit': {
                        'icon': 'fa fa-pencil-square-o',
                        'callback': (item) => this.editEnum(this.status, item)
                    }
                },
                'fields': fieldList
            },
            defaults,
            this.permissions
        );

        await this.status.loadItems();

        /** Load company types */
        this.companyTypes = new ItemContainer(
            'content/companytypes',
            {
                'title': "Company Type",
                'actions': {
                    'edit': {
                        'icon': 'fa fa-pencil-square-o',
                        'callback': (item) => this.editEnum(this.companyTypes, item)
                    }
                },
                'fields': fieldList
            },
            defaults,
            this.permissions
        );

        await this.companyTypes.loadItems();

        /** Load companies */
        // A company carries a type (typeId, a companyTypes row). The default
        // type for a new company is the first *active* type, matching the
        // dropdown (which offers only active types).
        const activeTypes = this.companyTypes.items
            .filter(e => (e.active === undefined) ? true : e.active);
        const defaultTypeId = activeTypes.length ? activeTypes[0].id : null;

        this.companies = new ItemContainer(
            'content/companies',
            {
                'title': 'Company',
                'select': null,
                'actions': null,
                'fields': [
                    {
                        'name': 'id',
                        'label': 'ID',
                        'editable': false,
                    },
                    {
                        'name': 'name',
                        'label': 'Name',
                        'editable': true,
                    },
                    {
                        'name': 'description',
                        'label': 'Description',
                        'editable': true,
                    },
                    {
                        'name': 'typeId',
                        'label': 'Type ID',
                        'editable': true,
                        'choice': this.companyTypes.items,
                    }
                ]
            },
            {
                "id": null,
                "name": '',
                "description": '',
                "typeId": defaultTypeId
            },
            this.permissions
        );

        await this.companies.loadItems();

        /** Load document categories */
        // Explicit edit-only `actions` (no delete): enum rows are retired via
        // their Activity Status toggle, not hard-deleted. The "Create new item"
        // button comes from defaultData, giving full create/edit without a
        // delete action.
        this.documentCategories = new ItemContainer(
            'content/documentcategories',
            {
                'title': "Document Categories",
                'actions': {
                    'edit': {
                        'icon': 'fa fa-pencil-square-o',
                        'callback': (item) => this.editEnum(this.documentCategories, item)
                    }
                },
                'fields': fieldList
            },
            defaults,
            this.permissions
        );

        await this.documentCategories.loadItems();

    }

    // ------------------------------------------------------------------
    // Part category icons (per-row widget in the categories table)
    //
    // The icon is the category's own image file, uploaded through the
    // per-row drop canvas below (mirroring the Revision logo handlers).
    // State is keyed by category id; the attached icon itself lives in the
    // row's `iconUrl`/`iconName` fields returned by the categories API.
    // The injected widget markup resolves its bindings through the scope
    // chain up to this controller (like bomnode.html reaching `control`).
    // ------------------------------------------------------------------

    /**
     * HTML for the per-row icon widget, returned by the icon field's
     * `html` callback. `x-html`-injected markup: x-if/x-show only, no
     * :class state toggles. The file picker is a single hidden input in
     * masterdata.html (x-ref="iconInput"), armed per row by pickIconFile.
     */
    iconRowHtml(item) {
        if (item.id == null) return '';
        const id = item.id;
        const esc = (v) => this.escapeHtml(v);
        const err = `<div x-show="iconErrors[${id}]" class="icon-error" x-text="iconErrors[${id}]"></div>`;

        // Readers: no write UI at all — the attached icon renders as a plain
        // read-only preview, and rows without an icon render an empty cell
        // (no drop canvas, no picker).
        if (!this.canWrite) {
            if (item.iconUrl != null) {
                const name = esc(item.iconName || 'icon');
                return `<div class="icon-widget">
                            <a class="icon-preview-link" :href="iconUrl(${id})" target="_blank" :title="${name}">
                                <img class="icon-thumb" :src="iconUrl(${id})" :alt="${name}">
                            </a>
                        </div>
                        ${err}`;
            }
            return '';
        }

        // Staged file (dropped/picked, not yet uploaded)
        if (this.iconFiles[id] != null) {
            const staged = esc(this.iconFiles[id].name);
            return `<div class="icon-widget icon-widget-staged" title="Ready to upload: ${staged}">
                        <img class="icon-thumb" :src="iconFiles[${id}].thumb">
                        <div class="icon-widget-actions">
                            <a class="icon-uplink" href="#" @click.prevent="uploadIcon(${id}, $event)"
                               title="Upload icon">
                                <i class="fa" :class="iconUploading[${id}] ? 'fa-spinner fa-spin' : 'fa-cloud-upload'"></i>
                            </a>
                            <a class="icon-clear" href="#" @click.prevent="clearIconFile(${id})" title="Cancel">
                                <i class="fa fa-times"></i>
                            </a>
                        </div>
                    </div>
                    ${err}`;
        }

        // Attached icon
        if (item.iconUrl != null) {
            const name = esc(item.iconName || 'icon');
            return `<div class="icon-widget">
                        <a class="icon-preview-link" :href="iconUrl(${id})" target="_blank" :title="${name}">
                            <img class="icon-thumb" :src="iconUrl(${id})" :alt="${name}">
                        </a>
                        <div class="icon-widget-actions">
                            <a class="icon-filelink" href="#" @click.prevent="pickIconFile(${id})" title="Replace icon">
                                <i class="fa fa-refresh"></i>
                            </a>
                            <a class="icon-remlink" href="#" @click.prevent="removeIcon(${id})" title="Remove icon">
                                <i class="fa fa-trash-o"></i>
                            </a>
                        </div>
                    </div>
                    ${err}`;
        }

        // No icon yet: a small drop canvas. Clicking it opens the file
        // picker (same affordance as the revision logo canvas).
        return `<div class="icon-canvas"
                    title="Drop an image here, or click to choose"
                    @click.prevent="pickIconFile(${id})"
                    @dragenter.prevent="iconDragEnter(${id})"
                    @dragover.prevent="iconDragOver(${id}, $event)"
                    @dragleave.prevent="iconDragLeave(${id})"
                    @drop.prevent="onIconDrop(${id}, $event)"
                    :class="{ 'drag-over': (iconDrag[${id}] != null) && iconDrag[${id}].over }">
                    <i class="fa fa-image icon-canvas-glyph"></i>
                </div>
                ${err}`;
    }

    /**
     * Drag-over highlight state per category. dragenter/dragleave also fire
     * on child elements, so a depth counter keeps the highlight stable while
     * inside a canvas (same pattern as the revision document canvases).
     */
    iconDragState(categoryId) {
        if (this.iconDrag[categoryId] == null) {
            this.iconDrag[categoryId] = { over: false, depth: 0 };
        }
        return this.iconDrag[categoryId];
    }

    iconDragEnter(categoryId) {
        const s = this.iconDragState(categoryId);
        s.depth++;
        s.over = true;
    }

    // Must keep firing while the pointer moves for the drop to stay allowed.
    iconDragOver(categoryId, $event) {
        $event.preventDefault();
    }

    iconDragLeave(categoryId) {
        const s = this.iconDragState(categoryId);
        s.depth = Math.max(0, s.depth - 1);
        s.over = (s.depth > 0);
    }

    /** Download route for a category's attached icon. */
    iconUrl(categoryId) {
        const row = (this.categories != null && this.categories.items != null)
            ? this.categories.items.find(i => i.id == categoryId)
            : null;
        return (row != null) ? row.iconUrl : null;
    }

    /** Drive the single hidden file input for the given category row. */
    pickIconFile(categoryId) {
        // The icon canvas is only rendered for writers.
        if (!this.canWrite) return;

        this.pendingIconId = categoryId;
        this.$refs['iconInput'].click();
    }

    /** Change handler for the shared file input; stages the picked file. */
    onIconChosen($event) {
        const input = $event.target;
        const categoryId = this.pendingIconId;
        if ((categoryId != null) && input.files && input.files.length > 0) {
            this.stageIconFile(categoryId, input.files[0]);
        }
        this.pendingIconId = null;
        // Reset so re-picking the same file re-fires change.
        input.value = '';
    }

    /** Clear a staged (not yet uploaded) file for a category. */
    clearIconFile(categoryId) {
        const entry = this.iconFiles[categoryId];
        if (entry != null) {
            URL.revokeObjectURL(entry.thumb);
        }
        this.iconFiles[categoryId] = null;
    }

    /** Drop handler for the per-row canvas. */
    onIconDrop(categoryId, $event) {
        $event.preventDefault();
        this.iconDragState(categoryId).depth = 0;
        this.iconDragState(categoryId).over = false;
        // The drop canvases are only rendered for writers.
        if (!this.canWrite) return;

        const files = ($event.dataTransfer != null) ? $event.dataTransfer.files : null;
        if (files && files.length > 0) {
            this.stageIconFile(categoryId, files[0]);
        }
    }

    /** Stage a dropped/picked file (with a local thumbnail) for a category. */
    stageIconFile(categoryId, file) {
        if (!this.canWrite) return;

        const prev = this.iconFiles[categoryId];
        if (prev != null) {
            URL.revokeObjectURL(prev.thumb);
        }
        const entry = { name: file.name, thumb: URL.createObjectURL(file), file: file };
        this.iconFiles[categoryId] = entry;
        this.iconErrors[categoryId] = null;
    }

    /** Upload the staged file to the categoryicon route, then refresh rows. */
    async uploadIcon(categoryId, $event) {
        if ($event && $event.preventDefault) $event.preventDefault();

        // Uploading an icon is a write operation.
        if (!this.canWrite) return;

        const entry = this.iconFiles[categoryId];
        if ((entry == null) || this.iconUploading[categoryId]) return;

        this.iconUploading[categoryId] = true;
        this.iconErrors[categoryId] = null;

        try {
            await new Api('categoryicon/' + categoryId).upload(entry.file);
            // Drop the object URL; the attached image will use the route.
            URL.revokeObjectURL(entry.thumb);
            this.iconFiles[categoryId] = null;
            await this.categories.loadItems(true);
        } catch (e) {
            this.iconErrors[categoryId] = e.message;
        }
        this.iconUploading[categoryId] = false;
    }

    /** Remove the attached icon (row + file) and refresh the rows. */
    async removeIcon(categoryId) {
        // Removing an icon is a write operation.
        if (!this.canWrite) return;

        if (this.iconUploading[categoryId]) return;

        if (!confirm('Remove the icon from this category? The stored image and its record will be deleted.')) {
            return;
        }

        this.iconErrors[categoryId] = null;
        try {
            // DELETE categoryicon/<categoryId> — id appended by Api.delete.
            await new Api('categoryicon').delete(categoryId);
            await this.categories.loadItems(true);
        } catch (e) {
            this.iconErrors[categoryId] = e.message;
        }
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
}