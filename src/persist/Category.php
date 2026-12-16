<?php

class Category extends DbObject
{

    public string $name;
    public ?string $description = null;
    public int $sort_order = 0;
    public bool $active = true;
    public bool $isComposite = true;
    // RoHS/REACH relevance flags (update0007.sql): does the regulation
    // apply to parts of this category? Drives the BOM aggregation —
    // parts of a category with required = 0 are excluded from the
    // calculation for that regulation.
    public bool $rohsRequired = true;
    public bool $reachRequired = true;

    public function assign(array $fields)
    {
        $this->name = $fields['name'];
        $this->description = $fields['description'];
        $this->sort_order = $fields['sort_order'];
        $this->active = ($fields['active'] > 0);
        $this->isComposite = ($fields['isComposite'] > 0);
        $this->rohsRequired = ($fields['rohs_required'] ?? 1) > 0;
        $this->reachRequired = ($fields['reach_required'] ?? 1) > 0;
    }

    public static function createNew(string $name, ?string $description = null, bool $active = false, int $sort_oder = 0, bool $isComposite = false, bool $rohsRequired = true, bool $reachRequired = true): self
    {
        return new static([
            'name' => $name,
            'sort_order' => $sort_oder,
            'active' => ($active == true ? 1 : 0),
            'description' => $description,
            'isComposite' => ($isComposite == true ? 1 : 0),
            'rohs_required' => ($rohsRequired ? 1 : 0),
            'reach_required' => ($reachRequired ? 1 : 0)
        ]);
    }

    #[Override]
    public static function byPK(PlmDB $db, int $pk): ?static
    {
        $q = 'SELECT * FROM plm_categories WHERE id = :pk;';

        $result = $db->querySingle($q, ['pk' => $pk]);
        if ($result) {
            return new static($result);
        }

        return null;
    }

    public static function fetchName(PlmDB $db, int $pk): string
    {
        $obj = static::byPK($db, $pk);
        return $obj ? $obj->name : 'N/A';
    }

    public static function byName(PlmDB $db, string $name): ?self
    {
        $q = 'SELECT * FROM plm_categories WHERE name = :name;';

        $result = $db->querySingle($q, ['name' => $name]);
        if ($result) {
            return new static($result);
        }

        return null;
    }

    /**
     * @return static[]
     */
    public static function fetchAll(PlmDB $db): array
    {
        $q = 'SELECT * FROM plm_categories;';

        $result = $db->fetchAll($q);
        $res = [];

        foreach ($result as $row) {
            $res[] = new static($row);
        }

        return $res;
    }

    #[Override]
    public function save(PlmDB $db)
    {
        if ($this->pk) {
            // Update
            $q = 'UPDATE plm_categories SET name=:name, description=:description, sort_order=:sort_order, active=:active, isComposite=:isComposite, rohs_required=:rohs_required, reach_required=:reach_required WHERE id=:pk;';
            $db->querySingle($q, [
                'pk' => $this->pk,
                'name' => $this->name,
                'description' => $this->description,
                'sort_order' => $this->sort_order,
                'active' => $this->active ? 1 : 0,
                'isComposite' => $this->isComposite ? 1 : 0,
                'rohs_required' => $this->rohsRequired ? 1 : 0,
                'reach_required' => $this->reachRequired ? 1 : 0
            ]);
        } else {
            // Insert
            $q = 'INSERT INTO plm_categories (name, description, sort_order, active, isComposite, rohs_required, reach_required) VALUES (:name, :description, :sort_order, :active, :isComposite, :rohs_required, :reach_required);';
            $db->querySingle($q, [
                'name' => $this->name,
                'description' => $this->description,
                'sort_order' => $this->sort_order,
                'active' => $this->active ? 1 : 0,
                'isComposite' => $this->isComposite ? 1 : 0,
                'rohs_required' => $this->rohsRequired ? 1 : 0,
                'reach_required' => $this->reachRequired ? 1 : 0
            ]);
            $this->pk = $db->lastInsertedId('plm_categories');
        }
        return $this;
    }

    #[Override]
    public function delete(PlmDB $db, bool $aprove)
    {
        if ($this->pk) {
            $q = 'DELETE FROM plm_categories WHERE id = :pk;';
            $db->querySingle($q, ['pk' => $this->pk]);
        }
        return $this;
    }
}
