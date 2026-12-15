class PlmManager extends Application {

    constructor(context) {
        super()

        this.config = context['config'];
        this.params = context['params'];
        this.permissions = context['permissions'] ?? [];
        this.csrf = context['csrf'] ?? null;

        this.html = '';
        this.view = null;
        this.control = null;
        this.data = null;
        this.loading = false;
        this.error = '';

        // URL parameters to forward to the view controller, keyed by view name.
        // Extend this map to forward additional parameters for a view.
        this.viewParams = {
            'revision': ['revisionId', 'tab'],
            'parts': ['partId', 'tab']
        };
    }

    /** Whether the current user has the 'plm_write' permission */
    get canWrite() {
        return this.permissions.includes('plm_write');
    }

    /** Load the default view */
    async init() {

        // The SPA context carries the CSRF token; hand it to the Api client
        // so all state-changing requests carry it.
        Api.csrfToken = this.csrf;

        var context = {};        
        var view = this.params['view'];
        if (view == null) {
            view = 'products';
        }

        // forward the URL parameters configured for this view
        var forwardParams = this.viewParams[view] ?? [];
        forwardParams.forEach(param => {
            if (this.params[param] != null) {
                context[param] = this.params[param];
            }
        });

        this.loadView(view, context);
    }

    /** Load  */
    async loadView(view, context) {

        this.loading = true;
        try {
            this.error = '';            
            this.view = view;

            // create the controller
            this.control = await this.getViewControl(view, context);            

            // Wait for the HTML to load
            this.html = await this.loadHtml(view);
            
            // initialize the control.
            if ('setup' in this.control && typeof this.control.setup === 'function') {
                await this.control.setup();
            } 

        } catch (error) {
            this.error = `Failed to fetch view: ${error.message}`;
            this.view = null;

        } finally {
            this.loading = false;
        }
    }

    async getViewControl(view, context) {
        var res = null;
        switch (view) {
            case 'parts':
                // requires part id
                res = new Parts(this, context);
                break;

            case 'revision':
                res = new Revision(this, context);
                break;

            case 'products':
                res = new Products(this);
                break;

            case 'masterdata':
                res = new Masterdata(this);
                break;

            default:
                throw new Error("No controller define for view: " + view);

        }

        return res;
    }


}