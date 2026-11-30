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

use OPNsense\Base\ApiMutableModelControllerBase;
use OPNsense\Base\UserException;

class SettingsController extends ApiMutableModelControllerBase
{
    protected static $internalModelName = 'speedtest';
    protected static $internalModelClass = '\OPNsense\Speedtest\Speedtest';

    protected function setActionHook()
    {
        $provider = (string)$this->getModel()->defaultProvider;
        $enabled = $provider . 'Enabled';
        if ((string)$this->getModel()->{$enabled} !== '1') {
            throw new UserException(gettext('The default provider must be enabled.'));
        }
    }

    public function searchTargetAction()
    {
        return $this->searchBase('targets.target', null, 'provider');
    }

    public function getTargetAction($uuid = null)
    {
        return $this->getBase('target', 'targets.target', $uuid);
    }

    public function addTargetAction()
    {
        return $this->addBase('target', 'targets.target');
    }

    public function setTargetAction($uuid)
    {
        return $this->setBase('target', 'targets.target', $uuid);
    }

    public function delTargetAction($uuid)
    {
        return $this->delBase('targets.target', $uuid);
    }

    protected function setBaseHook($node)
    {
        $provider = (string)$node->provider;
        $baseUrl = trim((string)$node->baseUrl);
        $parts = parse_url($baseUrl);
        $this->assertText((string)$node->name, 160, false, gettext('Target name'));
        $this->assertText((string)$node->location, 160, true, gettext('Location'));
        if (
            !in_array($provider, ['cloudflare', 'librespeed'], true) ||
            $parts === false ||
            !in_array(strtolower($parts['scheme'] ?? ''), ['http', 'https'], true) ||
            empty($parts['host']) ||
            isset($parts['user']) ||
            isset($parts['pass']) ||
            isset($parts['query']) ||
            isset($parts['fragment']) ||
            str_contains($baseUrl, '\\')
        ) {
            throw new UserException(
                gettext('A target requires an HTTP or HTTPS base URL without credentials, query or fragment.')
            );
        }
        $fields = ['downloadPath', 'uploadPath', 'pingPath', 'ipPath'];
        foreach ($fields as $field) {
            $path = trim((string)$node->{$field});
            $this->assertText($path, 512, true, gettext('Measurement path'));
            if (
                $path !== '' &&
                (
                    str_starts_with($path, '//') ||
                    preg_match('#^[a-z][a-z0-9+.-]*:#i', ltrim($path, '/')) ||
                    preg_match('/[\x00-\x1F\x7F]/', $path)
                )
            ) {
                throw new UserException(gettext('Measurement paths must be relative to the base URL.'));
            }
        }
    }

    private function assertText(string $value, int $maximum, bool $optional, string $label): void
    {
        $value = trim($value);
        if (!$optional && $value === '') {
            throw new UserException(sprintf(gettext('%s is required.'), $label));
        }
        if (strlen($value) > $maximum || preg_match('/[\x00-\x1F\x7F]/', $value)) {
            throw new UserException(
                sprintf(gettext('%s contains invalid or oversized text.'), $label)
            );
        }
    }
}
