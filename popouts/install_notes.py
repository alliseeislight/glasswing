#!/usr/bin/env python3
"""Installer for the Glass Notepad popup."""
import os
import re
import shutil
import subprocess
import sys

POPOUTS = os.path.expanduser("~/.config/hypr/scripts/popouts")
BINDS = os.path.expanduser("~/.config/hypr/components/binds.lua")
POPUP_SH = os.path.join(POPOUTS, "popup.sh")
GLASS_PY = os.path.join(POPOUTS, "glass.py")
GLASSD_PY = os.path.join(POPOUTS, "glassd.py")


def backup(path):
    """Create a timestamped backup if one doesn't exist."""
    if not os.path.exists(path):
        return
    ts = int(os.path.getmtime(path))
    bak = f"{path}.pre-notes-{ts}"
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
        print(f"  backed up {os.path.basename(path)} -> {os.path.basename(bak)}")


def read(path):
    with open(path) as f:
        return f.read()


def write(path, content):
    with open(path, "w") as f:
        f.write(content)


NOTES_CSS = """
.notes-scrolled {
  background-color: rgba(255,255,255,0.04);
  border: 1px solid rgba(255,255,255,0.12);
  border-radius: 16px;
}
.notes-textview {
  background-color: transparent;
  color: white;
  font-size: 14px;
  font-family: Inter;
  padding: 14px 16px;
}
.notes-textview:focus {
  background-color: rgba(255,255,255,0.06);
}
.notes-textview text {
  caret-color: @glass_accent;
}
button.chip.plus {
  background-color: @glass_accent_soft;
  border: 1px solid @glass_accent_mid;
  color: white;
  font-weight: bold;
  min-width: 36px;
}
button.chip.plus:hover {
  background-color: @glass_accent_mid;
}
button.chip.delete-pending {
  background-color: rgba(255,95,87,0.35);
  border: 1px solid #ff5f57;
  color: #ff8a80;
}
"""


def install_css():
    """Append NOTES_CSS to the CSS string in glass.py (before the closing \"\"\")."""
    backup(GLASS_PY)
    text = read(GLASS_PY)

    if "NOTES_CSS" in text or ".notes-scrolled" in text:
        print("  CSS already has notes styles")
        return

    # Find the CSS string: it starts with 'CSS = """' and ends with a line containing only '"""'
    lines = text.split("\n")
    css_start = None
    css_end = None
    for i, line in enumerate(lines):
        if line.strip().startswith('CSS = """'):
            css_start = i
        elif css_start is not None and css_end is None and line.strip() == '"""':
            css_end = i
            break

    if css_start is not None and css_end is not None and css_end > css_start:
        # Insert before the closing """
        lines.insert(css_end, NOTES_CSS.rstrip())
        write(GLASS_PY, "\n".join(lines))
        print("  appended NOTES_CSS to glass.py CSS string")
    else:
        print("  WARNING: couldn't locate CSS string boundaries in glass.py")


def install_glassd():
    """Register NotesPopup in glassd.py REGISTRY and imports."""
    backup(GLASSD_PY)
    text = read(GLASSD_PY)

    # Add import
    if "from pop_notes import NotesPopup" not in text:
        text = text.replace(
            "from pop_volume import VolumePopup",
            "from pop_volume import VolumePopup\nfrom pop_notes import NotesPopup"
        )
        print("  added NotesPopup import")

    # Add to REGISTRY
    if '"notes": NotesPopup' not in text:
        text = text.replace(
            'REGISTRY = {',
            'REGISTRY = {\n    "notes": NotesPopup,'
        )
        print("  added NotesPopup to REGISTRY")

    write(GLASSD_PY, text)


def install_popup_sh():
    """Add 'notes' case to popup.sh."""
    backup(POPUP_SH)
    text = read(POPUP_SH)

    if '"notes"' in text or "'notes'" in text:
        print("  popup.sh already has notes case")
        return

    # Find the case statement for toggle action
    old_list = "wifi|bluetooth|battery|calendar|volume|clipboard|settings|media"
    new_list = "wifi|bluetooth|battery|calendar|volume|clipboard|settings|media|notes"
    if old_list in text:
        text = text.replace(old_list, new_list)
        print("  added notes to popup.sh toggle list")
    else:
        print("  WARNING: couldn't find toggle list in popup.sh")

    write(POPUP_SH, text)


def install_bind():
    """Add SUPER+SHIFT+N bind to binds.lua if key is free."""
    backup(BINDS)
    text = read(BINDS)

    # Check if SUPER+SHIFT+N is already bound
    if "SUPER + SHIFT + N" in text or "M .. \" + SHIFT + N\"" in text:
        print("  SUPER+SHIFT+N already bound in binds.lua")
        return

    # Find a good place to insert - after the SUPER+V bind for clipboard
    popup_sh_path = os.path.expanduser("~/.config/hypr/scripts/popouts/popup.sh")
    new_bind = f'\nhl.bind("SUPER + SHIFT + N", hl.dsp.exec_cmd("{popup_sh_path} notes"))'

    # Try to insert after SUPER+V line
    if 'SUPER + V' in text:
        text = text.replace(
            'hl.bind("SUPER + V", hl.dsp.exec_cmd(os.getenv("HOME") .. "/.config/hypr/scripts/popouts/popup.sh clipboard"))',
            'hl.bind("SUPER + V", hl.dsp.exec_cmd(os.getenv("HOME") .. "/.config/hypr/scripts/popouts/popup.sh clipboard"))' + new_bind
        )
        print("  added SUPER+SHIFT+N bind after SUPER+V")
    else:
        # Fallback: append before the last non-empty line
        lines = text.split("\n")
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip():
                lines.insert(i + 1, new_bind)
                break
        text = "\n".join(lines)
        print("  appended SUPER+SHIFT+N bind at end")

    write(BINDS, text)


def run_tests():
    """Run the notes_logic tests."""
    print("\nRunning notes_logic tests...")
    result = subprocess.run([sys.executable, "-m", "notes_logic"], cwd=POPOUTS, capture_output=True, text=True)
    if result.returncode == 0:
        print("  ✓ All tests passed")
        if result.stdout:
            for line in result.stdout.strip().split("\n"):
                print(f"    {line}")
    else:
        print("  ✗ Tests failed:")
        print(result.stdout)
        print(result.stderr)
        return False
    return True


def reload_daemon():
    """Restart the glass daemon to pick up changes."""
    print("\nRestarting glass daemon...")
    subprocess.run(["pkill", "-f", "glassd.py"], capture_output=True)
    import time
    time.sleep(0.5)
    subprocess.run([POPUP_SH, "daemon"], capture_output=True)
    time.sleep(1.5)
    # Test the notes popup (just check daemon responds)
    result = subprocess.run([POPUP_SH, "notes"], capture_output=True, text=True, timeout=8)
    if result.returncode == 0:
        print("  ✓ glass daemon restarted, notes popup launches")
    else:
        print("  ✗ Failed to launch notes popup")
        print(result.stderr)
    return result.returncode == 0


def main():
    print("Installing Glass Notepad...\n")

    install_css()
    install_glassd()
    install_popup_sh()
    install_bind()

    print("\nRunning logic tests...")
    if not run_tests():
        print("\n✗ Tests failed, aborting")
        sys.exit(1)

    print("\nReloading daemon...")
    reload_daemon()

    print("\n✓ Glass Notepad installed!")
    print("  Bind: SUPER+SHIFT+N")
    print("  Command: popup.sh notes")
    print("  Data: ~/.local/share/glass/notes.json")


if __name__ == "__main__":
    main()