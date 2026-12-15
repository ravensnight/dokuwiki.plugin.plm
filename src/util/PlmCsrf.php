<?php

/**
 * PLM CSRF Protection
 *
 * State-changing PLM API requests (POST/PUT/DELETE) from session-authenticated
 * clients must carry the session token in the 'X-Plm-Csrf' request header.
 *
 * The token is created lazily on first use and kept in the DokuWiki session
 * ($_SESSION[DOKU_COOKIE]). The macro layer injects it into the Alpine
 * context; the JavaScript client (Api.js) attaches it as a header.
 *
 * Exemption: requests authenticated via an 'Authorization: Basic' header
 * (e.g. curl, the plm-parts-import skill) are exempt. A browser cannot attach
 * a Basic auth header to a cross-site request, so CSRF is structurally
 * impossible for that transport.
 */
class PlmCsrf {

    private const HEADER = 'X-Plm-Csrf';

    /**
     * Get (or create) the CSRF token for the current session.
     */
    public static function token(): string
    {
        if (!isset($_SESSION[DOKU_COOKIE]['plm']['csrf'])) {
            $_SESSION[DOKU_COOKIE]['plm']['csrf'] = bin2hex(random_bytes(32));
        }

        return $_SESSION[DOKU_COOKIE]['plm']['csrf'];
    }

    /**
     * Verify the CSRF token of the current request.
     * Terminates with 403 when the token is missing or invalid.
     */
    public static function verify(ResponseWriter $out): void
    {
        if (self::isBasicAuth()) {
            return; // Basic-auth transport is exempt (see class docblock).
        }

        $expected = self::token();

        // Apache uppercases request header names: 'X-Plm-Csrf' arrives as
        // 'HTTP_X_PLM_CSRF' (not 'HTTP_X_Plm_Csrf').
        $header = $_SERVER['HTTP_' . strtoupper(str_replace('-', '_', self::HEADER))] ?? '';
        if (!is_string($header) || $header === '' || !hash_equals($expected, $header)) {
            AbstractApi::halt($out, 403, 'CSRF token missing or invalid');
        }
    }

    /**
     * Whether the request is authenticated via an HTTP Basic header.
     */
    private static function isBasicAuth(): bool
    {
        $authorization = $_SERVER['HTTP_AUTHORIZATION'] ?? '';
        if (is_string($authorization) && str_starts_with($authorization, 'Basic ')) {
            return true;
        }

        // Apache/mod_php does not expose HTTP_AUTHORIZATION to PHP by
        // default, but it does set PHP_AUTH_USER for Basic-authenticated
        // requests — the same source DokuWiki's authplain backend reads.
        return !empty($_SERVER['PHP_AUTH_USER']);
    }
}
