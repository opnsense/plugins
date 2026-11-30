#!/usr/local/bin/python3

#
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
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
# LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
# CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.
#

import base64
import csv
import datetime
import fcntl
import functools
import http.client
import ipaddress
import json
import os
import re
import socket
import statistics
import sys
import syslog
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor


CONFIG_PATH = os.environ.get("OPNSENSE_SPEEDTEST_CONFIG", "/conf/config.xml")
STATE_DIR = os.environ.get("OPNSENSE_SPEEDTEST_STATE_DIR", "/var/db/speedtest")
RUN_DIR = os.environ.get("OPNSENSE_SPEEDTEST_RUN_DIR", "/var/run")
HISTORY_FILE = os.path.join(STATE_DIR, "history.csv")
TARGET_CACHE_FILE = os.path.join(STATE_DIR, "targets.json")
PROGRESS_FILE = os.path.join(RUN_DIR, "speedtest-progress.json")
LOCK_FILE = os.path.join(RUN_DIR, "speedtest.lock")
USER_AGENT = "OPNsense-Speedtest/1.0"
HISTORY_FIELDS = (
    "timestamp",
    "provider",
    "target",
    "downloadMbps",
    "uploadMbps",
    "latencyMs",
    "jitterMs",
    "clientIp",
    "warnings",
)
# At maximum model settings: 30s catalog, 300s probes, two 60s transfers and
# 30s client information.
MAX_MEASUREMENT_SECONDS = 480


class SpeedtestError(Exception):
    pass


class TransferError(SpeedtestError):
    pass


PROVIDERS = {
    "cloudflare": {
        "id": "cloudflare",
        "label": "Cloudflare",
        "automatic": True,
        "publicDiscovery": False,
        "capabilities": ["download", "upload", "latency", "jitter"],
        "website": "https://speed.cloudflare.com/",
        "source": "https://github.com/cloudflare/speedtest",
        "privacy": "https://www.cloudflare.com/privacypolicy/",
        "terms": "https://www.cloudflare.com/website-terms/",
        "dataDisclosure": (
            "The Cloudflare edge sees the firewall's public IP, HTTP request "
            "metadata, test byte counts and timing. This plugin does not send "
            "results to Cloudflare's browser result-sharing endpoint."
        ),
        "policyNote": (
            "Cloudflare's /__down and /__up HTTP endpoints are used directly. "
            "They are not a documented, versioned public API."
        ),
    },
    "librespeed": {
        "id": "librespeed",
        "label": "LibreSpeed",
        "automatic": True,
        "publicDiscovery": True,
        "capabilities": ["download", "upload", "latency", "jitter"],
        "website": "https://librespeed.org/",
        "source": "https://github.com/librespeed/speedtest",
        "privacy": "https://librespeed.org/",
        "terms": "https://github.com/librespeed/speedtest/blob/master/README.md",
        "dataDisclosure": (
            "The selected LibreSpeed server sees the firewall's public IP and "
            "HTTP request metadata. Results remain local unless that server "
            "implements separate collection. This plugin does not enable "
            "LibreSpeed telemetry."
        ),
        "policyNote": (
            "Server availability and data handling depend on the sponsor that "
            "operates the selected public endpoint."
        ),
    },
}


def normalize_http_url(value, allow_query=False):
    value = str(value or "").strip()
    if len(value) > 2048 or "\\" in value or re.search(r"\s|[\x00-\x1f\x7f]", value):
        return ""
    try:
        parsed = urllib.parse.urlsplit(value)
        parsed.port
    except ValueError:
        return ""
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or (parsed.query and not allow_query)
    ):
        return ""
    return value.rstrip("/")


def relative_endpoint(base_url, path):
    parsed = urllib.parse.urlsplit(str(path or "").lstrip("/"))
    if parsed.scheme or parsed.netloc or parsed.fragment or str(path).startswith("//"):
        raise SpeedtestError("Measurement paths must be relative to the target URL")
    return urllib.parse.urljoin(base_url.rstrip("/") + "/", str(path).lstrip("/"))


def with_query(url, **values):
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    query.extend((key, str(value)) for key, value in values.items() if value is not None)
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(query), "")
    )


def bounded_text(value, limit, default=""):
    text = str(value or default)
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", text)
    return text.strip()[:limit]


