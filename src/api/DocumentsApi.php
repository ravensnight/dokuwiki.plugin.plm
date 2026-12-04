<?php

class DocumentsApi extends AbstractApi {

    /**
     * Routes:
     *   GET    documents/<revisionId>                 -> list (reader)
     *   POST   documents/<revisionId>                 -> upload (author)
     *   PUT    documents/<revisionId>/<docId>         -> update name/category (author)
     *   DELETE documents/<revisionId>/<docId>         -> delete (author)
     *   GET    documents/<revisionId>/<docId>/download-> download (reader)
     */
    #[Override]
    protected function handleRead(array $nodePath, array $params): void
    {
        $this->requireRole('reader');

        // download/<revisionId>/<docId>/download
        if (count($nodePath) === 3 && $nodePath[2] === 'download') {
            $revisionId = $this->positiveInt($nodePath[0], 'revisionId');
            $docId = $this->positiveInt($nodePath[1], 'docId');

            $result = PlmMgrService::get()->downloadDocument($docId);

            $this->out->contentType = 'application/octet-stream';
            foreach ($result['headers'] as $h => $v) {
                $this->out->additionalHeaders[$h] = $v;
            }
            $this->out->write($result['body']);
            return;
        }

        // list/<revisionId>
        if (count($nodePath) === 1) {
            $revisionId = $this->positiveInt($nodePath[0], 'revisionId');
            $data = PlmMgrService::get()->getData('documents', ['revisionId' => $revisionId]);
            $this->out->write(json_encode($data));
            return;
        }

        $this->terminate(404, 'Invalid documents API path: ' . implode('/', $nodePath));
    }

    #[Override]
    protected function handleCreate(array $nodePath, array $params): void
    {
        $this->requireRole('author');

        if (count($nodePath) !== 1) {
            $this->terminate(404, 'Invalid documents API path: ' . implode('/', $nodePath));
            return;
        }

        $revisionId = $this->positiveInt($nodePath[0], 'revisionId');

        // This path does NOT read php://input (JSON); the file arrives as multipart.
        $data = PlmMgrService::get()->create('documents', ['revisionId' => $revisionId]);
        $this->out->write(json_encode($data));
    }

    #[Override]
    protected function handleUpdate(array $nodePath, array $params): void
    {
        $this->requireRole('author');

        // put/<revisionId>/<docId>
        if (count($nodePath) !== 2) {
            $this->terminate(404, 'Invalid documents API path: ' . implode('/', $nodePath));
            return;
        }

        $revisionId = $this->positiveInt($nodePath[0], 'revisionId');
        $docId = $this->positiveInt($nodePath[1], 'docId');

        // JSON payload (e.g. { "fileName": ..., "categoryId": ... }).
        $json = file_get_contents('php://input');
        $inputData = json_decode($json, true);
        if (!is_array($inputData)) {
            $this->terminate(400, 'Invalid data sent.');
            return;
        }

        $inputData['id'] = $docId;
        $data = PlmMgrService::get()->update('documents', $inputData, null);
        $this->out->write(json_encode($data));
    }

    #[Override]
    protected function handleDelete(array $nodePath, array $params): void
    {
        $this->requireRole('author');

        // delete/<revisionId>/<docId>
        if (count($nodePath) !== 2) {
            $this->terminate(404, 'Invalid documents API path: ' . implode('/', $nodePath));
            return;
        }

        $revisionId = $this->positiveInt($nodePath[0], 'revisionId');
        $docId = $this->positiveInt($nodePath[1], 'docId');

        PlmMgrService::get()->delete('documents', ['id' => $docId]);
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
