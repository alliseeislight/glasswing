#!/usr/bin/env /usr/bin/python3
"""
Glass Notepad — Wayland Layer-Shell Widget (GlassesArch Style)
A frosted-glass popup notepad with the exact GlassesArch glassmorphism aesthetic.
Toggle with Super+C (configured in Hyprland).
"""

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gtk4LayerShell', '1.0')
gi.require_version('Gdk', '4.0')
gi.require_version('GLib', '2.0')
gi.require_version('Pango', '1.0')

from gi.repository import Gtk, Gtk4LayerShell as LS, Gdk, GLib, GObject, Gio, Pango
import json
import os
import sys
import signal
from pathlib import Path

# ===== Configuration =====
DATA_DIR = Path.home() / '.local' / 'share' / 'glass-notepad'
DATA_FILE = DATA_DIR / 'notes.json'
WINDOW_WIDTH = 480
WINDOW_HEIGHT = 540
ACCENT = "#ff5f57"  # GlassesArch accent color

# ===== CSS — Exact GlassesArch Glassmorphism =====
CSS = f"""
window.glass-notepad {{
  background-color: rgba(20, 22, 32, 0.42);
  background-image: linear-gradient(155deg, rgba(255,255,255,0.20), rgba(255,255,255,0.04) 55%, rgba(255,255,255,0.10));
  border-radius: 28px;
  border: 1px solid rgba(255,255,255,0.28);
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.40), inset 0 -1px 0 rgba(255,255,255,0.08);
}}

.pad {{ padding: 16px 18px 14px 18px; }}

.tab-bar {{
  background: transparent;
  border-bottom: 1px solid rgba(255,255,255,0.14);
  border-radius: 28px 28px 0 0;
  padding: 6px 8px;
  margin: -16px -18px 12px -18px;
}}

.tab {{
  background: transparent;
  border: none;
  border-radius: 14px;
  color: rgba(255,255,255,0.88);
  font-family: 'JetBrains Mono', 'Fira Code', monospace;
  font-size: 12px;
  font-weight: 500;
  transition: all 180ms cubic-bezier(0.25, 0.46, 0.45, 0.94);
}}

.tab:hover {{
  background-color: rgba(255,255,255,0.14);
  color: white;
}}

.tab:checked {{
  background-color: rgba(255,255,255,0.20);
  color: white;
  font-weight: bold;
}}

.tab-title {{ padding: 2px 0; }}

.new-tab-btn {{
  background: transparent;
  border: 1px solid rgba(255,255,255,0.14);
  border-radius: 14px;
  color: rgba(255,255,255,0.88);
  min-width: 32px;
  min-height: 32px;
  transition: all 180ms;
}}

.new-tab-btn:hover {{
  background-color: rgba(255,255,255,0.18);
  border-color: rgba(255,255,255,0.28);
}}

.editor-box {{ padding: 0; }}

.editor {{
  background-color: rgba(255,255,255,0.12);
  color: white;
  border-radius: 14px;
  border: 1px solid rgba(255,255,255,0.22);
  box-shadow: none;
  padding: 12px;
  font-family: 'JetBrains Mono', 'Fira Code', monospace;
  font-size: 14px;
  line-height: 1.7;
  caret-color: {ACCENT};
}}

.editor:focus {{
  outline: none;
  border-color: {ACCENT};
  box-shadow: 0 0 0 2px rgba(255,95,87,0.3);
}}

.status-bar {{
  background: transparent;
  border-top: 1px solid rgba(255,255,255,0.14);
  border-radius: 0 0 28px 28px;
  padding: 8px 18px;
  margin: 12px -18px -14px -18px;
  font-size: 11px;
  color: rgba(255,255,255,0.55);
}}

.save-status {{
  padding: 4px 10px;
  border-radius: 20px;
  font-weight: 500;
  font-size: 10px;
  text-transform: uppercase;
}}

.save-status.saved {{
  background: rgba(166, 227, 161, 0.15);
  color: #a6e3a1;
}}

.save-status.saving {{
  background: rgba(249, 226, 175, 0.15);
  color: #f9e2af;
}}

.shortcut-hint {{
  color: rgba(255,255,255,0.35);
  font-size: 10px;
}}

.note-info {{ color: white; font-weight: bold; font-size: 12px; }}
.char-count {{ color: rgba(255,255,255,0.60); font-size: 11px; }}

scrollbar {{ background: transparent; }}
scrollbar slider {{
  background: rgba(255,255,255,0.15);
  border-radius: 3px;
  min-width: 6px;
  min-height: 6px;
}}
scrollbar slider:hover {{ background: rgba(255,255,255,0.25); }}

separator {{ background-color: rgba(255,255,255,0.14); min-height: 1px; margin: 8px 4px; }}

.chip {{
  background-color: rgba(255,255,255,0.10);
  border: 1px solid rgba(255,255,255,0.14);
  box-shadow: none;
  color: rgba(255,255,255,0.85);
  padding: 6px 10px;
  border-radius: 16px;
}}
.chip:hover {{ background-color: rgba(255,255,255,0.18); }}
"""

