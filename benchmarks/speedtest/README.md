# OPNsense Speedtest proof of concept

`benchmarks/speedtest` runs opt-in WAN download, upload, latency and jitter
tests from the firewall against Cloudflare or LibreSpeed HTTP endpoints.

## Scope

The plugin provides:

- Cloudflare automatic-edge and LibreSpeed one-click tests;
- provider policy and data-disclosure links;
- public target discovery and operator-managed custom HTTP targets;
- live progress, normalized local history, recent/statistics APIs and CSV export;
- MVC/API integration, configd actions, ACL, Settings and Log navigation.

It deliberately does not install packages, download binaries, expose Ookla or
NDT7, schedule jobs, change traffic shaping, migrate community history or add a
dashboard widget. A public target catalog is cached below `/var/db/speedtest`
and is never stored in `config.xml`.

## API

The UI uses these endpoints:

- `GET /api/speedtest/service/providers`
- `GET /api/speedtest/service/targets/{provider}`
- `POST /api/speedtest/service/refresh/{provider}`
- `POST /api/speedtest/service/run`
- `GET /api/speedtest/service/progress`
- `GET /api/speedtest/service/results/{limit}`
- `GET /api/speedtest/service/recent`
- `GET /api/speedtest/service/statistics`
- `GET /api/speedtest/service/csv`
- `POST /api/speedtest/service/clear`

Run requests accept `provider` (`auto`, `cloudflare` or `librespeed`) and
`target` (`auto` or a target identifier).

## Data handling

Starting a measurement is explicit opt-in. The selected endpoint receives the
firewall's public IP and HTTP request metadata. Provider-specific details are
shown on the page before a run. Results remain in the local CSV history;
Cloudflare result sharing and LibreSpeed telemetry are not enabled.

The HTTP opener disables environment proxies and FTP, permits redirects only to
the original scheme and origin, and checks public targets for global addresses.
Public connections use the validated address while retaining the hostname for
TLS verification. Intentionally configured private custom targets remain
supported, but redirects from them are still same-origin only.

Measurements use a bounded synchronous request path: at maximum settings a run
can spend 30 seconds discovering a catalog, 300 seconds on probes, 60 seconds
per transfer direction, and 30 seconds reading client information (480 seconds
total). The controller allows 540 seconds to include processing overhead.

## Development

Run focused tests with:

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
node tests/test_speedtest_view.js
```

The first implementation was reduced and rewritten from
`blackoutsecure/opn-repo` commit
`8689c2c004ba72dfe5bcf519942c4dc0bcfb0b58`,
`net-mgmt/speedtest-community`. Bill Mcilhargey authored that prototype and the
selected code remains BSD-2-Clause.
