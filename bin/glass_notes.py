#!/usr/bin/python3
import gi, json, os
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

DATA = os.path.expanduser("~/.local/share/glass-notes/notes.json")
os.makedirs(os.path.dirname(DATA), exist_ok=True)

def load():
    try:
        with open(DATA) as f:
            return json.load(f)
    except Exception:
        return [{"title": "Note 1", "text": ""}]

notes = load()
window = Gtk.Window(title="Glass Notes")
window.set_default_size(620, 440)
window.set_position(Gtk.WindowPosition.CENTER)
window.set_keep_above(True)
window.set_type_hint(3)
window.connect("destroy", Gtk.main_quit)

css = Gtk.CssProvider()
css.load_from_data(b"""
window { background: rgba(20,22,25,0.94); color: #eeeeee; }
headerbar, box { background: transparent; }
button { background: rgba(255,255,255,0.09); color: #eeeeee;
         border: 1px solid rgba(255,255,255,0.12); border-radius: 9px;
         padding: 6px 12px; }
notebook tab { background: rgba(255,255,255,0.07); padding: 8px; }
textview { background: rgba(255,255,255,0.025); color: #eeeeee;
           padding: 14px; font-size: 14px; }
""")
Gtk.StyleContext.add_provider_for_screen(
    window.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
)

root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
root.set_margin_top(12); root.set_margin_bottom(12)
root.set_margin_start(12); root.set_margin_end(12)
window.add(root)

bar = Gtk.Box(spacing=8)
root.pack_start(bar, False, False, 0)
tabs = Gtk.Notebook()
root.pack_start(tabs, True, True, 0)

def save():
    result = []
    for i in range(tabs.get_n_pages()):
        page = tabs.get_nth_page(i)
        buf = page.get_buffer()
        result.append({
            "title": tabs.get_tab_label_text(page),
            "text": buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
        })
    with open(DATA, "w") as f:
        json.dump(result, f, indent=2)

def changed(buf):
    GLib.timeout_add(500, save)

def add_note(title="New note", content=""):
    view = Gtk.TextView()
    view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    view.get_buffer().set_text(content)
    view.get_buffer().connect("changed", changed)
    scroll = Gtk.ScrolledWindow()
    scroll.add(view)
    label = Gtk.Label(label=title)
    tabs.append_page(scroll, label)
    tabs.set_tab_reorderable(scroll, True)
    tabs.set_current_page(tabs.page_num(scroll))
    save()

def new_note(_):
    add_note("New note")

def delete_note(_):
    page = tabs.get_current_page()
    if page >= 0:
        tabs.remove_page(page)
        if tabs.get_n_pages() == 0:
            add_note("Note 1")
        save()

new_btn = Gtk.Button(label="+ New")
new_btn.connect("clicked", new_note)
bar.pack_start(new_btn, False, False, 0)

del_btn = Gtk.Button(label="Delete")
del_btn.connect("clicked", delete_note)
bar.pack_start(del_btn, False, False, 0)

for note in notes:
    add_note(note.get("title", "Note"), note.get("text", ""))

window.show_all()

Gtk.main()