def syslog_text(value, limit=120):
    return bounded_text(value, limit, "unknown")


def public_address(host, port):
    if not host or len(host) > 253:
        raise SpeedtestError("Public target hostname is invalid")
    try:
        addresses = socket.getaddrinfo(
            host, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM
        )
    except OSError as exc:
        raise SpeedtestError("Unable to resolve public target host %s" % host) from exc
    resolved = []
    for address in addresses:
        candidate = address[4][0]
        try:
            parsed = ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if not parsed.is_global:
            raise SpeedtestError("Public target resolves to a non-global address")
        if candidate not in resolved:
            resolved.append(candidate)
    if not resolved:
        raise SpeedtestError("Public target did not resolve to a global address")
    return resolved


def public_destination(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise SpeedtestError("Public target URL is invalid")
    return public_address(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))


def origin(url):
    parsed = urllib.parse.urlsplit(url)
    default_port = 443 if parsed.scheme == "https" else 80
    return parsed.scheme, (parsed.hostname or "").lower(), parsed.port or default_port


class PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, address, *args, **kwargs):
        self.pinned_address = address
        super().__init__(host, *args, **kwargs)

    def _create_connection(self, address, timeout=None, source_address=None):
        return socket.create_connection(
            (self.pinned_address, address[1]), timeout, source_address
        )


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, address, *args, **kwargs):
        self.pinned_address = address
        super().__init__(host, *args, **kwargs)

    def _create_connection(self, address, timeout=None, source_address=None):
        return socket.create_connection(
            (self.pinned_address, address[1]), timeout, source_address
        )


class StrictTransport:
    def __init__(self, require_public=False):
        self.require_public = require_public
        super().__init__()

    def connection(self, request, connection_type):
        if not self.require_public:
            return connection_type
        addresses = public_destination(request.full_url)
        return functools.partial(connection_type, address=addresses[0])

    def http_open(self, request):
        connection_type = PinnedHTTPConnection if self.require_public else http.client.HTTPConnection
        return self.do_open(self.connection(request, connection_type), request)


class StrictHTTPHandler(StrictTransport, urllib.request.HTTPHandler):
    pass


class StrictHTTPSHandler(StrictTransport, urllib.request.HTTPSHandler):
    def https_open(self, request):
        connection_type = PinnedHTTPSConnection if self.require_public else http.client.HTTPSConnection
        return self.do_open(
            self.connection(request, connection_type),
            request,
            context=__import__("ssl").create_default_context(),
            check_hostname=True,
        )


class SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, original_url, require_public=False):
        super().__init__()
        self.original_origin = origin(original_url)
        self.require_public = require_public

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        redirected = urllib.parse.urljoin(request.full_url, newurl)
        if origin(redirected) != self.original_origin:
            raise SpeedtestError("Redirect destination must use the original origin and scheme")
        if self.require_public:
            public_destination(redirected)
        return super().redirect_request(request, fp, code, msg, headers, newurl)


class RejectFTPHandler(urllib.request.FTPHandler):
    def ftp_open(self, request):
        raise SpeedtestError("FTP transport is not permitted")


class NoProxyHandler(urllib.request.ProxyHandler):
    def __init__(self):
        super().__init__({})

    def http_request(self, request):
        request.remove_header("Proxy-authorization")
        return request

    https_request = http_request


def strict_opener(url, require_public=False):
    return urllib.request.build_opener(
        NoProxyHandler(),
        StrictHTTPHandler(require_public),
        StrictHTTPSHandler(require_public),
        SameOriginRedirectHandler(url, require_public),
        RejectFTPHandler(),
    )


def open_request(url, timeout, data=None, require_public=False):
    if not normalize_http_url(url, True):
        raise SpeedtestError("Request URL is invalid")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST" if data is not None else "GET",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Content-Type": "application/octet-stream",
        },
    )
    return strict_opener(url, require_public).open(request, timeout=timeout)


def open_target_request(target, url, timeout, data=None):
    return open_request(
        url,
        timeout,
        data=data,
        require_public=target.get("source") in ("automatic", "public"),
    )


def write_json_atomic(path, payload, mode=0o640):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, mode=0o750, exist_ok=True)
    temporary = path + ".new"
    with open(temporary, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, separators=(",", ":"), sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temporary, mode)
    os.replace(temporary, path)


