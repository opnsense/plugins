<?php

/*
 * Copyright (C) 2026 Bill Mcilhargey
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES,
 * INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 * AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 * AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 * OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 * SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.
 */

namespace OPNsense\Speedtest\Api;

use OPNsense\Base\ApiControllerBase;
use OPNsense\Core\Backend;

class ServiceController extends ApiControllerBase
{
    public function providersAction()
    {
        return $this->backendJson('speedtest providers');
    }

    public function targetsAction($provider)
    {
        if (!$this->validToken($provider)) {
            return ['error' => gettext('Invalid provider')];
        }
        return $this->backendJson('speedtest targets', [strtolower($provider)]);
    }

    public function refreshAction($provider)
    {
        if (!$this->requirePost()) {
            return ['error' => gettext('A POST request is required')];
        }
        if (!$this->validToken($provider)) {
            return ['error' => gettext('Invalid provider')];
        }
        return $this->backendJson('speedtest refresh', [strtolower($provider)], 30);
    }

    public function runAction()
    {
        if (!$this->requirePost()) {
            return ['error' => gettext('A POST request is required')];
        }
        $provider = strtolower(trim((string)$this->request->getPost('provider', 'string', 'auto')));
        $target = trim((string)$this->request->getPost('target', 'string', 'auto'));
        if (
            !in_array($provider, ['auto', 'cloudflare', 'librespeed'], true) ||
            preg_match('/^[A-Za-z0-9_.:-]{1,160}$/', $target) !== 1
        ) {
            return ['error' => gettext('Invalid provider or target')];
        }
        $payload = base64_encode(json_encode(['provider' => $provider, 'target' => $target]));
        // Maximum configured catalog/probe/transfer/client-info work is 480s.
        return $this->backendJson('speedtest run', [$payload], 540);
    }

    public function progressAction()
    {
        return $this->backendJson('speedtest progress', [], 10);
    }

    public function resultsAction($limit = 1000)
    {
        $limit = (int)$limit;
        if ($limit < 1 || $limit > 10000) {
            return ['error' => gettext('Result limit must be between 1 and 10000')];
        }
        return $this->backendJson('speedtest results', [$limit]);
    }

    public function recentAction()
    {
        return $this->backendJson('speedtest recent');
    }

    public function statisticsAction()
    {
        return $this->backendJson('speedtest statistics');
    }

    public function clearAction()
    {
        if (!$this->requirePost()) {
            return ['error' => gettext('A POST request is required')];
        }
        return $this->backendJson('speedtest clear');
    }

    public function csvAction()
    {
        $payload = $this->backendJson('speedtest csv');
        if (isset($payload['error'])) {
            return $payload;
        }
        $content = base64_decode((string)($payload['payload'] ?? ''), true);
        if ($content === false) {
            $this->response->setStatusCode(502, 'Bad Gateway');
            return ['error' => gettext('Speedtest backend returned an invalid CSV payload')];
        }
        $this->response->setRawHeader('Content-Type: text/csv; charset=utf-8');
        $this->response->setRawHeader(
            'Content-Disposition: attachment; filename="speedtest-results.csv"'
        );
        return $content;
    }

    private function backendJson(string $action, array $parameters = [], int $timeout = 30)
    {
        $backend = new Backend();
        $output = empty($parameters)
            ? $backend->configdRun($action, false, $timeout)
            : $backend->configdpRun($action, $parameters, false, $timeout);
        $payload = json_decode(trim((string)$output), true);
        if (json_last_error() !== JSON_ERROR_NONE || !is_array($payload)) {
            $this->response->setStatusCode(502, 'Bad Gateway');
            return ['error' => gettext('Speedtest backend returned an invalid response')];
        }
        return $payload;
    }

    private function requirePost(): bool
    {
        if ($this->request->isPost()) {
            return true;
        }
        $this->response->setStatusCode(405, 'Method Not Allowed');
        $this->response->setHeader('Allow', 'POST');
        return false;
    }

    private function validToken(string $value): bool
    {
        return preg_match('/^[a-z][a-z0-9_-]{0,31}$/i', $value) === 1;
    }
}
