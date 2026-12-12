#!/bin/sh

# Copyright (C) 2026 OPNsense contributors
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
# INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
# AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
# AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
# OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.

# dnscrypt-proxy is started through daemon(8), which holds the lock on the
# pidfile until the supervisor process itself has exited. rc.subr(8) only
# waits for the child on "stop", so a "start" issued right afterwards can
# run into the still locked pidfile, daemon(8) bails out and rc.subr reports
# "failed to start dnscrypt_proxy", leaving the system without DNS upstream.
# Wait for a stale supervisor to disappear before starting again.

RC="/usr/local/etc/rc.d/dnscrypt-proxy"

wait_supervisor()
{
	i=0
	while [ ${i} -lt 50 ] && pgrep -qf '^daemon: /usr/local/sbin/dnscrypt-proxy'; do
		sleep 0.1
		i=$((i + 1))
	done
}

case "${1}" in
start)
	if ! ${RC} status > /dev/null 2>&1; then
		wait_supervisor
	fi
	${RC} start
	;;
restart)
	${RC} stop
	wait_supervisor
	${RC} start
	;;
*)
	echo "usage: ${0} start|restart" >&2
	exit 1
	;;
esac
