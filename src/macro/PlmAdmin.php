<?php

/**
 * PLM Admin Macro
 * Provides a Single Page Application (SPA) interface for managing all PLM entities.
 *
 * Usage: {{plm:manager}}
 */

class PlmAdmin extends PlmMacro {
    private $context = [];

    public function __construct() {
        parent::__construct();
    }

    /**
     * Initialize the macro with configuration.
     * @param mixed $config
     * @throws Exception
     */
    public function init(mixed $config, array $queryParams): void {
        $this->context = [
            "config" => is_array($config) ? $config : [],
            "params" => $queryParams ?? []
        ];
    }

    /**
     * Override function for rendering the content.
     * @param Writer $out
     */
    public function render(Writer $out): void {

        // Without plm_read no PLM content is served at all.
        if (!$this->requireReadAccess($out)) {
            return;
        }

        // Load app main page.
        $file = PLM_HTML_DIR . '/plmadmin.html';

        $htmlContent = file_get_contents($file);
        if ($htmlContent === null) {
            throw new Exception("Failed to load page content from file: " . $file);
        }

        $contextString = $this->buildContext($this->context['config'], $this->context['params']);
        $htmlContent = str_replace('${context}', $contextString, $htmlContent);

        $out->write($htmlContent);
    }
}
