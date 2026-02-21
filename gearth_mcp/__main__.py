from __future__ import annotations

import argparse
import os
import pathlib
import sys

from .app import run


def _default_state_dir() -> pathlib.Path:
    return pathlib.Path(os.path.expanduser("~/.gearth-mcp")).resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gearth-mcp")
    parser.add_argument(
        "--bind",
        default=os.environ.get("GEARTH_BIND", "127.0.0.1"),
        help="HTTP bind address (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("GEARTH_PORT", "8765")),
        help="HTTP port (default: 8765)",
    )
    parser.add_argument(
        "--state-dir",
        type=pathlib.Path,
        default=pathlib.Path(os.environ.get("GEARTH_STATE_DIR", _default_state_dir())),
        help="Directory to store server state (default: ~/.gearth-mcp)",
    )
    parser.add_argument(
        "--write-root",
        type=pathlib.Path,
        default=pathlib.Path(
            os.environ.get("GEARTH_WRITE_ROOT", os.path.expanduser("~/.gearth-mcp"))
        ),
        help="Root dir for file writes (default: ~/.gearth-mcp)",
    )
    args = parser.parse_args(argv)

    try:
        run(
            bind=args.bind,
            port=args.port,
            state_dir=args.state_dir,
            write_root=args.write_root,
        )
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

