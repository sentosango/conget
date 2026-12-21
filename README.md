# Conget

Простая CLI библиотека для получения веб-контента с плагинной архитектурой. Conget предоставляет несколько специализированных утилит для фетчинга контента из разных источников, а также MCP сервер для интеграции с AI-агентами.

## Возможности

- **Множество фетчеров:**
  - Универсальный фетчер для любых веб-страниц (trafilatura)
  - GitHub репозитории (README.md)
  - Сериалы с MyShows.me
  - Публичные записи и стены VK

- **Несколько форматов вывода:** html, markdown, text, json, xmltei, csv

- **Единая CLI** с автоматическим выбором подходящего фетчера

- **MCP сервер** для интеграции с AI-агентами (Claude Code и др.)

- **Плагины сторонних разработчиков** через Python entry-points

- **Library API** для программного использования

## Установка

```bash
# Требуется uv (https://docs.astral.sh/uv/)
uv tool install .
```

## Использование

### Основная CLI

```bash
# Автоматический выбор фетчера по URL
conget https://example.com
conget https://github.com/user/repo
conget https://myshows.me/view/70013/
conget https://t.me/durov/352
conget https://vk.ru/wall-203344290_1006

# С указанием формата
conget https://example.com --format markdown
conget https://example.com --format json

# С указанием конкретного фетчера
conget https://example.com --fetcher default-trafilatura

# Подробный лог
conget https://example.com --verbose
```

#### Команды

```bash
# Получить контент
conget fetch <url> [--format <fmt>] [--fetcher <name>]

# Показать все доступные фетчеры
conget list [--format <fmt>]

# Проанализировать URL и показать подходящие фетчеры
conget analyze <url1> <url2> ...

# Запустить MCP сервер
conget mcp
```

### Запрос без кеша

Флаг `--no-cache` получает свежий ответ для одного вызова. Он не читает, не обновляет и не удаляет существующий кеш.

```bash
conget fetch https://example.com --no-cache
conget-telegram-post https://t.me/durov/352 --no-cache
```

### Специализированные CLI

Каждый фетчер имеет собственную CLI:

```bash
# Универсальный фетчер
conget-default-trafilatura https://example.com --format markdown

# GitHub репозитории
conget-github-repo https://github.com/user/repo

# MyShows сериалы
conget-myshows-show https://myshows.me/view/70013/

# MyShows фильмы
conget-myshows-movie https://myshows.me/movie/331468/

# Telegram посты
conget-telegram-post https://t.me/durov/352

# Лента публичного Telegram-канала
conget-telegram-feed https://t.me/deksden_notes --format json

# Публичная запись VK
conget-vk-post https://vk.ru/wall-203344290_1006 --format json

# Публичная стена VK
conget-vk-wall https://vk.ru/kodimua --format json
```

### Ленты публичных Telegram-каналов

`telegram-feed` принимает ссылку вида `https://t.me/<канал>` или `https://t.me/s/<канал>` и читает одну страницу публичной веб-ленты без входа. Для ссылки на отдельный пост по-прежнему используется `telegram-post`.

```bash
conget fetch https://t.me/deksden_notes -F telegram-feed --format json
conget-telegram-feed https://t.me/deksden_notes --format json \
  --options '{"continuation":"https://t.me/s/deksden_notes?before=1633"}'
```

Вместо примера `continuation` подставьте значение из предыдущего ответа без изменений. Это ссылка на более старую страницу того же канала или `null`, если страница не содержит такого перехода. Не передавайте `null` обратно: это не запрос следующей страницы.

JSON содержит `url`, `posts` и `continuation`. У каждого поста есть ID, ссылка, дата в UTC, доступный текст и `content_status`: `available` — текст получен, `unavailable` — веб-лента предлагает открыть пост в приложении, `no_text` — текстовых данных в карточке нет. Для двух последних вариантов `text` равен `null`. Вложения и скрытое содержимое не загружаются. Markdown и обычный текст также содержат ссылки и отметки о недоступном тексте. Нераспознанная страница возвращает ошибку, а не пустой список.

