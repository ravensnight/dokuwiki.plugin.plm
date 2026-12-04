class Masterdata {

    constructor() {
        this.categories = null;
        this.status = null;
        this.companyTypes = null;
        this.documentCategories = null;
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
                    'edit' : {
                        'icon': 'fa fa-pencil-square-o',
                        'callback': (item) => this.editCategory(item)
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
                'actions': {},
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
                'actions': {},
                'fields': fieldList
            },
            defaults
        );

        await this.companyTypes.loadItems();

        /** Load document categories */
        // No 'actions' key: the ItemContainer constructor injects the default
        // edit+delete actions and (via defaultData) the "Create new item"
        // button, giving full CRUD without extra wiring.
        this.documentCategories = new ItemContainer(
            'content/documentcategories',
            {
                'title': "Document Categories",
                'fields': fieldList
            },
            defaults
        );

        await this.documentCategories.loadItems();

    }

    async editCategory(item) {
        return await this.categories.doEdit(item);
    }
}