"""
iphone_mount/detector.py

Monitors USB events via pyudev and emits GObject signals when an Apple
iOS device is attached or detached.

The observer integrates with the GLib main loop so callbacks are always
invoked on the GTK thread — no locking needed.
"""

from __future__ import annotations

import logging
from typing import Callable

import pyudev
from gi.repository import GLib, GObject

logger = logging.getLogger(__name__)

# Apple Inc. USB vendor ID (decimal: 1452)
_APPLE_VENDOR_ID = "05ac"

# Known iOS product-ID prefixes (covers iPhone, iPad, iPod)
# We match any Apple USB device and let libimobiledevice confirm it's an iOS device.
_IOS_PRODUCT_IDS: set[str] = {
    "12a8",  # iPhone (various, Lightning)
    "12a9",  # iPhone (various, Lightning)
    "12aa",  # iPod Touch
    "12ab",  # iPad
    "12ac",  # iPhone (various)
    "12ad",
    "12ae",
    "12af",
    "12b0",
    "12b1",
    "12b2",
    "12b3",
    "12b4",
    "12b5",
    "12b6",
    "12b7",
    "12b8",  # iPhone 15 / USB-C
    "12b9",
    "8006",  # DFU / recovery mode
    "8600",  # iBoot DFU
}


class DeviceDetector(GObject.Object):
    """
    GObject that monitors udev for iOS USB device events and emits signals.

    Signals
    -------
    device-connected(udid: str)
        Emitted when an iOS device is plugged in.
    device-disconnected(udid: str)
        Emitted when an iOS device is unplugged.
    """

    __gsignals__ = {
        "device-connected": (
            GObject.SignalFlags.RUN_FIRST,
            None,
            (str,),  # udid (may be empty string if not yet available)
        ),
        "device-disconnected": (
            GObject.SignalFlags.RUN_FIRST,
            None,
            (str,),
        ),
    }

    def __init__(self) -> None:
        super().__init__()
        self._context = pyudev.Context()
        self._monitor: pyudev.Monitor | None = None
        self._observer: _GLibObserver | None = None
        # Maps serial/path → last seen UDID (populated once libimobiledevice knows it)
        self._known: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start monitoring USB events."""
        if self._monitor is not None:
            return  # already running

        self._monitor = pyudev.Monitor.from_netlink(self._context)
        self._monitor.filter_by(subsystem="usb", device_type="usb_device")
        self._observer = _GLibObserver(self._monitor, self._on_udev_event)
        self._observer.start()
        logger.info("USB device monitor started")

        # Emit events for any iOS devices already plugged in right now
        self._scan_existing()

    def stop(self) -> None:
        """Stop monitoring."""
        if self._observer is not None:
            self._observer.stop()
            self._observer = None
            self._monitor = None
            logger.info("USB device monitor stopped")

    def is_running(self) -> bool:
        return self._observer is not None

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _is_ios_device(self, device: pyudev.Device) -> bool:
        vendor = (device.get("ID_VENDOR_ID") or "").lower()
        product = (device.get("ID_MODEL_ID") or "").lower()
        # Broad check: any Apple USB device that could be iOS
        if vendor != _APPLE_VENDOR_ID:
            return False
        # If we have a known product ID, confirm; otherwise accept all Apple devices
        # (libimobiledevice will reject non-iOS devices gracefully)
        if product and _IOS_PRODUCT_IDS:
            return product in _IOS_PRODUCT_IDS
        return True

    def _device_key(self, device: pyudev.Device) -> str:
        """Return a stable key for the device (sys_path is stable per session)."""
        return device.sys_path

    def _on_udev_event(self, device: pyudev.Device) -> None:
        if not self._is_ios_device(device):
            return

        key = self._device_key(device)
        action = device.action

        if action == "add":
            # udev's ID_SERIAL_SHORT omits the dash in the UDID, so we ask
            # idevice_id for the canonical form (e.g. 00008030-000450560C9B802E)
            udid = self._resolve_udid()
            self._known[key] = udid
            logger.info("iOS device connected (udid=%r)", udid)
            self.emit("device-connected", udid)

        elif action == "remove":
            udid = self._known.pop(key, "")
            logger.info("iOS device disconnected (udid=%r)", udid)
            self.emit("device-disconnected", udid)

    def _resolve_udid(self, retries: int = 5, delay: float = 0.5) -> str:
        """
        Ask idevice_id for the canonical UDID (with dash separator).
        Retries a few times because usbmuxd needs a moment after plug-in
        before it can enumerate the device.
        """
        import subprocess
        import time
        for attempt in range(retries):
            try:
                result = subprocess.run(
                    ["idevice_id", "-l"],
                    capture_output=True, text=True, timeout=5
                )
                udids = [line.strip() for line in result.stdout.splitlines() if line.strip()]
                if udids:
                    return udids[0]
            except Exception as exc:
                logger.debug("idevice_id attempt %d failed: %s", attempt + 1, exc)
            if attempt < retries - 1:
                time.sleep(delay)
        logger.warning("Could not resolve UDID via idevice_id after %d attempts", retries)
        return ""

    def _scan_existing(self) -> None:
        """Emit connected signals for iOS devices already present at startup."""
        for device in self._context.list_devices(subsystem="usb", DEVTYPE="usb_device"):
            if self._is_ios_device(device):
                key = self._device_key(device)
                udid = self._resolve_udid()
                self._known[key] = udid
                logger.info("iOS device already connected at startup (udid=%r)", udid)
                self.emit("device-connected", udid)


# ---------------------------------------------------------------------------
# GLib-integrated pyudev observer (no extra threads needed)
# ---------------------------------------------------------------------------

class _GLibObserver:
    """
    Wraps a :class:`pyudev.Monitor` so that device events are delivered as
    GLib I/O callbacks on the default main loop.  This keeps everything on
    the GTK thread.
    """

    def __init__(
        self,
        monitor: pyudev.Monitor,
        callback: Callable[[pyudev.Device], None],
    ) -> None:
        self._monitor = monitor
        self._callback = callback
        self._watch_id: int | None = None

    def start(self) -> None:
        self._monitor.start()
        # Register the monitor's file descriptor with GLib
        self._watch_id = GLib.io_add_watch(
            self._monitor.fileno(),
            GLib.IOCondition.IN,
            self._on_io_ready,
        )

    def stop(self) -> None:
        if self._watch_id is not None:
            GLib.source_remove(self._watch_id)
            self._watch_id = None

    def _on_io_ready(self, fd: int, condition: GLib.IOCondition) -> bool:  # noqa: ARG002
        device = self._monitor.poll(timeout=0)
        if device is not None:
            try:
                self._callback(device)
            except Exception:
                logger.exception("Error in device event callback")
        return True  # keep the watch active
