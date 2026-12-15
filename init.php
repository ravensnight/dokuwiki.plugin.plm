<?php
/**
 * PLM Plugin Initialization
 * Ordered by dependency chain to ensure base classes are loaded before derived classes.
 */

// 1. Core Utilities (Used by Renderers and Macros)
require_once(__DIR__ . '/src/util/SubstitutionUtility.php');
require_once(__DIR__ . '/src/util/HtmlContext.php');
require_once(__DIR__ . '/src/util/Writer.php');
require_once(__DIR__ . '/src/util/RenderWriter.php');
require_once(__DIR__ . '/src/util/ResponseWriter.php');
require_once(__DIR__ . '/src/util/HtmlBuilder.php');
require_once(__DIR__ . '/src/util/PlmAuth.php');
require_once(__DIR__ . '/src/util/PlmCsrf.php');

// 2. Persistence & Core Database Objects (Base for almost everything)
require_once(__DIR__ . '/src/persist/DbObject.php');
require_once(__DIR__ . '/src/persist/DbEnum.php');
require_once(__DIR__ . '/src/persist/PlmDB.php');
require_once(__DIR__ . '/src/persist/Category.php');
require_once(__DIR__ . '/src/persist/Status.php');
require_once(__DIR__ . '/src/persist/Part.php');
require_once(__DIR__ . '/src/persist/PartItemRef.php');
require_once(__DIR__ . '/src/persist/PartItemVariant.php');
require_once(__DIR__ . '/src/persist/PartManufacturer.php');
require_once(__DIR__ . '/src/persist/PartSupplier.php');
require_once(__DIR__ . '/src/persist/Document.php');
require_once(__DIR__ . '/src/persist/DocumentCategory.php');
require_once(__DIR__ . '/src/persist/Revision.php');
require_once(__DIR__ . '/src/persist/RevisionLogo.php');
require_once(__DIR__ . '/src/persist/CategoryIcon.php');
require_once(__DIR__ . '/src/persist/Product.php');
require_once(__DIR__ . '/src/persist/Variant.php');
require_once(__DIR__ . '/src/persist/Company.php');
require_once(__DIR__ . '/src/persist/CompanyType.php');

// 3. Factories (Base for constructing components)
require_once(__DIR__ . '/src/service/HtmlBaseFactory.php');

require_once(__DIR__ . '/src/service/WebObjectsFactory.php');
require_once(__DIR__ . '/src/service/PlmMgrBase.php');
require_once(__DIR__ . '/src/service/PlmMgrParts.php');
require_once(__DIR__ . '/src/service/PlmMgrVersions.php');
require_once(__DIR__ . '/src/service/PlmMgrProducts.php');
require_once(__DIR__ . '/src/service/PlmMgrCompanies.php');
require_once(__DIR__ . '/src/service/PlmMgrPartManufacturer.php');
require_once(__DIR__ . '/src/service/PlmMgrPartSupplier.php');
require_once(__DIR__ . '/src/service/PlmMgrCompanyTypes.php');
require_once(__DIR__ . '/src/service/PlmMgrCategories.php');
require_once(__DIR__ . '/src/service/PlmMgrVariants.php');
require_once(__DIR__ . '/src/service/PlmMgrStatus.php');
require_once(__DIR__ . '/src/service/PlmMgrDocuments.php');
require_once(__DIR__ . '/src/service/PlmMgrDocumentCategories.php');
require_once(__DIR__ . '/src/service/PlmMgrRevisionLogo.php');
require_once(__DIR__ . '/src/service/PlmMgrCategoryIcon.php');
require_once(__DIR__ . '/src/service/PlmMgrBOM.php');
require_once(__DIR__ . '/src/service/PlmMgrService.php');

// 4. API Layer (Depends on Persistence)
require_once(__DIR__ . '/src/api/AbstractApi.php');
require_once(__DIR__ . '/src/api/DocumentsApi.php');
require_once(__DIR__ . '/src/api/LogoApi.php');
require_once(__DIR__ . '/src/api/CategoryIconApi.php');
require_once(__DIR__ . '/src/api/ContentApi.php');
require_once(__DIR__ . '/src/api/PagesApi.php');

// 5. Macro System (Depends on almost everything above)
require_once(__DIR__ . '/src/macro/RenderContext.php');
require_once(__DIR__ . '/src/macro/PlmMacro.php');
require_once(__DIR__ . '/src/macro/PlmBom2.php');
require_once(__DIR__ . '/src/macro/PlmAdmin.php');

define('PLM_HTML_DIR', __DIR__ . '/res/html');
