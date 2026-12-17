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

        // Per-column filter values (field name => value), set by the header
        // filter widgets: an array of checked option ids for the checkbox
        // filters (choice columns, select-state columns) and a plain string
        // for the text input — of fields configured with `filter: true` or
        // `selectFilter: true`.
        this.filters = {};

        this.setDefaults(defaultData);
    }

    setDefaults(defaultData) {
        this.defaultData = (defaultData) ? JSON.stringify(defaultData) : null;
    }

    /** Whether the current user has the 'plm_write' permission */
    get canWrite() {
        return this.permissions.includes('plm_write');
    }

    /**
     * Actions visible to the current user. Existing actions stay
     * write-gated (current behaviour); an action opts in for readers
     * with `visibleToReaders: true` (e.g. a pure navigation button).
     */
    visibleActions() {
        const actions = this.metadata['actions'] || {};
        const visible = {};
        for (const [name, spec] of Object.entries(actions)) {
            if (this.canWrite || spec.visibleToReaders === true) {
                visible[name] = spec;
            }
        }
        return visible;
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
            // Reconcile the checkbox filter state with the new content:
            // prune checked values that no longer exist and reset an emptied
            // selection to "all available" (see syncFilters).
            this.syncFilters();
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

    /**
     * Synchronous filter matching for the row x-show condition: every visible
     * filter widget must match.
     *   - select-state fields (`selectFilter: true`): the row's state id (the
     *     synchronous `selectState` callback, mapped to 'selected' /
     *     'unselected') must be one of the checked option ids.
     *   - choice fields (`filter: true` + `choice`): the row's raw value must
     *     be one of the checked enum values (compared loosely, like the rest
     *     of the code).
     *   - text fields (`filter: true` without choice): case-insensitive
     *     substring match on the displayed (plain) field value.
     * Fields without a filter flag (the default) never restrict. An unset or
     * empty checkbox selection matches every row — "all checked" is the
     * default state (there is no separate "All" option).
     */
    filtersMatch(item) {
        for (const f of this.metadata.fields) {
            if (f.hidden) continue;

            if (f.selectFilter === true) {
                const checked = this.filters[f.name];
                if (!Array.isArray(checked) || checked.length === 0) continue;  // untouched → all
                const selected = Boolean(f.selectState(item, f));
                const state = selected ? 'selected' : 'unselected';
                if (!checked.includes(state)) return false;
                continue;
            }

            if (f.filter !== true) continue;

            if (f.choice != null) {
                const checked = this.filters[f.name];
                if (!Array.isArray(checked) || checked.length === 0) continue;  // untouched → all
                if (!checked.some(v => v == item[f.name])) return false;
            }
            else {
                const value = this.filters[f.name];
                if (value == null || value === '') continue;
                const text = this.filterText(item, f);
                if (text == null) return false;
                if (!text.toLowerCase().includes(value.toLowerCase())) return false;
            }
        }
        return true;
    }

    /**
     * The plain (non-HTML) displayed value of a field, synchronously: the
     * `value` callback if present, otherwise the raw item property. Used by
     * the text-column filters — the `html` callback produces markup and must
     * not be matched against. `value` callbacks used for filtering must be
     * synchronous.
     */
    filterText(item, field) {
        if (field['value'] != null) {
            const res = field['value'](item);
            return (res == null) ? null : String(res);
        }
        const value = item[field.name];
        return (value == null) ? null : String(value);
    }

    /**
     * The enum entries (in enum order) whose value occurs in at least one
     * current row — the option set of a choice column's checkbox filter.
     * Only groups actually available in the table content are offered; the
     * set adapts as the content changes.
     */
    availableChoices(f) {
        if (this.items == null) return [];
        return f.choice.filter(c => this.items.some(item => item[f.name] == c.id));
    }

    /**
     * The selected/unselected states present in the current rows of a
     * select-state column (`selectFilter: true`), each as a {id, name} entry
     * shaped like an enum value. States with zero rows are omitted.
     */
    selectOptions(f) {
        if (this.items == null) return [];
        const options = [];
        let selected = 0;
        let unselected = 0;
        for (const item of this.items) {
            if (f.selectState(item, f)) selected++;
            else unselected++;
        }
        if (selected > 0) options.push({ id: 'selected', name: 'Selected' });
        if (unselected > 0) options.push({ id: 'unselected', name: 'Not selected' });
        return options;
    }

    /**
     * The {id, name} option set of a checkbox filter widget (select-state or
     * choice field).
     */
    filterOptions(f) {
        return (f.selectFilter === true) ? this.selectOptions(f) : this.availableChoices(f);
    }

    /**
     * Summary label of a checkbox filter widget: "All" when every available
     * option is checked, "None" when none is, "N of M" otherwise.
     */
    filterSummary(f) {
        const options = this.filterOptions(f);
        const checked = Array.isArray(this.filters[f.name]) ? this.filters[f.name] : [];
        if (options.length === 0 || checked.length === options.length) return 'All';
        if (checked.length === 0) return 'None';
        return `${checked.length} of ${options.length}`;
    }

    /**
     * Reconcile the checkbox filter state with the current table content:
     * checked values that are no longer available are dropped, and a
     * selection that becomes empty is reset to all available values, so the
     * table never renders blank. Runs after every load (loadItems) and must
     * be called explicitly after local row mutations that change a filter's
     * state without a re-fetch. Text filters keep their plain string state.
     */
    syncFilters() {
        for (const f of this.metadata.fields) {
            if (f.hidden) continue;
            const isCheckbox = (f.selectFilter === true) || (f.filter === true && f.choice != null);
            if (!isCheckbox) continue;

            const available = this.filterOptions(f).map(o => o.id);
            const checked = Array.isArray(this.filters[f.name])
                ? this.filters[f.name].filter(v => available.includes(v))
                : [];
            this.filters[f.name] = (checked.length === 0 && available.length > 0)
                ? available.slice()
                : checked;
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
     * Select without focus mode: fires the select callback (e.g. a checkbox
     * write action) but does not set `current`, so the table stays expanded
     * instead of collapsing to the clicked row. For fields with
     * `noFocus: true`.
     */
    async doSelectAction(item, field) {
        await this.selectCallback(item, field);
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

        // noRefresh: the callback replaced the whole view (a navigation
        // action) — refreshing the outgoing container would be wasted.
        if (actionEntry.noRefresh !== true) {
            await this.loadItems(true);
        }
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