def read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError, TypeError):
        return default


class Progress:
    def __init__(self):
        self.started = time.time()
        self.write("idle", 0, "Ready")

    def write(self, state, percent, message, **values):
        payload = {
            "state": state,
            "percent": round(percent, 1),
            "message": message,
            "started": self.started,
            "updated": time.time(),
        }
        payload.update(values)
        write_json_atomic(PROGRESS_FILE, payload, 0o644)

    def sample(self, direction, mbps, elapsed, percent, provider):
        percent = 10 + percent * 0.4 if direction == "download" else 55 + percent * 0.4
        self.write(
            "running",
            percent,
            "Measuring %s at %.1f Mbps" % (direction, mbps),
            provider=provider,
            direction=direction,
            currentMbps=round(mbps, 2),
            elapsed=round(elapsed, 1),
        )

    def failed(self, error):
        self.write("failed", 100, error)


def provider_status(settings):
    enabled = {
        "cloudflare": settings["cloudflareEnabled"],
        "librespeed": settings["librespeedEnabled"],
    }
    return [
        dict(
            PROVIDERS[key],
            id=key,
            enabled=enabled[key],
            default=key == settings["defaultProvider"],
        )
        for key in ("cloudflare", "librespeed")
    ]


def load_settings(config_path=CONFIG_PATH):
    settings = {
        "defaultProvider": "cloudflare",
        "cloudflareEnabled": True,
        "librespeedEnabled": True,
        "cloudflareBaseUrl": "https://speed.cloudflare.com",
        "librespeedListUrl": "https://librespeed.org/backend-servers/servers.json",
        "pingSamples": 3,
        "testDuration": 8,
        "transferStreams": 3,
        "timeout": 5,
        "targets": [],
    }
    if not os.path.isfile(config_path):
        return settings
    root = ET.parse(config_path).getroot()
    model = root.find("./OPNsense/speedtest")
    if model is None:
        return settings

    def text(name, default=""):
        value = model.findtext(name)
        return default if value is None else value.strip()

    def integer(name, default, minimum, maximum):
        try:
            return max(minimum, min(maximum, int(text(name, str(default)))))
        except (TypeError, ValueError):
            return default

    settings.update(
        {
            "defaultProvider": text("defaultProvider", "cloudflare"),
            "cloudflareEnabled": text("cloudflareEnabled", "1") == "1",
            "librespeedEnabled": text("librespeedEnabled", "1") == "1",
            "cloudflareBaseUrl": normalize_http_url(
                text("cloudflareBaseUrl"), False
            )
            or "https://speed.cloudflare.com",
            "librespeedListUrl": normalize_http_url(
                text("librespeedListUrl"), True
            )
            or "https://librespeed.org/backend-servers/servers.json",
            "pingSamples": integer("pingSamples", 3, 1, 10),
            "testDuration": integer("testDuration", 8, 2, 30),
            "transferStreams": integer("transferStreams", 3, 1, 8),
            "timeout": integer("timeout", 5, 1, 30),
        }
    )
    if settings["defaultProvider"] not in PROVIDERS:
        settings["defaultProvider"] = "cloudflare"
    for node in model.findall("./targets/target"):
        provider = (node.findtext("provider") or "").strip()
        base_url = normalize_http_url(node.findtext("baseUrl"))
        if provider not in PROVIDERS or not base_url:
            continue
        settings["targets"].append(
            {
                "id": "custom-" + node.attrib.get("uuid", ""),
                "provider": provider,
                "name": bounded_text(node.findtext("name"), 160, provider),
                "location": bounded_text(node.findtext("location"), 160),
                "baseUrl": base_url,
                "downloadPath": bounded_text(node.findtext("downloadPath"), 512),
                "uploadPath": bounded_text(node.findtext("uploadPath"), 512),
                "pingPath": bounded_text(node.findtext("pingPath"), 512),
                "ipPath": bounded_text(node.findtext("ipPath"), 512),
                "source": "custom",
            }
        )
    return settings


