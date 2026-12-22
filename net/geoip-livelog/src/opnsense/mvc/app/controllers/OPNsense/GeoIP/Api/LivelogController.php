<?php

/*
 * Copyright (c) 2026 d4rkd3n1337 <d4rkd3n1337@ydk.army>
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

namespace OPNsense\GeoIP\Api;

use OPNsense\Base\ApiControllerBase;
use OPNsense\Core\Backend;

/**
 * Firewall live log API with GeoIP enrichment.
 */
class LivelogController extends ApiControllerBase
{
    /**
     * Retrieve firewall log rows enriched with source/destination GeoIP data.
     *
     * @return array|null
     */
    public function logAction()
    {
        if (!$this->request->isGet()) {
            return null;
        }

        $digest = (string)($this->request->get('digest') ?? '');
        if (!preg_match('/^[0-9a-f]{32}$/', $digest)) {
            $digest = '';
        }

        $limit = empty($this->request->get('limit')) ? 1000 : (int)$this->request->get('limit');
        if ($limit < 1) {
            $limit = 1000;
        } elseif ($limit > 100000) {
            $limit = 100000;
        }

        $backend = new Backend();
        $response = $backend->configdpRun('geoip_livelog read log', [$limit, $digest]);
        $logoutput = json_decode((string)$response, true);
        return is_array($logoutput) ? $logoutput : [];
    }
}
