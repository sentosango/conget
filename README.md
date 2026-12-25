# ConGet

CLI и Python-библиотека для получения контента по URL. ConGet автоматически выбирает обработчик: универсальный для веб-страниц или специализированный для Telegram, ВКонтакте, GitHub, YouTube и MyShows.

## Быстрый старт

Установите из корня репозитория с помощью `uv` (Python 3.12+):

```bash
uv tool install .
```

```bash
conget https://t.me/durov/352
conget fetch https://example.com -F default-trafilatura -f markdown
```

В первой команде ConGet сам выбирает фетчер по URL. Во второй Trafilatura указана явно. Для обычных веб-страниц по умолчанию выбирается Defuddle, которому нужна отдельная команда `defuddle` в PATH. Если её нет, укажите `-F default-trafilatura`.

## Справочник команд

| Команда | Что делает |
| --- | --- |
| `conget fetch URL` или `conget URL` | Получает контент. |
| `conget list` | Показывает установленные фетчеры. |
| `conget analyze URL` | Показывает, какие фетчеры, форматы и параметры подходят для URL. |
| `conget config` | Показывает путь к конфигурации и добавляет недостающие настройки. |
| `conget mcp` | Запускает MCP-сервер. |

Параметры запроса: `-f` / `--format` выбирает формат, `-F` / `--fetcher` указывает конкретный фетчер, `--options` принимает JSON-объект с его настройками. `--no-cache` отключает чтение и запись кеша только для текущего вызова, не удаляя старые записи.

### Короткие ссылки

ConGet раскрывает ссылки с доменов `vk.cc`, `bit.ly`, `t.co` и `tinyurl.com` до выбора фетчера. Для остальных доменов дополнительного запроса нет.

Например, если ссылка с `vk.cc` ведёт на пост в Telegram, `conget fetch` выберет `telegram-post`. Команда `conget analyze` покажет целевой URL и подходящие фетчеры без загрузки целевой страницы. Формат, параметры и явно выбранный фетчер сохраняются. Если ссылка ведёт на другой сайт, `conget-telegram-post` сообщит, что адрес не подходит.

ConGet допускает до пяти HTTP-перенаправлений и останавливается на первом адресе за пределами списка сервисов. При цикле, недействительной ссылке или странице подтверждения без перенаправления команда сообщает об ошибке.

Если `vk.cc` возвращает ссылку на `away.php` с открытым целевым адресом в параметре `to`, ConGet извлекает его из заголовка ответа. Если VK возвращает только ключ `/cc?act=go`, команда сообщает, что адрес недоступен.

Для раскрытия ссылки ConGet подключается к сокращателю напрямую, без прокси и cookies. Он проверяет публичность IP-адресов каждого узла, включая цель. Допустимы только HTTP(S)-адреса без логина и пароля. Международные доменные имена должны быть в формате Punycode.

### Встроенные фетчеры

У каждого есть отдельная команда. Она принимает тот же URL и параметры `--format`, `--options`, `--no-cache`. В общей команде `conget fetch` используйте имя фетчера из первого столбца с флагом `-F`.

| Фетчер | Отдельная команда | Что получает |
| --- | --- | --- |
| `default-defuddle` | `conget-default-defuddle` | Основной текст веб-страницы через Defuddle. |
| `default-trafilatura` | `conget-default-trafilatura` | Основной текст веб-страницы через Trafilatura. |
| `default-md` | `conget-default-md` | Markdown по прямой ссылке на файл `.md`. |
| `github-repo` | `conget-github-repo` | README репозитория GitHub. |
| `youtube-video` | `conget-youtube-video` | Данные видео YouTube; `with_subs: true` добавляет доступные субтитры. |
| `youtube-playlist` | `conget-youtube-playlist` | Данные плейлиста YouTube и список роликов. |
| `myshows-show` | `conget-myshows-show` | Карточку сериала MyShows. |
| `myshows-movie` | `conget-myshows-movie` | Карточку фильма MyShows. |
| `telegram-post` | `conget-telegram-post` | Отдельный публичный пост Telegram. |
| `telegram-feed` | `conget-telegram-feed` | Страницу публичной ленты Telegram. |
| `vk-post` | `conget-vk-post` | Отдельную публичную запись VK. |
| `vk-wall` | `conget-vk-wall` | Страницу публичной стены VK. |

