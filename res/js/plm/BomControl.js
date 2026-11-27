class BomControl extends Application {

    constructor(context) {
        super();

        this.config = context['config'];
        this.params = context['params'];
        
        this.loading = false;
        this.error = null;
        this.variant = null;
        this.partNode = null;
        this.nodeDetails = null;
        this.nodeApi = new Api('content/versions');
        this.categories = null;
        this.statusList = null;
        this.adminPage = null;

    }

    /** initialize */
    async init() {      
        this.loading = true;

        if (this.categories == null) {
            var cat = new Api('content/categories');
            this.categories = await cat.all();
        }

        if (this.statusList == null) {
            var stat = new Api('content/status');
            this.statusList = await stat.all();
        }

        var name = this.config['variant'];
        var api = new Api('content/variants');
        
        this.variant = await api.all({'variantName' : name});

        if (this.variant != null) {

            this.partNode = new BomNode(true, this);
            await this.partNode.load(this.variant.revisionId);
        }


        this.adminPage = this.config['admin-page'];
        this.loading = false;
    }

    getVariantId() {
        return this.variant == null ? null : this.variant.id;
    }

    async setNodeDetails(node) {
        // this.nodeDetails = await this.nodeApi.get(nodeId);
        this.nodeDetails = node;
    }

    async isComposite(categoryId) {
        if (this.categories == null) return false;

        const found = this.categories.find(entry => entry.id == categoryId);
        return found.composite;
    }

    async getCategoryName(categoryId) {
        if (this.categories == null) return categoryId;

        const found = this.categories.find(entry => entry.id == categoryId);
        return found.name;
    }

    async getStatusName(statusId) {
        if (this.statusList == null) return statusId;

        const found = this.statusList.find(entry => entry.id == statusId);
        return found.name;
    }

}
