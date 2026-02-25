"""
iphone_mount/indicator.py

System-tray indicator using AppIndicator3 (with automatic fallback to
Gtk.StatusIcon on desktops that lack a KStatusNotifier host).

State machine
-------------
DISCONNECTED → icon: inactive  | menu: Mount(disabled), Unmount(disabled)
UNTRUSTED    → icon: attention | menu: Trust(enabled),  Unmount(disabled)
PAIRED       → icon: default   | menu: Mount(enabled),  Unmount(disabled)
MOUNTED      → icon: mounted   | menu: Mount(disabled),  Unmount(enabled)
"""

from __future__ import annotations

import logging
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GdkPixbuf

# Try AppIndicator3 (modern, works on XFCE + GNOME with extension)
_APPINDICATOR_AVAILABLE = False
try:
    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AppIndicator3
        _APPINDICATOR_AVAILABLE = True
        _INDICATOR_VARIANT = "ayatana"
    except (ValueError, ImportError):
        gi.require_version("AppIndicator3", "0.1")
        from gi.repository import AppIndicator3  # type: ignore[assignment]
        _APPINDICATOR_AVAILABLE = True
        _INDICATOR_VARIANT = "appindicator"
except (ValueError, ImportError):
    _INDICATOR_VARIANT = "none"

from iphone_mount.mounter import MountState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Icon helpers
# ---------------------------------------------------------------------------

# Source-tree location (works during development / venv install)
_SOURCE_ICONS_DIR = Path(__file__).parent.parent / "data" / "icons"

# System install location (after dpkg -i / apt install)
_SYSTEM_ICONS_DIR = Path("/usr/share/icons/hicolor/scalable/apps")


def _resolve_icon(name: str) -> str:
    """
    Return the best icon reference for *name*:
    - An absolute SVG path if the file is found on disk (source tree or system).
    - Otherwise the bare icon name so GTK/AppIndicator3 can look it up
      in the current icon theme.
    """
    for directory in (_SOURCE_ICONS_DIR, _SYSTEM_ICONS_DIR):
        path = directory / f"{name}.svg"
        if path.exists():
            logger.debug("Resolved icon %r → %s", name, path)
            return str(path)
    # Fall back to theme name lookup
    logger.debug("Icon file not found for %r, using theme name", name)
    return name


def _icon_pixbuf(name: str, size: int = 22) -> GdkPixbuf.Pixbuf | None:
    """Load a pixbuf for *name*, searching both known icon directories."""
    for directory in (_SOURCE_ICONS_DIR, _SYSTEM_ICONS_DIR):
        path = directory / f"{name}.svg"
        if path.exists():
            try:
                return GdkPixbuf.Pixbuf.new_from_file_at_size(str(path), size, size)
            except Exception as exc:
                logger.warning("Could not load icon %s: %s", path, exc)
    # Try loading from GTK icon theme by name
    try:
        theme = Gtk.IconTheme.get_default()
        return theme.load_icon(name, size, Gtk.IconLookupFlags.FORCE_SIZE)
    except Exception as exc:
        logger.warning("Could not load theme icon %r: %s", name, exc)
    return None


# ---------------------------------------------------------------------------
# Indicator widget (AppIndicator3 or Gtk.StatusIcon fallback)
# ---------------------------------------------------------------------------

