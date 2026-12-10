#!/usr/local/bin/php
<?php

declare(strict_types=1);

require_once('config.inc');
require_once('certs.inc');

const NTS_DIR = '/var/lib/chrony';
const NTS_CERT = NTS_DIR . '/chrony-nts-server.crt';
const NTS_KEY = NTS_DIR . '/chrony-nts-server.key';
const CHRONY_USER = 'chronyd';

// Find a certificate in the OPNsense configuration by its reference ID.
// Based on the Nginx plugin setup.php.
function find_cert($refid)
{
    global $config;
    foreach ($config['cert'] as $cert_entry) {
        if ($cert_entry['refid'] == $refid) {
            return $cert_entry;
        }
    }
}

// Based on the Nginx plugin setup.php.
function export_pem_file($filename, $data, $post_append = null)
{
    $pem_content = trim(str_replace("\n\n", "\n", str_replace(
        "\r",
        "",
        base64_decode((string)$data)
    ) . ($post_append == null ? '' : "\n" . $post_append)));

    file_put_contents($filename, $pem_content);

    // Chrony required it owned by it, and mode 0600.
    chown($filename, CHRONY_USER);
    chgrp($filename, CHRONY_USER);
    chmod($filename, 0600);
}

function remove_nts_files()
{
    @unlink(NTS_CERT);
    @unlink(NTS_KEY);
}

function install_nts_cert($general)
{
    $refid = $general['ntsservercert'] ?? '';
    $cert = $refid !== '' ? find_cert($refid) : null;

    if (!isset($cert) || empty($cert['crt']) || empty($cert['prv'])) {
        remove_nts_files();
        throw new RuntimeException('NTS server certificate or private key not found.');
    }

    $certificate = $cert['crt'];

    // Append the CA chain after the server certificate.
    $chain = ca_chain_array($cert);

    if (is_array($chain)) {
        $ca_chain = [];
        foreach ($chain as $entry) {
            $ca_chain[] = base64_decode($entry['crt']);
        }
        $certificate = base64_encode(
            base64_decode($certificate) . "\n" . implode("\n", $ca_chain)
        );
    } elseif (!empty($cert['caref'])) {
        remove_nts_files();
        throw new RuntimeException('Unable to resolve the CA chain of the selected certificate.');
    }

    export_pem_file(
        NTS_CERT,
        $certificate
    );

    export_pem_file(
        NTS_KEY,
        $cert['prv']
    );

    syslog(LOG_NOTICE, 'NTS server certificate and private key installed.');
}

openlog('chrony', LOG_ODELAY, LOG_USER);
syslog(LOG_DEBUG, 'Chrony NTS setup routine started.');

try {
    $general = $config['OPNsense']['chrony']['general'] ?? [];

    // Check if we need to install the nts certificate or not.
    // Exit early if it isn't needed.
    if (($general['ntsserverenabled'] ?? '0') == '1') {
        install_nts_cert($general);
    } else {
        remove_nts_files();
        syslog(LOG_DEBUG, 'NTS server is disabled. Removed any existing NTS credentials.');
    }
} catch (Throwable $error) {
    syslog(LOG_ERR, 'NTS setup: ' . $error->getMessage());
    exit(1);
}
