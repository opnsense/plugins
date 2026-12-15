#!/usr/local/bin/php
<?php

/*
 * Copyright (C) 2026 Konstantinos Spartalis <cspartalis@potatonetworks.com>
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

require_once 'script/load_phalcon.php';
require_once 'config.inc';
require_once 'interfaces.inc';
require_once 'util.inc';
require_once 'plugins.inc.d/netbird.inc';

use OPNsense\Core\Shell;

$auth = new \OPNsense\Netbird\Authentication();
$settings = new \OPNsense\Netbird\Settings();

$carp = netbird_carp_status($settings);
if ($carp['configured'] && !$carp['allowed']) {
    $msg = $carp['group'] !== null
        ? sprintf(
            'NetBird is in CARP standby (%s is %s). ' .
            'Register this firewall before configuring CARP dependency or while it is CARP MASTER.',
            $carp['group'],
            $carp['status']
        )
        : 'NetBird is held stopped because the configured CARP virtual IP could not be found.';
    echo json_encode(['ok' => false, 'output' => $msg]) . "\n";
    exit(1);
}

if (!$settings->syncConfig()) {
    echo json_encode(['ok' => false, 'output' => 'Failed to synchronize NetBird configuration.']) . "\n";
    exit(1);
}

$managementUrl = trim((string)$auth->managementUrl->getValue());
$setupKey = trim((string)$auth->setupKey->getValue());

if ($setupKey === '') {
    $status = json_decode(Shell::shell_safe('/usr/local/bin/netbird status --json'), true);
    $daemonStatus = is_array($status) ? (string)($status['daemonStatus'] ?? '') : '';
    if (in_array($daemonStatus, ['NeedsLogin', 'LoginFailed', 'SessionExpired'], true)) {
        echo json_encode(['ok' => false, 'output' => 'Setup key is required to register this peer.']) . "\n";
        exit(1);
    }
    putenv('NB_SETUP_KEY');
} else {
    putenv('NB_SETUP_KEY=' . $setupKey);
}

$cmd = $managementUrl !== ''
    ? Shell::exec_safe('/usr/bin/timeout 30 /usr/local/bin/netbird up --no-browser -m %s', [$managementUrl])
    : Shell::exec_safe('/usr/bin/timeout 30 /usr/local/bin/netbird up --no-browser');

$lines = [];
$exitCode = 0;
exec($cmd . ' </dev/null 2>&1', $lines, $exitCode);
$output = trim(implode("\n", $lines));

if (
    $setupKey === '' &&
    (stripos($output, 'Please do the SSO login') !== false ||
        stripos($output, 'use this URL to log in') !== false)
) {
    echo json_encode(['ok' => false, 'output' => 'Setup key is required to register this peer.']) . "\n";
    exit(1);
}

if ($exitCode === 124) {
    $output = ($output !== '' ? $output . "\n" : '') . 'Timed out waiting for netbird up.';
}

$ok = $exitCode === 0;
if (!$ok && $output === '') {
    $output = "netbird up failed (exit $exitCode).";
}

echo json_encode(['ok' => $ok, 'output' => $output]) . "\n";
exit($ok ? 0 : 1);
