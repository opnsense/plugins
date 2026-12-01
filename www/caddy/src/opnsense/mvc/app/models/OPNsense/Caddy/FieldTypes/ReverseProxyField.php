<?php

/*
 * Copyright (C) 2026 Greelan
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
 * THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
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

namespace OPNsense\Caddy\FieldTypes;

use OPNsense\Base\FieldTypes\ArrayField;

class ReverseProxyField extends ArrayField
{
    /**
     * Labels from the right, as DNS orders names, each ended by "!", which sorts below any
     * character of a name. "*" becomes "." and a port gets "-": both sort after the ","
     * sortedBy() appends to a key but before a label, so "example.com" comes first, then
     * "example.com:8443", "*.example.com" and "app.example.com".
     */
    private static function nameKey(string $name): string
    {
        $key = '';
        foreach (array_reverse(explode('.', rtrim($name, '.'))) as $label) {
            $key .= ($label == '*' ? '.' : $label) . '!';
        }
        return $key;
    }

    private static function domainKey($reverse): string
    {
        $port = (string)$reverse?->FromPort;
        return self::nameKey((string)$reverse?->FromDomain) . ($port !== '' ? '-' . $port . '!' : '');
    }

    /**
     * Key of the domain an item belongs to, with its uuid to keep domains of the same name apart.
     */
    private static function parentKey($proxy, $node): string
    {
        $uuid = (string)$node->reverse;
        return self::domainKey($proxy->reverse->getChild($uuid)) . '!' . $uuid . '!';
    }

    /**
     * {@inheritdoc}
     */
    protected function actionPostLoadingEvent()
    {
        parent::actionPostLoadingEvent();
        $proxy = $this->getParentModel()->reverseproxy;
        foreach ($this->iterateItems() as $node) {
            // subdomains and handlers sort below their domain, then by subdomain and path
            $node->sort_order = match ($this->getInternalXMLTagName()) {
                'reverse' => self::domainKey($node),
                'subdomain' => self::parentKey($proxy, $node) . self::nameKey((string)$node->FromDomain),
                'handle' => self::parentKey($proxy, $node) .
                    self::nameKey((string)$proxy->subdomain->getChild((string)$node->subdomain)?->FromDomain) .
                    $node->subdomain . '!' . $node->HandlePath . '!',
            };
        }
    }
}
