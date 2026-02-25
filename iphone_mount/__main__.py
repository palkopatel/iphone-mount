"""
iphone_mount/__main__.py

Entry point — allows both:
    python -m iphone_mount
    iphone-mount   (via pyproject.toml [project.scripts])
"""

from __future__ import annotations

import argparse
import logging
import sys


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="iphone-mount",
        description="System-tray GUI to mount/unmount an iPhone on XFCE and GNOME.",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="count",
        default=0,
        help="Increase verbosity (-v = INFO, -vv = DEBUG)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {_get_version()}",
    )
    return parser.parse_args()


def _get_version() -> str:
    try:
        from importlib.metadata import version
        return version("iphone-mount")
    except Exception:
        from iphone_mount import __version__
        return __version__


def _setup_logging(verbosity: int) -> None:
    level = {0: logging.WARNING, 1: logging.INFO}.get(verbosity, logging.DEBUG)
    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-8s  %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def main() -> None:
    args = _parse_args()
    _setup_logging(args.verbose)

    from iphone_mount.app import IPhoneMountApp

    app = IPhoneMountApp()
    exit_code = app.run(sys.argv[:1])  # don't pass CLI args to GTK
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
