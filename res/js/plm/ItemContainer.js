/**
 * ItemContainer class implementing PageFragment interface
 * Manages container for PLM items with CRUD operations
 */
class ItemContainer extends PageFragment {

    /**
     * @param {*} contentUri 
     * @param {*} metadata 
     * @param {*} defaultData 
     * @param {*} permissions - the PLM permissions of the current user
     *                         (e.g. ['plm_read', 'plm_write']); containers
     *                         without 'plm_write' render no write UI.
     */
    constructor(contentUri, metadata, defaultData = null, permissions = []) {

        super('pages/ItemContainer');

        this.api = new Api(contentUri);
        this.metadata = metadata;
        this.permissions = permissions;

        if (this.metadata['actions'] == null) {
            console.log("Add default actions");
            this.metadata['actions'] = {  // NULL assigns the defaults
                'edit' : {
                    'icon': 'fa fa-pencil-square-o',
                    'callback' : (item) => this.doEdit(item)
                }, 
                'delete' : {
                    'icon': 'fa fa-trash-o',
                    'callback': (item) => this.doDelete(item)
                }
            };
        }

        this.softFilter = null;
        this.hardFilter = null;
        this.current = null;
        this.editing = false;
        this.items = null;

        this.setDefaults(defaultData);
    }

    setDefaults(defaultData) {
        this.defaultData = (defaultData) ? JSON.stringify(defaultData) : null;
    }

    /** Whether the current user has the 'plm_write' permission */
    get canWrite() {
        return this.permissions.includes('plm_write');
    }

    async loadFiltered(filter) {
        if (filter == this.hardFilter) return;

        this.hardFilter = filter;
        this.current = null;
        this.editing = null;

        await this.loadItems(true);
    }

    async loadItems(force = false) {
        if ((this.items == null) || force) {
            this.items = await this.api.all(this.hardFilter);
        }
    }

    async load(itemId) {
        return await this.api.get(itemId);
    }

    async save() {
        if (!this.current || !this.editing) return;

        var result = null;
        if (this.current.id != null) {
            result = await this.api.put(this.current.id, this.current);
        } 
        else {
            result = await this.api.post(this.current);
        }

        this.loadItems(true);
        return result;
    }

    /**
     * Provide the field html for table rendering
     * @param {*} item 
     * @param {*} field 
     * @returns 
     */
    async fieldHtml(item, field) {
        if (!field || !item) return '';

        if (field['html'] != null) {
            var fnHtml = field['html'];
            return fnHtml(item);
        }

        const value = await this.fieldValue(item, field);
        if (value == null) return '';

        // Retired enum values (Activity Status = No) are rendered struck
        // through in tables:
        // - in the enum table itself: the row's own name,
        // - in tables referencing an enum: the resolved choice name.
        // (In the editor dropdown the same rows are shown disabled with an
        // "(inactive)" suffix, since native <option> elements cannot carry
        // text-decoration.)
        let inactive = false;
        if (field['choice'] != null) {
            const raw = item[field.name];
            const entry = field['choice'].find(e => e.id == raw);
            inactive = (entry != null) && (entry.active === 0);
        } else if ((field.name == 'name') && (item.active === 0)) {
            inactive = true;
        }

        return inactive ? `<s>${value}</s>` : value;
    }

    /**
     * Provide the field value for editing and table (if no html is specified)
     * @param {*} item 
     * @param {*} field 
     * @returns 
     */
    async fieldValue(item, field) {

        if (!field || !item) return null;

        const value = item[field.name];
        if (field['choice'] != null) {
            const choice = field['choice'];
            const found = choice.find(entry => entry.id == value);

            return found.name;
        }
        else if (field['value'] != null) {
            var callback = field['value'];
            var res = callback(item);
            
            return res;
        }
        else {
            return value;            
        }
    }

    async selectCallback(item, field) {
        var cb = this.metadata['select'];
        if (!cb) {
            return;
        }

        await cb(item, field);
    }

    async doSelect(item, field) {
        this.editing = false;
        this.current = item;
        this.selectCallback(item, field);
    }

    /**
     * Leave focus/edit mode without changing data: clears the selection and
     * restores the full table. Routed through the null-select path so custom
     * editors or other selection-driven UI close with it (the callback receives
     * null, which existing consumers treat as "selection cleared").
     */
    async doBack() {
        await this.doSelect(null, null);
    }

    async itemAction(item, action) {
        if ((item == null) || (action == null)) return;

        var actionEntry = this.metadata.actions[action];
        if (actionEntry == null) return;

        var cb = actionEntry['callback']
        if (cb == null) return;
        
        this.current = null;
        this.current = await cb(item);

        await this.loadItems(true);
    }

    async doDelete(item) {
        if (!item) return;

        await this.api.delete(item.id);
        return null;
    }

    async doCreate() {
        this.selectCallback(null, null);
        this.editing = true;        
        this.current = JSON.parse(this.defaultData);    
    }

    async doEdit(item) {
        this.selectCallback(null, null);
        this.editing = true;     
        return item;
    }

    async doSubmit(action) {
        switch (action) {
            case 'cancel':
                this.doSelect(null);
                return;

            case 'reset':
            case 'clear':
                this.current = await this.doEdit(null);
                return;

            case 'delete':
                this.current = await this.doDelete(this.current.id);
                return;

            case 'save':
            case 'submit':
                // save() throws when the backend rejects (e.g. duplicate), in
                // which case the editor stays open for correction. A successful
                // save closes the editor and returns to the full table view:
                // clearing current (not just editing) exits focus mode; the
                // refresh inside save() already reloaded the rows.
                await this.save();
                this.current = null;
                this.editing = false;
                return;


            default:
                throw new Error("Unknown action type: " + action);
        }
    }
}