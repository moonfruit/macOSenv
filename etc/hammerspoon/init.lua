local paths = require("paths")

---
--- Load EmmyLua
---
hs.loadSpoon("EmmyLua")

---
--- Reload config on change
---
Reloader = hs.pathwatcher.new(paths.home .. "/.hammerspoon", hs.reload):start()

---
--- Enable ipc module for `hs`
---
hs.ipc.cliSaveHistory(true)

--- Switch to English when a terminal app becomes active
require("terminal-input"):start()

---
--- Prevent nustore from creating some folders
---
-- local nutstore = require("nutstore")
-- nutstore.watchDirectory(paths.home .. "/NutstoreCloudBridge")
-- nutstore.watchDirectory(paths.home .. "/Nutstore Files")

---
--- Quit tunnelblick when connect to gingkoo wifi
--
-- local tunnelblick = require("tunnelblick"):start()

---
--- Launch HSTracker when Hearthstone is launching
---
-- hs.application.enableSpotlightForNameSearches(true)
-- require("hearthstone"):start()

---
--- Launch gost for virtual machines
---
-- local parallels = require("parallels")
-- parallels.forAddress("10.211.55.2", 7890):start()

--- Launch local server
-- local localserver = require("localserver").new("127.0.0.1"):start()

--- Monitor sing-box service
-- local singMonitor = require("sing-box")
