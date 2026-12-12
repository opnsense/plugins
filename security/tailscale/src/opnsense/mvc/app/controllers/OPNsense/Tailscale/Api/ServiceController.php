<?php

/*
 * Copyright (C) 2024 Sheridan Computers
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

namespace OPNsense\Tailscale\Api;

use OPNsense\Base\ApiMutableServiceControllerBase;
use OPNsense\Core\Backend;

/**
 * Class ServiceController
 * @package OPNsense\Tailscale
 */
class ServiceController extends ApiMutableServiceControllerBase
{
    protected static $internalServiceClass = '\OPNsense\Tailscale\Settings';
    protected static $internalServiceEnabled = 'enabled';
    protected static $internalServiceTemplate = 'OPNsense/Tailscale';
    protected static $internalServiceName = 'tailscale';

    public function reconfigureAction()
    {
        // Cold Apply needs a preference edit; ordinary Start only launches the daemon.
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }
        $reply = json_decode(trim((new Backend())->configdRun('tailscale apply')), true);
        $reply = is_array($reply) ? $reply : [];
        if (($reply['status'] ?? '') === 'ok') {
            return ['status' => 'ok'];
        }
        $messages = [
            'busy' => gettext('Another Tailscale operation is in progress. Try again shortly.'),
            'configuration_changed' => gettext('Tailscale settings changed during Apply. Try again.'),
            'enable_mismatch' => gettext(
                'Tailscale enable settings disagree. Check for an rc override or try Apply again.'
            ),
            'render_failed' => gettext('Unable to generate the Tailscale service configuration. Check the system log.'),
            'stop_failed' => gettext('Unable to stop the Tailscale service. Check the system log.'),
            'start_failed' => gettext('Unable to start the Tailscale service. Check the system log.'),
            'localapi_unavailable' => gettext(
                'The Tailscale local API did not become ready. Try Apply again once the service is ready.'
            ),
            'edit_failed' => gettext(
                'Tailscale is running, but its preferences could not be applied. Check the system log.'
            ),
            'edit_timeout' => gettext(
                'Tailscale did not confirm the preference edit. Check the active settings before retrying.'
            ),
            'invalid_relay_port' => gettext('The Peer Relay port must be between 0 and 65535.'),
            'invalid_relay_mode' => gettext('The Peer Relay mode is invalid.'),
        ];
        $reason = $reply['reason'] ?? '';
        return [
            'status' => 'failed',
            'status_msg' => $messages[is_string($reason) ? $reason : ''] ??
                gettext('Unable to apply Tailscale settings. Check the system log.'),
        ];
    }
}
