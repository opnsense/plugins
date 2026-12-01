#!/bin/sh

pkill -F /var/run/ddclient_opn.pid >/dev/null 2>&1 || true

for CONF in /usr/local/etc/ddclient.conf /usr/local/etc/ddclient.json; do
	chmod 0600 ${CONF}
done
