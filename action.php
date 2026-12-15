<?php

if (!defined('DOKU_INC')) {
    die();
}

// Load all plugin components
require_once(__DIR__ . '/init.php');

use \dokuwiki\Extension\EventHandler;
use \dokuwiki\Extension\ActionPlugin;

class action_plugin_plm extends ActionPlugin
{
    public function register(EventHandler $controller)
    {
        $controller->register_hook(
            'DOKUWIKI_STARTED', 'BEFORE', $this, 'handleAjax'
        );
        $controller->register_hook(
            'DOKUWIKI_STARTED', 'BEFORE', $this, 'ensureCsrfToken'
        );
    }

    /**
     * Persist the CSRF token in the session for PLM-authorized users.
     *
     * Runs during DOKUWIKI_STARTED, i.e. before doku.php closes the session
     * (session_write_close() executes right after the event). A token created
     * later — e.g. during macro rendering in act_dispatch() — would never reach
     * the session file: the next API request would load a session without the
     * token, verification would mint a fresh one, and the browser client's
     * token would always mismatch (403).
     */
    public function ensureCsrfToken($event, $param): void
    {
        if (PlmAuth::has(PlmAuth::PERM_READ)) {
            PlmCsrf::token();
        }
    }

    /**
     * Ajax handler being called by DokuWiki due to registration.
     */
    public function handleAjax( Doku_Event $event, $param ): void {

        global $INPUT;
        $route = $INPUT->get->str('plm');

        if (!str_starts_with($route, '/api/v1/')) {
            return;
        }

        // DokuWiki soll die Anfrage nicht weiter verarbeiten
        $event->preventDefault();
        $event->stopPropagation();

        try {     

            $uri = parse_url($route);

            $path = $uri['path'];

            $segments = explode('/', trim($path, '/'));
            $segments = array_slice($segments, 2);

            $params = [];
            parse_str($uri['query'] ?? '', $params);

            AbstractApi::handleRequest($segments, $params);
            exit;

        } catch (Throwable $e) {
            // The trace is logged, never returned in the HTTP response.
            error_log( 'PLM API error: ' . $e->getTraceAsString());

            $out = new ResponseWriter();
            AbstractApi::halt($out, 500, "PLM API error: " . $e->getMessage());
        }
    }
}

