# Conget

Простая CLI библиотека для получения веб-контента с плагинной архитектурой. Conget предоставляет несколько специализированных утилит для фетчинга контента из разных источников, а также MCP сервер для интеграции с AI-агентами.

## Возможности

- **Множество фетчеров:**
  - Универсальный фетчер для любых веб-страниц (trafilatura)
  - GitHub репозитории (README.md)
  - Вакансии с HH.ru
  - Информация о работодателях с HH.ru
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
conget https://hh.ru/vacancy/123456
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

### Специализированные CLI

Каждый фетчер имеет собственную CLI:

```bash
# Универсальный фетчер
conget-default-trafilatura https://example.com --format markdown

# GitHub репозитории
conget-github-repo https://github.com/user/repo

# HH вакансии
conget-hh-vacancy https://hh.ru/vacancy/123456

# HH работодатели
conget-hh-employer https://hh.ru/employer/123456

# MyShows сериалы
conget-myshows-show https://myshows.me/view/70013/

# MyShows фильмы
conget-myshows-movie https://myshows.me/movie/331468/

# Telegram посты
conget-telegram-post https://t.me/durov/352

# Публичная запись VK
conget-vk-post https://vk.ru/wall-203344290_1006 --format json

# Публичная стена VK
conget-vk-wall https://vk.ru/kodimua --format json --options '{"limit": 2}'
```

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
conget fetch https://vk.ru/wall-203344290 --format json --options '{"limit": 2, "since": "2026-01-01T00:00:00Z"}'
```

Опция `limit` — положительное целое, по умолчанию 20. Опция `since` — дата ISO 8601 или Unix-время в секундах. Для даты без часового пояса используется UTC. Фильтр выбирает записи строго после указанного времени и пропускает записи без даты. Обрабатывается только одна доступная публичная страница. Фетчер сохраняет порядок записей VK, удаляет дубликаты по владельцу и ID и оставляет записи с пустым текстом.

JSON и метаданные содержат `url`, `posts`, `complete`. Каждая запись содержит `id`, `url`, `text`, `date` (ISO UTC или `null`), `author` (имя или `null`) и `is_pinned`. Канонические адреса имеют вид `https://vk.ru/wall-123` и `https://vk.ru/wall-123_456`. `complete` равно `false` при усечении или неизвестной полноте. В этом случае Markdown и текст содержат явное предупреждение о неполноте.

17 декабря 2026 года запросы [стены сообщества](https://vk.ru/wall-203344290) с `offset=0`, `2` и `20` возвращали одинаковые 10 ID, включая закреплённую запись. Поэтому фетчер не выдаёт маркер продолжения. Фильтр `since` не гарантирует, что в выборку попадут все новые записи. При проверке [личной стены](https://vk.ru/wall1) VK иногда возвращал страницу без читаемых данных. В таких случаях фетчер сообщает об ошибке.

```python
from src.fetchers.vk_wall import VKWallFetcher

result = VKWallFetcher().fetch("https://vk.ru/kodimua", "json", fetch_options={"limit": 2})
```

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

#### HH fetchers

```toml
[hh-vacancy]
timeout = 30               # Таймаут запросов (секунды)

[hh-employer]
timeout = 30               # Таймаут запросов (секунды)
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
| markdown | Markdown формат | default-trafilatura, github-repo, hh-vacancy, hh-employer, myshows-show, myshows-movie, telegram-post, vk-post, vk-wall |
| text | Чистый текст без форматирования | default-trafilatura, github-repo, hh-vacancy, hh-employer, myshows-show, myshows-movie, telegram-post, vk-post, vk-wall |
| json | JSON структура | default-trafilatura, github-repo, hh-vacancy, hh-employer, myshows-show, myshows-movie, telegram-post, vk-post, vk-wall |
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