## Telegram: лента и пересылки

```bash
conget-telegram-post https://t.me/durov/352
conget-telegram-feed https://t.me/s/deksden_notes -f json
```

`telegram-post` читает отдельный публичный пост, `telegram-feed` — одну страницу публичной ленты. Для следующей страницы передайте значение `continuation` из JSON-ответа в `--options '{"continuation":"<ссылка из ответа>"}'`. При `null` продолжения нет.

В обоих фетчерах `is_forwarded` означает, что Telegram явно пометил запись как пересылку. `forwarded_from` содержит имя источника и ссылку на оригинал, если они доступны. Отсутствие пометки не подтверждает авторство. В Markdown и тексте обе команды показывают источник в поле `Forwarded from:` и сохраняют абзацы поста.

У записей в ленте `content_status` показывает, прочитан ли текст: `available`, `unavailable` (веб-превью недоступно) или `no_text` (текста нет). В постах без доступного текста поле `text` равно `null`.

## ВКонтакте: стены и репосты

```bash
conget-vk-post https://vk.ru/wall-203344290_1006 -f markdown
conget-vk-wall https://vk.ru/kodimua -f json
conget-vk-wall https://vk.ru/kodimua -f json --options '{"skip_pinned":true}'
```

`vk-post` читает одну публичную запись по ссылке `wall<владелец>_<запись>` или по параметру `w`. `vk-wall` читает одну страницу стены. Для сообщества подходит короткое имя или ссылка вида `club123`, `public123`, `event123` или `wall-123`; для открытой личной стены — `id123` или `wall123`. Варианты `vk.com`, `m.` и `www.` приводятся к `vk.ru`. Оба фетчера работают без входа; комментарии, ссылки на видео и закрытые записи не обрабатываются.

У репоста в `text` остаётся только его собственный комментарий. Оригинал вынесен в `original`: текст, ссылка, автор, дата и ссылки на доступные вложения. При `original.status: "unavailable"` запись репоста сохраняется даже без комментария. У обычных записей `is_repost: false`, `original: null`. Файлы вложений не скачиваются.

### Постраничная выдача стены

Передайте **весь объект** `continuation` из предыдущего ответа в `--options`. Один вызов читает одну страницу. JSON ленты не кешируется; объект продолжения содержит временный гостевой токен, его не следует записывать в логи.

- `pagination_status: "more"` — есть следующая страница.
- `pagination_status: "end"` — конец подтверждён.
- `pagination_status: "unavailable"` — продолжение получить не удалось; это не конец стены.

`complete` означает, что одна полученная страница охватила стену целиком. Если `vk-wall` получает HTTP 429, команда завершается с кодом `75` и не повторяет запрос сама; при наличии корректного `Retry-After` выводит `retry_after_seconds`.

## Конфигурация

`conget config` показывает путь к файлу и добавляет недостающие параметры. По умолчанию файл находится в `~/.config/conget/config.toml`:

```toml
[general]
default_format = "markdown"
cache_ttl = 300
```

`cache_ttl` задаётся в секундах; `0` отключает кеш. Опции конкретного фетчера показывает `conget analyze URL`.

## Python и MCP

```python
from src.conget import Conget

content = Conget().fetch("https://example.com", format="markdown")
```

MCP-сервер предоставляет инструменты `fetch` и `analyze`. Пример для клиента с конфигурацией `mcpServers`:

```json
{
  "mcpServers": {
    "conget": { "command": "conget", "args": ["mcp"] }
  }
}
```

## Разработка

```bash
uv sync
uv run python -m unittest discover -s tests
```

[Структура проекта и регистрация фетчеров](AGENTS.md) · [Дорожная карта](.ai-factory/ROADMAP.md) · [Открытые задачи](https://github.com/sentosango/conget/issues)
