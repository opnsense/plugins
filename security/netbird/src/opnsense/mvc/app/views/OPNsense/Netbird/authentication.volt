{#
 # Copyright (C) 2026 Konstantinos Spartalis <cspartalis@potatonetworks.com>
 # Copyright (C) 2025 Ralph Moser, PJ Monitoring GmbH
 # Copyright (C) 2025 squared GmbH
 # Copyright (C) 2025 Christopher Linn, BackendMedia IT-Services GmbH
 # Copyright (C) 2025 NetBird GmbH
 # All rights reserved.
 #
 # Redistribution and use in source and binary forms, with or without modification,
 # are permitted provided that the following conditions are met:
 #
 # 1.  Redistributions of source code must retain the above copyright notice,
 #     this list of conditions and the following disclaimer.
 #
 # 2.  Redistributions in binary form must reproduce the above copyright notice,
 #     this list of conditions and the following disclaimer in the documentation
 #     and/or other materials provided with the distribution.
 #
 # THIS SOFTWARE IS PROVIDED “AS IS” AND ANY EXPRESS OR IMPLIED WARRANTIES,
 # INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 # AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 # AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 # OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 # SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 # INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 # CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 # ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 # POSSIBILITY OF SUCH DAMAGE.
 #}

<script>
    function updateNetBirdStatusUI(actionOutput = '', isError = false) {
        ajaxGet('/api/netbird/settings/get', {}, (settings) => {
            const isEnabled = settings?.settings?.general?.enable === '1';

            const updateUI = (isConnected) => {
                const $connectBtn = $("#connectBtn");
                const $disconnectBtn = $("#disconnectBtn");
                const $reconnectBtn = $("#reconnectBtn");

                $("#netbird-actions").toggleClass("hidden", !isEnabled);

                let message;
                let type;
                if (!isEnabled) {
                    message = "{{ lang._('Enable NetBird first') }}";
                    type = "warning";
                } else {
                    message = isConnected
                        ? "{{ lang._('NetBird is connected') }}"
                        : "{{ lang._('NetBird is not connected') }}";
                    type = isError ? "danger" : (isConnected ? "info" : "warning");
                }

                if (actionOutput) {
                    message += "\n" + actionOutput;
                }

                $connectBtn.toggleClass("hidden", !isEnabled || isConnected);
                $disconnectBtn.toggleClass("hidden", !isEnabled || !isConnected);
                $reconnectBtn.toggleClass("hidden", !isEnabled || !isConnected);
                $("#authentication\\.setupKey").attr(
                    "placeholder",
                    isConnected
                        ? "{{ lang._('Registered (key cleared)') }}"
                        : "XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX"
                );

                $("#status")
                    .removeClass()
                    .addClass("alert alert-" + type)
                    .css("white-space", "pre-wrap")
                    .text(message)
                    .show();
            };

            if (!isEnabled) {
                updateUI(false);
            } else {
                ajaxGet('/api/netbird/status/status', {}, (data) => {
                    const isConnected = data?.management?.connected === true;
                    updateUI(isConnected);
                });
            }
        });
    }

    /* SimpleActionButton only calls its endpoint once the returned deferred resolves */
    function confirmTunnelDrop(title, message, confirmLabel) {
        const dfObj = new $.Deferred();
        BootstrapDialog.confirm({
            type: BootstrapDialog.TYPE_WARNING,
            title: title,
            message: message,
            btnCancelLabel: "{{ lang._('Cancel') }}",
            btnOKLabel: confirmLabel,
            callback: (confirmed) => {
                confirmed ? dfObj.resolve() : dfObj.reject();
            }
        });
        return dfObj;
    }

    function saveAuthentication() {
        const dfObj = new $.Deferred();
        saveFormToEndpoint("/api/netbird/authentication/set", 'frmAuthentication', () => {
            dfObj.resolve();
        }, true, () => {
            dfObj.reject();
        });
        return dfObj;
    }

    function onConnectResult(data) {
        if (data?.connected) {
            $("#authentication\\.setupKey").val("");
        }
        const output = data?.connected ? '' : (data?.result || '');
        updateServiceControlUI('netbird');
        updateNetBirdStatusUI(output, !data?.connected);
    }

    $(document).ready(() => {
        $("#authentication\\.setupKey").attr("placeholder", "XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX");
        mapDataToFormUI({
            'frmAuthentication': "/api/netbird/authentication/get"
        }).done(() => {
            updateServiceControlUI('netbird');
            updateNetBirdStatusUI();
        });

        $("#connectBtn").SimpleActionButton({
            onPreAction: saveAuthentication,
            onAction: onConnectResult
        });

        $("#reconnectBtn").SimpleActionButton({
            onPreAction: () => {
                if ($("#authentication\\.setupKey").val().trim() === '') {
                    BootstrapDialog.warning("{{ lang._('Enter a setup key for the new NetBird network first.') }}");
                    return (new $.Deferred()).reject();
                }
                return confirmTunnelDrop(
                    "{{ lang._('Change NetBird network') }}",
                    "{{ lang._('This removes the firewall from its current NetBird network and registers it again using the new management URL and setup key entered here. If that fails, the firewall stays disconnected. If you are reaching it through NetBird, make sure you have an alternative way to access it.') }}",
                    "{{ lang._('Change') }}"
                ).then(saveAuthentication);
            },
            onAction: onConnectResult
        });

        $("#disconnectBtn").SimpleActionButton({
            onPreAction: () => confirmTunnelDrop(
                "{{ lang._('Disconnect NetBird') }}",
                "{{ lang._('This takes the tunnel offline. If you are reaching this firewall through NetBird, you will need an alternative way to access it.') }}",
                "{{ lang._('Disconnect') }}"
            ),
            onAction: (data) => {
                const output = (data?.result && data.result !== 'OK') ? data.result : '';
                updateServiceControlUI('netbird');
                updateNetBirdStatusUI(output, data?.disconnected === false);
            }
        });
    });
</script>

<div class="alert hidden" role="alert" id="status"></div>
<div class="content-box">
    {{ partial("layout_partials/base_form",['fields':authenticationForm,'id':'frmAuthentication']) }}
</div>
<section class="page-content-main hidden" id="netbird-actions">
    <div class="content-box">
        <div class="col-md-12">
            <br/>
            <button class="btn btn-primary hidden" id="connectBtn"
                data-endpoint="/api/netbird/authentication/up"
                data-label="{{ lang._('Connect') }}"
                data-error-title="{{ lang._('Error connecting NetBird') }}"
                type="button"
            ></button>
            <button class="btn btn-primary hidden" id="disconnectBtn"
                data-endpoint="/api/netbird/authentication/down"
                data-label="{{ lang._('Disconnect') }}"
                data-error-title="{{ lang._('Error disconnecting NetBird') }}"
                type="button"
            ></button>
            <button class="btn btn-default hidden" id="reconnectBtn"
                data-endpoint="/api/netbird/authentication/reconnect"
                data-label="{{ lang._('Connect with new credentials') }}"
                data-error-title="{{ lang._('Error connecting NetBird') }}"
                type="button"
            ></button>
            <br/><br/>
        </div>
    </div>
</section>