def fetch_json(url, timeout):
    with open_request(url, timeout, require_public=True) as response:
        payload = response.read(4 * 1024 * 1024 + 1)
    if len(payload) > 4 * 1024 * 1024:
        raise SpeedtestError("Remote JSON response is too large")
    return json.loads(payload.decode("utf-8"))


def cloudflare_target(settings):
    official = origin(settings["cloudflareBaseUrl"]) == ("https", "speed.cloudflare.com", 443)
    return {
        "id": "public-edge" if official else "operator-cloudflare-compatible",
        "provider": "cloudflare",
        "name": "Automatic global edge" if official else "Operator-managed endpoint",
        "location": "DNS-routed" if official else "",
        "baseUrl": settings["cloudflareBaseUrl"],
        "downloadPath": "__down",
        "uploadPath": "__up",
        "pingPath": "__down",
        "ipPath": "cdn-cgi/trace",
        "source": "automatic" if official else "custom",
    }


def normalize_librespeed_target(item):
    if not isinstance(item, dict):
        return None
    base_url = normalize_http_url(item.get("server"))
    if not base_url:
        return None
    host = urllib.parse.urlsplit(base_url).hostname
    try:
        literal_address = ipaddress.ip_address(host)
    except ValueError:
        literal_address = None
    if literal_address is not None and not literal_address.is_global:
        return None
    identifier = str(
        item.get("id")
        or urllib.parse.urlsplit(base_url).hostname
        or uuid.uuid5(uuid.NAMESPACE_URL, base_url).hex
    )
    identifier = re.sub(r"[^A-Za-z0-9_.:-]", "-", identifier)[:120] or uuid.uuid4().hex
    for path in ("dlURL", "ulURL", "pingURL", "getIpURL"):
        value = str(item.get(path) or "")
        if value:
            parsed = urllib.parse.urlsplit(value.lstrip("/"))
            if parsed.scheme or parsed.netloc or parsed.fragment or value.startswith("//"):
                return None
    return {
        "id": "public-" + identifier,
        "provider": "librespeed",
        "name": bounded_text(item.get("name"), 160, "LibreSpeed server"),
        "location": bounded_text(item.get("location"), 160),
        "baseUrl": base_url,
        "downloadPath": bounded_text(item.get("dlURL"), 512, "backend/garbage.php"),
        "uploadPath": bounded_text(item.get("ulURL"), 512, "backend/empty.php"),
        "pingPath": bounded_text(item.get("pingURL"), 512, "backend/empty.php"),
        "ipPath": bounded_text(item.get("getIpURL"), 512, "backend/getIP.php"),
        "source": "public",
    }


def public_targets(settings, provider, refresh=False):
    if provider == "cloudflare":
        return [cloudflare_target(settings)]
    if provider != "librespeed":
        raise SpeedtestError("Unknown provider: %s" % provider)
    cache = read_json(TARGET_CACHE_FILE, {})
    cached = cache.get(provider, {})
    if not refresh and time.time() - cached.get("updated", 0) < 6 * 3600:
        targets = cached.get("targets", [])
        if isinstance(targets, list) and targets:
            return targets
    payload = fetch_json(settings["librespeedListUrl"], settings["timeout"])
    if not isinstance(payload, list):
        raise SpeedtestError("LibreSpeed public target list did not return an array")
    candidates = [normalize_librespeed_target(item) for item in payload[:200]]
    targets = []
    seen = set()
    for target in candidates:
        if target is None:
            continue
        key = (target["id"], target["baseUrl"])
        if key not in seen:
            targets.append(target)
            seen.add(key)
    if not targets:
        raise SpeedtestError("LibreSpeed public target list contained no usable targets")
    os.makedirs(STATE_DIR, mode=0o750, exist_ok=True)
    lock = open(TARGET_CACHE_FILE + ".lock", "a+", encoding="utf-8")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        write_json_atomic(
            TARGET_CACHE_FILE,
            {provider: {"updated": time.time(), "targets": targets}},
        )
    finally:
        lock.close()
    return targets


def provider_targets(settings, provider):
    if provider not in PROVIDERS:
        raise SpeedtestError("Unknown provider: %s" % provider)
    custom = [target for target in settings["targets"] if target["provider"] == provider]
    try:
        public = public_targets(settings, provider)
    except (SpeedtestError, OSError, ValueError, urllib.error.URLError):
        if not custom:
            raise
        public = []
    return public + custom


