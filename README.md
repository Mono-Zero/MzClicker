# MZ Clicker

A dark autoclicker and macro recorder for Linux Mint, Ubuntu and Debian on X11. Wayland is not supported.

## Install

1. Download the `.deb` file from the Releases page.
2. Double-click it and press Install.
3. Open MZ Clicker from your app menu.

## From source

Prefer to read it first? `mz_clicker.py` is the whole app.

```bash
sudo apt install python3-tk python3-xlib
python3 mz_clicker.py
```

For a menu shortcut, save this as `~/.local/share/applications/mz-clicker.desktop` and change the path to wherever you keep the script:

```ini
[Desktop Entry]
Type=Application
Name=MZ Clicker
Exec=python3 /full/path/to/mz_clicker.py
Icon=input-mouse
Terminal=false
Categories=Utility;
```

## Features

- Click a saved spot or wherever the mouse is
- Left, middle or right button, click or hold
- Up to 5000 CPS as a setting, with a readout of what you actually get
- Macro recording with timing, playback at 0.5x, 1x or 2x
- Disguise mode that varies timing (and position, on a saved spot)

## Keys

| Key | Action |
| --- | --- |
| F6 | Start or stop clicking |
| F7 | Start or stop recording |
| F8 | Play or stop the macro |
| F9 | Save the spot under the mouse |
| Ctrl+Super+Shift+T | Panic stop |

## Stopping

On a saved spot, or during a macro, moving the mouse stops it. When clicking wherever the mouse is, move to the top of the screen.

Many games and sites ban autoclickers, so check the rules first.
