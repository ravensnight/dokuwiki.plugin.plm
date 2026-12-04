<?php

class PlmMgrStatus extends PlmMgrBase {


    #[Override]
    public function getData(array $params): ?array
    {
        $db = PlmDB::get();
        $key = PlmMgrBase::id($params);

        if ($key === null) {
            /** @var Status[] */
            $status = Status::fetchAll($db);
            return PlmMgrBase::transformEnumList($status);
        } else {

            /** @var Status */
            $status = Status::byPK($db, $key);
            return PlmMgrBase::transformEnum($status);
        }
    }

    #[Override]
    public function create(array $inputData): array
    {
        if (!isset($inputData['name']) || trim($inputData['name']) === '') {
            throw new Exception("Status name must not be empty");
        }

        $db = PlmDB::get();

        $name = $inputData['name'];
        $desc = $inputData['description'] ?? '';
        $active = ($inputData['active'] ?? 0) == 1;
        $sortOrder = $inputData['sortorder'] ?? 0;

        $status = Status::createNew($name, $desc, $active, $sortOrder);
        $status->save($db);

        return PlmMgrBase::transformEnum($status);
    }

    #[Override]
    public function update(array $inputData, ?array $attrNames): array
    {
        if (!isset($inputData['id'])) {
            throw new Exception("Status ID not set for update.");
        }

        $pk = $inputData['id'];
        $db = PlmDB::get();

        $status = Status::byPK($db, $pk);
        if ($status === null) {
            throw new Exception("Status not found for id " . $pk);
        }

        if (isset($inputData['name']) && $inputData['name'] !== '') {
            $status->name = $inputData['name'];
        }

        if (isset($inputData['description'])) {
            $status->description = $inputData['description'];
        }

        if (isset($inputData['active'])) {
            // Loose == 1: the editor sends the select value as a string
            // (Alpine x-model yields "1"/"0"), so a strict === 1 would never
            // match "1" and re-activating a row would silently not stick.
            $status->active = ($inputData['active'] == 1);
        }

        if (isset($inputData['sortorder'])) {
            $status->sort_order = $inputData['sortorder'];
        }

        $status->save($db);
        return PlmMgrBase::transformEnum($status);
    }

    #[Override]
    public function delete(array $inputData): void
    {
        $pk = $inputData['id'];
        $db = PlmDB::get();

        $status = Status::byPK($db, $pk);
        if ($status === null) {
            throw new Exception("Status not found for id " . $pk);
        }

        $status->delete($db, true);
    }

}
