/*
 * Copyright (C) 2026 Bill Mcilhargey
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
 * THIS SOFTWARE IS PROVIDED "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES,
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

(function (root, factory) {
    const api = factory();
    if (typeof module === "object" && module.exports) {
        module.exports = api;
    }
    root.OPNsenseSpeedtest = api;
}(typeof globalThis !== "undefined" ? globalThis : this, function () {
    "use strict";

    function number(value) {
        const parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : 0;
    }

    function mbps(value) {
        return number(value).toFixed(1) + " Mbps";
    }

    function milliseconds(value) {
        return number(value).toFixed(1) + " ms";
    }

    function progress(payload) {
        const value = payload && typeof payload === "object" ? payload : {};
        return {
            state: typeof value.state === "string" ? value.state : "idle",
            percent: Math.max(0, Math.min(100, number(value.percent))),
            message: typeof value.message === "string" ? value.message : "Ready",
            currentMbps: number(value.currentMbps)
        };
    }

    function targetHost(value) {
        try {
            return new URL(value).host;
        } catch (error) {
            return "";
        }
    }

    return {
        mbps: mbps,
        milliseconds: milliseconds,
        progress: progress,
        targetHost: targetHost
    };
}));
