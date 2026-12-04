<?php

/**
 * Entity for Document Categories.
 */
class DocumentCategory extends DbEnum
{
    #[Override]
    protected static function getTableName(): string
    {
        return 'plm_document_categories';
    }
}
