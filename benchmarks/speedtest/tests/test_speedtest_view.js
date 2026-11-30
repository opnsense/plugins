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

"use strict";

const assert = require("assert");
const view = require("../src/opnsense/www/js/speedtest.js");

assert.strictEqual(view.mbps(123.456), "123.5 Mbps");
assert.strictEqual(view.milliseconds("12.34"), "12.3 ms");
assert.deepStrictEqual(
    view.progress({state: "running", percent: 1000, message: "Download", currentMbps: 42}),
    {state: "running", percent: 100, message: "Download", currentMbps: 42}
);
assert.deepStrictEqual(
    view.progress(null),
    {state: "idle", percent: 0, message: "Ready", currentMbps: 0}
);
assert.strictEqual(view.targetHost("https://example.net:8443/path"), "example.net:8443");
assert.strictEqual(view.targetHost("not a url"), "");