В JSON обоих Telegram-фетчеров `is_forwarded` показывает, пометил ли Telegram запись как пересылку. При `true` поле `forwarded_from` содержит `name` (имя автора или канала) и `url` (прямая ссылка на оригинал); если Telegram их не показывает, соответствующее значение равно `null`. При `false` всё поле `forwarded_from` равно `null`: это означает, что отметки о пересылке нет, а не что авторство подтверждено. У отдельного поста и записи в ленте одинаковый блок Markdown и текста: `Channel`, `URL`, `Date`, `Forwarded from:` (для пересылки) и текст с исходными абзацами. В JSON ленты сохраняется точное время публикации. `url` самого поста по-прежнему указывает на запись в текущем канале.

### Публичные записи VK

Оба фетчера VK принимают HTTPS-ссылки на `vk.ru` и `vk.com`, включая варианты с `m.` и `www.`. До первого запроса Conget заменяет домен на `vk.ru`. Например, `https://m.vk.com/wall-203344290_1006` откроется как `https://vk.ru/wall-203344290_1006`.

Фетчер получает одну публичную запись по прямой ссылке `https://vk.ru/wall-123_45` или `https://vk.com/wall123_45`. Также можно передать ссылку с параметром `w` на странице сообщества, профиля, стены, главной странице или в ленте. Значение `w` может быть URL-кодированным. Поддерживается суффикс `/all`. Фетчер открывает `https://vk.ru/wall<owner>_<id>`. Если ссылка содержит `reply` или `thread`, он возвращает саму запись без комментариев.

```bash
conget-vk-post 'https://vk.com/kodimua?w=wall-203344290_1006' --format markdown
conget fetch https://vk.ru/wall-203344290_1006 --format json
```

Доступны форматы `markdown`, `text` и `json`. JSON и метаданные содержат `id`, `owner_id`, `url`, `text`, `author` и `date`: дата приводится к ISO 8601 в UTC с суффиксом `Z`, отсутствующие необязательные данные имеют значение `null`. Markdown и текст содержат ссылку, текст и доступные автора и дату.

Фетчер работает без входа и токена. Он сверяет ID записи и владельца стены с учётом знака (минус у сообщества). Комментарии и вложения не загружаются. Для стены целиком Conget выбирает `vk-wall`. Ссылки на видео, ссылки с параметром `z` и неоднозначные ссылки `vk-post` не обрабатывает.

