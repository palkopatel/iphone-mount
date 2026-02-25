"""
iphone_mount/mounter.py

Handles pairing validation, mounting via ifuse, and unmounting via fusermount.
All subprocess calls run synchronously; callers should invoke from a thread or
GLib idle if they want to avoid blocking the GTK main loop.
"""

from __future__ import annotations

import enum
import grp
import logging
import os
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


class MountState(enum.Enum):
    """Current state of the iPhone connection / mount."""
    DISCONNECTED = "disconnected"   # no device detected via USB
    UNTRUSTED = "untrusted"         # device present but pairing not validated
    PAIRED = "paired"               # paired & ready to mount
    MOUNTED = "mounted"             # ifuse mount is active


class MountError(Exception):
    """Raised when a mount/unmount operation fails."""


# ---------------------------------------------------------------------------
# Prerequisite checks
# ---------------------------------------------------------------------------

def check_prerequisites() -> list[str]:
    """
    Return a list of human-readable warning strings for any missing
    prerequisites.  An empty list means everything is in order.
    """
    warnings: list[str] = []

    for tool in ("ifuse", "idevicepair", "idevice_id", "fusermount"):
        if shutil.which(tool) is None:
            warnings.append(f"'{tool}' not found in PATH — please install libimobiledevice / ifuse.")

    # On Debian/Ubuntu the user must be in the 'fuse' group (or be root).
    # On Arch fuse3 doesn't require group membership, so skip if the group
    # doesn't exist.
    if os.geteuid() != 0:
        try:
            fuse_group = grp.getgrnam("fuse")
            if os.getlogin() not in fuse_group.gr_mem:
                warnings.append(
                    "Your user is not in the 'fuse' group. "
                    "Run: sudo adduser $USER fuse  (then log out and back in)."
                )
        except KeyError:
            pass  # 'fuse' group doesn't exist on this distro — not required

    return warnings


# ---------------------------------------------------------------------------
# Device listing
# ---------------------------------------------------------------------------

def list_devices() -> list[str]:
    """
    Return a list of UDIDs for currently attached iOS devices.
    Returns an empty list if none are found or idevice_id is unavailable.
    """
    try:
        result = subprocess.run(
            ["idevice_id", "-l"],
            capture_output=True, text=True, timeout=5
        )
        udids = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        return udids
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        logger.warning("idevice_id failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Pairing / trust
# ---------------------------------------------------------------------------

def validate_pairing(udid: str | None = None) -> bool:
    """
    Return True if the device is trusted/paired and ready to use.
    Pass *udid* to target a specific device when multiple are connected.
    """
    cmd = ["idevicepair", "validate"]
    if udid:
        cmd += ["-u", udid]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        success = result.returncode == 0 and "SUCCESS" in result.stdout
        logger.debug("idevicepair validate → %s | %s", result.returncode, result.stdout.strip())
        return success
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        logger.warning("idevicepair validate failed: %s", exc)
        return False


def pair_device(udid: str | None = None) -> bool:
    """
    Attempt to pair with the device.  Returns True on success.
    The iPhone must show "Trust This Computer?" and the user must tap Trust.
    """
    cmd = ["idevicepair", "pair"]
    if udid:
        cmd += ["-u", udid]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        success = result.returncode == 0 and "SUCCESS" in result.stdout
        logger.info("idevicepair pair → %s | %s", result.returncode, result.stdout.strip())
        return success
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        logger.warning("idevicepair pair failed: %s", exc)
        return False


# ---------------------------------------------------------------------------
# Mount / unmount
# ---------------------------------------------------------------------------

def is_mounted(mount_point: Path) -> bool:
    """Return True if *mount_point* is currently a FUSE mount."""
    try:
        result = subprocess.run(
            ["findmnt", "--noheadings", "--output", "FSTYPE", str(mount_point)],
            capture_output=True, text=True, timeout=5
        )
        fstype = result.stdout.strip().lower()
        return "fuse" in fstype
    except (FileNotFoundError, subprocess.TimeoutExpired):
        # findmnt not available — fall back to /proc/mounts
        try:
            mounts = Path("/proc/mounts").read_text()
            return str(mount_point) in mounts
        except OSError:
            return False


def mount(mount_point: Path, udid: str | None = None) -> None:
    """
    Mount the iPhone via ifuse at *mount_point*.
    Raises :class:`MountError` on failure.
    """
    if is_mounted(mount_point):
        logger.info("Already mounted at %s", mount_point)
        return

    mount_point.mkdir(parents=True, exist_ok=True)

    cmd = ["ifuse", str(mount_point)]
    if udid:
        cmd += ["-u", udid]

    logger.info("Mounting: %s", " ".join(cmd))
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        raise MountError("'ifuse' not found. Please install the ifuse package.") from None
    except subprocess.TimeoutExpired:
        raise MountError("ifuse timed out while mounting.") from None

    if result.returncode != 0:
        stderr = result.stderr.strip() or result.stdout.strip()
        raise MountError(f"ifuse failed (exit {result.returncode}): {stderr}")

    logger.info("Mounted iPhone at %s", mount_point)


def unmount(mount_point: Path) -> None:
    """
    Unmount the iPhone via fusermount.
    Raises :class:`MountError` on failure.
    """
    if not is_mounted(mount_point):
        logger.info("Not mounted at %s — nothing to do", mount_point)
        return

    cmd = ["fusermount", "-u", str(mount_point)]
    logger.info("Unmounting: %s", " ".join(cmd))
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    except FileNotFoundError:
        # fusermount3 is the name on some distros
        try:
            result = subprocess.run(
                ["fusermount3", "-u", str(mount_point)],
                capture_output=True, text=True, timeout=15
            )
        except FileNotFoundError:
            raise MountError("'fusermount' / 'fusermount3' not found.") from None
    except subprocess.TimeoutExpired:
        raise MountError("fusermount timed out.") from None

    if result.returncode != 0:
        stderr = result.stderr.strip() or result.stdout.strip()
        raise MountError(f"fusermount failed (exit {result.returncode}): {stderr}")

    logger.info("Unmounted %s", mount_point)