# ===== Storage =====
class NoteStorage:
    def __init__(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.data = self.load()
        self.save_pending = False

    def load(self):
        try:
            if DATA_FILE.exists():
                with open(DATA_FILE) as f:
                    data = json.load(f)
                if self.validate(data):
                    return data
        except Exception as e:
            print(f'[Notepad] Load error: {e}')
        return self.default_data()

    def default_data(self):
        now = int(GLib.DateTime.new_now_local().to_unix())
        note_id = f'note_{now}'
        return {
            'version': 1,
            'notes': [{
                'id': note_id,
                'title': 'Note 1',
                'content': '',
                'created': now,
                'updated': now,
                'pinned': False
            }],
            'active_id': note_id,
            'settings': {'autosave': True, 'font_size': 14}
        }

    def validate(self, data):
        return (data and isinstance(data.get('notes'), list) and len(data['notes']) > 0 and
                all('id' in n and 'title' in n and 'content' in n for n in data['notes']) and
                data.get('active_id') in [n['id'] for n in data['notes']])

    def save(self):
        if self.save_pending:
            return
        self.save_pending = True
        GLib.timeout_add(500, self._do_save)

    def _do_save(self):
        try:
            with open(DATA_FILE, 'w') as f:
                json.dump(self.data, f, indent=2)
        except Exception as e:
            print(f'[Notepad] Save error: {e}')
        self.save_pending = False
        return False

    def flush(self):
        if self.save_pending:
            GLib.source_remove_by_func(self._do_save)
            self._do_save()

    def all_notes(self):
        notes = sorted(self.data['notes'],
                       key=lambda n: (not n.get('pinned', False), -n.get('updated', 0)))
        return notes

    def active_note(self):
        return next((n for n in self.data['notes'] if n['id'] == self.data['active_id']), self.data['notes'][0])

    def create_note(self, title='Untitled'):
        now = int(GLib.DateTime.new_now_local().to_unix())
        note_id = f'note_{now}_{GLib.random_int_range(1000, 9999)}'
        note = {'id': note_id, 'title': title, 'content': '',
                'created': now, 'updated': now, 'pinned': False}
        self.data['notes'].append(note)
        self.data['active_id'] = note_id
        self.save()
        return note

    def update_note(self, note_id, **kwargs):
        for n in self.data['notes']:
            if n['id'] == note_id:
                n.update(kwargs)
                n['updated'] = int(GLib.DateTime.new_now_local().to_unix())
                self.save()
                return n
        return None

    def delete_note(self, note_id):
        self.data['notes'] = [n for n in self.data['notes'] if n['id'] != note_id]
        if self.data['active_id'] == note_id:
            self.data['active_id'] = self.data['notes'][0]['id'] if self.data['notes'] else None
        if not self.data['notes']:
            self.data = self.default_data()
        self.save()

    def set_active(self, note_id):
        if any(n['id'] == note_id for n in self.data['notes']):
            self.data['active_id'] = note_id
            return True
        return False

    def toggle_pin(self, note_id):
        for n in self.data['notes']:
            if n['id'] == note_id:
                n['pinned'] = not n.get('pinned', False)
                n['updated'] = int(GLib.DateTime.new_now_local().to_unix())
                self.save()
                return n
        return None


# ===== Custom Widgets =====
class TabButton(Gtk.ToggleButton):
    def __init__(self, note, is_active, on_activate, on_close, on_rename):
        super().__init__()
        self.note = note
        self.on_activate = on_activate
        self.on_close = on_close
        self.on_rename = on_rename
        self.add_css_class('tab')
        self.set_active(is_active)
        if note.get('pinned'):
            self.add_css_class('pinned')

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        self.title_label = Gtk.Label(label=note['title'] or 'Untitled')
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.title_label.set_max_width_chars(18)
        self.title_label.add_css_class('tab-title')
        box.append(self.title_label)

        if note.get('pinned'):
            pin = Gtk.Label(label='📌')
            pin.add_css_class('pin-icon')
            box.prepend(pin)

        self.set_child(box)
        self.connect('clicked', self._on_click)

        gesture = Gtk.GestureClick.new()
        gesture.set_button(3)
        gesture.connect('pressed', self._on_right_click)
        self.add_controller(gesture)

        self.click_count = 0
        self.last_click_time = 0

    def _on_click(self, btn):
        now = GLib.get_monotonic_time() // 1000
        if now - self.last_click_time < 300:
            self.click_count += 1
        else:
            self.click_count = 1
        self.last_click_time = now

        if self.click_count == 2:
            self.click_count = 0
            self.on_rename(self.note)
        else:
            self.on_activate(self.note['id'])

    def _on_right_click(self, gesture, n_press, x, y):
        self.on_close(self.note['id'])

    def update_state(self, is_active, pinned):
        self.set_active(is_active)
        if pinned:
            self.add_css_class('pinned')
        else:
            self.remove_css_class('pinned')


class GlassNotepad(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Glass Notepad')
        self.add_css_class('glass-notepad')
        self.storage = NoteStorage()
        self.current_note_id = None
        self.is_visible = True

        # Layer-shell setup - exact GlassesArch positioning
        LS.init_for_window(self)
        LS.set_namespace(self, "glass-popup")
        LS.set_layer(self, LS.Layer.TOP)
        LS.set_anchor(self, LS.Edge.TOP, True)
        LS.set_anchor(self, LS.Edge.RIGHT, True)
        LS.set_margin(self, LS.Edge.TOP, 58)   # Below waybar
        LS.set_margin(self, LS.Edge.RIGHT, 12)
        LS.set_keyboard_mode(self, LS.KeyboardMode.EXCLUSIVE)

        # Centered horizontally (like clipboard popup)
        self.set_default_size(WINDOW_WIDTH, WINDOW_HEIGHT)

        # Write PID file for toggle script
        self.write_pid_file()

        # Signal handler for toggle
        signal.signal(signal.SIGUSR1, self.on_toggle_signal)

        # CSS
        self.setup_css()

        # Build UI
        self.build_ui()

        # Load active note
        self.switch_note(self.storage.active_note()['id'])

        # Keyboard shortcuts
        self.setup_shortcuts()

        # Show window
        self.present()

    def write_pid_file(self):
        pid_file = DATA_DIR / 'notepad.pid'
        try:
            pid_file.write_text(str(os.getpid()))
        except Exception as e:
            print(f'[Notepad] PID file error: {e}')

    def on_toggle_signal(self, signum, frame):
        GLib.idle_add(self.toggle_widget)

    def setup_css(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def build_ui(self):
        # Main box
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        main_box.add_css_class('pad')
        main_box.set_size_request(WINDOW_WIDTH, -1)
        self.set_child(main_box)

        # ===== Tab Bar =====
        tab_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        tab_bar.add_css_class('tab-bar')
        main_box.append(tab_bar)

        self.tabs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.tabs_box.set_hexpand(True)
        self.tabs_box.set_halign(Gtk.Align.START)
        tab_bar.append(self.tabs_box)

        # New tab button
        new_tab_btn = Gtk.Button()
        new_tab_btn.add_css_class('new-tab-btn')
        new_tab_btn.set_tooltip_text('New note (Ctrl+N)')
        plus = Gtk.Label(label='+')
        plus.set_css_classes(['tab-title'])
        new_tab_btn.set_child(plus)
        new_tab_btn.connect('clicked', lambda _: self.create_note())
        tab_bar.append(new_tab_btn)

        # ===== Editor =====
        editor_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        editor_box.add_css_class('editor-box')
        editor_box.set_vexpand(True)
        main_box.append(editor_box)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_propagate_natural_height(True)
        scrolled.set_max_content_height(420)
        editor_box.append(scrolled)

        self.editor = Gtk.TextView()
        self.editor.add_css_class('editor')
        self.editor.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.editor.set_left_margin(12)
        self.editor.set_right_margin(12)
        self.editor.set_top_margin(12)
        self.editor.set_bottom_margin(12)
        scrolled.set_child(self.editor)

        buffer = self.editor.get_buffer()
        buffer.connect('changed', self.on_text_changed)

        # ===== Status Bar =====
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        status_bar.add_css_class('status-bar')
        main_box.append(status_bar)

        # Left side
        left_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        left_box.set_halign(Gtk.Align.START)
        status_bar.append(left_box)

        self.note_info = Gtk.Label(label='Note 1')
        self.note_info.add_css_class('note-info')
        left_box.append(self.note_info)

        self.char_count = Gtk.Label(label='0 chars · 0 words')
        self.char_count.add_css_class('char-count')
        left_box.append(self.char_count)

        # Right side
        right_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        right_box.set_halign(Gtk.Align.END)
        right_box.set_hexpand(True)
        status_bar.append(right_box)

        self.save_status = Gtk.Label(label='Saved')
        self.save_status.add_css_class('save-status saved')
        right_box.append(self.save_status)

        shortcut_hint = Gtk.Label(label='Ctrl+N new · Ctrl+S save · Ctrl+W close · Esc hide')
        shortcut_hint.add_css_class('shortcut-hint')
        right_box.append(shortcut_hint)

        # Build initial tabs
        self.rebuild_tabs()

    def rebuild_tabs(self):
        child = self.tabs_box.get_first_child()
        while child:
            self.tabs_box.remove(child)
            child = self.tabs_box.get_first_child()

        active_id = self.storage.data['active_id']
        for note in self.storage.all_notes():
            tab = TabButton(
                note,
                is_active=(note['id'] == active_id),
                on_activate=self.switch_note,
                on_close=self.close_note,
                on_rename=self.rename_note
            )
            self.tabs_box.append(tab)

    def switch_note(self, note_id):
        note = next((n for n in self.storage.data['notes'] if n['id'] == note_id), None)
        if not note:
            return

        self.current_note_id = note_id
        buffer = self.editor.get_buffer()
        buffer.set_text(note['content'] or '')
        self.storage.set_active(note_id)
        self.update_ui_for_note(note)
        self.rebuild_tabs()
        self.editor.grab_focus()

    def update_ui_for_note(self, note):
        title = note['title'] or 'Untitled'
        if note.get('pinned'):
            self.note_info.set_label(f'📌 {title}')
        else:
            self.note_info.set_label(title)

        text = note['content'] or ''
        chars = len(text)
        words = len(text.split()) if text.strip() else 0
        self.char_count.set_label(f'{chars} chars · {words} words')

    def on_text_changed(self, buffer):
        if self.current_note_id:
            text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
            self.storage.update_note(self.current_note_id, content=text)
            self.save_status.remove_css_class('saved')
            self.save_status.add_css_class('saving')
            self.save_status.set_label('Saving...')

    def create_note(self):
        idx = len(self.storage.data['notes']) + 1
        note = self.storage.create_note(f'Note {idx}')
        self.switch_note(note['id'])

    def close_note(self, note_id):
        if len(self.storage.data['notes']) <= 1:
            return
        self.storage.delete_note(note_id)
        self.switch_note(self.storage.active_note()['id'])

    def rename_note(self, note):
        dialog = Gtk.Dialog(title='Rename Note', transient_for=self, modal=True)
        dialog.add_css_class('glass-notepad')
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Rename', Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)

        box = dialog.get_content_area()
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        box.set_spacing(12)

        entry = Gtk.Entry()
        entry.add_css_class('editor')
        entry.set_text(note['title'] or 'Untitled')
        entry.set_placeholder_text('Note title')
        entry.connect('activate', lambda _: dialog.response(Gtk.ResponseType.OK))
        box.append(entry)

        dialog.connect('response', lambda d, r: self._on_rename_response(d, r, entry, note['id']))
        dialog.present()

    def _on_rename_response(self, dialog, response, entry, note_id):
        if response == Gtk.ResponseType.OK:
            new_title = entry.get_text().strip() or 'Untitled'
            self.storage.update_note(note_id, title=new_title)
            self.update_ui_for_note(self.storage.get_note(note_id))
            self.rebuild_tabs()
        dialog.destroy()

    def setup_shortcuts(self):
        controller = Gtk.EventControllerKey.new()
        controller.connect('key-pressed', self.on_key_pressed)
        self.add_controller(controller)

        # Escape to close (auto-arm after focus)
        def arm_close():
            self.connect('notify::is-active', lambda w, _p: w.hide_widget() if not w.is_active() else None)
            return False
        GLib.timeout_add(400, arm_close)

    def on_key_pressed(self, controller, keyval, keycode, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        shift = state & Gdk.ModifierType.SHIFT_MASK

        # Escape = hide
        if keyval == Gdk.KEY_Escape and not ctrl and not shift:
            self.hide_widget()
            return True

        if ctrl:
            if keyval == Gdk.KEY_n:  # Ctrl+N = new
                self.create_note()
                return True
            elif keyval == Gdk.KEY_s:  # Ctrl+S = save
                self.storage.flush()
                self.save_status.remove_css_class('saving')
                self.save_status.add_css_class('saved')
                self.save_status.set_label('Saved')
                return True
            elif keyval == Gdk.KEY_w:  # Ctrl+W = close tab
                if len(self.storage.data['notes']) > 1:
                    self.close_note(self.current_note_id)
                return True
            elif keyval == Gdk.KEY_Tab:  # Ctrl+Tab / Ctrl+Shift+Tab
                notes = self.storage.all_notes()
                if len(notes) > 1:
                    current_idx = next((i for i, n in enumerate(notes) if n['id'] == self.current_note_id), 0)
                    next_idx = (current_idx + (-1 if shift else 1)) % len(notes)
                    self.switch_note(notes[next_idx]['id'])
                return True
            elif Gdk.KEY_1 <= keyval <= Gdk.KEY_9:  # Ctrl+1-9
                notes = self.storage.all_notes()
                idx = keyval - Gdk.KEY_1
                if idx < len(notes):
                    self.switch_note(notes[idx]['id'])
                return True

        return False

    def hide_widget(self):
        self.set_visible(False)
        self.is_visible = False

    def show_widget(self):
        self.set_visible(True)
        self.is_visible = True
        self.present()
        self.editor.grab_focus()

    def toggle_widget(self):
        if self.is_visible:
            self.hide_widget()
        else:
            self.show_widget()


class NotepadApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='com.github.glass-notepad',
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = None

    def do_activate(self):
        if not self.window:
            self.window = GlassNotepad(self)
        self.window.present()

    def do_command_line(self, command_line):
        args = command_line.get_arguments()
        if len(args) > 1 and args[1] == 'toggle':
            if self.window:
                self.window.toggle_widget()
            else:
                self.activate()
                GLib.timeout_add(100, lambda: self.window.toggle_widget() if self.window else False)
            return 0
        self.activate()
        return 0


if __name__ == '__main__':
    app = NotepadApp()
    app.run(sys.argv)