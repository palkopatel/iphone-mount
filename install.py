#!/usr/bin/env python3
"""
install.py — post-install helper
Installs the .desktop file and icon so the app appears in application menus
and the icon loads correctly from the system theme lookup path.

Run once after `pip install -e .` or `pip install .`:
    python install.py
    python install.py --uninstall
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
DATA_DIR = HERE / "data"
ICONS_DIR = DATA_DIR / "icons"

XDG_DATA_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
APP_ICON_DEST = XDG_DATA_HOME / "icons" / "hicolor" / "scalable" / "apps"
DESKTOP_DEST = XDG_DATA_HOME / "applications"
AUTOSTART_DEST = Path.home() / ".config" / "autostart"


def _find_executable() -> Path:
    """
    Return the absolute path to the iphone-mount executable.
    Prefers the venv binary next to this script, then falls back to PATH.
    """
    # Running inside the project venv?
    venv_bin = HERE / ".venv" / "bin" / "iphone-mount"
    if venv_bin.exists():
        return venv_bin.resolve()
    # sys.executable's bin dir (covers pip install --user and other venvs)
    bin_dir = Path(sys.executable).parent
    candidate = bin_dir / "iphone-mount"
    if candidate.exists():
        return candidate.resolve()
    # Last resort: whatever is on PATH
    found = shutil.which("iphone-mount")
    if found:
        return Path(found).resolve()
    raise FileNotFoundError(
        "Could not find the iphone-mount executable. "
        "Make sure you have run: .venv/bin/pip install -e ."
    )


def _write_desktop_file(dst: Path, exec_path: Path, icon_path: Path) -> None:
    """Write a .desktop file with the correct Exec= and Icon= lines."""
    content = f"""[Desktop Entry]
Type=Application
Version=1.0
Name=iPhone Mount
GenericName=iPhone Mount Manager
Comment=Mount and unmount your iPhone from the system tray
Exec={exec_path}
Icon={icon_path}
Categories=Utility;FileManager;
Keywords=iPhone;iOS;mount;ifuse;Apple;
Terminal=false
StartupNotify=false
"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(content)


def _write_autostart_file(dst: Path, exec_path: Path, icon_path: Path) -> None:
    content = f"""[Desktop Entry]
Type=Application
Name=iPhone Mount
Comment=Mount and unmount your iPhone from the system tray
Exec={exec_path}
Icon={icon_path}
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=5
Hidden=false
"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(content)


def install(autostart: bool = False) -> None:
    exec_path = _find_executable()
    print(f"  executable → {exec_path}")

    # Install icons into XDG hicolor theme so GTK can find them by name
    APP_ICON_DEST.mkdir(parents=True, exist_ok=True)
    for svg in ICONS_DIR.glob("*.svg"):
        dest = APP_ICON_DEST / svg.name
        shutil.copy2(svg, dest)
        print(f"  icon → {dest}")

    # Use the installed icon path for the .desktop Icon= field
    icon_path = APP_ICON_DEST / "iphone-mount.svg"

    # Update icon cache
    try:
        subprocess.run(
            ["gtk-update-icon-cache", "-f", "-t",
             str(XDG_DATA_HOME / "icons" / "hicolor")],
            check=True, capture_output=True
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        pass  # not fatal

    # Install .desktop with correct Exec= and Icon= paths
    DESKTOP_DEST.mkdir(parents=True, exist_ok=True)
    desktop_dst = DESKTOP_DEST / "iphone-mount.desktop"
    _write_desktop_file(desktop_dst, exec_path, icon_path)
    print(f"  desktop → {desktop_dst}")

    # Autostart
    if autostart:
        autostart_dst = AUTOSTART_DEST / "iphone-mount.desktop"
        _write_autostart_file(autostart_dst, exec_path, icon_path)
        print(f"  autostart → {autostart_dst}")

    # Update desktop database
    try:
        subprocess.run(
            ["update-desktop-database", str(DESKTOP_DEST)],
            check=True, capture_output=True
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        pass

    print(f"\nInstallation complete.")
    print(f"Launch from your application menu or run: {exec_path}")


def uninstall() -> None:
    for path in [
        APP_ICON_DEST / "iphone-mount.svg",
        APP_ICON_DEST / "iphone-mount-mounted.svg",
        APP_ICON_DEST / "iphone-mount-inactive.svg",
        DESKTOP_DEST / "iphone-mount.desktop",
        AUTOSTART_DEST / "iphone-mount.desktop",
    ]:
        if path.exists():
            path.unlink()
            print(f"  removed {path}")
    print("Uninstall complete.")


def main() -> None:
    parser = argparse.ArgumentParser(description="iphone-mount desktop integration installer")
    parser.add_argument("--uninstall", action="store_true", help="Remove installed files")
    parser.add_argument("--autostart", action="store_true",
                        help="Also install autostart entry (launch at login)")
    args = parser.parse_args()

    if args.uninstall:
        uninstall()
    else:
        install(autostart=args.autostart)


if __name__ == "__main__":
    main()
