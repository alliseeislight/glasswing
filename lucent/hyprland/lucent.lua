-- Lucent — add these lines to your Hyprland Lua config.

-- components/binds.lua
hl.bind("SUPER + SPACE", hl.dsp.exec_cmd("lucent toggle"))
hl.bind("SUPER + Escape", hl.dsp.exec_cmd("lucent hide"))

-- components/glass.lua (real frosted-glass blur)
hl.layer_rule({ match = { namespace = "lucent" }, blur = true, ignore_alpha = 0.2 })

-- components/autostart.lua, inside the hyprland.start callback
hl.exec_cmd("lucent")
