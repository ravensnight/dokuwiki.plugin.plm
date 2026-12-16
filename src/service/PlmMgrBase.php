<?php

abstract class PlmMgrBase {

    protected static function id(array $params) : ?int {
        return $params['id'];
    }

    protected static function partId(array $params): ?int
    {
        return $params['partId'];
    }

    protected static function productId(array $params): ?int
    {
        return $params['productId'];
    }

    protected static function variantId(array $params): ?int
    {
        return $params['variantId'];
    }

    protected static function variantName(array $params): ?string
    {
        return $params['variantName'];
    }

    /** Provide the data for a certain section */
    public abstract function getData(array $params) : ?array;

    public function create(array $inputData) : array {
        throw new Exception('Function "create" not implemented.');
    }

    public function update(array $inputData, ?array $attrNames): array {
        throw new Exception('Function "update" not implemented.');
    }

    public function delete(array $inputData): void
    {
        throw new Exception('Function "delete" not implemented.');
    }

    /**
     * Normalize an optional URL field (e.g. the product-page URL on a
     * manufacturer/supplier link row): trim, blank becomes null, and a
     * non-blank value must be a valid http(s):// URL — anything else is
     * rejected with an exception.
     */
    protected static function normalizeUrl($value): ?string
    {
        if ($value === null) {
            return null;
        }
        $url = trim((string) $value);
        if ($url === '') {
            return null;
        }
        if (filter_var($url, FILTER_VALIDATE_URL) === false) {
            throw new Exception('Invalid URL: ' . $url);
        }
        $scheme = strtolower((string) parse_url($url, PHP_URL_SCHEME));
        if ($scheme !== 'http' && $scheme !== 'https') {
            throw new Exception('URL must use the http or https scheme: ' . $url);
        }
        return $url;
    }

    protected static function transformEnum(DbEnum $entry) : array {
        return [
            "id" => $entry->pk,
            "name" => $entry->name,
            "description" => $entry->description,
            "sortorder" => $entry->sort_order,
            "active" => ($entry->active ? 1 : 0)
        ];
    }

    /** @param DbEnum[] $enumList */
    protected static function transformEnumList(array $enumList): array
    {
        $result = [];

        foreach ($enumList as $entry) {
            $result[] = PlmMgrBase::transformEnum($entry);
        }

        return $result;
    }
}