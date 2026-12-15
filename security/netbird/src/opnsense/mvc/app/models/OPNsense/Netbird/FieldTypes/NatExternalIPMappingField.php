<?php

/*
 * Copyright (C) 2026 Kithara Software GmbH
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

namespace OPNsense\Netbird\FieldTypes;

use OPNsense\Base\FieldTypes\BaseSetField;
use OPNsense\Base\Validators\CallbackValidator;

class NatExternalIPMappingField extends BaseSetField
{
    protected $internalAsList = true;

    protected function defaultValidationMessage()
    {
        return gettext('"%s" must be an IPv4 address, an external/local IPv4 pair, or an external IPv4/interface pair.');
    }

    public function getValidators()
    {
        $validators = parent::getValidators();
        if ($this->isSet()) {
            $validators[] = new CallbackValidator(['callback' => function ($data) {
                foreach ($this->iterateInput($data) as $mapping) {
                    [$external, $local] = array_pad(explode('/', $mapping, 2), 2, null);
                    if (
                        !filter_var($external, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4)
                        || (
                            $local !== null
                            && !filter_var($local, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4)
                            && !preg_match('/\A[a-zA-Z][a-zA-Z0-9_.-]*\z/', $local)
                        )
                    ) {
                        return [$this->getValidationMessage($mapping)];
                    }
                }
                return [];
            }]);
        }
        return $validators;
    }
}
