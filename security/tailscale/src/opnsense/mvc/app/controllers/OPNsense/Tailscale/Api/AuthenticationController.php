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

use OPNsense\Base\ApiMutableModelControllerBase;
use OPNsense\Core\Backend;

class AuthenticationController extends ApiMutableModelControllerBase
{
    protected static $internalModelName = 'authentication';
    protected static $internalModelClass = '\OPNsense\Tailscale\Authentication';

    private function authenticationResult($action)
    {
        $reply = json_decode(trim((new Backend())->configdRun('tailscale ' . $action)), true);
        $messages = [
            'running' => gettext('Tailscale is connected. Use Settings Apply to apply the saved preferences.'),
            'needs_approval' => gettext('Approve this device in the tailnet admin console, then check its login status.'),
            'needs_browser' => gettext('Open the login URL to complete enrollment.'),
            'pending' => gettext('Login has not completed. Check the login status again shortly.'),
            'busy' => gettext('Another Tailscale operation is in progress. Try again shortly.'),
            'enable_first' => gettext('Enable Tailscale and click Apply in Settings before requesting login.'),
            'stopped' => gettext('The Tailscale profile has been stopped. Resume it explicitly from the console.'),
            'different_control' => gettext('The current profile uses a different login server. Switch profiles explicitly from the console.'),
            'restarted' => gettext('Tailscale restarted during login. Check the login status before retrying.'),
            'login_rejected' => gettext('Tailscale rejected the login request. Check the service and saved enrollment settings.'),
            'insecure_login_url' => gettext('The login server did not return a safe HTTPS link. Use an HTTPS login server or enroll from the console.'),
            'login_unknown' => gettext('Tailscale did not confirm the login request. Check the login status before retrying.')
        ];
        $code = $reply['result'] ?? $reply['reason'] ?? '';
        $result = [
            'status' => isset($reply['result']) ? 'ok' : 'failed',
            'status_msg' => $messages[$code] ??
                gettext('Unable to check Tailscale login. Make sure the service is enabled and running.')
        ];
        if ($code === 'needs_browser' && isset($reply['auth_url']) && filter_var($reply['auth_url'], FILTER_VALIDATE_URL)) {
            $url = parse_url($reply['auth_url']);
            if (strtolower($url['scheme'] ?? '') === 'https' && !isset($url['user']) && !isset($url['pass'])) {
                $result['auth_url'] = $reply['auth_url'];
            }
        }
        return $result;
    }

    public function loginAction()
    {
        return $this->request->isPost() ? $this->authenticationResult('login') : ['status' => 'failed'];
    }

    public function loginStatusAction()
    {
        return $this->request->isGet() ? $this->authenticationResult('auth-status') : ['status' => 'failed'];
    }
}