class TrayIndicator:
    """
    Encapsulates the tray icon and its context menu.

    Callbacks
    ---------
    on_mount()    – called when the user clicks Mount
    on_unmount()  – called when the user clicks Unmount
    on_trust()    – called when the user clicks Trust / Pair device
    on_open()     – called when the user clicks Open in file manager
    on_settings() – called when the user clicks Settings
    on_quit()     – called when the user clicks Quit
    """

    def __init__(
        self,
        on_mount,
        on_unmount,
        on_trust,
        on_open,
        on_settings,
        on_quit,
    ) -> None:
        self._on_mount = on_mount
        self._on_unmount = on_unmount
        self._on_trust = on_trust
        self._on_open = on_open
        self._on_settings = on_settings
        self._on_quit = on_quit

        self._menu = self._build_menu()
        self._state = MountState.DISCONNECTED

        if _APPINDICATOR_AVAILABLE:
            self._indicator = self._build_appindicator()
            self._status_icon = None
            logger.debug("Using AppIndicator3 (%s)", _INDICATOR_VARIANT)
        else:
            self._indicator = None
            self._status_icon = self._build_status_icon()
            logger.debug("Using Gtk.StatusIcon (AppIndicator3 not available)")

        self.update_state(MountState.DISCONNECTED)

    # ------------------------------------------------------------------
    # Build widgets
    # ------------------------------------------------------------------

    def _build_menu(self) -> Gtk.Menu:
        menu = Gtk.Menu()

        # Title label (non-clickable)
        title_item = Gtk.MenuItem(label="iPhone Mount")
        title_item.set_sensitive(False)
        menu.append(title_item)

        menu.append(Gtk.SeparatorMenuItem())

        self._item_trust = Gtk.MenuItem(label="🔐  Trust / Pair Device")
        self._item_trust.connect("activate", lambda _: self._on_trust())
        menu.append(self._item_trust)

        self._item_mount = Gtk.MenuItem(label="🔗  Mount")
        self._item_mount.connect("activate", lambda _: self._on_mount())
        menu.append(self._item_mount)

        self._item_unmount = Gtk.MenuItem(label="⏏  Unmount")
        self._item_unmount.connect("activate", lambda _: self._on_unmount())
        menu.append(self._item_unmount)

        self._item_open = Gtk.MenuItem(label="📂  Open in File Manager")
        self._item_open.connect("activate", lambda _: self._on_open())
        menu.append(self._item_open)

        menu.append(Gtk.SeparatorMenuItem())

        self._item_settings = Gtk.MenuItem(label="⚙  Settings…")
        self._item_settings.connect("activate", lambda _: self._on_settings())
        menu.append(self._item_settings)

        quit_item = Gtk.MenuItem(label="✕  Quit")
        quit_item.connect("activate", lambda _: self._on_quit())
        menu.append(quit_item)

        menu.show_all()
        return menu

    def _build_appindicator(self):
        indicator = AppIndicator3.Indicator.new(
            "iphone-mount",
            _resolve_icon("iphone-mount-inactive"),
            AppIndicator3.IndicatorCategory.HARDWARE,
        )
        indicator.set_status(AppIndicator3.IndicatorStatus.ACTIVE)
        indicator.set_menu(self._menu)
        indicator.set_title("iPhone Mount")
        return indicator

    def _build_status_icon(self) -> Gtk.StatusIcon:
        icon = Gtk.StatusIcon()
        icon.set_tooltip_text("iPhone Mount")
        icon.set_visible(True)

        pixbuf = _icon_pixbuf("iphone-mount-inactive")
        if pixbuf:
            icon.set_from_pixbuf(pixbuf)
        else:
            icon.set_from_icon_name("phone")

        icon.connect("activate", self._on_status_icon_activate)
        icon.connect("popup-menu", self._on_status_icon_popup)
        return icon

    # ------------------------------------------------------------------
    # State updates
    # ------------------------------------------------------------------

    def update_state(self, state: MountState) -> None:
        """Refresh icon and menu sensitivity to reflect *state*."""
        self._state = state

        disconnected = state == MountState.DISCONNECTED
        untrusted = state == MountState.UNTRUSTED
        paired = state == MountState.PAIRED
        mounted = state == MountState.MOUNTED

        self._item_trust.set_sensitive(untrusted)
        self._item_trust.set_visible(untrusted)
        self._item_mount.set_sensitive(paired)
        self._item_unmount.set_sensitive(mounted)
        self._item_open.set_sensitive(mounted)

        icon_name = {
            MountState.DISCONNECTED: "iphone-mount-inactive",
            MountState.UNTRUSTED: "iphone-mount",
            MountState.PAIRED: "iphone-mount",
            MountState.MOUNTED: "iphone-mount-mounted",
        }[state]

        tooltip = {
            MountState.DISCONNECTED: "iPhone Mount — no device connected",
            MountState.UNTRUSTED: "iPhone connected — tap Trust on device",
            MountState.PAIRED: "iPhone connected — ready to mount",
            MountState.MOUNTED: "iPhone mounted",
        }[state]

        self._set_icon(icon_name)
        self._set_tooltip(tooltip)

    def set_visible(self, visible: bool) -> None:
        """Show or hide the tray icon."""
        if self._indicator is not None:
            status = (
                AppIndicator3.IndicatorStatus.ACTIVE
                if visible
                else AppIndicator3.IndicatorStatus.PASSIVE
            )
            self._indicator.set_status(status)
        elif self._status_icon is not None:
            self._status_icon.set_visible(visible)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _set_icon(self, name: str) -> None:
        icon_ref = _resolve_icon(name)
        if self._indicator is not None:
            self._indicator.set_icon_full(icon_ref, name.replace("-", " "))
        elif self._status_icon is not None:
            pixbuf = _icon_pixbuf(name)
            if pixbuf:
                self._status_icon.set_from_pixbuf(pixbuf)
            else:
                self._status_icon.set_from_icon_name("phone")

    def _set_tooltip(self, text: str) -> None:
        if self._indicator is not None:
            self._indicator.set_title(text)
        elif self._status_icon is not None:
            self._status_icon.set_tooltip_text(text)

    def _on_status_icon_activate(self, _icon) -> None:
        """Left-click on StatusIcon — show mount/unmount action directly."""
        if self._state == MountState.PAIRED:
            self._on_mount()
        elif self._state == MountState.MOUNTED:
            self._on_unmount()

    def _on_status_icon_popup(self, icon, button: int, activate_time: int) -> None:
        self._menu.popup(
            None, None,
            Gtk.StatusIcon.position_menu,
            icon,
            button,
            activate_time,
        )
