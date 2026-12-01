class Revision  {

    /**
     * 
     * @param {*} appControl 
     * @param {*} context 
     */
    constructor(appControl, context) {        
        this.baseuri = `content/bom`;
        this.appControl = appControl;
        this.context = context;
        this.breadcrumbs = [];
        this.statusList = null;
        this.categories = null;
        this.revision = null;
        this.variantList = null;
        this.selectedChild = null;
        this.selectedCategory = null;
        this.tab = 'structure'

        // Document / upload state
        this.selectedFiles = [];   // [{ file, name, type, size, status, progress, error }]
        this.documents = [];       // server-backed list
        this.uploading = false;
        this.activeUpload = null;  // { fileName, progress } for the progress bar
        this.uploadError = null;
    }

    async setup() {

        if (this.statusList == null) {
            var api = new Api('content/status');
            this.statusList = await api.all();
        }

        if (this.categories == null) {
            var api = new Api('content/categories');
            this.categories = await api.all();
        }
        this.selectedCategory = -1;


        // Assign Context to revision... now statusList is loaded.
        var revisionId = this.context['revisionId'];
        if (revisionId) {
            var api = new Api('content/versions');
            this.revision = await api.get(revisionId);
        } else {
            this.revision = null;
        }

        if (this.revision) {            

            // load attached documents
            this.documents = await this.loadDocuments();

            // build breadcrumbs
            if (this.context['parentPath'] != null) {
                this.breadcrumbs.push(...this.context.parentPath);
            }

            if (this.breadcrumbs.length >= 5) {
                this.breadcrumbs.splice(0, (this.breadcrumbs.length - 4)); // remove the first
            }

            this.breadcrumbs.push({
                'id' : this.revision.id,
                'name' : this.revision.revisionTag
            });

            // check composite feature
            if (!this.hasChildren(this.revision.part_categoryId)) {
                this.childList = null;
                return;
            }
        }

        this.childList = new ItemContainer(
            this.baseuri,
            {
                "title": null, // title is set in html
                'select': (item, field) => this.childSelect(item, field),
                'softFilter': (item) => { return this.childFilter(item) },
                'actions': {
                    "edit" : {
                        'icon': 'fa fa-pencil-square-o',
                        'callback' : (item) => this.doEdit(item)
                    } 
                },
                "fields": [
                    {
                        "name": "id",
                        "label": "ID",
                    },
                    {
                        "name": "parentId",
                        "label": "Parent ID",
                        "hidden" : true
                    },
                    {
                        "name": "revisionTag",
                        "label": "Revision",
                        "select": true,
                        "html": (item) => { return `<span>${item.part_description}</span><span class='small' >${item.revisionTag}</span>` }
                    },
                    {
                        "name" : "part_categoryId",
                        "label" : "Category",
                        "choice" : this.categories
                    },
                    {
                        "name": "quantity",
                        "label": "Quantity",
                        "editable" : true
                    },
                    {
                        "name": "variantIDs",
                        "label": "Variants",
                        "editable" : false,
                        "select" : true,
                        "value" : (item) => { return this.getVariantsField(item); }
                    },
                    {
                        "name": "statusId",
                        "label": "Status",
                        "choice": this.statusList,
                    },
                    {
                        "name": "isChild",
                        "label": "Is Child",
                        "select" : true,
                        "value": (item) => { return item.quantity > 0 ? 'true' : 'false'; },
                        "html": (item) => { return (item.quantity > 0) ? "<i class='fa fa-check-square-o' >" : "<i class='fa fa-square-o' >"; }
                    },
                    {
                        "name": "reference",
                        "label": "Reference",
                        "hidden": true
                    },
                    {
                        "name": "designators",
                        "label": "Designators",
                        "hidden": true
                    }
                ]
            },
            null
        );

        if (this.revision !== null) {
            await this.childList.loadFiltered({'parentId': this.revision.id});
        }
        else {
            await this.childList.loadItems(true);            
        }        
    }

    hasChildren(categoryId) {
        if (this.categories == null) return false;

        const found = this.categories.find(entry => entry.id == categoryId);
        // console.log("hasChildten: " + found.composite);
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

    async getVariantsField(bomItem) {
        var res = null;

        for (var entry of bomItem.variantIDs) {
            if (res == null) {
                res = `${entry}`;
            } 
            else {
                res = `${res}, ${entry}`;
            }
        }

        if (res == null) res = 'any';
        // console.log(JSON.stringify(bomItem));

        return res;
    }

    async doEdit(childItem) {
        return await this.childList.doEdit(childItem);  
    }

    async openPart(partId) {
        if (partId == null) return;
        await this.appControl.loadView('parts', partId);
    }

    async openParent(parentId) {
        var idx = this.breadcrumbs.findIndex(item => item.id === parentId);

        if ((idx >= 0) && (idx < this.breadcrumbs.length)) {
            this.breadcrumbs.splice(idx, this.breadcrumbs.length - idx);

            console.log("new parents: " + JSON.stringify(this.breadcrumbs));

            this.appControl.loadView('revision', {
                'revisionId' : parentId,
                'parentPath' : this.breadcrumbs
            });            
        }

        return;
    }

    childFilter(childItem) {
        if (this.selectedCategory == -1) return true;

        var res = (childItem.part_categoryId == this.selectedCategory);
        if ((res == false) && (this.childList.current != null) && (this.childList.current.id == childItem.id)) {
            this.childList.doSelect(null, null);
        }

        return res;
    }

    async setTab(tab) {
        this.tab = tab;
    }

    // ------------------------------------------------------------------
    // Documents
    // ------------------------------------------------------------------

    async loadDocuments() {
        if (this.revision == null) return [];
        var api = new Api(`documents/${this.revision.id}`);
        return (await api.all()) || [];
    }

    onFileChosen($event) {
        const input = $event.target;
        const files = Array.from(input.files);

        for (const file of files) {
            this.selectedFiles.push({
                file: file,
                name: file.name,
                type: file.type,
                size: file.size,
                status: 'queued',
                progress: 0,
                error: null
            });
        }

        // Reset so re-picking the same file re-fires change.
        input.value = '';
    }

    removeFile(index) {
        this.selectedFiles.splice(index, 1);
    }

    async uploadFiles($event) {
        $event.preventDefault();

        if ((this.revision == null) || this.uploading || (this.selectedFiles.length === 0)) return;

        this.uploading = true;
        this.uploadError = null;

        const api = new Api(`documents/${this.revision.id}`);

        for (const entry of this.selectedFiles) {
            entry.status = 'uploading';
            entry.progress = 0;
            this.activeUpload = { fileName: entry.name, progress: 0 };

            try {
                const doc = await api.upload(entry.file, (p) => {
                    entry.progress = p;
                    if (this.activeUpload) this.activeUpload.progress = p;
                });
                entry.status = 'success';
                this.documents.push(doc);
            } catch (e) {
                entry.status = 'error';
                entry.error = e.message;
                this.uploadError = e.message;
            }
        }

        this.activeUpload = null;
        this.uploading = false;
    }

    async removeDocument(doc) {
        if (this.revision == null) return;
        var api = new Api(`documents/${this.revision.id}`);
        try {
            await api.delete(doc.id);
            this.documents = await this.loadDocuments();
        } catch (e) {
            this.uploadError = e.message;
        }
    }

    getDocumentUrl(doc) {
        if ((this.revision == null) || (doc == null)) return '#';
        return new Api('documents').downloadUrl(this.revision.id, doc.id);
    }

    isDocumentPdf(doc) {
        return this.isDocType(doc, ['application/pdf'], ['pdf']);
    }

    isDocumentDoc(doc) {
        return this.isDocType(doc, [
            'application/msword',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        ], ['doc', 'docx']);
    }

    isDocumentXls(doc) {
        return this.isDocType(doc, [
            'application/vnd.ms-excel',
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        ], ['xls', 'xlsx']);
    }

    isDocType(doc, mimes, exts) {
        if (doc == null) return false;
        const mime = (doc.mimeType || '').toLowerCase();
        if (mimes.includes(mime)) return true;

        const name = (doc.fileName || '').toLowerCase();
        const dot = name.lastIndexOf('.');
        if (dot >= 0 && exts.includes(name.substring(dot + 1))) return true;
        return false;
    }

    getFileTypeName(mime) {
        const map = {
            'application/pdf': 'PDF',
            'application/msword': 'Word',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'Word',
            'application/vnd.ms-excel': 'Excel',
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'Excel',
            'text/plain': 'Text',
            'image/png': 'PNG',
            'image/jpeg': 'JPEG',
            'image/gif': 'GIF',
            'application/zip': 'Zip',
            'application/x-rar-compressed': 'RAR',
            'application/vnd.rar': 'RAR'
        };
        return map[mime] || 'File';
    }

    formatFileSize(bytes) {
        if ((bytes == null) || isNaN(bytes)) return '';
        if (bytes < 1024) return `${bytes} B`;
        if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
        return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    }
        
    async childSelect(childItem, field) {
        if (childItem != null) {
            switch (field) {
                case 'revisionTag' : 
                    this.appControl.loadView('revision', {
                        'revisionId' : childItem.id,
                        'parentPath': this.breadcrumbs
                    });                    
                    return;

                case 'isChild':
                    this.childAddRemove(childItem);
                    return;

                case 'variantIDs':
                    this.editVariants(childItem);
                    return;

                default:
                    console.log("Selected " + JSON.stringify(childItem));
                    return;
            }
        } else {
            this.editVariants(null);
        }
    }

    async childAddRemove(childItem) {
        if ((this.revision === null) || (this.childList === null)) {
            return;
        } 

        if (childItem.quantity > 0) {
            childItem.quantity = 0;
        } else {
            childItem.quantity = 1;
        }

        var api = new Api(this.baseuri);
        await api.put(childItem.id, {
            'parentId' : this.revision.id,
            'quantity' : childItem.quantity
        })

        this.childList.loadItems(true);
    }

    async editVariants(childItem) {
        if (childItem == null) {
            this.selectedChild = null;
            this.variantList = null;
            return;
        }
 
        if (this.variantList == null) {
            this.variantList = new ItemContainer('content/variants', {
                "title" : "Child Item Variants",
                "actions" : {},
                "select" : (item) => this.selectVariantEntry(item),
                'fields': [
                    {
                        'name': 'id',
                        'label': 'ID',
                    },
                    {
                        'name': 'name',
                        'label': 'Name',
                        'select': true,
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
                        'label': 'Root Part',
                    },
                    {
                        'name' : 'assigned',
                        'label' : 'Applies to Variant',
                        'html': (variantItem) => { return this.selectedChild.variantIDs.includes(variantItem.id) ? "<i class='fa fa-check-square-o' >" : "<i class='fa fa-square-o' >"; },
                        'select' : true
                    }
                ]
            },
            null);
        }

        this.selectedChild = childItem;
        await this.variantList.loadItems(true);
    }

    async selectVariantEntry(variantItem) {
        if ((this.childList.current == null) || (variantItem == null)) {
            return;
        }

        var variantId = variantItem.id;
        var childItem = this.childList.current;

        if (childItem.variantIDs.includes(variantId)) {
            // remove variant id
            var index = childItem.variantIDs.indexOf(variantId);
            if (index > -1) {
                childItem.variantIDs.splice(index, 1);
            }
        } 
        else {
            // add variant id
            childItem.variantIDs.push(variantId);
        }

        var api = new Api(this.baseuri);
        await api.put(childItem.id, {
            'parentId' : this.revision.id,
            'variantIDs' : childItem.variantIDs
        });
    }
}