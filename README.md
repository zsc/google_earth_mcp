# Google Earth Pro MCP (via KML NetworkLink)

This project implements a **local MCP server (STDIO)** that exposes tools to **generate/update KML**, plus a **local HTTP server** (`127.0.0.1`) that serves:

- `GET /bootstrap.kml` (load once in Google Earth Pro)
- `GET /live.kml` (auto-refreshed by NetworkLink)

## Quick start

1) Install deps

```bash
python3 -m pip install -r requirements.txt
```

2) Run the server

```bash
python3 -m gearth_mcp --port 8765
```

3) In **Google Earth Pro**:

- `Add` → `Network Link`
- URL: `http://127.0.0.1:8765/bootstrap.kml`

## Codex MCP config example

`~/.codex/config.toml`:

```toml
[mcp_servers.gearth]
command = "python3"
args = ["-m", "gearth_mcp", "--port", "8765"]
env = { "GEARTH_BIND" = "127.0.0.1" }
```

## Notes

- Default write root for `gearth.bootstrap.write` is `~/.gearth-mcp/` (override with `--write-root` or `GEARTH_WRITE_ROOT`).
- HTTP binds to `127.0.0.1` by default (override with `--bind` or `GEARTH_BIND`).

