<?php

/**
 *    Copyright (C) 2023-2026 Cedrik Pischem
 *
 *    All rights reserved.
 *
 *    Redistribution and use in source and binary forms, with or without
 *    modification, are permitted provided that the following conditions are met:
 *
 *    1. Redistributions of source code must retain the above copyright notice,
 *       this list of conditions and the following disclaimer.
 *
 *    2. Redistributions in binary form must reproduce the above copyright
 *       notice, this list of conditions and the following disclaimer in the
 *       documentation and/or other materials provided with the distribution.
 *
 *    THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 *    INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 *    AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 *    AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 *    OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 *    SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 *    INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 *    CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 *    ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 *    POSSIBILITY OF SUCH DAMAGE.
 *
 */

namespace OPNsense\Caddy;

use OPNsense\Base\BaseModel;
use OPNsense\Base\Messages\Message;
use OPNsense\Core\Config;

class Caddy extends BaseModel
{
    // Check domain-port combinations
    private function checkForUniquePortCombos($messages)
    {
        $combos = [];
        foreach ($this->reverseproxy->reverse->iterateItems() as $item) {
            $key = $item->__reference;
            $fromDomain = $item->FromDomain->getValue();
            $fromPort = $item->FromPort->getValue();

            if ($fromPort === '') {
                $defaultPorts = ['80', '443'];
            } else {
                $defaultPorts = [$fromPort];
            }

            foreach ($defaultPorts as $port) {
                $comboKey = $fromDomain . ':' . $port;

                if (isset($combos[$comboKey])) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'Duplicate entry: The combination of %s and port %s is already used. ' .
                                'Each combination of domain and port must be unique.'
                            ),
                            $fromDomain,
                            $port
                        ),
                        $key . ".FromDomain"
                    ));
                } else {
                    $combos[$comboKey] = true;
                }
            }
        }
    }

    // Prevent the usage of conflicting options when TLS is deactivated for a Domain
    private function checkDisableTlsConflicts($messages)
    {
        foreach ($this->reverseproxy->reverse->iterateItems() as $item) {
            if ($item->isFieldChanged()) {
                if ($item->DisableTls->isEqual('1')) {
                    $conflictChecks = [
                        'DnsChallenge' => $item->DnsChallenge->isEqual('1'),
                        'AcmePassthrough' => !$item->AcmePassthrough->isEmpty(),
                        'CustomCertificate' => !$item->CustomCertificate->isEmpty()
                    ];

                    $conflictFields = array_keys(array_filter($conflictChecks));

                    if (!empty($conflictFields)) {
                        $messages->appendMessage(new Message(
                            gettext(
                                'TLS cannot be disabled if one of the following options are used: ' .
                                '"DNS-01 Challenge", "HTTP-01 Challenge Redirection" and "Custom Certificate"'
                            ),
                            $item->__reference . ".DisableTls"
                        ));
                    }
                }
            }
        }
    }

    /**
     * Check that when Superuser is disabled, all ports are 1024 and above.
     * In General settings where this triggers, a validation dialog will show the hidden validation of the domain ports.
     * The default HTTP and HTTPS ports are not allowed to be empty, since then they are 80 and 443.
     * Domain ports are allowed to be empty, since then they have the same value as the HTTP and HTTPS default ports.
     * Any value that is below 1024 will trigger the validation.
     */
    private function checkSuperuserPorts($messages)
    {
        if ($this->general->DisableSuperuser->isEqual('1')) {
            $httpPort = !$this->general->HttpPort->isEmpty() ? $this->general->HttpPort->asInt() : 80;
            $httpsPort = !$this->general->HttpsPort->isEmpty() ? $this->general->HttpsPort->asInt() : 443;

            // Check default HTTP port
            if ($httpPort < 1024) {
                $messages->appendMessage(new Message(
                    gettext(
                        'www user is active, HTTP port must not be empty and must be 1024 or above.'
                    ),
                    "general.HttpPort"
                ));
            }

            // Check default HTTPS port
            if ($httpsPort < 1024) {
                $messages->appendMessage(new Message(
                    gettext(
                        'www user is active, HTTPS port must not be empty and must be 1024 or above.'
                    ),
                    "general.HttpsPort"
                ));
            }

            // Check ports under domain configurations
            foreach ($this->reverseproxy->reverse->iterateItems() as $item) {
                $fromPort = !$item->FromPort->isEmpty() ? $item->FromPort->asInt() : null;

                if ($fromPort !== null && $fromPort < 1024) {
                    $messages->appendMessage(new Message(
                        gettext(
                            'www user is active, port must be empty or must be 1024 or above.'
                        ),
                        $item->__reference . ".FromPort"
                    ));
                    $messages->appendMessage(new Message(
                        gettext(
                            'Ports in "Reverse Proxy - Domains" must be empty or must be 1024 or above.'
                        ),
                        "general.DisableSuperuser"
                    ));
                }
            }

            foreach ($this->reverseproxy->layer4->iterateItems() as $item) {
                $fromPort = !$item->FromPort->isEmpty() ? $item->FromPort->asInt() : null;

                if ($fromPort !== null && $fromPort < 1024) {
                    $messages->appendMessage(new Message(
                        gettext(
                            'www user is active, port must be empty or must be 1024 or above.'
                        ),
                        $item->__reference . ".FromPort"
                    ));
                    $messages->appendMessage(new Message(
                        gettext(
                            'Ports in "Reverse Proxy - Layer4 Routes" must be empty or must be 1024 or above.'
                        ),
                        "general.DisableSuperuser"
                    ));
                }
            }
        }
    }

    private function checkLayer4Matchers($messages)
    {
        foreach ($this->reverseproxy->layer4->iterateItems() as $layer4) {
            if ($layer4->isFieldChanged()) {
                $key = $layer4->__reference;
                if (
                    in_array($layer4->Matchers->getValue(), ['httphost', 'tlssni', 'quicsni']) &&
                    $layer4->FromDomain->isEmpty()
                ) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'When "%s" matcher is selected, domain is required.'
                            ),
                            $layer4->Matchers->getValue()
                        ),
                        $key . ".FromDomain"
                    ));
                } elseif (
                        !in_array($layer4->Matchers->getValue(), ['httphost', 'tlssni', 'quicsni']) &&
                        (
                            !$layer4->FromDomain->isEmpty() &&
                            !$layer4->FromDomain->isEqual('*')
                        )
                ) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'When "%s" matcher is selected, domain must be empty or *.'
                            ),
                            $layer4->Matchers->getValue()
                        ),
                        $key . ".FromDomain"
                    ));
                }

                if (!in_array($layer4->Matchers->getValue(), ['tlssni', 'quicsni']) && !$layer4->TerminateTls->isEmpty()) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'When "%s" matcher is selected, TLS can not be terminated.'
                            ),
                            $layer4->Matchers->getValue()
                        ),
                        $key . ".TerminateTls"
                    ));
                }

                if ($layer4->TerminateTls->isEmpty() && !$layer4->OriginateTls->isEmpty()) {
                    $messages->appendMessage(new Message(
                        gettext(
                            'This field cannot be selected without terminating TLS.'
                        ),
                        $key . ".OriginateTls"
                    ));
                }

                if (!$layer4->Matchers->isEqual('openvpn') && !$layer4->FromOpenvpnModes->isEmpty()) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'When "%s" matcher is selected, field must be empty.'
                            ),
                            $layer4->Matchers->getValue()
                        ),
                        $key . ".FromOpenvpnModes"
                    ));
                }

                if (!$layer4->Matchers->isEqual('openvpn') && !$layer4->FromOpenvpnStaticKey->isEmpty()) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'When "%s" matcher is selected, field must be empty.'
                            ),
                            $layer4->Matchers->getValue()
                        ),
                        $key . ".FromOpenvpnStaticKey"
                    ));
                }

                if ($layer4->Type->isEqual('global') && $layer4->FromPort->isEmpty()) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'When routing type is "%s", port is required.'
                            ),
                            $layer4->Type->getValue()
                        ),
                        $key . ".FromPort"
                    ));
                } elseif (!$layer4->Type->isEqual('global') && !$layer4->FromPort->isEmpty()) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'When routing type is "%s", port must be empty.'
                            ),
                            $layer4->Type->getValue()
                        ),
                        $key . ".FromPort"
                    ));
                }

                if (
                    ($layer4->Type->isEqual('listener_wrappers') && !$layer4->Protocol->isEqual('tcp')) ||
                    ($layer4->Type->isEqual('packet_conn_wrappers') && !$layer4->Protocol->isEqual('udp'))
                ) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'When routing type is "%s", protocol must be %s.'
                            ),
                            $layer4->Type->getValue(),
                            $layer4->Type->isEqual('packet_conn_wrappers') ? 'UDP' : 'TCP'
                        ),
                        $key . ".Protocol"
                    ));
                }

                $udpMatchers = ['dns', 'openvpn', 'proxy_protocol', 'quicsni', 'wireguard'];
                if (
                    $layer4->Type->isEqual('packet_conn_wrappers') &&
                    !in_array($layer4->Matchers->getValue(), $udpMatchers)
                ) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext('Packet connection wrappers require a UDP matcher: %s.'),
                            implode(', ', $udpMatchers)
                        ),
                        $key . ".Matchers"
                    ));
                }

                $wrapperExcludedMatchers = ['any', 'tls', 'http', 'quic'];
                if (
                    !$layer4->Type->isEqual('global') &&
                    in_array($layer4->Matchers->getValue(), $wrapperExcludedMatchers)
                ) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext(
                                'When routing type is "%s", matchers %s cannot be chosen.'
                            ),
                            $layer4->Type->getValue(),
                            implode(', ', $wrapperExcludedMatchers)
                        ),
                        $key . ".Matchers"
                    ));
                }
            }
        }
    }

    private function checkHeaders($messages)
    {
        foreach ($this->reverseproxy->header->iterateItems() as $header) {
            if ($header->isFieldChanged()) {
                $key = $header->__reference;
                if (!$header->HeaderUpDown->isEqual($header->HeaderUpDown->getInitialValue())) {
                    $messages->appendMessage(new Message(
                        gettext('The directive of an existing header cannot be changed.'),
                        $key . ".HeaderUpDown"
                    ));
                }
                if ($header->HeaderDefer->isEqual('1') && !$header->HeaderUpDown->isEqual('header')) {
                    $messages->appendMessage(new Message(
                        gettext('Defer is only supported for client response headers.'),
                        $key . ".HeaderDefer"
                    ));
                }
                if (str_starts_with($header->HeaderType->getValue(), '-')) {
                    if ($header->HeaderDefer->isEqual('1')) {
                        $messages->appendMessage(new Message(
                            gettext('Defer cannot be enabled when deleting a header.'),
                            $key . ".HeaderDefer"
                        ));
                    }
                    foreach (['HeaderValue', 'HeaderReplace'] as $field) {
                        if (!$header->$field->isEmpty()) {
                            $messages->appendMessage(new Message(
                                gettext('Header value and replacement must be empty when deleting a header.'),
                                $key . "." . $field
                            ));
                        }
                    }
                }
            }
        }
    }

    private function checkBasicAuth($messages)
    {
        foreach ($this->reverseproxy->basicauth->iterateItems() as $user) {
            if ($user->isFieldChanged()) {
                $key = $user->__reference;
                $initialPassword = $user->basicauthpass->getInitialValue();
                if (
                    $user->basicauthpass->isEqual($initialPassword) &&
                    !$user->hash_algorithm->isEqual(password_get_info($initialPassword)['algoName'])
                ) {
                    $messages->appendMessage(new Message(
                        gettext('Enter a password when changing the hash algorithm.'),
                        $key . ".basicauthpass"
                    ));
                }
            }
        }
    }

    // Perform the actual validation
    public function performValidation($validateFullModel = false)
    {
        $messages = parent::performValidation($validateFullModel);

        $this->checkForUniquePortCombos($messages);
        $this->checkDisableTlsConflicts($messages);
        $this->checkSuperuserPorts($messages);
        $this->checkLayer4Matchers($messages);
        $this->checkHeaders($messages);
        $this->checkBasicAuth($messages);

        return $messages;
    }
}
