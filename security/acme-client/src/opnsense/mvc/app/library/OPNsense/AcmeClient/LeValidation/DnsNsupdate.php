<?php

/*
 * Copyright (C) 2020-2026 Frank Wall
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

namespace OPNsense\AcmeClient\LeValidation;

use OPNsense\AcmeClient\LeUtils;
use OPNsense\AcmeClient\LeValidationInterface;
use OPNsense\Core\Config;

/**
 * BIND nsupdate
 * @package OPNsense\AcmeClient
 */
class DnsNsupdate extends Base implements LeValidationInterface
{
    public function prepare()
    {
        $configdir = (string)sprintf(self::ACME_CONFIG_DIR, $this->cert_id);
        $secret_key_filename = "{$configdir}secret.key";
        $zone = (string)$this->config->dns_nsupdate_zone;

        if ((string)$this->config->dns_nsupdate_keytype == 'legacy') {
            $secret_key_data = (string)$this->config->dns_nsupdate_key . "\n";
            file_put_contents($secret_key_filename, $secret_key_data);
        } else {
            $key_name = (string)$this->config->dns_nsupdate_keyname;
            $key_algo = (string)$this->config->dns_nsupdate_keyalgo;
            $key_secret = (string)$this->config->dns_nsupdate_keysecret;

            if (!empty($key_name) && !empty($key_algo) && !empty($key_secret)) {
                // Write the TSIG key as named.conf key statement for "nsupdate -k".
                $secret_key_data = "key \"{$key_name}\" {\n"
                  . "\talgorithm {$key_algo};\n"
                  . "\tsecret \"{$key_secret}\";\n"
                  . "};\n";
                file_put_contents($secret_key_filename, $secret_key_data);
                chmod($secret_key_filename, 0600);
            } else {
                // nsupdate sends unsigned updates without a key file.
                $secret_key_filename = '';
                if (!empty($key_name) || !empty($key_secret)) {
                    LeUtils::log_error(
                        'TSIG key for nsupdate is incomplete, key name, algorithm and secret are required'
                    );
                }
            }

            // Remove a trailing dot from the zone, acme.sh appends one.
            $zone = rtrim($zone, '.');
        }

        // Add env variables
        $this->acme_env['NSUPDATE_KEY'] = $secret_key_filename;
        $this->acme_env['NSUPDATE_SERVER'] = (string)$this->config->dns_nsupdate_server;
        $this->acme_env['NSUPDATE_ZONE'] = $zone;
    }
}
