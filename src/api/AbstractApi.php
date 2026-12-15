<?php

abstract class AbstractApi
{

    protected readonly ResponseWriter $out;

    public function __construct(ResponseWriter $out) {
        $this->out = $out;
    }

    public static function halt(ResponseWriter $out, int $status, string $message, ?array $trace = null) : never {
        $out->statusCode = $status;

        $res = [
            "status" => $status,
            "message" => $message,
            "trace" => $trace
        ];

        $out->write(json_encode($res));
        $out->flush();

        exit;
    }

    public function terminate(int $status, string $message, ?array $trace = null): never
    {
        AbstractApi::halt($this->out, $status, $message, $trace);
    }

    protected function requireAuthentication(): void {
        global $INPUT;
        $user = $INPUT->server->str('REMOTE_USER');
        if ($user === '') {
            $this->terminate(401, 'Authentication required');
        }
    }

    protected function currentUser(): string
    {
        global $INPUT;
        return $INPUT->server->str('REMOTE_USER');
    }

    /**
     * Require a PLM role for the current request.
     *
     * Roles are mapped to internal PLM permissions (PlmAuth):
     *   reader -> plm_read
     *   author -> plm_write
     *
     * The group-to-permission assignment itself is maintained exclusively
     * in PlmAuth::GROUP_PERMISSIONS (plm_reader / plm_author).
     */
    protected function requireRole(string $role): void
    {
        $roles = [
            'reader' => PlmAuth::PERM_READ,   // read-only access
            'author' => PlmAuth::PERM_WRITE   // read + write + delete
        ];

        if (!isset($roles[$role])) {
            $this->terminate(500, 'Invalid API role' );
        }

        $this->requireAuthentication();

        if (!PlmAuth::has($roles[$role])) {
            $this->terminate(403, 'Forbidden' );
        }
    }

    protected function notFound(): never {
        $this->terminate(404, 'Not found' );
    }

    protected function methodNotAllowed(string $method): never {
        $this->terminate(405, 'Method ' . $method . ' not allowed!' );
    }

    /**
     * Request handler
     */
    public static function handleRequest(array $path, array $params): void
    {
        /** @var ResponseWriter $w */
        $w = new ResponseWriter();

        $api = null;
        $apiName = $path[0];

        $nodePath = array_slice($path, 1); // cut the api name
        
        switch ($apiName) {

            case 'pages':
                $api = new PagesApi($w);
                break;

            case 'documents':
                $api = new DocumentsApi($w);
                break;

            case 'logo':
                $api = new LogoApi($w);
                break;

            case 'categoryicon':
                $api = new CategoryIconApi($w);
                break;

            case 'content':
                $api = new ContentApi($w);
                break;

            default:
                AbstractApi::halt($w, 404, 'PLM API not found: ' . $apiName);
                return;
        }

        // Get method and call api.
        $method = strtolower($_SERVER['REQUEST_METHOD'] ?? 'get');
        if ($api !== null) {
            $api->handle($method, $nodePath, $params);
        }

        $w->statusCode = 200;
        $w->flush();
        return;
    }

    /**
     * Handle the api call.
     * @param string $method
     * @param string[] $nodePath
     */
    protected final function handle(string $method, array $nodePath, array $params) {
        
        try {

            // CSRF protection for all state-changing requests (session clients).
            // Authentication comes first: unauthenticated requests get 401,
            // not a CSRF error (and no session token is created for them).
            if (in_array($method, ['post', 'put', 'delete'], true)) {
                $this->requireAuthentication();
                PlmCsrf::verify($this->out);
            }

            switch ($method) {
                case 'get' :
                    $this->handleRead($nodePath, $params);
                    break;

                case 'post':
                    $this->handleCreate($nodePath, $params);
                    break;

                case 'put':
                    $this->handleUpdate($nodePath, $params);
                    break;

                case 'delete':
                    $this->handleDelete($nodePath, $params);
                    break;

                default:
                    $this->methodNotAllowed($method);
            }

        } catch (Exception $e) {
            // The trace is logged, never returned in the HTTP response.
            error_log('PLM API exception: ' . $e->getTraceAsString());
            $this->terminate(400, $e->getMessage());
        }

    }

    /**
     * Handle some get request.
     */
    protected function handleRead(array $nodePath, array $params) : void {
        $this->terminate(400, 'Function not supported.');
    }

    /**
     * Handle some create request.
     */
    protected function handleCreate(array $nodePath, array $params): void {
        $this->terminate(400, 'Function not supported.');
    }

    /**
     * Handle some update request.
     */
    protected function handleUpdate(array $nodePath, array $params): void {
        $this->terminate(400, 'Function not supported.');
    }

    /**
     * Handle some delete request.
     */
    protected function handleDelete(array $nodePath, array $params): void {
        $this->terminate(400, 'Function not supported.');
    }
}