def select_target(settings, provider, target_id):
    targets = provider_targets(settings, provider)
    if not target_id or target_id == "auto":
        target = targets[0]
        if target.get("source") in ("automatic", "public"):
            public_destination(target["baseUrl"])
        return target
    for target in targets:
        if target["id"] == target_id:
            if target.get("source") in ("automatic", "public"):
                public_destination(target["baseUrl"])
            return target
    raise SpeedtestError("The selected target is not available")


def measure_latency(target, settings):
    url = relative_endpoint(target["baseUrl"], target["pingPath"])
    samples = []
    for index in range(settings["pingSamples"]):
        started = time.perf_counter()
        try:
            with open_target_request(
                target,
                with_query(url, r="%s-%d" % (time.time_ns(), index)),
                settings["timeout"],
            ) as response:
                response.read(1)
        except Exception as exc:
            raise SpeedtestError("Latency probe failed: %s" % exc) from exc
        samples.append((time.perf_counter() - started) * 1000)
    jitter = (
        statistics.mean(abs(current - previous) for previous, current in zip(samples, samples[1:]))
        if len(samples) > 1
        else 0.0
    )
    return statistics.median(samples), jitter, samples


def transfer(target, settings, direction, progress):
    duration = settings["testDuration"]
    deadline = time.perf_counter() + duration
    started = time.perf_counter()
    total_bytes = [0]
    failures = []
    last_report = [0.0]
    byte_lock = threading.Lock()
    payload = os.urandom(1024 * 1024)

    def worker(stream_id):
        size = 8 * 1024
        while time.perf_counter() < deadline:
            try:
                if direction == "download":
                    path = relative_endpoint(target["baseUrl"], target["downloadPath"])
                    values = {"r": "%s-%d" % (time.time_ns(), stream_id)}
                    if target["provider"] == "cloudflare":
                        values["bytes"] = 25_000_000
                    else:
                        values["ckSize"] = 32
                    url = with_query(path, **values)
                    with open_target_request(
                        target,
                        url, min(settings["timeout"], max(1, deadline - time.perf_counter() + 1))
                    ) as response:
                        while time.perf_counter() < deadline:
                            chunk = response.read(65536)
                            if not chunk:
                                break
                            count = len(chunk)
                            now = time.perf_counter()
                            with byte_lock:
                                total_bytes[0] += count
                                report = now - last_report[0] >= 0.2
                                if report:
                                    last_report[0] = now
                            if report:
                                elapsed = now - started
                                progress.sample(
                                    direction,
                                    total_bytes[0] * 8 / max(elapsed, 0.001) / 1_000_000,
                                    elapsed,
                                    min(100, elapsed / duration * 100),
                                    target["provider"],
                                )
                else:
                    path = relative_endpoint(target["baseUrl"], target["uploadPath"])
                    body = payload[:size]
                    request_started = time.perf_counter()
                    with open_target_request(
                        target,
                        with_query(path, r="%s-%d" % (time.time_ns(), stream_id)),
                        min(settings["timeout"], max(1, deadline - time.perf_counter() + 1)),
                        data=body,
                    ) as response:
                        response.read(4096)
                    now = time.perf_counter()
                    elapsed = now - started
                    with byte_lock:
                        total_bytes[0] += len(body)
                        report = now - last_report[0] >= 0.2
                        if report:
                            last_report[0] = now
                    if report:
                        progress.sample(
                            direction,
                            total_bytes[0] * 8 / max(elapsed, 0.001) / 1_000_000,
                            elapsed,
                            min(100, elapsed / duration * 100),
                            target["provider"],
                        )
                    size = max(
                        8192,
                        min(len(payload), int(len(body) * 4 / max(now - request_started, 0.001))),
                    )
            except Exception as exc:
                failures.append("%s stream %d: %s" % (direction, stream_id, exc))
                return

    with ThreadPoolExecutor(max_workers=settings["transferStreams"]) as executor:
        list(executor.map(worker, range(settings["transferStreams"])))
    if total_bytes[0] == 0:
        raise TransferError(
            "%s failed: %s" % (direction.title(), failures[0] if failures else "no bytes transferred")
        )
    elapsed = max(time.perf_counter() - started, 0.001)
    return total_bytes[0] * 8 / elapsed / 1_000_000, failures


