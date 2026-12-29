"""HTTP client for the PLM REST API.

urllib + Basic auth (Basic-auth requests are CSRF-exempt server-side, so no
session or token handling is needed). Transport errors and HTTP errors are
mapped to ApiError with the server's message where available.
"""

import base64
import json
import mimetypes
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid

API_TIMEOUT = 15.0


class ApiError(Exception):
    """A request failed. `status` is the HTTP code (0 = transport failure)."""

    def __init__(self, status, message, trace=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.trace = trace


class PlmClient:
    def __init__(self, cfg, timeout=API_TIMEOUT):
        self.cfg = cfg
        self.timeout = timeout
        self.base = cfg.api_base  # raises ConfigError when no URL is set
        self._caches = {}

    # -- low level -------------------------------------------------------

    def _headers(self):
        headers = {"Accept": "application/json"}
        if self.cfg.user:
            token = base64.b64encode(
                ("%s:%s" % (self.cfg.user, self.cfg.password)).encode("utf-8")
            ).decode("ascii")
            headers["Authorization"] = "Basic " + token
        return headers

    def _ssl_context(self):
        if self.cfg.insecure:
            return ssl._create_unverified_context()
        return None

    def _url(self, path):
        # self.base already carries "?plm=/api/v1"; the API path is appended
        # to that query value, extra query params use "&".
        return self.base + "/" + path.lstrip("/")

    def _request(self, method, path, data=None, headers=None):
        url = self._url(path)
        req = urllib.request.Request(url, data=data, method=method)
        for key, value in self._headers().items():
            req.add_header(key, value)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(
                req, timeout=self.timeout, context=self._ssl_context()
            ) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            message, trace = self._error_message(exc.code, exc.read())
            raise ApiError(exc.code, message, trace)
        except urllib.error.URLError as exc:
            raise ApiError(0, "cannot reach %s: %s" % (url, exc.reason))

    def _error_message(self, status, body):
        message = "HTTP %d" % status
        if body:
            try:
                payload = json.loads(body.decode("utf-8"))
                if isinstance(payload, dict) and "message" in payload:
                    message = payload["message"]
                    return message, payload.get("trace")
            except (ValueError, UnicodeDecodeError):
                pass
            try:
                message = body[:300].decode("utf-8", "replace")
            except Exception:
                pass
        return message, None

    # -- high level ------------------------------------------------------

    def get(self, path, raw=False):
        """GET a JSON (or raw) resource; empty body yields None."""
        status, body = self._request("GET", path)
        if not body:
            return None
        if raw:
            return body
        return json.loads(body.decode("utf-8"))

    def put_json(self, path, payload):
        data = json.dumps(payload).encode("utf-8")
        status, body = self._request(
            "PUT", path, data=data, headers={"Content-Type": "application/json"}
        )
        if not body:
            return None
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return body.decode("utf-8", "replace")

    def post_json(self, path, payload):
        """POST a JSON body (the create route shape: POST content/<view>)."""
        data = json.dumps(payload).encode("utf-8")
        status, body = self._request(
            "POST", path, data=data, headers={"Content-Type": "application/json"}
        )
        if not body:
            return None
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return body.decode("utf-8", "replace")

    def delete(self, path):
        """DELETE content/<view>/<id> (no body; the server answers null)."""
        _status, body = self._request("DELETE", path)
        if not body:
            return None
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return body.decode("utf-8", "replace")

    def post_multipart(self, path, file_path, fields=None, filename=None):
        """POST a file upload: field `file` + optional extra text fields.

        `filename` overrides the multipart filename the server stores as
        the document's original name (needed for URL uploads, where the
        local path is a random temp name and the display name comes from
        the URL). Defaults to the file's basename."""
        boundary = "----plmcli" + uuid.uuid4().hex
        chunks = []
        for name, value in (fields or {}).items():
            chunks.append(
                (
                    "--%s\r\n"
                    'Content-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                    % (boundary, name, value)
                ).encode("utf-8")
            )
        file_path = str(file_path)
        filename = filename or os.path.basename(file_path) or "upload"
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        with open(file_path, "rb") as fh:
            file_bytes = fh.read()
        chunks.append(
            (
                "--%s\r\n"
                'Content-Disposition: form-data; name="file"; filename="%s"\r\n'
                "Content-Type: %s\r\n\r\n" % (boundary, filename, mime)
            ).encode("utf-8")
        )
        chunks.append(file_bytes)
        chunks.append(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
        body = b"".join(chunks)
        status, raw = self._request(
            "POST",
            path,
            data=body,
            headers={
                "Content-Type": "multipart/form-data; boundary=%s" % boundary
            },
        )
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))

    def fetch_file(self, url):
        """Download a remote http(s) file; returns (bytes, basename)."""
        req = urllib.request.Request(url)
        with urllib.request.urlopen(
            req, timeout=self.timeout, context=self._ssl_context()
        ) as resp:
            data = resp.read()
        name = urllib.parse.urlparse(url).path.rsplit("/", 1)[-1]
        return data, urllib.parse.unquote(os.path.basename(name)) or "download"

    # -- session caches (cleared by `refresh`) ---------------------------

    def cache(self, key, loader):
        if key not in self._caches:
            self._caches[key] = loader()
        return self._caches[key]

    def clear_caches(self):
        self._caches = {}
