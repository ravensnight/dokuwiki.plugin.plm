class Parts {

    constructor(appControl, context) {
        this.appControl = appControl;
        this.context = context;
        this.permissions = appControl.permissions ?? [];
        this.categories = null;
        this.statusList = null;
        this.parts = null;
        this.manufacturers = null;
        this.suppliers = null;
        this.companyTypes = null;
        this.companies = null;
        this.revisions = null;
        this.childList = null;
        this.partId = context ? context['partId'] : null;
        this.partSelected = null;
        this.selectedMpn = null;
        this.tab = 'revisions';
    }

    async setup() {
        if (this.categories == null) {
            var api = new Api('content/categories');
            this.categories = await api.all();
        }

        if (this.statusList == null) {
            var api = new Api('content/status');
            this.statusList = await api.all();
        }

        if (this.companyTypes == null) {
            var api = new Api('content/companytypes');
            this.companyTypes = await api.all();
        }

        if (this.companies == null) {
            var api = new Api('content/companies');
            this.companies = await api.all();
        }

        this.parts = new ItemContainer(
            'content/parts',
            {
                "title": null,
                'select': (part, field) => this.selectPart(part, field),
                'actions': null,
                "fields" : [
                    {
                        'name': 'id',
                        'label': 'ID',
                        'editable': false
                    },
                    {
                        'name': 'ipn',
                        'label': 'IPN',
                        'editable': true,
                        'select': true
                    },
                    {
                        'name': 'description',
                        'label': 'Description',
                        'editable': true
                    },
                    {
                        'name': 'categoryId',
                        'label': 'Category',
                        'editable': true,
                        'choice' : this.categories,
                        // Header checkbox filter over the categories present
                        // in the table (replaces the old radio-choice list
                        // in parts.html). Matches the raw categoryId value —
                        // the html callback below only affects the cell.
                        'filter': true,
                        // Table cell: <icon> <name>. The editor dropdown is
                        // untouched — "html" only affects the table.
                        'html': (item) => this.categoryCellHtml(item, 'categoryId')
                    },
                ]
            }, 
            {
                "id" : null,
                "ipn" : '',
                "description" : '',
                "categoryId": this.firstActiveId(this.categories)
            },
            this.permissions
        )

        if (this.partId != null) {
            await this.parts.loadFiltered({ 'partId' : this.partId });

            // Focus the requested part so the detail panel (revisions, MPN/SPN
            // tabs) is shown immediately, as the BOM pane's "Open Part Editor"
            // link expects.
            const part = this.parts.items && this.parts.items[0];
            if (part) {
                await this.selectPart(part, null);

                // Initial tab from the URL (e.g. the BOM pane's "Manage" link
                // opens the part directly on the Manufacturers tab). Applied
                // after selectPart(), which resets the tab on a new part. Only
                // known tab values are honored; setTab() additionally guards
                // the Suppliers tab (it needs a selected MPN).
                if (this.context['tab'] === 'revisions' ||
                    this.context['tab'] === 'manufacturers' ||
                    this.context['tab'] === 'suppliers') {
                    await this.setTab(this.context['tab']);
                }
            }
        } else {
            await this.parts.loadItems(true);
        }
    }

    /**
     * The id of the first *active* entry in a choice list, for use as the
     * default value of a new item. Retired (active=0) enum values must not be
     * pre-selected, matching what the editor dropdown offers.
     */
    firstActiveId(list) {
        const active = (list || []).filter(e => (e.active === undefined) ? true : e.active);
        return active.length ? active[0].id : null;
    }

    /**
     * Table cell for a category field: `<icon> <name>`. The icon is the
     * category's own image, resolved against the cached content/categories
     * payload (iconUrl/iconName — the authed download-route URL only, never a
     * filesystem path). Falls back to the plain name when the category has no
     * icon, and '' when the part has no/unknown category. Read-only display —
     * the editor dropdown is untouched; upload/replace/remove lives in
     * Master Data -> Categories.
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

    escapeHtml(value) {
        if (value == null) return '';
        return String(value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    async setTab(tab) {
        // Suppliers only exist under a chosen manufacturer/MPN row.
        if (tab === 'suppliers' && this.selectedMpn == null) return;
        this.tab = tab;
    }

    async selectPart(part, field) {

        this.revisionSelect(null, null);
        const previousPart = this.partSelected;
        this.partSelected = part;

        if (!part) {
            this.revisions = null;
            this.selectedMpn = null;
            this.suppliers = null;
            this.tab = 'revisions';
            return;
        }

        // A different part was selected: the supplier scope (tied to a manufacturer
        // row of the previously selected part) is no longer valid.
        if ((previousPart == null) || (previousPart.id != part.id)) {
            this.selectedMpn = null;
            this.suppliers = null;
            this.tab = 'revisions';
        }

        /** Part version defaults */
        const defaults = {
            "id" : null,
            "revisionTag" : '',
            "statusId": this.firstActiveId(this.statusList),
            "partId" : part.id
        };

        if (this.revisions == null) {

            this.revisions = new ItemContainer(
                'content/versions',
                {
                    "title" : "Part Revisions",
                    'select': (item, field) => this.revisionSelect(item, field),
                    "actions" : {
                        'edit' : {
                            'icon': 'fa fa-pencil-square-o',
                            'title': 'Edit',
                            'callback' : (item) => this.revisions.doEdit(item)
                        },
                        'delete' : {
                            'icon': 'fa fa-trash-o',
                            'title': 'Delete',
                            'callback': (item) => this.revisions.doDelete(item)
                        },
                        'details' : {
                            'icon': 'fa fa-cog',
                            'title': 'Open revision',
                            'visibleToReaders': true,
                            'noRefresh': true,
                            'callback': (item) => this.appControl.loadView('revision', { "revisionId" : item.id })
                        }
                    },
                    "fields" : [
                        {
                            "name": "id",
                            "label": "ID",
                            "editable": false,
                        },
                        {
                            "name" : "revisionTag",
                            "label" : "Revision",
                            "editable" : true,
                            // Not selectable: plain-text cell, no link, no
                            // click behavior — navigation to the revision
                            // view is the "details" action in the Action
                            // column.
                            'select' : false,
                            "html": (item) => { return `<span>${item.revisionTag}</span><span class='small' >${item.part_description}</span>` }
                        },
                        {
                            "name": "statusId",
                            "label": "Status",
                            "editable": true,
                            "choice": this.statusList,
                        },
                        {
                            "name": "part_id",
                            "label": "Part ID",
                            "editable": false,
                            "hidden": true,
                        }
                    ]
                },
                defaults,
                this.permissions
            );

        } else {
            this.revisions.setDefaults(defaults);
        }

        await this.revisions.loadFiltered({ "partId": part.id });

        if (this.manufacturers == null) {
            this.manufacturers = new ItemContainer(
                'content/partmanu',
                {
                    "title": null,
                    'select': (item, field) => this.selectManufacturer(item, field),
                    "actions": {
                        'edit': {
                            'icon': 'fa fa-pencil-square-o',
                            'callback': (item) => this.manufacturers.doEdit(item)
                        },
                        'delete': {
                            'icon': 'fa fa-trash-o',
                            'callback': (item) => this.deleteManufacturer(item)
                        },
                    },
                    'fields': [
                        {
                            'name': 'id',
                            'label': 'ID',
                            'editable': false,
                        },
                        {
                            'name': 'manufacturerId',
                            'label': 'Manufacturer',
                            'select': true,
                            'editable': true,
                            'choice': this.manufacturerCompanies(),
                        },
                        {
                            'name': 'mpn',
                            'label': 'MPN',
                            'editable': true,
                        },
                        {
                            'name': 'url',
                            'label': 'Product Page',
                            'editable': true,
                            'html': (item) => this.urlCellHtml(item),
                        },
                        {
                            'name': 'description',
                            'label': 'Description',
                            'editable': true,
                        },
                    ]
                },
                {
                    "id": null,
                    "partId": part.id,
                    "manufacturerId": this.firstCompanyId(this.manufacturerCompanies()),
                    "mpn": '',
                    "url": '',
                    "description": ''
                },
                this.permissions
            );
        } else {
            this.manufacturers.setDefaults({
                "id": null,
                "partId": part.id,
                "manufacturerId": this.firstCompanyId(this.manufacturerCompanies()),
                "mpn": '',
                "url": '',
                "description": ''
            });
        }

        await this.manufacturers.loadFiltered({ "partId": part.id });
    }

    /**
     * A manufacturer/MPN row was selected in the Manufacturers tab. Selecting a
     * row scopes the Suppliers tab to that MPN (mpn_id FK, not the part) and
     * switches to it.
     *
     * A null item is a no-op here: ItemContainer sends one when starting an
     * edit/create (doCreate/doEdit call selectCallback(null, null)), and it must
     * not clear the active MPN or bounce the tab. The scope is actually managed
     * in selectPart (part switch/clear) and deleteManufacturer (row removed).
     */
    async selectManufacturer(item, field) {
        if (item == null) {
            return;
        }

        this.selectedMpn = item;

        const suppliersDefault = {
            "id": null,
            "mpnId": item.id,
            "supplierId": this.firstCompanyId(this.supplierCompanies()),
            "spn": '',
            "url": '',
            "description": ''
        };

        if (this.suppliers == null) {
            this.suppliers = new ItemContainer(
                'content/partsup',
                {
                    "title": null,
                    'select': null,
                    "actions": null,
                    'fields': [
                        {
                            'name': 'id',
                            'label': 'ID',
                            'editable': false,
                        },
                        {
                            'name': 'supplierId',
                            'label': 'Supplier',
                            'select': true,
                            'editable': true,
                            'choice': this.supplierCompanies(),
                        },
                        {
                            'name': 'spn',
                            'label': 'SPN',
                            'editable': true,
                        },
                        {
                            'name': 'url',
                            'label': 'Product Page',
                            'editable': true,
                            'html': (item) => this.urlCellHtml(item),
                        },
                        {
                            'name': 'description',
                            'label': 'Description',
                            'editable': true,
                        },
                    ]
                },
                suppliersDefault,
                this.permissions
            );
        } else {
            this.suppliers.setDefaults(suppliersDefault);
        }

        await this.suppliers.loadFiltered({ "mpnId": item.id });
        this.tab = 'suppliers';
    }

    /**
     * Delete a manufacturer/MPN row. If it was the active MPN, the supplier scope
     * must be cleared too (its suppliers are removed with it by the backend).
     */
    async deleteManufacturer(item) {
        const wasSelected = (this.selectedMpn != null) && (item.id == this.selectedMpn.id);
        await this.manufacturers.doDelete(item);
        if (wasSelected) {
            this.selectedMpn = null;
            this.suppliers = null;
        }
    }

    /**
     * Render the product-page URL cell (manufacturer/supplier link rows):
     * an anchor into the named, reusable tab target `_plm-part-link`, so
     * repeated clicks replace the open tab instead of stacking new ones.
     * A blank URL renders as an em dash.
     */
    urlCellHtml(item) {
        const url = (item && item.url) ? String(item.url) : '';
        if (!url) {
            return '—';
        }
        const esc = (s) => s.replace(/&/g, '&amp;').replace(/"/g, '&quot;')
                            .replace(/</g, '&lt;').replace(/>/g, '&gt;');
        return `<a href="${esc(url)}" target="_plm-part-link" rel="noopener noreferrer" title="${esc(url)}">${esc(url)}</a>`;
    }

    /**
     * Id of the first company in a (pre-filtered) company list, for use as the
     * default manufacturer/supplier when creating a link row.
     */
    firstCompanyId(list) {
        return (list && list.length) ? list[0].id : null;
    }

    /**
     * Companies that can act as a manufacturer: type MAN or BOT.
     */
    manufacturerCompanies() {
        return this.companiesOfType('MAN', 'BOT');
    }

    /**
     * Companies that can act as a supplier: type SUP or BOT.
     */
    supplierCompanies() {
        return this.companiesOfType('SUP', 'BOT');
    }

    /**
     * Filter the loaded company list to those whose company type name is one of
     * the given names. Type ids are data (the plm_company_types rows), so they
     * are resolved by name from the loaded companyTypes list rather than hard-coded.
     */
    companiesOfType(...names) {
        const wanted = (this.companyTypes || [])
            .filter(t => names.includes(t.name))
            .map(t => t.id);

        return (this.companies || [])
            .filter(c => wanted.includes(c.typeId))
            .map(c => ({ id: c.id, name: c.name }));
    }

    async revisionSelect(item, field) {
        // A name-column click selects the row only (focus mode). Navigation
        // to the revision view is the explicit "details" action in the
        // Action column. Kept as a no-op: selectPart() still calls it to
        // reset the selection state.
    }

}
