<?php

class PlmMgrDocumentCategories extends PlmMgrBase {

    #[Override]
    public function getData(array $params): ?array
    {
        $db = PlmDB::get();
        $key = PlmMgrBase::id($params);

        if ($key === null) {
            /** @var DocumentCategory[] */
            $list = DocumentCategory::fetchAll($db);
            return PlmMgrBase::transformEnumList($list);
        } else {

            /** @var DocumentCategory */
            $elem = DocumentCategory::byPK($db, $key);
            return PlmMgrBase::transformEnum($elem);
        }
    }

    #[Override]
    public function create(array $inputData): array
    {
        if (!isset($inputData['name']) || trim($inputData['name']) === '') {
            throw new Exception("Document category name must not be empty");
        }

        $db = PlmDB::get();

        $name = $inputData['name'];
        $desc = $inputData['description'] ?? '';
        $active = $inputData['active'] ?? false;
        $sortOrder = $inputData['sortorder'] ?? 0;

        $cat = DocumentCategory::createNew($name, $desc, $active, $sortOrder);
        $cat->save($db);

        return PlmMgrBase::transformEnum($cat);
    }

    #[Override]
    public function update(array $inputData, ?array $attrNames): array
    {
        if (!isset($inputData['id'])) {
            throw new Exception("Document category ID not set for update.");
        }

        $pk = $inputData['id'];
        $db = PlmDB::get();

        $cat = DocumentCategory::byPK($db, $pk);
        if ($cat === null) {
            throw new Exception("Document category not found for id " . $pk);
        }

        if (isset($inputData['name']) && $inputData['name'] !== '') {
            $cat->name = $inputData['name'];
        }

        if (isset($inputData['description'])) {
            $cat->description = $inputData['description'];
        }

        if (isset($inputData['active'])) {
            // Loose == 1: the editor sends the select value as a string
            // (Alpine x-model yields "1"/"0"), so a strict === 1 would never
            // match "1" and re-activating a row would silently not stick.
            $cat->active = ($inputData['active'] == 1);
        }

        if (isset($inputData['sortorder'])) {
            $cat->sort_order = $inputData['sortorder'];
        }

        $cat->save($db);
        return PlmMgrBase::transformEnum($cat);
    }

    #[Override]
    public function delete(array $inputData): void
    {
        $pk = $inputData['id'];
        $db = PlmDB::get();

        $cat = DocumentCategory::byPK($db, $pk);
        if ($cat === null) {
            throw new Exception("Document category not found for id " . $pk);
        }

        $cat->delete($db, true);
    }

}
