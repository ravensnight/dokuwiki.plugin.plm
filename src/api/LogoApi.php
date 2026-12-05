<?php

/**
 * Routes for the per-revision logo:
 *   GET    logo/<revisionId>                 -> logo metadata, or null (reader)
 *   POST   logo/<revisionId>                 -> upload / replace (author)
 *   DELETE logo/<revisionId>                 -> delete (author)
 *   GET    logo/<revisionId>/download        -> inline image bytes (reader)
 */
class LogoApi extends AbstractApi {

    #[Override]
    protected function handleRead(array $nodePath, array $params): void
    {
        $this->requireRole('reader');

        // logo/<revisionId>/download
        if (count($nodePath) === 2 && $nodePath[1] === 'download') {
            $revisionId = $this->positiveInt($nodePath[0], 'revisionId');

            $result = PlmMgrService::get()->downloadLogo($revisionId);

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

        // logo/<revisionId>
        if (count($nodePath) === 1) {
            $revisionId = $this->positiveInt($nodePath[0], 'revisionId');
            $data = PlmMgrService::get()->getData('revisionlogo', ['revisionId' => $revisionId]);
            $this->out->write(json_encode($data));
            return;
        }

        $this->terminate(404, 'Invalid logo API path: ' . implode('/', $nodePath));
    }

    #[Override]
    protected function handleCreate(array $nodePath, array $params): void
    {
        $this->requireRole('author');

        if (count($nodePath) !== 1) {
            $this->terminate(404, 'Invalid logo API path: ' . implode('/', $nodePath));
            return;
        }

        $revisionId = $this->positiveInt($nodePath[0], 'revisionId');

        // The file arrives as multipart (field "file"); this path does NOT
        // read php://input JSON.
        $data = PlmMgrService::get()->create('revisionlogo', ['revisionId' => $revisionId]);
        $this->out->write(json_encode($data));
    }

    #[Override]
    protected function handleUpdate(array $nodePath, array $params): void
    {
        // Logos are replaced, never edited in place.
        $this->methodNotAllowed('put');
    }

    #[Override]
    protected function handleDelete(array $nodePath, array $params): void
    {
        $this->requireRole('author');

        if (count($nodePath) !== 1) {
            $this->terminate(404, 'Invalid logo API path: ' . implode('/', $nodePath));
            return;
        }

        $revisionId = $this->positiveInt($nodePath[0], 'revisionId');

        PlmMgrService::get()->delete('revisionlogo', ['revisionId' => $revisionId]);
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
