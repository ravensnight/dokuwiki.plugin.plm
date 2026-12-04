class Parts {

    constructor(appControl, partId) {
        this.appControl = appControl;
        this.categories = null;
        this.statusList = null;
        this.parts = null;
        this.manufacturer = null;
        this.suppliers = null;
        this.companyTypes = null;
        this.revisions = null;
        this.childList = null;
        this.partId = partId;
        this.partSelected = null;
        this.tab = 'revisions';
        this.selectedCategory = -1;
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

        this.parts = new ItemContainer(
            'content/parts',
            {
                "title": null,
                'select': (part, field) => this.selectPart(part, field),
                'softFilter' : (part) => { return this.doFilter(part); },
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
                        'choice' : this.categories
                    },
                ]
            }, 
            {
                "id" : null,
                "ipn" : '',
                "description" : '',
                "categoryId": this.firstActiveId(this.categories)
            }
        )

        if (this.partId != null) {
            await this.parts.loadFiltered({ 'partId' : this.partId });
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

    doFilter(part) {        
        if (this.selectedCategory == -1) return true;

        var res = (this.selectedCategory == part.categoryId);

        if ((res == false) && (this.parts.current != null) && (part.id == this.parts.current.id)) {
            this.parts.doSelect(null, null);
        }

        return res;
    }

    async setTab(tab) {
        this.tab = tab;
    }

    async selectPart(part, field) {

        this.revisionSelect(null, null);
        this.partSelected = part;

        if (!part) {
            this.revisions = null;
            return;
        }

        /** Part version defaults */
        const defaults = {
            "id" : null,
            "revisionTag" : '',
            "reference" : '',
            "statusId": this.firstActiveId(this.statusList),
            "partId" : part.id
        };

        if (this.revisions == null) {

            this.revisions = new ItemContainer(
                'content/versions',
                {
                    "title" : "Part Revisions",
                    'select': (item, field) => this.revisionSelect(item, field),
                    "actions" : null,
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
                            'select' : true,
                            "html": (item) => { return `<span>${item.revisionTag}</span><span class='small' >${item.part_description}</span>` }
                        },
                        {
                            "name": "statusId",
                            "label": "Status",
                            "editable": true,
                            "choice": this.statusList,
                        },
                        {
                            "name": "reference",
                            "label": "Reference",
                            "editable": true,
                        },
                        {
                            "name": "part_id",
                            "label": "Part ID",
                            "editable": false,
                            "hidden": true,
                        }
                    ]
                },
                defaults
            );

        } else {
            this.revisions.setDefaults(defaults);
        }

        await this.revisions.loadFiltered({ "partId": part.id });

        if (this.manufacturer == null) {
            this.manufacturer = new ItemContainer(
                'content/companies',
                {
                    "title": null,
                    'select': (item, field) => this.manufacturerSelect(item, field),
                    "actions": null,
                    'fields': [
                        {
                            'name': 'id',
                            'label': 'ID',
                        },
                        {
                            'name' : 'name',
                            'label' : 'Name',
                            'select' : true
                        },
                        {
                            'name': 'description',
                            'label': 'Description',
                        },
                        {
                            'name': 'typeId',
                            'label': 'Type ID',
                            'choice': this.companyTypes,
                        },
                        {
                            'name': 'isManufacturer',
                            'label': 'Is Manufacturer',
                            'select': true,
                            'html': (item) => { return this.isPartManufacturer(item) ? "<i class='fa fa-check-square-o' >" : "<i class='fa fa-square-o' >"; }
                        }
                    ]                   
                },
                null
            );
        }

        await this.manufacturer.loadItems(true);
    }

    async isPartManufacturer(manufacturerId) {
        if (this.partSelected != null) return false;
        
        var index = this.partSelected.manufacturer.findIndex(item => item.id == manufacturerId);
        return (index >= 0);
    }

    async revisionSelect(item, field) {
        if ((item !== null) && (field == 'revisionTag')) {
            this.appControl.loadView('revision', { "revisionId" : item.id });
        }
    } 

    async manufacturerSelect(item, field) {
        console.log("Selected: " + JSON.stringify(item));
    }
}
