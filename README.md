# Open Wallpaper Engine

<a href="README.EN.md">English README</a> | <a href="README.RU.md">Russian README</a>

出于兴趣制作。

## 场景渲染器
开源场景渲染器，主要面向 Linux。

- Vulkan 1.1
- 渲染图（render graph），自动推导通道依赖

## 网页渲染器
基于 CEF 的网页壁纸宿主。

## 使用方法

### Waywallen 插件
对于 Waywallen 的 Flatpak 和 AppImage 版本，请从
[发布页面](https://github.com/waywallen/open-wallpaper-engine/releases)
下载对应架构的 `open-wallpaper-engine-*.zip`，然后在 Waywallen 的插件页面中安装。

如果你自行构建了 Waywallen，请[构建并安装插件](BUILD.md#plugin-bundle)。
如果你使用 Linux 发行版软件包，请安装对应的插件包。

### 无需 Steam 下载创意工坊内容

Waywallen 可以在不运行 Steam 桌面客户端的情况下发现创意工坊壁纸。
下载仍然需要一个拥有 Wallpaper Engine 的 Steam 账号：首次登录 SteamCMD
需要输入密码和 Steam Guard 验证码（如果启用了手机令牌，还需要在手机应用中确认）；
之后 SteamCMD 会缓存登录会话。

前置条件：Python 3.10+，以及系统自带的 `steamcmd` 或仓库中的
`steamcmd_linux.tar.gz`（`--archive`）。仓库自带的 32 位程序需要 32 位 glibc
（openSUSE 为 `glibc-32bit`，Fedora 为 `glibc.i686`，Debian/Ubuntu 为
`libc6:i386`）。

```bash
# 解压仓库自带的 SteamCMD（如果系统已安装 steamcmd 可跳过）
mkdir -p ~/.cache/owe-download/steamcmd
tar -xzf steamcmd_linux.tar.gz -C ~/.cache/owe-download/steamcmd

# 首次登录（Steam Guard 手机确认需手动批准）
~/.cache/owe-download/steamcmd/steamcmd.sh +login 'your_account' +quit

# 按 ID 或创意工坊链接下载
python3 scripts/owe-download.py 824911868
python3 scripts/owe-download.py \
  'https://steamcommunity.com/sharedfiles/filedetails/?id=824911868'

# 下载 appworkshop_431960.acf 中记录的订阅项目
python3 scripts/owe-download.py --sync

# 自定义目录（插件读取同一个 OWE_DOWNLOAD_DIR 环境变量）
export OWE_DOWNLOAD_DIR="$HOME/Wallpapers/WE"
python3 scripts/owe-download.py --sync

# 显式指定目录、使用仓库压缩包，或写入 Flatpak 版 Waywallen 的数据目录
python3 scripts/owe-download.py --dir "$HOME/Wallpapers/WE" 824911868
python3 scripts/owe-download.py --archive ./steamcmd_linux.tar.gz --sync
python3 scripts/owe-download.py --flatpak --sync
```

项目以 `<id>/` 目录的形式保存在 `$OWE_DOWNLOAD_DIR` 下（默认
`$XDG_DATA_HOME/owe-wallpapers`，即 `~/.local/share/owe-wallpapers`）。
Waywallen 会自动发现该目录，监听库变化（60 秒），并自动显示新壁纸。
订阅本身不会触发下载：请手动运行 `--sync`，或通过定时器运行。
`--flatpak` 会把下载内容、缓存和 SteamCMD 登录状态全部保存在
`~/.var/app/org.waywallen.waywallen/` 下，使 Flatpak 版 Waywallen
无需额外文件系统权限即可读取；该模式下需用
`HOME="$HOME/.var/app/org.waywallen.waywallen"` 完成首次登录。

<a id="standalone-viewer"></a>
### 独立查看器
解压预构建 ZIP，并在解压后的目录中运行下面的命令。压缩包中包含用于独立预览
和 Waywallen 集成的同一套可执行文件。从源码构建请参阅 [BUILD.md](BUILD.md)。

`owe-scene` 直接加载 Wallpaper Engine 的 `scene.pkg`。传入 Wallpaper Engine
的 `assets/` 目录和场景文件：

```bash
./bin/owe-scene \
    "/path/to/steamapps/common/wallpaper_engine/assets" \
    "/path/to/steamapps/workshop/content/431960/<id>/scene.pkg"
```

参数（详见 `owe-scene --help`）：

| 参数 | 默认值 | 说明 |
|------|---------|-------------|
| `-R, --resolution WxH` | `1280x720` | 窗口尺寸，例如 `1920x1080` |
| `-f, --fps N`          | `15`       | 渲染帧率 |
| `-M, --msaa N`         | `1`        | 屏幕渲染目标的 MSAA 采样数（1/2/4/8/16；`1` = 关闭） |
| `-C, --cache-path DIR` | XDG 缓存目录 | 着色器缓存目录 |
| `-V, --valid-layer`    | 关闭       | 启用 Vulkan 验证层 |
| `-G, --graphviz`       | 关闭       | 将渲染图导出为 `graph.dot` |


`owe-web` 是基于 CEF 的 HTML/JS 对应实现，使用 Vulkan 进行显示。
请将自带的 CEF 运行时放在可执行文件旁边：

```bash
./bin/weweb/owe-web \
    "/path/to/steamapps/workshop/content/431960/<id>" \
    --width 1920 --height 1080
```

## 功能列表

- [x] 图层
	- [x] 图像
	- [x] 合成 / 全屏
	- [x] 文本
- [x] 效果
    - [x] 基础
	- [x] 带延迟的鼠标位置
	- [x] 视差
    - [x] 深度视差
	- [x] ColorBlendMode
	- [x] PBR 光照
	- [x] 全局泛光
- [x] 相机
	- [x] 缩放
	- [x] 抖动
	- [x] 路径
- [x] 音频
	- [x] 循环
	- [x] 随机
	- [x] 可视化
- [x] 粒子系统
	- [x] 渲染器
	- [x] 发射器
	- [x] 初始化器
	- [x] 操作器
	- [x] 控制点
        - [x] 鼠标跟随
	- [x] 子对象
    - [x] 音频响应
- [x] Puppet
    - [x] 网格
    - [x] 骨骼
    - [x] 动画
	- [x] 附件（MDAT）
	- [x] 网格遮罩
	- [x] 交互
    - [ ] 骨骼模拟
	- [ ] 形状动画
- [X] 3D 模型
- [x] 场景脚本
- [x] 用户属性

## 许可证

[GPL-2.0-only](LICENSE)
