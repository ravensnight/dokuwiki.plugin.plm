<?php

/**
 * Routes for the per-category icon:
 *   GET    categoryicon/<categoryId>                 -> icon metadata, or null (reader)
 *   POST   categoryicon/<categoryId>                 -> upload / replace (author)
 *   DELETE categoryicon/<categoryId>                 -> delete (author)
 *   GET    categoryicon/<categoryId>/download        -> inline image bytes (reader)
 */
class CategoryIconApi extends AbstractApi {

    #[Override]
    protected function handleRead(array $nodePath, array $params): void
    {
        $this->requireRole('reader');

        // categoryicon/<categoryId>/download
        if (count($nodePath) === 2 && $nodePath[1] === 'download') {
            $categoryId = $this->positiveInt($nodePath[0], 'categoryId');

            $result = PlmMgrService::get()->downloadCategoryIcon($categoryId);

            // The Content-Type is set per-response from the stored MIME;
            // default to image/png so a missing header cannot fall back to
            // the writer's generic type.
            $this->out->contentType = 'image/png';
            foreach ($result['headers'] as $h => $v) {
                $this->out->additionalHeaders[$h] = $v;
            }
            $this->out->write($result['body']);
            return;
        }

        // categoryicon/<categoryId>
        if (count($nodePath) === 1) {
            $categoryId = $this->positiveInt($nodePath[0], 'categoryId');
            $data = PlmMgrService::get()->getData('categoryicon', ['categoryId' => $categoryId]);
            $this->out->write(json_encode($data));
            return;
        }

        $this->terminate(404, 'Invalid category icon API path: ' . implode('/', $nodePath));
    }

    #[Override]
    protected function handleCreate(array $nodePath, array $params): void
    {
        $this->requireRole('author');

        if (count($nodePath) !== 1) {
            $this->terminate(404, 'Invalid category icon API path: ' . implode('/', $nodePath));
            return;
        }

        $categoryId = $this->positiveInt($nodePath[0], 'categoryId');

        // The file arrives as multipart (field "file"); this path does NOT
        // read php://input JSON.
        $data = PlmMgrService::get()->create('categoryicon', ['categoryId' => $categoryId]);
        $this->out->write(json_encode($data));
    }

    #[Override]
    protected function handleUpdate(array $nodePath, array $params): void
    {
        // Icons are replaced, never edited in place.
        $this->methodNotAllowed('put');
    }

    #[Override]
    protected function handleDelete(array $nodePath, array $params): void
    {
        $this->requireRole('author');

        if (count($nodePath) !== 1) {
            $this->terminate(404, 'Invalid category icon API path: ' . implode('/', $nodePath));
            return;
        }

        $categoryId = $this->positiveInt($nodePath[0], 'categoryId');

        PlmMgrService::get()->delete('categoryicon', ['categoryId' => $categoryId]);
        $this->out->write(json_encode(null));
    }

    /**
     * Validate and cast a node path element to a positive int.
     */
    private function positiveInt(?string $value, string $label): int
    {
        if ($value === null || !ctype_digit($value) || (int) $value <= 0) {
            $this->terminate(400, "Invalid $label.");
        }
        return (int) $value;
    }
}
