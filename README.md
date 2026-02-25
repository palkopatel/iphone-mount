# iphone-mount

A lightweight system-tray GUI for mounting and unmounting an iPhone on **XFCE** and **GNOME** desktops using `ifuse` / `libimobiledevice`.

---

## Features

- System-tray indicator that appears as soon as an iPhone is plugged in
- One-click **Mount** and **Unmount**
- Detects pairing state — prompts you when the iPhone shows "Trust This Computer?"
- Warns if prerequisites are missing (`ifuse`, `fuse` group membership)
- Works on XFCE (native) and GNOME (requires AppIndicator extension)

---

## Dependencies

### System packages — Debian / Ubuntu

```bash
sudo apt install \
    usbmuxd \
    libimobiledevice-utils \
    ifuse \
    fuse3 \
    python3-gi \
    python3-gi-cairo \
    gir1.2-gtk-3.0 \
    gir1.2-ayatanaappindicator3-0.1 \
    libayatana-appindicator3-1 \
    python3-pyudev
```

### System packages — Arch Linux

```bash
sudo pacman -S usbmuxd libimobiledevice ifuse fuse3 \
               python-gobject libayatana-appindicator python-pyudev
```

### fuse group (Debian/Ubuntu only)

```bash
sudo adduser $USER fuse
# log out and back in, or: newgrp fuse
```

### GNOME — AppIndicator extension

Stock GNOME (3.26+) has no system tray. Install the **AppIndicator and KStatusNotifierItem Support** extension:

- Via browser: https://extensions.gnome.org/extension/615/appindicator-support/
- Or: `sudo apt install gnome-shell-extension-appindicator`

---

## Installation

> **Note**: the system pip on Debian/Ubuntu is too old for editable installs.
> Use a virtualenv (Python 3.10+ ships `venv` built-in).

```bash
git clone https://github.com/you/iphone-mount.git
cd iphone-mount

python3 -m venv .venv
.venv/bin/pip install --upgrade pip setuptools wheel
.venv/bin/pip install -e .
```

To run the app from the venv:

```bash
.venv/bin/iphone-mount
```

Or activate the venv first:

```bash
source .venv/bin/activate.fish   # fish shell
iphone-mount
```

### Enable autostart

```bash
mkdir -p ~/.config/autostart
cp data/iphone-mount.desktop ~/.config/autostart/
```

---

## Usage

```bash
iphone-mount        # start the tray app
iphone-mount --help
```

1. Plug in your iPhone → the tray icon appears
2. Tap **Trust** on the iPhone if prompted
3. Right-click the tray icon → **Mount**
4. Access files at `~/iPhone`
5. Right-click → **Unmount** before unplugging
