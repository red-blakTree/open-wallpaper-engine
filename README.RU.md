# Open Wallpaper Engine

<a href="README.md">中文 README</a> | <a href="README.EN.md">English README</a>

Создано ради интереса.

## Рендерер сцен

Открытый рендерер сцен, в основном для Linux.

- Vulkan 1.1
- граф рендеринга для автоматического определения зависимостей между проходами

## Веб-рендерер

Хост на основе CEF для веб-обоев.

## Использование

### Плагин Waywallen

Для версий Waywallen в форматах Flatpak и AppImage скачайте архив
`open-wallpaper-engine-*.zip` для своей архитектуры со
[страницы релизов](https://github.com/waywallen/open-wallpaper-engine/releases)
и установите его через раздел «Плагины» в Waywallen.

Если вы собирали Waywallen самостоятельно, [соберите и установите плагин](BUILD.md#plugin-bundle).
Если Waywallen установлен из репозитория дистрибутива, установите соответствующий пакет плагина.

### Загрузка из Мастерской без Steam

Waywallen может находить обои Мастерской без клиента Steam. Для загрузки
по-прежнему нужен аккаунт Steam с Wallpaper Engine: при первом входе в SteamCMD
потребуются пароль и код Steam Guard (и подтверждение в мобильном приложении,
если оно включено); далее SteamCMD кеширует сеанс.

Требуется Python 3.10+ и системный `steamcmd` либо `steamcmd_linux.tar.gz` из
репозитория (`--archive`). Встроенному 32-битному бинарному файлу нужна 32-битная
glibc (`glibc-32bit` в openSUSE, `glibc.i686` в Fedora, `libc6:i386` в
Debian/Ubuntu).

```bash
# Распакуйте встроенный SteamCMD (пропустите, если установлен системный steamcmd)
mkdir -p ~/.cache/owe-download/steamcmd
tar -xzf steamcmd_linux.tar.gz -C ~/.cache/owe-download/steamcmd

# Первый вход (подтверждение в приложении Steam Guard нужно одобрить вручную)
~/.cache/owe-download/steamcmd/steamcmd.sh +login 'your_account' +quit

# Загрузка по ID или ссылке на Мастерскую
python3 scripts/owe-download.py 824911868
python3 scripts/owe-download.py \
  'https://steamcommunity.com/sharedfiles/filedetails/?id=824911868'

# Загрузить подписки из appworkshop_431960.acf
python3 scripts/owe-download.py --sync

# Свой каталог (плагин читает ту же переменную OWE_DOWNLOAD_DIR)
export OWE_DOWNLOAD_DIR="$HOME/Wallpapers/WE"
python3 scripts/owe-download.py --sync

# Явный каталог, архив или каталог данных Flatpak-версии Waywallen
python3 scripts/owe-download.py --dir "$HOME/Wallpapers/WE" 824911868
python3 scripts/owe-download.py --archive ./steamcmd_linux.tar.gz --sync
python3 scripts/owe-download.py --flatpak --sync
```

Материалы сохраняются в подкаталоги `<id>/` внутри `$OWE_DOWNLOAD_DIR` (по
умолчанию `$XDG_DATA_HOME/owe-wallpapers`, то есть
`~/.local/share/owe-wallpapers`). Waywallen автоматически обнаруживает этот
каталог, следит за библиотеками (60 с) и показывает новые обои. Сама подписка не
запускает загрузку: `--sync` нужно запускать вручную или по таймеру. С `--flatpak`
загрузки, кеш и состояние входа SteamCMD хранятся в
`~/.var/app/org.waywallen.waywallen/`, поэтому Flatpak-версия Waywallen читает их
без дополнительных разрешений файловой системы; для этого режима выполните вход
с `HOME="$HOME/.var/app/org.waywallen.waywallen"`.

### Автономный просмотрщик

Распакуйте готовый ZIP-архив и выполните команды ниже из распакованного каталога.
В архиве находятся одни и те же исполняемые файлы для автономного просмотра и
интеграции с Waywallen. О сборке из исходников см. [BUILD.md](BUILD.md).

`owe-scene` загружает `scene.pkg` напрямую. Укажите каталог `assets/`
установленного Wallpaper Engine и файл сцены:

```bash
./bin/owe-scene \
    "/path/to/steamapps/common/wallpaper_engine/assets" \
    "/path/to/steamapps/workshop/content/431960/<id>/scene.pkg"
```

Параметры (см. `owe-scene --help`):

| Параметр | По умолчанию | Описание |
|-----------|--------------|----------|
| `-R, --resolution WxH` | `1280x720` | размер окна, например `1920x1080` |
| `-f, --fps N` | `15` | частота рендеринга в FPS |
| `-M, --msaa N` | `1` | число выборок MSAA для экранной целевой поверхности (1/2/4/8/16; `1` = выкл.) |
| `-C, --cache-path DIR` | кэш XDG | каталог кэша шейдеров |
| `-V, --valid-layer` | выкл. | включить слои валидации Vulkan |
| `-G, --graphviz` | выкл. | сохранить граф рендеринга в `graph.dot` |

`owe-web` использует CEF для HTML/JS и Vulkan для вывода изображения.
Оставьте файлы CEF из архива рядом с исполняемым файлом:

```bash
./bin/weweb/owe-web \
    "/path/to/steamapps/workshop/content/431960/<id>" \
    --width 1920 --height 1080
```

## Список возможностей

- [x] Слой
  - [x] Изображение
  - [x] Композиция / полноэкранный режим
  - [x] Текст
- [x] Эффекты
  - [x] Базовые
  - [x] Позиция мыши с задержкой
  - [x] Параллакс
  - [x] Параллакс глубины
  - [x] ColorBlendMode
  - [x] PBR-освещение
  - [x] Глобальное свечение
- [x] Камера
  - [x] Масштабирование
  - [x] Встряхивание
  - [x] Траектория
- [x] Аудио
  - [x] Зацикливание
  - [x] Случайный выбор
  - [x] Визуализация
- [x] Система частиц
  - [x] Рендереры
  - [x] Эмиттеры
  - [x] Инициализаторы
  - [x] Операторы
  - [x] Контрольные точки
  - [x] Следование за мышью
  - [x] Дочерние элементы
  - [x] Реакция на аудио
- [x] Puppet
  - [x] Сетка
  - [x] Скелет
  - [x] Анимация
  - [x] Привязки (MDAT)
  - [x] Маски сетки
  - [ ] Симуляция костей
  - [ ] Морфинг (MDMP)
- [x] 3D-модели
- [x] Scenescript
- [x] Пользовательские свойства

## Лицензия

[GPL-2.0-only](LICENSE)
