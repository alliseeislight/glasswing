#!/usr/bin/env python3
import json, os, subprocess, shutil
CFG=os.path.expanduser('~/.config/glass/mac-settings.json')
def run(*a):
    try: subprocess.run(a, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception: pass
def read(path, default='{}'):
    try:
        with open(path) as f: return f.read()
    except Exception: return default
def load():
    try:
        d=json.loads(read(CFG))
        return d if isinstance(d,dict) else {}
    except Exception: return {}
d=load()
# animations
a=d.get('animations',{})
perf=bool(a.get('performance',False))
anim = False if perf else bool(a.get('enabled',True))
blur = False if perf else bool(a.get('blur',True))
run('hyprctl','keyword','animations:enabled','1' if anim else '0')
run('hyprctl','keyword','decoration:blur:enabled','1' if blur else '0')
# night light
disp=d.get('display',{})
if disp.get('night_light') and shutil.which('hyprsunset'):
    t=str(int(disp.get('night_temp',4500)))
    run('pkill','hyprsunset')
    subprocess.Popen(['hyprsunset','-t',t], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
# dock delay/icon size applied when dock loads via shell.json; store for dock read
# appearance dark mode
ap=d.get('appearance',{})
dm=ap.get('dark_mode')
if dm is not None:
    scheme='prefer-dark' if dm else 'prefer-light'
    theme='Adwaita-dark' if dm else 'Adwaita'
    run('gsettings','set','org.gnome.desktop.interface','color-scheme',scheme)
    run('gsettings','set','org.gnome.desktop.interface','gtk-theme',theme)
