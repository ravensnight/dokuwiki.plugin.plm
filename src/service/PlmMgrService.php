<?php

/**
 * Service for fetching data related to the PLM Manager views.
 */
class PlmMgrService {

    /** @var PlmMgrBase[] $registry */
    private array $registry = [];

    /** @var PlmMgrService $me */
    private static ?PlmMgrService $me = null;

    private function __construct() {
    }

    public static function get() : PlmMgrService {
        if (PlmMgrService::$me === null) {
            PlmMgrService::$me = new PlmMgrService();
        }

        return PlmMgrService::$me;
    }

    private function getSubService(string $name) : PlmMgrBase {
        if (!isset($this->registry[$name])) {

            switch ($name) {
                case 'parts':
                    $this->registry[$name] = new PlmMgrParts();
                    break;

                case 'revs':
                    $this->registry[$name] = new PlmMgrVersions();
                    break;

                case 'products':
                    $this->registry[$name] = new PlmMgrProducts();
                    break;

                case 'variants':
                    $this->registry[$name] = new PlmMgrVariants();
                    break;

                case 'firms':
                    $this->registry[$name] = new PlmMgrCompanies();
                    break;

                case 'stats':
                    $this->registry[$name] = new PlmMgrStatus();
                    break;

                case 'ctypes':
                    $this->registry[$name] = new PlmMgrCompanyTypes();
                    break;

                case 'pcats':
                    $this->registry[$name] = new PlmMgrCategories();
                    break;

                case 'docs':
                    $this->registry[$name] = new PlmMgrDocuments();
                    break;

                case 'dcats':
                    $this->registry[$name] = new PlmMgrDocumentCategories();
                    break;

                case 'mparts':
                    $this->registry[$name] = new PlmMgrPartManufacturer();
                    break;

                case 'sparts':
                    $this->registry[$name] = new PlmMgrPartSupplier();
                    break;

                case 'bom':
                    $this->registry[$name] = new PlmMgrBOM();
                    break;

                case 'logo':
                    $this->registry[$name] = new PlmMgrRevisionLogo();
                    break;

                case 'pcats-icon':
                    $this->registry[$name] = new PlmMgrCategoryIcon();
                    break;

                default:
                    throw new Exception("SubService not defined: " . $name);
            }
        }

        return $this->registry[$name];
    }

    /**
     * Get data for the requested view.
     * 
     * @param string $view
     * @return array
     */
    public function getData(string $view, array $params): ?array {

        $subService = $this->getSubService($view);
        if ($subService) {
            return $subService->getData($params);
        }

        throw new Exception('SubService not found: ' . $view);
    }

    public function create(string $view, mixed $inputData) : mixed {
        $subService = $this->getSubService($view);
        if ($subService) {
            return $subService->create($inputData);
        }

        throw new Exception('SubService not found: ' . $view);

    }

    public function update(string $view, mixed $inputData, ?array $attrNames) : mixed {
        $subService = $this->getSubService($view);
        if ($subService) {
            return $subService->update($inputData, $attrNames);
        }

        throw new Exception('SubService not found: ' . $view);

    }

    public function delete(string $view, mixed $inputData) : void {
        $subService = $this->getSubService($view);
        if ($subService) {
            $subService->delete($inputData);
            return;
        }

        throw new Exception('SubService not found: ' . $view);
    }

    /**
     * Download a stored document as a streamable response payload.
     * @return array{headers: array<string,string>, body: string}
     */
    public function downloadDocument(int $docId) : array {
        /** @var PlmMgrDocuments $subService */
        $subService = $this->getSubService('docs');
        return $subService->download($docId);
    }

    /**
     * Download the stored revision logo as a streamable response payload.
     * @return array{headers: array<string,string>, body: string}
     */
    public function downloadLogo(int $revisionId) : array {
        /** @var PlmMgrRevisionLogo $subService */
        $subService = $this->getSubService('logo');
        return $subService->download($revisionId);
    }

    /**
     * Download the stored category icon as a streamable response payload.
     * @return array{headers: array<string,string>, body: string}
     */
    public function downloadCategoryIcon(int $categoryId) : array {
        /** @var PlmMgrCategoryIcon $subService */
        $subService = $this->getSubService('pcats-icon');
        return $subService->download($categoryId);
    }
}
