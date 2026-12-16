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

$action = $argv[1] ?? '';
$subsystem = trim((string)($argv[2] ?? ''));

if (!in_array($action, ['start', 'stop', 'restart', 'configure'], true)) {
    fwrite(STDERR, "Usage: service_control.php [start|stop|restart|configure] [subsystem]\n");
    exit(1);
}

require_once 'interfaces.inc';
require_once 'util.inc';
require_once 'plugins.inc.d/netbird.inc';

openlog('netbird', LOG_ODELAY, LOG_DAEMON);

$ensureTun = static function (): bool {
    if (does_interface_exist('wt0')) {
        return true;
    }
    if (netbird_prepare('wt0') === null) {
        syslog(LOG_ERR, 'failed to create persistent tunnel interface wt0');
        return false;
    }
    require_once 'filter.inc';
    ifgroup_setup();
    return true;
};

$rcStart = static function (): int {
    $rc = mwexecfm('/usr/local/etc/rc.d/netbird start </dev/null >/dev/null 2>&1');
    if ($rc !== 0) {
        syslog(LOG_ERR, sprintf('failed to start service (exit %d)', $rc));
    }
    return $rc;
};

$rcStop = static function (): int {
    if (!netbird_service_is_running()) {
        return 0;
    }
    $rc = mwexecfm('/usr/local/etc/rc.d/netbird onestop </dev/null >/dev/null 2>&1');
    if ($rc !== 0) {
        syslog(LOG_ERR, sprintf('failed to stop service (exit %d)', $rc));
        return $rc;
    }
    if (netbird_service_is_running()) {
        syslog(LOG_ERR, 'service still running after stop');
        return 1;
    }
    return 0;
};

$logCarpBlocked = static function (array $carp, string $verb): void {
    if ($carp['group'] === null) {
        syslog(LOG_WARNING, sprintf(
            'configured CARP virtual IP could not be found; %s netbird',
            $verb
        ));
    } else {
        syslog(LOG_NOTICE, sprintf(
            'CARP VIP %s is %s; %s netbird',
            $carp['group'],
            $carp['status'],
            $verb
        ));
    }
};

/* Acquire the lock before config.inc parses config.xml into the Config singleton. */
$lockHandle = fopen('/var/run/netbird_control.lock', 'c+e');
if ($lockHandle === false || !flock($lockHandle, LOCK_EX)) {
    syslog(LOG_ERR, 'failed to acquire control lock');
    if ($lockHandle !== false) {
        fclose($lockHandle);
    }
    exit(1);
}

$exitCode = 0;
try {
    if ($action === 'stop') {
        $exitCode = $rcStop();
    } else {
        if ($action === 'restart') {
            $exitCode = $rcStop();
        }

        if ($exitCode === 0) {
            require_once 'script/load_phalcon.php';
            require_once 'config.inc';
            openlog('netbird', LOG_ODELAY, LOG_DAEMON);

            $settings = new \OPNsense\Netbird\Settings();
            $enabled = !$settings->general->enable->isEmpty();
            $carp = ($enabled || ($action === 'configure' && $subsystem !== '' && netbird_service_is_running()))
                ? netbird_carp_status($settings)
                : ['configured' => false, 'allowed' => false, 'group' => null, 'status' => 'NONE'];
            $shouldRun = $enabled && $carp['allowed'];

            $ignoreEvent = $action === 'configure' &&
                $subsystem !== '' &&
                (!$carp['configured'] || ($carp['group'] !== null && $subsystem !== $carp['group']));

            if (!$ignoreEvent) {
                if (!$shouldRun) {
                    if (netbird_service_is_running()) {
                        if ($enabled) {
                            $logCarpBlocked($carp, 'stopping');
                        }
                        $exitCode = $rcStop();
                    } elseif ($enabled && $action !== 'configure') {
                        $logCarpBlocked($carp, $action === 'restart' ? 'keeping stopped' : 'not starting');
                    }
                    if ($enabled && !$ensureTun()) {
                        $exitCode = $exitCode ?: 1;
                    }
                } elseif (!$ensureTun()) {
                    $exitCode = 1;
                } elseif (!netbird_service_is_running()) {
                    if ($action === 'configure' && $carp['configured']) {
                        syslog(LOG_NOTICE, sprintf(
                            'CARP VIP %s is MASTER; starting netbird',
                            $carp['group']
                        ));
                    }
                    $exitCode = $rcStart();
                }
            }
        }
    }
} finally {
    flock($lockHandle, LOCK_UN);
    fclose($lockHandle);
}

exit($exitCode);