При проверке 17 декабря 2026 года VK отдал текст [записи сообщества](https://vk.ru/wall-203344290_1006) в данных `wall.getById`, а [личной записи](https://vk.ru/wall1_2442097) — в HTML-блоке `PostContentContainer`. Даже при HTTP 200 текст доступен не всегда. У [записи без текста](https://vk.ru/wall1_2422169) поле `text` было пустым, а для `wall-203344290_999999999` VK вернул пустой список записей. В обоих случаях, как и при недоступной записи, фетчер сообщает об ошибке (`FetchError`).

```python
from src.fetchers.vk_post import VKPostFetcher

result = VKPostFetcher().fetch("https://vk.ru/wall-203344290_1006", "json")
```

### Публичные стены VK

Для сообщества укажите `wall-123`, `club123`, `public123`, `event123` (мероприятие) или короткое имя, например [kodimua](https://vk.ru/kodimua). Для открытой личной стены используйте `wall123` или ссылку на профиль `id123`, которая преобразуется в адрес стены. Фетчер заменяет `vk.com` на `vk.ru` до первого запроса и работает без входа и токена. Ссылки на видео не поддерживаются.

По ссылке на запись Conget по умолчанию выбирает `vk-post`. Чтобы получить стену по той же ссылке, укажите `--fetcher vk-wall`. Для `wall-123_45`, `/?w=wall-123_45` и `/feed?w=wall-123_45` фетчер откроет стену `wall-123`. Если в пути уже указано имя или ID стены, `vk-wall` использует его, даже когда параметр `w` указывает на запись с другой стены.

```bash
conget fetch 'https://vk.com/kodimua?w=wall-203344290_1006'
conget fetch 'https://vk.com/kodimua?w=wall-203344290_1006' --fetcher vk-wall
```

```bash
conget fetch https://vk.ru/wall-203344290 --format json --options '{"skip_pinned": true}'
```

Фетчер возвращает все читаемые посты полученной страницы. Опция `skip_pinned` по умолчанию выключена. При `true` записи с признаком закрепления пропускаются; если тот же пост встречается без этого признака в хронологической ленте, он остаётся в выдаче. Фетчер сохраняет порядок записей ВК, удаляет дубликаты внутри страницы и оставляет записи с пустым текстом. Отбор по дате делает вызывающий код, если ему нужно проверить период, а не одну страницу.

#### Следующая страница

Без опции `continuation` фетчер запрашивает первую страницу. Для следующей передайте в этой опции **весь объект `continuation`** из предыдущего JSON-ответа. Один вызов делает один HTTP-запрос. Цикл, дедупликация между страницами и проверка периода остаются у вызывающего кода.

В JSON помимо `url`, `posts` и `complete` есть `pagination_status`:

- `more`: поле `continuation` содержит объект для следующего вызова.
- `end`: конец стены подтверждён, `continuation` равно `null`.
- `unavailable`: продолжение неизвестно или часть записей не удалось прочитать, `continuation` равно `null`. Это не подтверждение конца стены.

`complete` означает, что текущий ответ охватывает стену целиком, а не то, что клиент завершил постраничный обход. Markdown и обычный текст не содержат служебного объекта. В нём есть временный гостевой токен ВК: обрабатывайте объект в памяти и передавайте как есть. JSON-ответы `vk-wall` не записываются в кэш. Если токен истёк, запросите первую страницу заново.

При HTTP 429 обе CLI-команды завершаются с кодом `75`, оставляют stdout пустым и пишут `rate_limited: HTTP 429` в stderr. Если ВК прислал корректный `Retry-After` (число секунд или HTTP-дату), строка дополнительно содержит `retry_after_seconds=<число>`. Это не зависит от формата вывода. Python API возбуждает `RateLimitError` с полем `retry_after_seconds` (`None`, если неизвестно). Conget не ждёт и не повторяет запрос сам.

```python
import json

from src.fetchers.vk_wall import VKWallFetcher

url = "https://vk.ru/kodimua"
fetcher = VKWallFetcher()
first = json.loads(fetcher.fetch(url, "json").content)
if first["pagination_status"] == "more":
    second = json.loads(fetcher.fetch(
        url, "json", fetch_options={"continuation": first["continuation"]},
    ).content)
```

17 декабря 2026 года на стене Сележей HTML-адреса с разными смещениями возвращали одни и те же 10 ID. Веб-метод ВК с гостевым токеном из первой страницы и выданными ВК курсорами вернул две разные порции по 10 новых записей, без браузера, аккаунта и cookies ([#9](https://github.com/sentosango/conget/issues/9)). Гостевой токен не сохранялся. Если ВК отдаёт страницу без читаемых данных, фетчер сообщает об ошибке.

### Library API

```python
from src.conget import Conget

conget = Conget()

# Получить контент
content = conget.fetch("https://example.com", format="markdown")

# Проанализировать URL
info = conget.analyze_url("https://github.com/user/repo")

# Список всех фетчеров
fetchers = conget.list_fetchers()

# Выбрать лучший фетчер для URL
fetcher_name = conget.select_fetcher("https://example.com")
```

### MCP сервер

Conget предоставляет MCP сервер для интеграции с AI-агентами. Настройте в `.mcp.json` или настройках MCP-клиента:

```json
{
  "conget": {
    "command": "conget",
    "args": ["mcp"]
  }
}
```

**Доступные инструменты:**
- `fetch` — получить контент с URL
- `analyze` — проанализировать URL и показать доступные фетчеры

## Конфигурация

Файл конфигурации создается автоматически при первом запуске:
```
~/.config/conget/config.toml
```

### Общие настройки

```toml
[general]
default_format = "markdown"  # Формат по умолчанию
```

### Настройки фетчеров

#### Default trafilatura fetcher

```toml
[default-trafilatura]
include_comments = true      # Включать комментарии
include_tables = true        # Включать таблицы
include_images = true        # Включать изображения
include_formatting = true   # Включать форматирование
include_links = true        # Включать ссылки
with_metadata = true        # Включать метаданные
no_ssl = false             # Отключить SSL проверку
```

#### GitHub fetcher

```toml
[github-repo]
prefer_branch = "main"      # Предпочитаемая ветка (main или master)
```

#### MyShows fetcher

```toml
[myshows-show]
timeout = 30               # Таймаут запросов (секунды)
```

## Доступные форматы

| Формат | Описание | Поддержка по фетчерам |
|---------|-----------|----------------------|
| html | Исходный HTML | default-trafilatura |
| markdown | Markdown формат | default-trafilatura, github-repo, myshows-show, myshows-movie, telegram-post, vk-post, vk-wall |
| text | Чистый текст без форматирования | default-trafilatura, github-repo, myshows-show, myshows-movie, telegram-post, vk-post, vk-wall |
| json | JSON структура | default-trafilatura, github-repo, myshows-show, myshows-movie, telegram-post, vk-post, vk-wall |
| xmltei | XML TEI формат | default-trafilatura |
| csv | CSV формат | default-trafilatura |

## Создание собственных фетчеров

```python
from src.core.interfaces import BaseFetcher
from src.core.types import FetcherMetadata, FetchResult

class MyFetcher(BaseFetcher):
    @property
    def metadata(self) -> FetcherMetadata:
        return FetcherMetadata(
            name="my-fetcher",
            description="Описание вашего фетчера",
            is_special=True,  # True для специализированных фетчеров
            supported_formats=["markdown", "text"],
        )

    def can_fetch(self, url: str) -> bool:
        # Проверьте, может ли фетчер обработать этот URL
        return "example.com" in url

    def fetch(self, url: str, output_format: str) -> FetchResult:
        # Получите контент
        content = "..."
        return FetchResult(
            content=content,
            url=url,
            output_format=output_format,
            fetcher_name=self.metadata.name,
        )
```

Зарегистрируйте фетчер в `pyproject.toml`:

```toml
[project.entry-points."conget.fetchers"]
my-fetcher = "src.fetchers.my_fetcher:MyFetcher"
```

## Структура проекта

```
.                              # Project root
├── pyproject.toml             # Конфигурация проекта и entry-points
├── src/
│   ├── conget.py              # Library API
│   ├── cli/                   # Команды CLI
│   ├── core/                  # Базовые модули
│   └── fetchers/              # Реализации фетчеров
├── README.md
├── AGENTS.md
└── TODO.md
```

## Известные проблемы

### YouTube фетчеры

Фетчеры `youtube-video` и `youtube-playlist` возвращают контент на оригинальном языке, вне зависимости от указанной опции языка в конфигурации.

Это связано с ограничением библиотеки `yt-dlp`, которая используется для этих фетчеров. Опция остаётся в конфигурации в надежде на то, что проблема будет исправлена в будущих версиях yt-dlp.

Связанные ресурсы:
- [Issue в репозитории conget](https://github.com/sentosango/test_conget/issues/5)
- [Issue в репозитории yt-dlp](https://github.com/yt-dlp/yt-dlp/issues/13363)

## Лицензия

MIT

## Разработка

```bash
# Создать виртуальное окружение и установить зависимости
uv sync

# Запуск команд
uv run conget --help
uv run pytest
```

## Дополнительная информация

- Описание архитектуры: `.ai-factory/DESCRIPTION.md`
- Карта проекта: `AGENTS.md`
- Дорожная карта: `.ai-factory/ROADMAP.md`
- Идеи для новых фетчеров: `TODO.md`
