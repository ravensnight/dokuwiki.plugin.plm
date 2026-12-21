<?php

if (!defined('DOKU_INC')) {
    die();
}

class PagesApi extends AbstractApi {

    /**
     * @param array $nodePath
     */
    #[Override]
    protected function handleRead(array $nodePath, array $params): void
    {
        $this->requireRole('reader');

        if (!isset($nodePath[0])) {
            $this->terminate(404, "Invalid Content API path: " . implode('/', $nodePath));
            return;
        }

        $view = $nodePath[0];
        if ($view === null) {
            $this->terminate(404, "Invalid Content API path: " . implode('/', $nodePath));
            return;
        }

        // This route serves raw HTML fragments (injected via x-html); the
        // writer defaults to application/json, so set the type explicitly.
        $this->out->contentType = 'text/html; charset=utf-8';

        // Load app main page.
        $file = PLM_HTML_DIR . '/' . $view .'.html';

        $content = file_get_contents($file);
        if ($content === null) {
            $this->terminate(500, "SubPage not defined for: " . implode('/', $nodePath));
        }

        // write the content
        $this->out->write($content);
    }
}
