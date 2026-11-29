{% if not helpers.empty('OPNsense.DynDNS.general.enabled') and OPNsense.DynDNS.general.backend == 'ddclient' %}
ddclient_flags="-daemon {{OPNsense.DynDNS.general.daemon_delay|default('300')}}"
ddclient_setup="/usr/local/opnsense/scripts/ddclient/setup.sh"
ddclient_enable="YES"
ddclient_defer="YES"
{% else %}
ddclient_enable="NO"
{% endif %}
