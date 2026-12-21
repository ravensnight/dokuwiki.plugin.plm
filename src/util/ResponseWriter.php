<?php

class ResponseWriter extends Writer {
    
    public int $statusCode = 200;

    /**
     * Most API routes return JSON (including error halts); the Pages API
     * serves HTML fragments and sets 'text/html; charset=utf-8' explicitly.
     */
    public string $contentType = 'application/json; charset=utf-8';

    /** @var array[string => string] */
    public array $additionalHeaders = [];

    private string $buffer = '';

    public function __construct() {
    }

    /**
     * Write a string to 
     */
    public function write(string $text): void
    {
        $this->buffer .= $text;
    }

    /** Flush the whole buffer */
    public function flush() : void {
        http_response_code($this->statusCode);
        header('Content-Type: ' . $this->contentType);

        foreach ($this->additionalHeaders as $h => $v) {
            if (($h !== '') && ($v !== null)) {
                // Note: the download routes (documents/logo/icon) put the real
                // stored MIME in additionalHeaders['Content-Type']; PHP emits
                // the last Content-Type header it sees, so that value wins over
                // the $contentType default — intentionally not skipped here.
                header($h . ': ' . $v);
            }
        }

        echo $this->buffer;
    }
}
