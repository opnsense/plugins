# os-geoip-livelog

An OPNsense plugin that adds **GeoIP** country information to the firewall
live log.

The plugin reuses the GeoIP databases already maintained by the firewall alias
GeoIP subsystem (`/usr/local/share/GeoIP/alias/<CC>-IPv4` and `<CC>-IPv6`) and
shows the source and destination country directly in the live log:

- **Source GeoIP** and **Destination GeoIP** columns with a flag and ISO code;
- full country name in the tooltip and in the detailed record popup;
- filters by `src_geoip` / `dst_geoip`, by country name
  (`src_geoip_name` / `dst_geoip_name`) and a combined
  `GeoIP (src or dst)` filter that accepts both codes (`US`) and names
  (`United States`);
- the `Firewall -> Log Files -> Live View` menu entry opens the enhanced page
  (the original core page remains available at `/ui/diagnostics/firewall/log`).

## How it works

1. OPNsense downloads the GeoIP database and splits it per country into
   `/usr/local/share/GeoIP/alias/`.
2. The plugin lazily builds a compact binary index in `/var/db/geoip_livelog/`
   from these files. The index is rebuilt automatically when the source files
   change (file name, size and mtime signature).
3. The plugin's `read_log.py` reuses the core
   `/usr/local/opnsense/scripts/filter/read_log.py` parser (with a subprocess
   fallback) and adds `src_geoip`, `dst_geoip`, `src_geoip_name` and
   `dst_geoip_name` to each row.
4. The page requests `/api/geoip/livelog/log`, backed by the configd action
   `geoip_livelog read log`.

The index uses `mmap` and binary search over sorted ranges, so a large number
of networks is not loaded into memory on every request. Country names are read
from the core ISO 3166 table (`tzdata-iso3166.tab`), with `EU` mapped to
`Unclassified`.

## Layout

```
Makefile                 -- standard OPNsense plugin Makefile
pkg-descr                -- package description and changelog
src/opnsense/scripts/geoip_livelog/
  geoip_index.py         -- GeoIP index builder and lookup
  read_log.py            -- core log reader wrapper + GeoIP enrichment
src/opnsense/service/conf/actions.d/actions_geoip_livelog.conf
src/opnsense/mvc/app/controllers/OPNsense/GeoIP/...
src/opnsense/mvc/app/models/OPNsense/GeoIP/{ACL,Menu}/...
src/opnsense/mvc/app/views/OPNsense/GeoIP/livelog.volt
tests/                   -- unit tests for the index and read_log.py
```

## Building the package

The plugin is laid out as a regular plugin from the `opnsense/plugins`
repository and targets the `net/geoip-livelog` directory. Copy it into a
checkout of `opnsense/plugins` and build it on OPNsense/FreeBSD:

```sh
cp -R /path/to/os-geoip-livelog net/geoip-livelog
cd net/geoip-livelog
make package
```

The package is written below `work/pkg/` (for example
`os-geoip-livelog-1.0.pkg`) and can be installed with `pkg install`.

## Quick test install

For a test OPNsense box the files can be copied manually from the plugin
directory:

```sh
rsync -a src/opnsense/ root@firewall:/usr/local/opnsense/
```

On the firewall:

```sh
chmod +x /usr/local/opnsense/scripts/geoip_livelog/read_log.py
/usr/local/etc/rc.d/configd restart
/usr/local/etc/rc.configure_plugins
```

`rc.configure_plugins` flushes the menu and ACL caches. If needed, the cache
can also be removed manually (`opnsense_menu_cache.xml` and
`opnsense_acl_cache.json` in `application.tempDir`, usually
`/var/lib/php/tmp`).

Reload the WebGUI afterwards: `Firewall -> Log Files -> Live View` should open
the live log with the GeoIP columns.

Check the backend directly:

```sh
/usr/local/opnsense/scripts/geoip_livelog/read_log.py --limit 10 --digest ''
```

On the first run with a populated GeoIP database the script may spend a few
seconds building the index. After that the JSON rows contain `src_geoip` /
`dst_geoip` and `*_geoip_name`. The index is rebuilt automatically after a
GeoIP update; remove `/var/db/geoip_livelog/` to force a rebuild.

## Removal

When installed as a package:

```sh
pkg delete -y os-geoip-livelog
```

After flushing the menu cache the core Live View menu entry points back to the
original page. The `/var/db/geoip_livelog/` directory can be removed manually.

## Tests

The unit tests do not require OPNsense:

```sh
python3 -m unittest discover -s tests -v
```

Run the upstream checks on OPNsense/FreeBSD before submitting a change:

```sh
make lint
make style
make test
```

## Compatibility

The live log view is based on the core `fw_log.volt` and targets OPNsense
26.1 and newer (including 26.x and the 27.x layout where the rule lookup page
moved to the MVC route). The plugin uses only standard Python 3 and PHP and has
no additional dependencies.
