<?php

class PlmMgrCompanyTypes extends PlmMgrBase {

    #[Override]
    public function getData(array $params): ?array
    {
        $db = PlmDB::get();
        $key = PlmMgrBase::id($params);

        if ($key === null) {
            /** @var CompanyType[] */
            $list = CompanyType::fetchAll($db);
            return PlmMgrBase::transformEnumList($list);
        } else {

            /** @var CompanyType */
            $elem = CompanyType::byPK($db, $key);
            return PlmMgrBase::transformEnum($elem);
        }
    }

    #[Override]
    public function create(array $inputData): array
    {
        if (!isset($inputData['name']) || trim($inputData['name']) === '') {
            throw new Exception("Company type name must not be empty");
        }

        $db = PlmDB::get();

        $name = $inputData['name'];
        $desc = $inputData['description'] ?? '';
        $active = ($inputData['active'] ?? 0) == 1;
        $sortOrder = $inputData['sortorder'] ?? 0;

        $type = CompanyType::createNew($name, $desc, $active, $sortOrder);
        $type->save($db);

        return PlmMgrBase::transformEnum($type);
    }

    #[Override]
    public function update(array $inputData, ?array $attrNames): array
    {
        if (!isset($inputData['id'])) {
            throw new Exception("Company type ID not set for update.");
        }

        $pk = $inputData['id'];
        $db = PlmDB::get();

        $type = CompanyType::byPK($db, $pk);
        if ($type === null) {
            throw new Exception("Company type not found for id " . $pk);
        }

        if (isset($inputData['name']) && $inputData['name'] !== '') {
            $type->name = $inputData['name'];
        }

        if (isset($inputData['description'])) {
            $type->description = $inputData['description'];
        }

        if (isset($inputData['active'])) {
            // Loose == 1: the editor sends the select value as a string
            // (Alpine x-model yields "1"/"0"), so a strict === 1 would never
            // match "1" and re-activating a row would silently not stick.
            $type->active = ($inputData['active'] == 1);
        }

        if (isset($inputData['sortorder'])) {
            $type->sort_order = $inputData['sortorder'];
        }

        $type->save($db);
        return PlmMgrBase::transformEnum($type);
    }

    #[Override]
    public function delete(array $inputData): void
    {
        $pk = $inputData['id'];
        $db = PlmDB::get();

        $type = CompanyType::byPK($db, $pk);
        if ($type === null) {
            throw new Exception("Company type not found for id " . $pk);
        }

        $type->delete($db, true);
    }

}
