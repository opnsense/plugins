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

    private function authenticationResult(string $action): array
    {
        $reply = json_decode(trim((new Backend())->configdRun('tailscale ' . $action)), true);
        $reply = is_array($reply) ? $reply : [];
        $messages = [
            'running' => gettext(
                'The Tailscale profile is running. Click Apply in Settings to apply saved preferences.'
            ),
            'needs_approval' => gettext(
                'Approve this device in the tailnet admin console, then check its login status.'
            ),
            'needs_browser' => gettext('Open the login URL to complete enrollment.'),
            'not_started' => gettext('No login is in progress. Select Save and Log In to request login.'),
            'pending' => gettext(
                'Login has not completed. Check the login status again shortly. '
                . 'If an enrollment key has expired or already been used, replace it or clear the field '
                . 'to use browser login.'
            ),
            'busy' => gettext('Another Tailscale operation is in progress. Try again shortly.'),
            'not_ready' => gettext(
                'The Tailscale profile is not ready for login. Check the service status and try again.'
            ),
            'enable_first' => gettext('Enable Tailscale and click Apply in Settings before requesting login.'),
            'stopped' => gettext('The Tailscale profile has been stopped. Resume it explicitly from the console.'),
            'different_control' => gettext(
                'The current profile uses a different login server. Switch profiles explicitly from the console.'
            ),
            'restarted' => gettext('Tailscale restarted during login. Check the login status before retrying.'),
            'login_rejected' => gettext(
                'Tailscale rejected the login request. Check the service and saved enrollment settings.'
            ),
            'insecure_login_url' => gettext(
                'The login server did not return a safe HTTPS link. Use an HTTPS server or enroll from the console.'
            ),
            'login_unknown' => gettext(
                'Tailscale did not confirm the login request. Check the login status before retrying.'
            ),
            'login_unavailable' => gettext(
                'Unable to check Tailscale login. Make sure the service is enabled and running.'
            ),
        ];
        $code = $reply['result'] ?? $reply['reason'] ?? 'login_unavailable';
        if (!is_string($code) || !isset($messages[$code])) {
            $code = 'login_unavailable';
        }
        $response = [];
        if ($code === 'needs_browser') {
            $authUrl = $reply['auth_url'] ?? null;
            $url = is_string($authUrl) && filter_var($authUrl, FILTER_VALIDATE_URL) ? parse_url($authUrl) : false;
            if (
                is_array($url) && !empty($url['host']) && strtolower($url['scheme'] ?? '') === 'https'
                && !isset($url['user']) && !isset($url['pass'])
            ) {
                $response['auth_url'] = $authUrl;
            } else {
                $code = 'insecure_login_url';
            }
        }
        $ok = in_array($code, ['not_started', 'pending', 'needs_browser', 'running', 'needs_approval'], true);
        return $response + [
            'status' => $ok ? 'ok' : 'failed',
            ($ok ? 'result' : 'reason') => $code,
            'status_msg' => $messages[$code],
        ];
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
