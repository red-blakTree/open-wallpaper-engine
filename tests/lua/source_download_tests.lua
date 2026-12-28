local source = assert(arg[1], "plugin directory required")

local logs, refreshed = {}, nil
local workshop = {
    refresh = function(_, roots) refreshed = roots end,
    subscription_id = function(id) return id end,
    update_available = function() return true end,
    size = function() return 123 end,
}
local project_mod = assert(loadfile(source .. "/wallpaper_engine/project.lua"))()
function import(name)
    if name == "wallpaper_engine.project" then return project_mod end
    assert(name == "wallpaper_engine.workshop")
    return workshop
end
local source_mod = assert(loadfile(source .. "/wallpaper_engine/source.lua"))()

local HOME = "/home/u"
local FLAT = HOME .. "/.local/share/owe-wallpapers"
local STEAM = HOME .. "/.local/share/Steam"
local STEAM_ALIAS = HOME .. "/.steam/steam"
local CONTENT = "/steamapps/workshop/content/431960"

local dirs, files, manifests = {}, {}, {}
local function ensure_dir(path)
    if not path or path == "" or dirs[path] then return end
    ensure_dir(path:match("^(.*)/"))
    dirs[path] = true
end
local function add_file(path)
    ensure_dir(path:match("^(.*)/"))
    files[path] = true
end
local function add_manifest(path, manifest)
    ensure_dir(path:match("^(.*)/"))
    manifests[path] = manifest
end

add_manifest(FLAT .. "/100/project.json", { title = "Flat Scene" })
add_file(FLAT .. "/100/scene.pkg")
add_file(FLAT .. "/100/preview.jpg")
add_manifest(FLAT .. "/200/project.json", { title = "Flat Web", type = "web" })
add_manifest(FLAT .. "/300/project.json", {
    title = "Flat Preset", dependency = "100", preset = { speed = 2 },
})

add_manifest(STEAM .. CONTENT .. "/400/project.json", {
    title = "Steam Preset", dependency = "100", preset = {},
})
add_manifest(STEAM .. CONTENT .. "/401/project.json", { title = "Steam Scene" })
add_file(STEAM .. CONTENT .. "/401/scene.pkg")
ensure_dir(STEAM_ALIAS .. CONTENT)