def trace_client(target, settings):
    if not target.get("ipPath"):
        return ""
    try:
        url = relative_endpoint(target["baseUrl"], target["ipPath"])
        with open_target_request(
            target, with_query(url, r=time.time_ns()), settings["timeout"]
        ) as response:
            content = response.read(16384).decode("utf-8", "replace")
        if target["provider"] == "cloudflare":
            for line in content.splitlines():
                if line.startswith("ip="):
                    return line[3:].strip()
        try:
            payload = json.loads(content)
            if isinstance(payload, dict):
                return str(payload.get("ip") or payload.get("processedString") or "").split(" - ", 1)[0]
        except ValueError:
            pass
        return content.strip().split(" - ", 1)[0][:128]
    except Exception:
        return ""


def normalize_target(target):
    target = dict(target)
    defaults = {
        "cloudflare": ("__down", "__up", "__down", "cdn-cgi/trace"),
        "librespeed": (
            "backend/garbage.php",
            "backend/empty.php",
            "backend/empty.php",
            "backend/getIP.php",
        ),
    }[target["provider"]]
    for field, value in zip(
        ("downloadPath", "uploadPath", "pingPath", "ipPath"), defaults
    ):
        target[field] = target.get(field) or value
    return target


def measure(settings, provider, target_id):
    if provider == "auto":
        provider = settings["defaultProvider"]
    if provider not in PROVIDERS:
        raise SpeedtestError("Unknown provider: %s" % provider)
    enabled_field = provider + "Enabled"
    if not settings[enabled_field]:
        raise SpeedtestError("%s is disabled in Settings" % PROVIDERS[provider]["label"])
    target = normalize_target(select_target(settings, provider, target_id))
    progress = Progress()
    progress.write("running", 1, "Probing %s" % target["name"], provider=provider, target=target["name"])
    latency, jitter, samples = measure_latency(target, settings)
    progress.write("running", 8, "Measuring download", provider=provider, target=target["name"])
    download, download_warnings = transfer(target, settings, "download", progress)
    progress.write("running", 53, "Measuring upload", provider=provider, target=target["name"])
    upload, upload_warnings = transfer(target, settings, "upload", progress)
    result = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "provider": provider,
        "providerLabel": PROVIDERS[provider]["label"],
        "target": target["name"],
        "targetId": target["id"],
        "targetSource": target["source"],
        "targetUrl": target["baseUrl"],
        "location": target.get("location", ""),
        "downloadMbps": round(download, 2),
        "uploadMbps": round(upload, 2),
        "latencyMs": round(latency, 2),
        "jitterMs": round(jitter, 2),
        "latencySamplesMs": [round(value, 2) for value in samples],
        "clientIp": trace_client(target, settings),
        "warnings": download_warnings + upload_warnings,
    }
    append_result(result)
    progress.write(
        "done",
        100,
        "Measurement complete",
        provider=provider,
        target=target["name"],
        result=result,
    )
    return result


