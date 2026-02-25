"""
iphone_mount/app.py

Main application class.  Wires together:
  - DeviceDetector  (udev USB events)
  - TrayIndicator   (AppIndicator3 / StatusIcon tray)
  - mounter         (ifuse mount / unmount helpers)
  - config          (user settings)

All mount/unmount work is done in a GLib thread-pool thread to avoid
blocking the GTK main loop; results are delivered back via
GLib.idle_add().
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib, Gtk

from iphone_mount import config as cfg_mod
from iphone_mount.detector import DeviceDetector
from iphone_mount.indicator import TrayIndicator
from iphone_mount import mounter
from iphone_mount.mounter import MountState

logger = logging.getLogger(__name__)


class IPhoneMountApp(Gtk.Application):
    """
    Main GTK Application.

    Lifecycle
    ---------
    1. ``do_startup``  — load config, check prerequisites, build indicator
    2. ``do_activate`` — start USB monitor (idempotent: called once)
    3. User events flow through indicator callbacks → mounter helpers
    4. ``on_quit``     — unmount if mounted, stop monitor, quit
    """

    APP_ID = "io.github.iphone_mount"

    def __init__(self) -> None:
        super().__init__(
            application_id=self.APP_ID,
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self._config = cfg_mod.load()
        self._mount_point: Path = cfg_mod.get_mount_point(self._config)
        self._auto_mount: bool = cfg_mod.get_auto_mount(self._config)
        self._current_udid: str = ""
        self._state: MountState = MountState.DISCONNECTED
        self._indicator: TrayIndicator | None = None
        self._detector: DeviceDetector | None = None

    # ------------------------------------------------------------------
    # Gtk.Application overrides
    # ------------------------------------------------------------------

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)

        # Show startup warnings for missing tools
        warnings = mounter.check_prerequisites()
        if warnings:
            self._show_warning_dialog("\n\n".join(warnings))

        self._indicator = TrayIndicator(
            on_mount=self._action_mount,
            on_unmount=self._action_unmount,
            on_trust=self._action_trust,
            on_open=self._action_open,
            on_settings=self._action_settings,
            on_quit=self._action_quit,
        )

        self._detector = DeviceDetector()
        self._detector.connect("device-connected", self._on_device_connected)
        self._detector.connect("device-disconnected", self._on_device_disconnected)

        logger.debug("Application startup complete")

    def do_activate(self) -> None:
        Gtk.Application.do_activate(self)

        if self._detector and not self._detector.is_running():
            self._detector.start()

        # Keep the app alive even with no windows open
        self.hold()

    # ------------------------------------------------------------------
    # Device events (always called on GTK thread via GLib observer)
    # ------------------------------------------------------------------

    def _on_device_connected(self, _detector: DeviceDetector, udid: str) -> None:
        logger.info("Device connected: %r", udid)
        self._current_udid = udid

        # Check if already mounted (e.g. app restarted while device is mounted)
        if mounter.is_mounted(self._mount_point):
            self._set_state(MountState.MOUNTED)
            return

        # Validate pairing asynchronously
        GLib.Thread.new("pair-check", self._bg_check_pairing, None)

    def _on_device_disconnected(self, _detector: DeviceDetector, udid: str) -> None:
        logger.info("Device disconnected: %r", udid)
        self._current_udid = ""

        # If it was mounted, unmount gracefully
        if self._state == MountState.MOUNTED:
            GLib.Thread.new("unmount-on-disconnect", self._bg_unmount_silent, None)
        else:
            self._set_state(MountState.DISCONNECTED)

    # ------------------------------------------------------------------
    # Background workers (run in GLib thread pool)
    # ------------------------------------------------------------------

    def _bg_check_pairing(self, _data: Any) -> None:
        paired = mounter.validate_pairing(self._current_udid or None)
        GLib.idle_add(self._on_pairing_result, paired)

    def _on_pairing_result(self, paired: bool) -> bool:
        if paired:
            self._set_state(MountState.PAIRED)
            if self._auto_mount:
                self._action_mount()
        else:
            self._set_state(MountState.UNTRUSTED)
        return False  # remove idle source

    def _bg_mount(self, _data: Any) -> None:
        try:
            mounter.mount(self._mount_point, self._current_udid or None)
            GLib.idle_add(self._on_mount_success)
        except mounter.MountError as exc:
            GLib.idle_add(self._on_mount_error, str(exc))

    def _on_mount_success(self) -> bool:
        self._set_state(MountState.MOUNTED)
        self._notify("iPhone Mounted", f"Mounted at {self._mount_point}")
        return False

    def _on_mount_error(self, message: str) -> bool:
        logger.error("Mount failed: %s", message)
        self._show_error_dialog("Mount Failed", message)
        self._set_state(MountState.PAIRED)  # revert
        return False

    def _bg_unmount(self, _data: Any) -> None:
        try:
            mounter.unmount(self._mount_point)
            GLib.idle_add(self._on_unmount_success)
        except mounter.MountError as exc:
            GLib.idle_add(self._on_unmount_error, str(exc))

    def _on_unmount_success(self) -> bool:
        # Device may still be connected
        if self._current_udid:
            self._set_state(MountState.PAIRED)
        else:
            self._set_state(MountState.DISCONNECTED)
        self._notify("iPhone Unmounted", "You can now safely unplug your iPhone.")
        return False

    def _on_unmount_error(self, message: str) -> bool:
        logger.error("Unmount failed: %s", message)
        self._show_error_dialog("Unmount Failed", message)
        return False

    def _bg_unmount_silent(self, _data: Any) -> None:
        """Unmount after disconnect — no error dialogs."""
        try:
            mounter.unmount(self._mount_point)
        except mounter.MountError as exc:
            logger.warning("Silent unmount on disconnect failed: %s", exc)
        GLib.idle_add(self._set_state, MountState.DISCONNECTED)

    def _bg_trust(self, _data: Any) -> None:
        """Retry pairing for up to 30 s to give the user time to tap Trust."""
        import time
        udid = self._current_udid or None
        paired = False
        for _ in range(10):  # 10 × 3 s = 30 s window
            paired = mounter.pair_device(udid)
            if paired:
                break
            time.sleep(3)
        GLib.idle_add(self._on_trust_result, paired)

    def _on_trust_result(self, paired: bool) -> bool:
        if paired:
            self._set_state(MountState.PAIRED)
            self._notify("iPhone Trusted", "Device paired successfully.")
            if self._auto_mount:
                self._action_mount()
        else:
            self._show_info_dialog(
                "Pairing Failed",
                "Could not pair with the iPhone.\n\n"
                "Make sure the iPhone is unlocked and tap "
                "\u201cTrust\u201d when prompted.",
            )
        return False

    # ------------------------------------------------------------------
    # Indicator callbacks (called on GTK thread)
    # ------------------------------------------------------------------

    def _action_mount(self) -> None:
        if self._state != MountState.PAIRED:
            return
        logger.info("User requested mount")
        GLib.Thread.new("mount", self._bg_mount, None)

    def _action_unmount(self) -> None:
        if self._state != MountState.MOUNTED:
            return
        logger.info("User requested unmount")
        GLib.Thread.new("unmount", self._bg_unmount, None)

    def _action_trust(self) -> None:
        if self._state != MountState.UNTRUSTED:
            return
        logger.info("User requested pairing")
        # Show a non-blocking notification-style dialog, then immediately
        # start the pair attempt in the background.
        dialog = Gtk.MessageDialog(
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text="Trust iPhone",
        )
        dialog.format_secondary_text(
            "Unlock your iPhone and tap \u201cTrust\u201d when the "
            "\u201cTrust This Computer?\u201d dialog appears, "
            "then click OK."
        )
        dialog.connect("response", lambda d, _r: d.destroy())
        dialog.show()
        GLib.Thread.new("trust", self._bg_trust, None)

    def _action_open(self) -> None:
        """Open the mount point in the default file manager."""
        if self._state != MountState.MOUNTED:
            return
        uri = self._mount_point.as_uri()
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error as exc:
            logger.warning("Could not open file manager: %s", exc)
            # Fallback to xdg-open
            subprocess.Popen(["xdg-open", str(self._mount_point)])

    def _action_settings(self) -> None:
        SettingsDialog(self._config, self._on_settings_saved).run()

    def _action_quit(self) -> None:
        logger.info("Quitting…")
        if self._state == MountState.MOUNTED:
            self._show_confirm_dialog(
                "Quit — iPhone Still Mounted",
                f"The iPhone is still mounted at {self._mount_point}.\n\n"
                "Unmount before quitting?",
                on_yes=self._unmount_then_quit,
                on_no=self._do_quit,
            )
        else:
            self._do_quit()

    def _unmount_then_quit(self) -> None:
        try:
            mounter.unmount(self._mount_point)
        except mounter.MountError as exc:
            logger.warning("Unmount on quit failed: %s", exc)
        self._do_quit()

    def _do_quit(self) -> None:
        if self._detector:
            self._detector.stop()
        self.release()
        self.quit()

    # ------------------------------------------------------------------
    # Settings callback
    # ------------------------------------------------------------------

    def _on_settings_saved(self) -> None:
        self._config = cfg_mod.load()
        self._mount_point = cfg_mod.get_mount_point(self._config)
        self._auto_mount = cfg_mod.get_auto_mount(self._config)

    # ------------------------------------------------------------------
    # State management
    # ------------------------------------------------------------------

    def _set_state(self, state: MountState) -> None:
        if self._state == state:
            return
        logger.debug("State: %s → %s", self._state.value, state.value)
        self._state = state
        if self._indicator:
            self._indicator.update_state(state)

    # ------------------------------------------------------------------
    # Notification
    # ------------------------------------------------------------------

    def _notify(self, summary: str, body: str) -> None:
        if not cfg_mod.get_notify(self._config):
            return
        try:
            notification = Gio.Notification.new(summary)
            notification.set_body(body)
            notification.set_icon(Gio.ThemedIcon.new("phone"))
            self.send_notification("iphone-mount", notification)
        except Exception as exc:
            logger.debug("Notification failed: %s", exc)

    # ------------------------------------------------------------------
    # Dialog helpers
    # ------------------------------------------------------------------

    def _show_error_dialog(self, title: str, message: str) -> None:
        dialog = Gtk.MessageDialog(
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.CLOSE,
            text=title,
        )
        dialog.format_secondary_text(message)
        dialog.run()
        dialog.destroy()

    def _show_info_dialog(self, title: str, message: str) -> None:
        dialog = Gtk.MessageDialog(
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dialog.format_secondary_text(message)
        dialog.run()
        dialog.destroy()

    def _show_warning_dialog(self, message: str) -> None:
        dialog = Gtk.MessageDialog(
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.CLOSE,
            text="Missing Prerequisites",
        )
        dialog.format_secondary_text(message)
        dialog.run()
        dialog.destroy()

    def _show_confirm_dialog(
        self,
        title: str,
        message: str,
        on_yes,
        on_no,
    ) -> None:
        dialog = Gtk.MessageDialog(
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text=title,
        )
        dialog.format_secondary_text(message)
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.YES:
            on_yes()
        else:
            on_no()


# ---------------------------------------------------------------------------
# Settings dialog
# ---------------------------------------------------------------------------

class SettingsDialog:
    """Simple modal dialog for user preferences."""

    def __init__(self, config, on_save) -> None:
        self._config = config
        self._on_save = on_save

        self._dialog = Gtk.Dialog(
            title="iPhone Mount — Settings",
            modal=True,
            destroy_with_parent=True,
        )
        self._dialog.set_default_size(400, 200)
        self._dialog.add_buttons(
            "Cancel", Gtk.ResponseType.CANCEL,
            "Save", Gtk.ResponseType.OK,
        )
        self._build_ui()

    def _build_ui(self) -> None:
        box = self._dialog.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)

        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        box.add(grid)

        # Mount point
        grid.attach(Gtk.Label(label="Mount point:", xalign=1.0), 0, 0, 1, 1)
        self._mount_entry = Gtk.Entry(
            text=cfg_mod.get_mount_point(self._config),
            hexpand=True,
        )
        grid.attach(self._mount_entry, 1, 0, 1, 1)

        browse_btn = Gtk.Button(label="Browse…")
        browse_btn.connect("clicked", self._on_browse)
        grid.attach(browse_btn, 2, 0, 1, 1)

        # Auto-mount
        grid.attach(Gtk.Label(label="Auto-mount:", xalign=1.0), 0, 1, 1, 1)
        self._auto_switch = Gtk.Switch(
            active=cfg_mod.get_auto_mount(self._config),
            halign=Gtk.Align.START,
        )
        grid.attach(self._auto_switch, 1, 1, 1, 1)

        # Notifications
        grid.attach(Gtk.Label(label="Notifications:", xalign=1.0), 0, 2, 1, 1)
        self._notify_switch = Gtk.Switch(
            active=cfg_mod.get_notify(self._config),
            halign=Gtk.Align.START,
        )
        grid.attach(self._notify_switch, 1, 2, 1, 1)

        box.show_all()

    def _on_browse(self, _button) -> None:
        chooser = Gtk.FileChooserDialog(
            title="Choose Mount Point",
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        chooser.add_buttons(
            "Cancel", Gtk.ResponseType.CANCEL,
            "Select", Gtk.ResponseType.OK,
        )
        chooser.set_filename(self._mount_entry.get_text())
        if chooser.run() == Gtk.ResponseType.OK:
            self._mount_entry.set_text(chooser.get_filename())
        chooser.destroy()

    def run(self) -> None:
        response = self._dialog.run()
        if response == Gtk.ResponseType.OK:
            self._config["General"]["mount_point"] = self._mount_entry.get_text()
            self._config["General"]["auto_mount"] = (
                "true" if self._auto_switch.get_active() else "false"
            )
            self._config["General"]["notify"] = (
                "true" if self._notify_switch.get_active() else "false"
            )
            cfg_mod.save(self._config)
            self._on_save()
        self._dialog.destroy()
