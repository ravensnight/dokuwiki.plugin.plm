class Companies {

    constructor() {
        this.companies = null;
    }

    async setup() {

        const types = await fetch('/doku.php?plm=/api/v1/content/companytypes');
        if (!types.ok) {
            throw new Error(`Failed to load list of company types: ${types.status} - ${types.text}`);
        }

        const companyTypes = await types.json();

        // The first *active* entry, used as the default type for a new company.
        // Retired (active=0) types must not be pre-selected (matches the
        // dropdown, which only offers active types).
        const activeTypes = companyTypes.filter(e => (e.active === undefined) ? true : e.active);
        const defaultTypeId = activeTypes.length ? activeTypes[0].id : null;

        this.companies = new ItemContainer(
            'content/companies',
            {
                'title': 'Company',
                'select' : null,
                'actions' : null,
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
                        'choice': companyTypes,
                    }
                ]
            },
            {
                "id" : null,
                "name" : '',
                "description" : '',
                "typeId": defaultTypeId
            }
        );

        await this.companies.loadItems();
    } 
}