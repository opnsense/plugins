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

namespace OPNsense\Netbird\Migrations;

use OPNsense\Base\BaseModelMigration;
use OPNsense\Core\Config;
use OPNsense\Netbird\Settings;

class M1_3_0 extends BaseModelMigration
{
    /*
     * Legacy firewall and Rosenpass nodes are no longer part of the model.
     * Obsolete nodes (firewall, enableRosenpass, rosenpassPermissive)
     * are dropped when the model is serialized after the migration.
     */
    public function run($model)
    {
        if ($model instanceof Settings) {
            $raw = Config::getInstance()->object()->OPNsense->netbird->settings ?? null;
            $firewall = $raw->firewall ?? null;
            if ($firewall !== null) {
                $model->routing->trafficHandling = (string)$firewall->allowConfig === '0' ? 'opnsense' : 'netbird';
                $model->routing->blockInbound = (string)$firewall->blockInboundConnection === '1' ? '1' : '0';
            }

            $pq = $raw->postquantum ?? null;
            if ($pq !== null && (string)$pq->enableRosenpass === '1') {
                $model->postquantum->mode = (string)$pq->rosenpassPermissive === '1'
                    ? 'rosenpass_permissive'
                    : 'rosenpass_strict';
            }

            $ipmapping = trim((string)$model->general->ipmapping);
            if ($ipmapping !== '') {
                $items = array_filter(array_map('trim', explode(',', $ipmapping)), 'strlen');
                $model->general->ipmapping = implode(',', $items);
            }
        }

        parent::run($model);
    }
}
