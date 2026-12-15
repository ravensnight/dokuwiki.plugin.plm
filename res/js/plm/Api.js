class Api {

    constructor(uri) { 
        this.baseUri = `/doku.php?plm=/api/v1/${uri}`;
    }

    /**
     * Standard headers for state-changing requests (PUT/POST/DELETE).
     * Adds the PLM CSRF token when one has been provided by the view
     * controller (from the SPA context injected by the macro).
     */
    headers() {
        const h = {
            'Content-Type': 'application/json',
            'Accept': 'application/json'
        };
        if (Api.csrfToken != null) {
            h['X-Plm-Csrf'] = Api.csrfToken;
        }
        return h;
    }

    buildFilter(filter) {
        var res = '';
        if (filter != null) {
            Object.entries(filter).forEach(([key, val]) => {
                if(val == null) return;

                var xval = encodeURIComponent(val);
                if (res.length) {
                    res += `&${key}=${xval}`
                } else {
                    res += `?${key}=${xval}`
                }                
            });
        }

        return res;
    }

    /**
     * Fetch all entries
     */
    async all(filter = null, asJson = true) {
        var f = this.buildFilter(filter);

        var uri = `${this.baseUri}${f}`;
        var resp = await fetch(uri, {
            'method': 'GET',
            'Content-Type': asJson ? 'application/json' : 'text/plain',
            'Accept': asJson ? 'application/json' : 'text/plain'
        });

        if (!resp.ok) {
            throw new Error(`Fetch all request failed: ${resp.status} - ${await resp.text()}`);
        }

        if (asJson) {
            return await resp.json();
        } else {
            return await resp.text();
        }
    }

    /**
     * Fetch an item by id
     * @param {*} id 
     */
    async get(id, filter = null, asJson = true) {

        if (id == null) return null;

        var f = this.buildFilter(filter);
        var uri = `${this.baseUri}/${id}${f}`;
        var resp = await fetch(uri, {
            'method' : 'GET',
            'Content-Type': asJson ? 'application/json' : 'text/plain',
            'Accept': asJson ? 'application/json' : 'text/plain'
        });

        if (!resp.ok) {
            throw new Error(`Fetch item request failed: ${resp.status} - ${await resp.text()}`);
        }

        if (asJson) {
            return await resp.json();
        } else {
            return await resp.text();
        }
    }

    /**
     * Update some object named by <id>
     * @param {*} id 
     * @param {*} data 
     */
    async put(id, data) {
        if (id == null) throw new Error("Cannot put data to NULL");

        var uri = `${this.baseUri}/${id}`;
        const resp = await fetch(uri, {
            method: 'PUT',
            headers: this.headers(),

            body: JSON.stringify(data)
        });

        if (!resp.ok) {
            throw new Error(`Update item request failed: ${resp.status} - ${await resp.text()}`);
        }

        return await resp.json();
    }

    /**
     * Create some object posted to base uri
     * @param {*} data 
     */
    async post(data) {
        const resp = await fetch(this.baseUri, {
            method: 'POST',
            headers: this.headers(),

            body: JSON.stringify(data)
        });

        if (!resp.ok) {
            throw new Error(`Create item request failed: ${resp.status} - ${await resp.text()}`);
        }

        return await resp.json();
    }

    /**
     * Delete some item by id.
     * @param {*} id 
     */
    async delete(id) {
        if (id == null) throw new Error("Cannot delete data with ID=NULL");

        var uri = `${this.baseUri}/${id}`;
        const resp = await fetch(uri, {
            method: 'DELETE',
            headers: this.headers()
        });

        if (!resp.ok) {
            throw new Error(`Delete item request failed: ${resp.status} - ${await resp.text()}`);
        }
    }

    /**
     * Upload a single file as multipart FormData.
     * Uses XHR (not fetch) so that upload progress can be reported.
     * @param {*} file - the File to upload (sent under the field name "file")
     * @param {*} onProgress - optional callback(percent 0..100)
     * @param {*} category - optional document category id (sent under "category");
     *                       omitted when null/undefined
     * @returns {Promise<object>} the JSON response
     */
    upload(file, onProgress = null, category = null) {
        if (file == null) throw new Error("Cannot upload NULL file");

        const fd = new FormData();
        fd.append('file', file);
        if (category != null) {
            fd.append('category', category);
        }

        return new Promise((resolve, reject) => {
            const xhr = new XMLHttpRequest();
            xhr.open('POST', this.baseUri);
            xhr.responseType = 'json';

            if (onProgress) {
                xhr.upload.onprogress = (e) => {
                    if (e.lengthComputable) {
                        onProgress(Math.round((e.loaded / e.total) * 100));
                    }
                };
            }

            // CSRF token (multipart cannot reuse the JSON headers() helper)
            if (Api.csrfToken != null) {
                xhr.setRequestHeader('X-Plm-Csrf', Api.csrfToken);
            }

            xhr.onload = () => {
                if (xhr.status >= 200 && xhr.status < 300) {
                    resolve(xhr.response);
                } else {
                    reject(new Error(this.extractErrorMessage(xhr)));
                }
            };
            xhr.onerror = () => reject(new Error('Upload network error'));
            xhr.send(fd);
        });
    }

    /**
     * Pull a human-readable message out of a failed XHR. The PLM API returns a
     * JSON body on errors ({ status, message, trace }) even though the response
     * Content-Type is text/html, so the message (when present) is surfaced to the
     * user instead of the bare "400 Bad Request". Falls back to the status text.
     * @param {XMLHttpRequest} xhr
     */
    extractErrorMessage(xhr) {
        let msg = null;
        const body = xhr.response;
        if (body && typeof body === 'object' && body.message) {
            msg = String(body.message);
        } else if (typeof body === 'string' && body.trim().length > 0) {
            try {
                const parsed = JSON.parse(body);
                if (parsed && parsed.message) {
                    msg = String(parsed.message);
                }
            } catch (e) {
                msg = null;
            }
        }
        return msg || `Upload failed: ${xhr.status} ${xhr.statusText}`;
    }

    /**
     * Build the (authed) download URL for a stored document.
     * @param {*} revisionId
     * @param {*} docId
     */
    downloadUrl(revisionId, docId) {
        return `/doku.php?plm=/api/v1/documents/${revisionId}/${docId}/download`;
    }
}

/**
 * The PLM CSRF token for the current session, or null when not yet set.
 * The SPA view controllers (PlmManager, BomControl) fill this from the
 * context injected by the macro; state-changing Api calls send it as the
 * 'X-Plm-Csrf' header.
 */
Api.csrfToken = null;