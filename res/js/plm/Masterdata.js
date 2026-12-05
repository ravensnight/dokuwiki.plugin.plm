class Masterdata {

    constructor() {
        this.categories = null;
        this.status = null;
        this.companyTypes = null;
        this.companies = null;
        this.documentCategories = null;
        this.tab = 'categories';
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
                ]
            },
            {
                "id": null,
                "name": '',
                "description": '',
                "sortorder": 0,
                "active": 0,
                "composite": 0
            }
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
            defaults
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
            defaults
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
            }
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
            defaults
        );

        await this.documentCategories.loadItems();

    }
}