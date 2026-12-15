<?php

abstract class PlmMacro {

    public function __construct() {
    }

    /**
     * Write some error message.
     */
    protected function error(Writer $out, string $msg) : void {
        $html = new HtmlBuilder();
        $html->tag('div', $msg, 'error');
        $html->flush($out);
    }

    /**
     * Gate for PLM macro rendering.
     *
     * Users without the 'plm_read' permission (i.e. without the plm_reader or
     * plm_author group) receive no PLM content at all - the macro renders
     * only the single line "PLM not authorized." and no SPA shell.
     */
    protected function requireReadAccess(Writer $out): bool {
        if (!PlmAuth::has(PlmAuth::PERM_READ)) {
            $out->write('<p class="plm-not-authorized">PLM not authorized.</p>');
            return false;
        }
        return true;
    }

    /**
     * Build the context JSON injected into the SPA shell (${context}).
     * Carries the current user's PLM permissions and the CSRF token so the
     * front-end can gate the write UI and sign state-changing requests.
     */
    protected function buildContext(array $config, array $queryParams): string {
        return json_encode([
            "config" => is_array($config) ? $config : [],
            "params" => $queryParams ?? [],
            "permissions" => PlmAuth::permissions(),
            "csrf" => PlmCsrf::token()
        ]);
    }

    /**
     * Initialize the from given config.
     * @throws Exception
     */
    public abstract function init(mixed $config, array $queryParams): void;

    /**
     * Override function for rendering the content.
     */
    public abstract function render(Writer $out): void;
    
}