def ensure_history():
    os.makedirs(STATE_DIR, mode=0o750, exist_ok=True)
    with open(HISTORY_FILE, "a+", newline="", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        os.chmod(HISTORY_FILE, 0o640)
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            csv.DictWriter(stream, fieldnames=HISTORY_FIELDS).writeheader()
            stream.flush()
            os.fsync(stream.fileno())


def serialise_history_row(result):
    row = {field: result.get(field, "") for field in HISTORY_FIELDS}
    row["warnings"] = json.dumps(result.get("warnings", []), separators=(",", ":"))
    return row


def append_result(result):
    ensure_history()
    with open(HISTORY_FILE, "a", newline="", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        csv.DictWriter(stream, fieldnames=HISTORY_FIELDS).writerow(serialise_history_row(result))
        stream.flush()
        os.fsync(stream.fileno())


def read_results(limit=1000):
    ensure_history()
    rows = []
    with open(HISTORY_FILE, "r", newline="", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        for row in csv.DictReader(stream):
            try:
                row["warnings"] = json.loads(row["warnings"])
                for key in ("downloadMbps", "uploadMbps", "latencyMs", "jitterMs"):
                    row[key] = float(row[key])
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            rows.append(row)
    rows.sort(key=lambda row: row["timestamp"], reverse=True)
    return rows[: max(1, min(int(limit), 10000))]


def statistics_result():
    rows = read_results(10000)
    result = {"samples": len(rows)}
    for key in ("downloadMbps", "uploadMbps", "latencyMs", "jitterMs"):
        values = [row[key] for row in rows]
        result[key] = {
            "average": round(statistics.mean(values), 2) if values else 0,
            "minimum": round(min(values), 2) if values else 0,
            "maximum": round(max(values), 2) if values else 0,
        }
    result["oldest"] = min((row["timestamp"] for row in rows), default="")
    result["newest"] = max((row["timestamp"] for row in rows), default="")
    return result


def clear_history():
    os.makedirs(STATE_DIR, mode=0o750, exist_ok=True)
    with open(HISTORY_FILE, "a+", newline="", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        os.chmod(HISTORY_FILE, 0o640)
        stream.seek(0)
        stream.truncate()
        csv.DictWriter(stream, fieldnames=HISTORY_FIELDS).writeheader()
        stream.flush()
        os.fsync(stream.fileno())


def csv_export():
    ensure_history()
    with open(HISTORY_FILE, "r", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        return base64.b64encode(stream.read().encode("utf-8")).decode("ascii")


def decode_request(value):
    try:
        payload = json.loads(base64.b64decode(value, validate=True).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SpeedtestError("Invalid run request") from exc
    if not isinstance(payload, dict):
        raise SpeedtestError("Invalid run request")
    provider = str(payload.get("provider", "auto")).lower()
    target = str(payload.get("target", "auto"))
    if provider not in (*PROVIDERS, "auto") or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", target):
        raise SpeedtestError("Invalid provider or target")
    return provider, target


def run_measurement_locked(settings, provider, target):
    os.makedirs(RUN_DIR, mode=0o755, exist_ok=True)
    descriptor = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o640)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SpeedtestError("Another Speedtest measurement is already running") from exc
        try:
            return measure(settings, provider, target)
        except Exception:
            progress = read_json(PROGRESS_FILE, None)
            if progress is None or progress.get("state") != "done":
                Progress().failed(str(sys.exc_info()[1]))
            raise
    finally:
        os.close(descriptor)


def command(argv):
    if len(argv) < 2:
        raise SpeedtestError("A command is required")
    action = argv[1].lower()
    settings = load_settings()
    if action == "providers":
        return provider_status(settings)
    if action == "targets":
        provider = argv[2].lower() if len(argv) > 2 else settings["defaultProvider"]
        return provider_targets(settings, provider)
    if action == "refresh":
        provider = argv[2].lower() if len(argv) > 2 else settings["defaultProvider"]
        return public_targets(settings, provider, True)
    if action == "progress":
        return read_json(PROGRESS_FILE, {"state": "idle", "percent": 0, "message": "Ready"})
    if action == "results":
        return read_results(argv[2] if len(argv) > 2 else 1000)
    if action == "recent":
        results = read_results(1)
        return results[0] if results else {}
    if action == "statistics":
        return statistics_result()
    if action == "clear":
        clear_history()
        return {"status": "ok"}
    if action == "csv":
        return {"filename": "speedtest-results.csv", "payload": csv_export()}
    if action == "run" and len(argv) == 3:
        provider, target = decode_request(argv[2])
        result = run_measurement_locked(settings, provider, target)
        syslog.syslog(
            syslog.LOG_NOTICE,
            "measurement complete provider=%s target=%s download=%.2f upload=%.2f latency=%.2f"
            % (
                syslog_text(result["provider"], 32),
                syslog_text(result["target"], 120),
                result["downloadMbps"],
                result["uploadMbps"],
                result["latencyMs"],
            ),
        )
        return result
    raise SpeedtestError("Unknown Speedtest command")


def main():
    syslog.openlog("speedtest", syslog.LOG_PID, syslog.LOG_USER)
    try:
        print(json.dumps(command(sys.argv), separators=(",", ":")))
    except Exception as exc:
        syslog.syslog(syslog.LOG_ERR, "measurement failed error=%s" % syslog_text(exc, 240))
        print(json.dumps({"error": str(exc)}, separators=(",", ":")))


if __name__ == "__main__":
    main()
