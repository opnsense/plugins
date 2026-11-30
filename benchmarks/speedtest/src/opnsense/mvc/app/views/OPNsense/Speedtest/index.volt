{#
 # Copyright (C) 2026 Bill Mcilhargey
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
 # THIS SOFTWARE IS PROVIDED "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES,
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

<script src="/ui/js/speedtest.js"></script>
<script>
$(document).ready(function () {
    "use strict";
    const providers = new Map();
    const targets = new Map();
    let pollTimer = null;
    let measurementActive = false;
    let selectedProvider = "cloudflare";

    function showError(data) {
        BootstrapDialog.show({
            type: BootstrapDialog.TYPE_WARNING,
            title: "{{ lang._('Speedtest') }}",
            message: $("<span/>").text(data.error || data.status || "{{ lang._('Request failed') }}")
        });
    }

    function setRunning(running) {
        $("#btn-run, #btn-refresh-targets").prop("disabled", running);
        $("#speed-progress").toggleClass("active", running);
    }

    function renderProviders(data) {
        if (!Array.isArray(data)) {
            showError(data);
            return;
        }
        const selected = $("#run-provider").val();
        $("#run-provider").empty();
        data.forEach(function (provider) {
            providers.set(provider.id, provider);
            $("#run-provider").append(
                $("<option/>")
                    .val(provider.id)
                    .text(provider.label)
                    .prop("disabled", !provider.enabled)
            );
        });
        const preferred = data.find(function (provider) {
            return provider.default && provider.enabled;
        }) || data.find(function (provider) {
            return provider.enabled;
        });
        $("#run-provider").val(preferred ? preferred.id : selected);
        $("#run-provider").selectpicker("refresh");
        renderPolicy($("#run-provider").val());
        loadTargets();
    }

    function renderPolicy(id, target) {
        const provider = providers.get(id);
        const container = $("#provider-policy").empty();
        if (!provider) {
            return;
        }
        if (target) {
            const host = OPNsenseSpeedtest.targetHost(target.baseUrl);
            const endpoint = host ? target.name + " (" + host + ")" : target.name;
            if (target.source === "custom") {
                $("<h4/>").text("{{ lang._('Operator-managed endpoint disclosure') }}")
                    .appendTo(container);
                $("<p/>").text(
                    "{{ lang._('Selected endpoint:') }} " + endpoint
                ).appendTo(container);
                $("<p/>").text(
                    "{{ lang._('This is an operator-managed custom target. Its operator controls the endpoint, data handling and infrastructure; it is not represented as infrastructure operated by Cloudflare or the LibreSpeed project.') }}"
                ).appendTo(container);
                return;
            }
            $("<p/>").text("{{ lang._('Selected endpoint:') }} " + endpoint)
                .appendTo(container);
        }
        $("<h4/>").text(provider.label + " {{ lang._('data disclosure') }}").appendTo(container);
        $("<p/>").text(provider.dataDisclosure).appendTo(container);
        $("<p/>").text(provider.policyNote).appendTo(container);
        const links = $("<p/>").appendTo(container);
        ["website", "privacy", "terms"].forEach(function (key) {
            if (!provider[key]) {
                return;
            }
            if (links.children().length) {
                links.append(" · ");
            }
            $("<a/>", {
                href: provider[key],
                target: "_blank",
                rel: "noopener noreferrer",
                text: key === "website" ? "{{ lang._('Website') }}" :
                    key === "privacy" ? "{{ lang._('Privacy') }}" : "{{ lang._('Terms') }}"
            }).appendTo(links);
        });
    }

    function loadTargets() {
        selectedProvider = $("#run-provider").val();
        const requestedProvider = selectedProvider;
        const previousTarget = $("#run-target").val();
        targets.clear();
        renderPolicy(selectedProvider);
        $("#run-target").prop("disabled", true).empty().append(
            $("<option/>").val("auto").text("{{ lang._('Automatic or lowest listed target') }}")
        ).selectpicker("refresh");
        ajaxGet("/api/speedtest/service/targets/" + selectedProvider, {}, function (data) {
            if (!Array.isArray(data)) {
                showError(data);
                $("#run-target").prop("disabled", false).selectpicker("refresh");
                return;
            }
            if (selectedProvider !== requestedProvider) {
                return;
            }
            data.forEach(function (target) {
                let label = target.name;
                if (target.location) {
                    label += " — " + target.location;
                }
                label += target.source === "custom" ? " (custom)" : "";
                targets.set(target.id, target);
                $("#run-target").append($("<option/>").val(target.id).text(label));
            });
            if (previousTarget && targets.has(previousTarget)) {
                $("#run-target").val(previousTarget);
            } else {
                $("#run-target").val("auto");
            }
            renderPolicy(
                requestedProvider,
                targets.get($("#run-target").val()) || data[0]
            );
            $("#run-target").prop("disabled", false);
            $("#run-target").selectpicker("refresh");
        });
    }

    function loadStats() {
        ajaxGet("/api/speedtest/service/statistics", {}, function (data) {
            if (data.error) {
                return;
            }
            $("#stat-samples").text(data.samples || 0);
            $("#stat-download").text(OPNsenseSpeedtest.mbps(data.downloadMbps.average));
            $("#stat-upload").text(OPNsenseSpeedtest.mbps(data.uploadMbps.average));
            $("#stat-latency").text(OPNsenseSpeedtest.milliseconds(data.latencyMs.average));
        });
    }

    function loadResults() {
        ajaxGet("/api/speedtest/service/results/100", {}, function (data) {
            if (!Array.isArray(data)) {
                showError(data);
                return;
            }
            const body = $("#history-body").empty();
            data.forEach(function (row) {
                $("<tr/>")
                    .append($("<td/>").text(row.timestamp))
                    .append($("<td/>").text(row.providerLabel || row.provider))
                    .append($("<td/>").text(row.target))
                    .append($("<td/>").text(OPNsenseSpeedtest.mbps(row.downloadMbps)))
                    .append($("<td/>").text(OPNsenseSpeedtest.mbps(row.uploadMbps)))
                    .append($("<td/>").text(OPNsenseSpeedtest.milliseconds(row.latencyMs)))
                    .appendTo(body);
            });
        });
    }

    function updateProgress() {
        ajaxGet("/api/speedtest/service/progress", {}, function (data) {
            const progress = OPNsenseSpeedtest.progress(data);
            $("#progress-bar").css("width", progress.percent + "%").text(
                progress.percent.toFixed(0) + "%"
            );
            $("#progress-message").text(progress.message);
            if (progress.state === "running" || (measurementActive && progress.state === "idle")) {
                setRunning(true);
                pollTimer = setTimeout(updateProgress, 1000);
            } else {
                clearTimeout(pollTimer);
                setRunning(false);
                loadResults();
                loadStats();
            }
        });
    }

    $("#run-provider").on("change", loadTargets);
    $("#run-target").on("change", function () {
        renderPolicy(
            selectedProvider,
            targets.get($(this).val()) || targets.values().next().value
        );
    });
    $("#btn-refresh-targets").on("click", function () {
        ajaxCall(
            "/api/speedtest/service/refresh/" + selectedProvider,
            {},
            function (data) {
                if (!Array.isArray(data)) {
                    showError(data);
                    return;
                }
                loadTargets();
            }
        );
    });
    $("#btn-run").on("click", function () {
        measurementActive = true;
        setRunning(true);
        clearTimeout(pollTimer);
        pollTimer = setTimeout(updateProgress, 250);
        ajaxCall(
            "/api/speedtest/service/run",
            {provider: $("#run-provider").val(), target: $("#run-target").val()},
            function (data) {
                measurementActive = false;
                setRunning(false);
                clearTimeout(pollTimer);
                if (data.error) {
                    showError(data);
                    return;
                }
                loadResults();
                loadStats();
                updateProgress();
            }
        );
    });
    $("#btn-clear").on("click", function () {
        BootstrapDialog.confirm({
            title: "{{ lang._('Clear Speedtest history') }}",
            message: "{{ lang._('Remove all locally stored results? This cannot be undone.') }}",
            callback: function (confirmed) {
                if (!confirmed) {
                    return;
                }
                ajaxCall("/api/speedtest/service/clear", {}, function (data) {
                    if (data.error) {
                        showError(data);
                        return;
                    }
                    loadResults();
                    loadStats();
                });
            }
        });
    });

    mapDataToFormUI({frm_SpeedtestSettings: "/api/speedtest/settings/get"})
        .done(function () {
            $(".selectpicker").selectpicker("refresh");
        });
    $("#btn-save-settings").on("click", function () {
        saveFormToEndpoint(
            "/api/speedtest/settings/set",
            "frm_SpeedtestSettings",
            function (data) {
                if (data.result !== "saved") {
                    showError(data);
                    return;
                }
                ajaxGet("/api/speedtest/service/providers", {}, renderProviders);
            },
            true,
            showError
        );
    });

    $("#grid-targets").UIBootgrid({
        search: "/api/speedtest/settings/search_target",
        datakey: "uuid",
        options: {
            selection: false
        },
        commands: {
            edit: {
                title: "{{ lang._('Edit') }}",
                classname: "fa fa-pencil",
                method: function () {
                    const uuid = $(this).data("row-id");
                    mapDataToFormUI({
                        frm_SpeedtestTarget: "/api/speedtest/settings/get_target/" + uuid
                    }).done(function () {
                        $("#target-uuid").val(uuid);
                        $("#target-dialog").modal("show");
                    });
                }
            },
            delete: {
                title: "{{ lang._('Remove') }}",
                classname: "fa fa-trash",
                method: function () {
                    const uuid = $(this).data("row-id");
                    ajaxCall("/api/speedtest/settings/del_target/" + uuid, {}, function () {
                        $("#grid-targets").bootgrid("reload");
                    });
                }
            }
        }
    });
    $("#btn-add-target").on("click", function () {
        $("#frm_SpeedtestTarget")[0].reset();
        $("#target-uuid").val("");
        $("#target-dialog").modal("show");
    });
    $("#btn-save-target").on("click", function () {
        const uuid = $("#target-uuid").val();
        const endpoint = uuid ?
            "/api/speedtest/settings/set_target/" + uuid :
            "/api/speedtest/settings/add_target";
        saveFormToEndpoint(endpoint, "frm_SpeedtestTarget", function (data) {
            if (data.result !== "saved") {
                showError(data);
                return;
            }
            $("#target-dialog").modal("hide");
            $("#grid-targets").bootgrid("reload");
            loadTargets();
        }, true);
    });

    ajaxGet("/api/speedtest/service/providers", {}, renderProviders);
    loadResults();
    loadStats();
    if (location.hash === "#settings") {
        $('a[href="#settings"]').tab("show");
    }
});
</script>

<ul class="nav nav-tabs" role="tablist">
    <li class="active"><a href="#overview" data-toggle="tab">{{ lang._('Overview') }}</a></li>
    <li><a href="#settings" data-toggle="tab">{{ lang._('Settings') }}</a></li>
</ul>

<div class="tab-content">
    <div class="tab-pane active" id="overview">
        <div class="content-box">
            <div class="row">
                <div class="col-md-4">
                    <label for="run-provider">{{ lang._('Provider') }}</label>
                    <select id="run-provider" class="selectpicker form-control"></select>
                </div>
                <div class="col-md-8">
                    <label for="run-target">{{ lang._('Target') }}</label>
                    <select id="run-target" class="selectpicker form-control"></select>
                </div>
            </div>
            <div class="row" style="margin-top:1em">
                <div class="col-md-12">
                    <button id="btn-run" class="btn btn-primary">
                        <i class="fa fa-play"></i> {{ lang._('Run test') }}
                    </button>
                    <button id="btn-refresh-targets" class="btn btn-default">
                        <i class="fa fa-refresh"></i> {{ lang._('Refresh public targets') }}
                    </button>
                </div>
            </div>
            <div id="speed-progress" class="progress" style="margin-top:1em">
                <div id="progress-bar" class="progress-bar progress-bar-striped"
                     role="progressbar" style="width:0%">0%</div>
            </div>
            <p id="progress-message">{{ lang._('Ready') }}</p>
            <div id="provider-policy" class="alert alert-info"></div>
        </div>
        <div class="content-box">
            <div class="row">
                <div class="col-md-3"><strong>{{ lang._('Samples') }}</strong> <span id="stat-samples">0</span></div>
                <div class="col-md-3"><strong>{{ lang._('Average download') }}</strong> <span id="stat-download">—</span></div>
                <div class="col-md-3"><strong>{{ lang._('Average upload') }}</strong> <span id="stat-upload">—</span></div>
                <div class="col-md-3"><strong>{{ lang._('Average latency') }}</strong> <span id="stat-latency">—</span></div>
            </div>
        </div>
        <div class="content-box">
            <div class="btn-toolbar" style="margin-bottom:1em">
                <a class="btn btn-default" href="/api/speedtest/service/csv">
                    <i class="fa fa-download"></i> {{ lang._('Export CSV') }}
                </a>
                <button id="btn-clear" class="btn btn-default">
                    <i class="fa fa-trash"></i> {{ lang._('Clear history') }}
                </button>
            </div>
            <table class="table table-condensed table-striped">
                <thead><tr>
                    <th>{{ lang._('Time') }}</th>
                    <th>{{ lang._('Provider') }}</th>
                    <th>{{ lang._('Target') }}</th>
                    <th>{{ lang._('Download') }}</th>
                    <th>{{ lang._('Upload') }}</th>
                    <th>{{ lang._('Latency') }}</th>
                </tr></thead>
                <tbody id="history-body"></tbody>
            </table>
        </div>
    </div>
    <div class="tab-pane" id="settings">
        <div class="content-box">
            {{ partial('layout_partials/base_form', ['fields': settingsForm, 'id': 'frm_SpeedtestSettings']) }}
            <button id="btn-save-settings" class="btn btn-primary">{{ lang._('Save') }}</button>
        </div>
        <div class="content-box">
            <div class="btn-toolbar" style="margin-bottom:1em">
                <button id="btn-add-target" class="btn btn-primary">
                    <i class="fa fa-plus"></i> {{ lang._('Add custom target') }}
                </button>
            </div>
            <table id="grid-targets" class="table table-condensed table-hover table-striped">
                <thead><tr>
                    <th data-column-id="uuid" data-identifier="true" data-visible="false">ID</th>
                    <th data-column-id="provider">{{ lang._('Provider') }}</th>
                    <th data-column-id="name">{{ lang._('Name') }}</th>
                    <th data-column-id="location">{{ lang._('Location') }}</th>
                    <th data-column-id="baseUrl">{{ lang._('Base URL') }}</th>
                    <th data-column-id="commands" data-formatter="commands" data-sortable="false"
                        data-width="8em">{{ lang._('Commands') }}</th>
                </tr></thead>
            </table>
        </div>
    </div>
</div>

<div class="modal fade" id="target-dialog" tabindex="-1" role="dialog">
    <div class="modal-dialog" role="document"><div class="modal-content">
        <div class="modal-header">
            <button type="button" class="close" data-dismiss="modal">&times;</button>
            <h4>{{ lang._('Custom target') }}</h4>
        </div>
        <div class="modal-body">
            <input type="hidden" id="target-uuid"/>
            {{ partial('layout_partials/base_form', ['fields': targetForm, 'id': 'frm_SpeedtestTarget']) }}
        </div>
        <div class="modal-footer">
            <button type="button" class="btn btn-default" data-dismiss="modal">{{ lang._('Cancel') }}</button>
            <button type="button" id="btn-save-target" class="btn btn-primary">{{ lang._('Save') }}</button>
        </div>
    </div></div>
</div>
