local project_util = import("wallpaper_engine.project")
local workshop = import("wallpaper_engine.workshop")

local M = {}

function M.download_dir(ctx)
    local env = ctx.env or function() return nil end
    local custom = env("OWE_DOWNLOAD_DIR")
    if type(custom) == "string" and custom ~= "" then
        return project_util.normalize_root(custom)
    end
    local data = env("XDG_DATA_HOME")
    if type(data) ~= "string" or data == "" then
        local home = env("HOME") or ""
        if home == "" then return nil end
        data = home .. "/.local/share"
    end
    return project_util.normalize_root(data .. "/owe-wallpapers")
end

function M.auto_detect(ctx)
    local home = ctx.env("HOME") or ""
    local candidates = {}
    if home ~= "" then
        candidates = {
            home .. "/.steam/steam",
            home .. "/.local/share/Steam",
            home .. "/.var/app/com.valvesoftware.Steam/data/Steam",
        }
    end
    local found, seen = {}, {}
    local function add(root)
        -- ~/.steam/steam is usually a symlink to ~/.local/share/Steam.
        local key = ctx.fs.canonicalize and ctx.fs.canonicalize(root) or root
        key = key or root
        if not seen[key] then
            seen[key] = true
            table.insert(found, root)
        end
    end
    for _, root in ipairs(candidates) do
        if ctx.fs.exists(root .. project_util.WORKSHOP)
            or ctx.fs.exists(root .. project_util.PROJECTS_REL) then
            add(root)
        end
    end
    local downloads = M.download_dir(ctx)
    if downloads and ctx.fs.exists(downloads) then
        add(downloads)
    end
    return found
end

local function scan_container(
    ctx, resolver, steam_root, container, name_prefix, is_workshop, entries, resolve_presets
)
    if not ctx.fs.exists(container) then return end
    local presets = is_workshop
    if resolve_presets ~= nil then presets = resolve_presets end
    for _, dir in ipairs(ctx.fs.list_dirs(container)) do
        local id = ctx.fs.basename(dir) or dir
        local resolved, err = resolver.scan(dir, steam_root, presets)
        if resolved then
            local project = resolved.manifest
            local external_id = is_workshop and workshop.subscription_id(id) or nil
            table.insert(entries, {
                name = (project and project.title) or (name_prefix .. id),
                wp_type = resolved.wp_type,
                resource = resolved.resource,
                preview = project_util.pick_preview(ctx, dir, project),
                library_root = steam_root,
                description = project and project.description or nil,
                tags = (project and project.tags) or {},
                content_rating = project and project.contentrating or nil,
                external_id = external_id,
                update_available = is_workshop and workshop.update_available(id, steam_root) or false,
                web_url = external_id and
                    ("https://steamcommunity.com/sharedfiles/filedetails/?id=" .. external_id) or nil,
                -- Steam measured the item when it unpacked it; without that the
                -- daemon stats `resource` alone and calls a web wallpaper's
                -- directory inode the size of the wallpaper.
                size = is_workshop and workshop.size(id) or nil,
                metadata = {},
            })
        elseif err then
            ctx.log("wallpaper_engine: skipping Workshop preset " .. id .. ": " .. err)
        end
    end
end

function M.scan(ctx)
    local entries = {}

    local roots = {}
    for _, library in ipairs(ctx.libraries()) do
        table.insert(roots, project_util.normalize_root(library))
    end
    -- Steam's own record decides which Workshop directories are subscriptions;
    -- read it once per scan, before any entry asks about its id.
    workshop.refresh(ctx, roots)
    local resolver = project_util.resolver(ctx)
    local downloads = M.download_dir(ctx)
    local scanned_downloads = false

    for _, steam_root in ipairs(roots) do
        if downloads and steam_root == downloads then
            if not scanned_downloads then
                -- Flat download directory: resolve presets, but keep Steam
                -- subscription metadata (external_id, size, updates) off.
                scan_container(ctx, resolver, steam_root, downloads, "", false, entries, true)
                scanned_downloads = true
            end
        else
            local content = steam_root .. project_util.WORKSHOP
            if not ctx.fs.exists(content) then
                ctx.log("wallpaper_engine: no WE workshop under " .. steam_root)
            else
                scan_container(ctx, resolver, steam_root, content, "Workshop ", true, entries)
            end
            for _, name in ipairs(project_util.LOCAL_DIRS) do
                scan_container(
                    ctx,
                    resolver,
                    steam_root,
                    steam_root .. project_util.PROJECTS_REL .. "/" .. name,
                    "",
                    false,
                    entries
                )
            end
        end
    end
    if downloads and not scanned_downloads then
        scan_container(ctx, resolver, downloads, downloads, "", false, entries, true)
    end

    ctx.log("wallpaper_engine: " .. #entries .. " wallpapers")
    return entries
end

return M
