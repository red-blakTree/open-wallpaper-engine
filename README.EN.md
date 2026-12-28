# Open Wallpaper Engine

<a href="README.md">中文 README</a> | <a href="README.RU.md">Russian README</a>

Made this for fun.

## Scene Renderer
Open source scene renderer, mostly for linux.  

- vulkan 1.1
- render graph for automatic pass dependencies

## Web Renderer
CEF-based host for web wallpapers.

## How to use

### Waywallen plugin
For Waywallen's Flatpak and AppImage builds, download the
`open-wallpaper-engine-*.zip` for your architecture from the
[Releases page](https://github.com/waywallen/open-wallpaper-engine/releases) and
install it from Waywallen's Plugins page.

If you built Waywallen yourself, [build and install the plugin](BUILD.md#plugin-bundle).
If you use a Linux distribution package, install its matching plugin package.

### Workshop downloads without Steam

Waywallen can discover Workshop wallpapers without the Steam desktop client.
Downloading still requires a Steam account that owns Wallpaper Engine: the
first SteamCMD login needs the password and Steam Guard code (and mobile
confirmation if enabled); SteamCMD caches the session afterwards.

Prerequisites: Python 3.10+, and either a system `steamcmd` or the repository's
`steamcmd_linux.tar.gz` (`--archive`). The bundled 32-bit binary needs 32-bit
glibc (`glibc-32bit` on openSUSE, `glibc.i686` on Fedora, `libc6:i386` on
Debian/Ubuntu).

```bash
# Extract the bundled SteamCMD (skip if a system steamcmd is installed)
mkdir -p ~/.cache/owe-download/steamcmd
tar -xzf steamcmd_linux.tar.gz -C ~/.cache/owe-download/steamcmd

# One-time login (Steam Guard mobile confirmation must be approved manually)
~/.cache/owe-download/steamcmd/steamcmd.sh +login 'your_account' +quit

# Download by ID or Workshop URL
python3 scripts/owe-download.py 824911868
python3 scripts/owe-download.py \
  'https://steamcommunity.com/sharedfiles/filedetails/?id=824911868'

# Download subscribed items recorded in appworkshop_431960.acf
python3 scripts/owe-download.py --sync

# Custom directory (the plugin reads the same OWE_DOWNLOAD_DIR variable)
export OWE_DOWNLOAD_DIR="$HOME/Wallpapers/WE"
python3 scripts/owe-download.py --sync

# Explicit directory, bundled archive, or Flatpak Waywallen data directory
python3 scripts/owe-download.py --dir "$HOME/Wallpapers/WE" 824911868
python3 scripts/owe-download.py --archive ./steamcmd_linux.tar.gz --sync
python3 scripts/owe-download.py --flatpak --sync
```

Items are stored as `<id>/` directories under `$OWE_DOWNLOAD_DIR` (default
`$XDG_DATA_HOME/owe-wallpapers`, i.e. `~/.local/share/owe-wallpapers`).
Waywallen auto-detects that directory, watches libraries (60 s), and shows new
wallpapers automatically. Subscriptions do not trigger downloads by themselves;
run `--sync` manually or from a timer. `--flatpak` keeps downloads, cache, and
SteamCMD login state under `~/.var/app/org.waywallen.waywallen/` so the Flatpak
Waywallen can read them without extra filesystem permissions; log in once with
`HOME="$HOME/.var/app/org.waywallen.waywallen"` for that mode.

### Standalone viewer
Extract the prebuilt ZIP and run the commands below from the extracted
directory. The bundle contains the same binaries for standalone preview and
Waywallen integration. For source builds, see [BUILD.md](BUILD.md).

`owe-scene` loads a Wallpaper Engine `scene.pkg` directly. Pass the
Wallpaper Engine `assets/` directory and the scene file:

```bash
./bin/owe-scene \
    "/path/to/steamapps/common/wallpaper_engine/assets" \
    "/path/to/steamapps/workshop/content/431960/<id>/scene.pkg"
```

Flags (see `owe-scene --help`):

| Flag | Default | Description |
|------|---------|-------------|
| `-R, --resolution WxH` | `1280x720` | window size, e.g. `1920x1080` |
| `-f, --fps N`          | `15`       | render fps |
| `-M, --msaa N`         | `1`        | MSAA samples for the screen RT (1/2/4/8/16; `1` = off) |
| `-C, --cache-path DIR` | XDG cache  | shader cache directory |
| `-V, --valid-layer`    | off        | enable Vulkan validation layers |
| `-G, --graphviz`       | off        | dump render graph to `graph.dot` |


`owe-web` is the CEF-backed HTML/JS counterpart and uses Vulkan for presentation.
Keep the bundled CEF runtime alongside the executable:

```bash
./bin/weweb/owe-web \
    "/path/to/steamapps/workshop/content/431960/<id>" \
    --width 1920 --height 1080
```

## Feature list

- [x] Layer
	- [x] Image
	- [x] Composition / Fullscreen
	- [x] Text
- [x] Effect
    - [x] Basic
	- [x] Mouse position with delay
	- [x] Parallax
    - [x] Depth Parallax
	- [x] ColorBlendMode
	- [x] PBR light
	- [x] Global bloom
- [x] Camera
	- [x] Zoom
	- [x] Shake
	- [x] Path
- [x] Audio
	- [x] Loop
	- [x] Random
	- [x] Visualization
- [x] Particle System
	- [x] Renderers
	- [x] Emitters
	- [x] Initializers
	- [x] Operators
	- [x] Control Points
        - [x] Mouse Follow
	- [x] Children
    - [x] Audio Response
- [x] Puppet
    - [x] Mesh
    - [x] Skeleton
    - [x] Animation
	- [x] Attachments (MDAT)
	- [x] Mesh masks
	- [x] Interactive
    - [ ] Bone simulation
	- [ ] Shape Animations
- [X] 3D model
- [x] Scenescript  
- [x] User Properties

## License

[GPL-2.0-only](LICENSE)
