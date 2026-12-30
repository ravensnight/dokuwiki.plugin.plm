
class Products {
    
    constructor(appControl) {
        this.appControl = appControl;
        this.permissions = appControl.permissions ?? [];
        this.statusList = null;
        this.products = null;
        this.variants = null;
        this.variantParts = null;
        this.categories = null;
    }

    /** Whether the current user has the 'plm_write' permission */
    get canWrite() {
        return this.permissions.includes('plm_write');
    }

    async setup() {

        var api = new Api('content/categories');
        this.categories = await api.all();

        api = new Api('content/status');
        this.statusList = await api.all();

        this.products = new ItemContainer(
            'content/products',
            {
                'title': 'Product List',
                'select': (product) => this.selectProduct(product),
                'actions' : null, // adds default actions create/edit/delete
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
                        'select': true,
                    },
                    {
                        'name': 'description',
                        'label': 'Description',
                        'editable': true,
                    }
                ]
            },
            {
                'id' : null,
                'name' : '',
                'description': ''
            },
            this.permissions
        );

        await this.products.loadItems();
    }

    async selectProduct(product) {

        if (product == null) {
            this.selectVariant(null);
            this.variants = null;
            return;
        }

        // variants default data
        const defaultData = {
            "id" : null,
            "name" : '',
            "description" : '',
            "productId" : product.id,
            "revisionId" : null
        };

        if (this.variants == null) {
            this.variants = new ItemContainer('content/variants',
                {
                    'title': 'Product Variants',
                    'select': (variant) => this.selectVariant(variant),
                    'actions': null, // adds default actions create/edit/delete
                    'fields': [
                        {
                            'name': 'id',
                            'label': 'ID',
                        },
                        {
                            'name':'name',
                            'label':'Name',
                            'select' : true,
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
                            'label': 'Assigned Part Revision',
                        },
                    ]
                },  
                defaultData,
                this.permissions
            );
        }
        else {
            this.variants.setDefaults(defaultData);
        }

        this.variants.loadFiltered({
            'productId' : `${product.id}`
        });
    }

    async selectVariant(variant) {    

        if (variant == null) {
            this.variant = null;
            this.variantParts = null;
            return;
        }

        this.variant = variant;

        if (!this.variantParts) {
            this.variantParts = new ItemContainer(
                'content/versions',
                {
                    "title": null, // title is in html
                    'select': (partVersion, field) => this.selectRevision(partVersion, field),
                    'actions': {
                        'details' : {
                            'icon': 'fa fa-cog',
                            'title': 'Open revision',
                            'visibleToReaders': true,
                            'noRefresh': true,
                            'callback': (item) => this.appControl.loadView('revision', {
                                'revisionId' : item.id,
                                'parentPath' : null
                            })
                        }
                    },
                    "fields": [
                        {
                            "name": "id",
                            "label": "ID",
                        },
                        {
                            "name": "revisionTag",
                            "label": "Revision",
                            // Not selectable: plain-text cell, no link, no
                            // click behavior — navigation to the revision
                            // view is the "details" action in the Action
                            // column.
                            'select': false,
                            "html": (item) => { return `<span>${item.part_description}</span><span class='small' >${item.part_ipn} - ${item.revisionTag}</span>` }
                        },
                        {
                            'name': 'part_categoryId',
                            'label': 'Category',
                            'choice': this.categories,
                            // Header dropdown filter over the category enum
                            // (replaces the old radio-choice list).
                            'filter': true,
                            // Table cell: <icon> <name> (the editor dropdown is
                            // untouched — "html" only affects the table).
                            'html': (item) => this.categoryCellHtml(item, 'part_categoryId'),
                        },
                        {
                            "name": "statusId",
                            "label": "Status",
                            'choice': this.statusList,
                            // Header dropdown filter over the status enum
                            // (checkbox list of the values present in the
                            // table, multiple selectable).
                            'filter': true,
                        },
                        {
                            "name": "assign",
                            "label": "Assigned", 
                            // Assigning the variant's root revision is a write
                            // operation: readers get the plain (non-link) cell.
                            'select': this.canWrite,
                            // Checkbox column: the click performs the write but
                            // must not collapse the table into focus mode.
                            'noFocus': true,
                            // Filter by assignment state (checkbox dropdown:
                            // Selected / Not selected). The state mirrors the
                            // check-icon cell logic: the variant's root
                            // revision is the assigned one.
                            'selectFilter': true,
                            'selectState': (item, f) => { return this.variant != null && item.id == this.variant.revisionId; },
                            "html": (item) => { return (item.id == this.variant.revisionId) ? "<i class='fa fa-check-square-o' >" : "<i class='fa fa-square-o' >"; }
                        }
                    ]
                },
                null,
                this.permissions
            );
        }

        await this.variantParts.loadItems(true);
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

    escapeHtml(value) {
        if (value == null) return '';
        return String(value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    async selectRevision(revision, field) {
        switch (field) {
            case 'revisionTag':
                // A name-column click selects the row only (focus mode).
                // Navigation to the revision view is the explicit "details"
                // action in the Action column.
                break;

            case 'assign':
                await this.assignRevision(revision.id);
                console.log(`Assign part version ID: ${revision.id}`);
                break;

            default:
                console.log(`${field} select for version ID: ${revision.id}`);
                break;
        }        
    }

    async assignRevision(revisionId) {

        // Defense in depth: the "Assigned" column is only selectable for
        // writers, but refuse a stray call without the permission anyway.
        if (!this.canWrite) return;

        if (this.variant === null || this.variant.id === null) return;

        // settings for create
        var api = new Api('content/variants');

        this.variant =await api.put(this.variant.id, {
            'revisionId' : revisionId
        });

        this.variants.loadItems(true);
    }
}