local env = {}
local libraries = {}
local ctx = {
    env = function(name) return env[name] end,
    log = function(message) logs[#logs + 1] = message end,
    libraries = function() return libraries end,
    json = { parse = function(content) return manifests[content] end },
    fs = {
        basename = function(path) return path:match("[^/]+$") end,
        parent = function(path) return path:match("^(.*)/") end,
        extension = function(path) return path:match("%.([^./]+)$") end,
        exists = function(path) return dirs[path] or files[path] or manifests[path] or false end,
        read = function(path) if manifests[path] then return path end end,
        glob = function() return {} end,
        canonicalize = function(path)
            if path == STEAM_ALIAS then return STEAM end
            return path
        end,
        list_dirs = function(container)
            local result = {}
            local prefix = container .. "/"
            for path in pairs(dirs) do
                if path:sub(1, #prefix) == prefix then
                    local rest = path:sub(#prefix + 1)
                    if rest ~= "" and not rest:find("/", 1, true) then
                        result[#result + 1] = path
                    end
                end
            end
            table.sort(result)
            return result
        end,
    },
}

-- Flat download directory resolution: OWE_DOWNLOAD_DIR > XDG_DATA_HOME > HOME.
env = { HOME = HOME, XDG_DATA_HOME = "/xdg/data", OWE_DOWNLOAD_DIR = FLAT .. "/" }
assert(source_mod.download_dir(ctx) == FLAT)
env = { HOME = HOME, XDG_DATA_HOME = "/xdg/data" }
assert(source_mod.download_dir(ctx) == "/xdg/data/owe-wallpapers")
env = { HOME = HOME }
assert(source_mod.download_dir(ctx) == HOME .. "/.local/share/owe-wallpapers")
env = {}
assert(source_mod.download_dir(ctx) == nil)
assert(source_mod.download_dir({}) == nil)

-- auto_detect appends an existing download directory after Steam roots and
-- deduplicates aliases through canonicalize.
env = { HOME = HOME, OWE_DOWNLOAD_DIR = FLAT }
local found = source_mod.auto_detect(ctx)
assert(#found == 2 and found[1] == STEAM_ALIAS and found[2] == FLAT)

env = { HOME = HOME, OWE_DOWNLOAD_DIR = STEAM }
found = source_mod.auto_detect(ctx)
assert(#found == 1 and found[1] == STEAM_ALIAS)

env = { HOME = HOME, OWE_DOWNLOAD_DIR = "/missing/owe" }
found = source_mod.auto_detect(ctx)
assert(#found == 1 and found[1] == STEAM_ALIAS)

-- A download directory still wins when HOME is unset.
env = { OWE_DOWNLOAD_DIR = FLAT }
found = source_mod.auto_detect(ctx)
assert(#found == 1 and found[1] == FLAT)

-- Flat directory entries behave like local wallpapers, while presets inside it
-- (and in Steam libraries) resolve dependencies from the flat layout.
env = { HOME = HOME, OWE_DOWNLOAD_DIR = FLAT }
libraries = { FLAT, STEAM }
logs = {}
local entries = source_mod.scan(ctx)
assert(#entries == 5)
assert(refreshed[1] == FLAT and refreshed[2] == STEAM)
local by_name = {}
for _, entry in ipairs(entries) do
    assert(not by_name[entry.name], "duplicate entry " .. entry.name)
    by_name[entry.name] = entry
end
for _, message in ipairs(logs) do
    assert(not message:find(FLAT, 1, true), message)
end

local flat_scene = by_name["Flat Scene"]
assert(flat_scene and flat_scene.wp_type == "scene")
assert(flat_scene.resource == FLAT .. "/100/scene.pkg")
assert(flat_scene.preview == FLAT .. "/100/preview.jpg")
assert(flat_scene.library_root == FLAT)
assert(flat_scene.external_id == nil and flat_scene.web_url == nil)
assert(flat_scene.update_available == false and flat_scene.size == nil)

local flat_web = by_name["Flat Web"]
assert(flat_web and flat_web.wp_type == "web" and flat_web.resource == FLAT .. "/200")
assert(flat_web.external_id == nil and flat_web.size == nil)

local flat_preset = by_name["Flat Preset"]
assert(flat_preset and flat_preset.wp_type == "scene")
assert(flat_preset.resource == FLAT .. "/300/project.json")
assert(flat_preset.external_id == nil and flat_preset.size == nil)

local steam_preset = by_name["Steam Preset"]
assert(steam_preset and steam_preset.wp_type == "scene")
assert(steam_preset.resource == STEAM .. CONTENT .. "/400/project.json")
assert(steam_preset.external_id == "400")
assert(steam_preset.web_url == "https://steamcommunity.com/sharedfiles/filedetails/?id=400")
assert(steam_preset.update_available == true and steam_preset.size == 123)

local resolved, err = project_mod.resolver(ctx).entry(flat_preset)
assert(resolved and not err)
assert(resolved.wp_type == "scene" and resolved.resource == FLAT .. "/100/scene.pkg")
assert(resolved.project_dir == FLAT .. "/100" and resolved.preset_dir == FLAT .. "/300")
assert(resolved.preset.speed == 2 and resolved.manifest.title == "Flat Scene")

-- The download directory is scanned once even when it is not a registered
-- library (auto_detect disabled or --dir path without OWE_DOWNLOAD_DIR).
libraries = { "/other" }
logs = {}
entries = source_mod.scan(ctx)
assert(#entries == 3)
for _, entry in ipairs(entries) do
    assert(entry.external_id == nil and entry.size == nil)
end

print("source download tests passed")
