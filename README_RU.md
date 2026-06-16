## Сервис FastAPI

Запуск сервера разработки:

```bash
make web
```

FastAPI CLI считывает точку входа из `pyproject.toml`:

```toml
[tool.fastapi]
entrypoint = "app.main:app"
```

### Конфигурация

`DATABASE_URL` по умолчанию:

```text
postgresql+psycopg://postgres:postgres@localhost:5432/diplome
```

`UPLOAD_DIR` по умолчанию:

```text
uploads
```

`VLM_DESCRIPTION_PROMPT_PATH` по умолчанию:

```text
prompts/vlm_description.md
```

Промпт описания VLM загружается из этого UTF-8 Markdown-файла при
инициализации настроек приложения. Относительные пути разрешаются от рабочей
директории процесса, а файл должен существовать и содержать непустой текст.

`REDIS_URL` по умолчанию равен `redis://localhost:6379/0`. Задачи обработки
изображений по умолчанию используют три попытки всего, а временные сбои
повторяются примерно через 10 и 30 секунд.

Создание таблиц базы данных для начального каркаса SQLAlchemy:

```bash
make db-init
```

### Docker

Запуск стека разработки с FastAPI, ARQ-воркером, PostgreSQL и Redis:

```bash
docker compose up --build
```

Инициализация таблиц базы данных в базе Compose:

```bash
docker compose run --rm web uv run --no-sync python -m app.db.init_db
```

Сборка production-образа:

```bash
docker build -t diplome:prod .
```

### Логирование

Веб-сервис и воркер пишут логи в стандартный вывод. Docker и платформа
развертывания отвечают за сбор, хранение и ротацию; приложение не пишет
лог-файлы внутри контейнеров.

Docker-образы и сервисы Compose по умолчанию выводят структурированный JSON.
Локальные команды по умолчанию используют читаемые консольные логи.
Настройка логирования выполняется через:

- `LOG_LEVEL`: `DEBUG`, `INFO`, `WARNING`, `ERROR` или `CRITICAL`.
- `LOG_FORMAT`: `json` или `console`.
- `SERVICE_NAME`: имя процесса, включаемое в каждую запись.
- `ENVIRONMENT`: среда развертывания, включаемая в каждую запись.

HTTP-ответы содержат `X-Request-ID`. Печатный входящий `X-Request-ID` длиной
не более 128 символов переиспользуется; иначе сервис генерирует новый.
Логи запросов содержат метод, путь без query-параметров, код статуса,
длительность и идентификатор запроса. Тела запросов, заголовки, имена файлов,
пути к файлам, промпты, payload-пакеты провайдера и секреты не логируются.

Просмотр логов всего стека Compose или одного сервиса:

```bash
docker compose logs -f
docker compose logs -f web
docker compose logs -f worker
```

JSON-записи стабильно содержат `timestamp`, `level`, `event`, `logger`,
`service` и `environment`, а также специфичные для события идентификаторы и
счетчики. Успешные запросы liveness и readiness опускаются, чтобы уменьшить
шум от probe-запросов.

### CLI управления пользователями

CLI управления пользователями работает напрямую с базой данных, настроенной
через `DATABASE_URL`. Перед использованием инициализируйте таблицы базы данных:

```bash
make db-init
```

Локальный запуск команд из корня проекта:

```bash
uv run python -m app.cli.users <command> [username]
```

При использовании Docker Compose запускайте CLI в сервисе `web`, чтобы он
использовал конфигурацию базы данных Compose:

```bash
docker compose run --rm web uv run --no-sync python -m app.cli.users <command> [username]
```

Доступные команды:

| Команда | Описание |
| --- | --- |
| `list` | Вывести имена пользователей и показать, является ли каждая учетная запись `active` или `disabled`. |
| `create <username>` | Создать активного пользователя. Запрашивает пароль и подтверждение. |
| `set-password <username>` | Установить новый пароль, очистить блокировки входа и отозвать все активные сессии. |
| `disable <username>` | Отключить вход для пользователя и отозвать все активные сессии. |
| `enable <username>` | Повторно включить вход для отключенного пользователя. |
| `unlock <username>` | Очистить счетчики неудачных попыток входа и текущую блокировку. |
| `revoke-sessions <username>` | Отозвать все активные сессии без изменения пароля или статуса учетной записи. |

Например:

```bash
uv run python -m app.cli.users create alice
uv run python -m app.cli.users list
uv run python -m app.cli.users set-password alice
uv run python -m app.cli.users disable alice
uv run python -m app.cli.users enable alice
uv run python -m app.cli.users unlock alice
uv run python -m app.cli.users revoke-sessions alice
```

Имена пользователей обрезаются по краям, приводятся к нижнему регистру и должны
содержать 3-64 ASCII-буквы, цифры, точки, подчеркивания или дефисы. Они должны
начинаться с буквы или цифры. Ввод пароля скрыт; пароли должны содержать
14-256 символов, не должны начинаться или заканчиваться пробельными символами
и должны совпадать с подтверждением.

Используйте `--help`, чтобы показать список команд:

```bash
uv run python -m app.cli.users --help
```

### Эндпоинты

`GET /api/v1/ping` возвращает статус liveness.

`GET /api/v1/ready` проверяет подключение к PostgreSQL.

`POST /api/v1/auth/token` принимает поля OAuth2-формы `username` и `password`
и возвращает отзывной bearer-токен, действительный семь дней. Для всех
остальных бизнес-эндпоинтов требуется этот токен. `GET /api/v1/auth/me`
возвращает текущего пользователя, а `POST /api/v1/auth/logout` отзывает
предъявленный токен.

`POST /api/v1/upload` принимает multipart-загрузки изображений в поле `file`,
сохраняет байты изображения на диск и сохраняет метаданные в PostgreSQL.

`POST /api/v1/uploads/{upload_id}/processing-jobs` создает и отправляет
долговечную задачу обработки изображения. PostgreSQL хранит статус и результаты
задачи; Redis транспортирует работу в ARQ-воркер. Если Redis временно
недоступен, задача остается в очереди, а reconciler воркера отправляет ее после
восстановления Redis.

`GET /api/v1/processing-jobs/{job_id}` возвращает статус обработки, счетчики
попыток, сгенерированное описание и сведения об ошибке.

`POST /api/v1/real-estates/{real_estate_id}/advertisement-generation-jobs`
создает и отправляет новый запуск генерации объявления из последнего полностью
обработанного снимка фотографий объекта недвижимости. Каждый запрос сохраняет
предыдущие запуски и возвращает `409 Conflict`, когда последний снимок не готов
или не содержит фотографий, классифицированных как недвижимость.

Запуск воркера вне Docker Compose:

```bash
make worker
```

### Smoke-тестирование

Создание первого пользователя из среды развертывания:

```bash
uv run python -m app.cli.users create alice
```

Получение токена перед запуском защищенных HTTPie-скриптов:

```bash
docs/httpie/api/v1/auth/login.sh alice
export AUTH_TOKEN="<access_token returned by login.sh>"
docs/httpie/api/v1/auth/me.sh
```

Каждый защищенный скрипт требует `AUTH_TOKEN` и отправляет его как bearer-токен.
Скрипты liveness, readiness и login остаются публичными.

Если HTTPie возвращает `502 Bad Gateway` для localhost-эндпоинта, а `curl`
работает, вероятно, системные настройки прокси перехватывают трафик Python
Requests.

Передавайте пути к изображениям и идентификаторы ресурсов в HTTPie-скрипты
явно. Каждая загрузка сохраняет исходное имя файла как метаданные и получает
уникальное сохраненное имя на основе UUID, поэтому разные изображения могут
безопасно использовать одно и то же исходное имя файла.

```bash
docs/httpie/api/v1/upload/upload_image.sh docs/httpie/api/v1/upload/demo.jpeg
docs/httpie/api/v1/image_processing/create_processing_job.sh 1

docs/httpie/api/v1/upload/upload_image.sh docs/httpie/api/v1/upload/another.jpeg
docs/httpie/api/v1/image_processing/create_processing_job.sh 2

docs/httpie/api/v1/advertisement_generation_jobs/create_advertisement_generation_job.sh 1
```

Обход прокси для loopback-адресов при smoke-тестировании:

```bash
NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
  http --ignore-stdin --print=BbHh GET http://127.0.0.1:8000/api/v1/ping
```

Скрипты в `scripts/` настраивают этот обход автоматически.

### Production-развертывание на VPS

Production-развертывание запускает один неизменяемый GHCR-образ на одном Ubuntu
24.04 LTS VPS с Docker Compose, HTTPS под управлением Caddy, PostgreSQL, Redis
и общим volume для uploads. Единственные публичные порты контейнеров - это
`80` и `443` Caddy; PostgreSQL, Redis, веб-процесс и воркер остаются в сети
Compose.

Подготовка VPS:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
mkdir -p ~/diplome
```

Направьте DNS-запись домена развертывания на публичный IP VPS, скопируйте
`compose.prod.yml` и `Caddyfile` в `~/diplome` и создайте серверный `.env` из
`.env.production.example`. Замените `IMAGE`, `IMAGE_TAG`,
`POSTGRES_PASSWORD`, `OPENROUTER_API_KEY` и `DOMAIN` реальными значениями.
Если пакет приватный, используйте read-only GHCR-токен:

```bash
echo "<ghcr-token>" | docker login ghcr.io -u "<github-user>" --password-stdin
```

Первое развертывание:

```bash
cd ~/diplome
docker compose --env-file .env -f compose.prod.yml pull
docker compose --env-file .env -f compose.prod.yml up -d db redis
docker compose --env-file .env -f compose.prod.yml run --rm migrate
docker compose --env-file .env -f compose.prod.yml up -d web worker caddy
docker compose --env-file .env -f compose.prod.yml run --rm web python -m app.cli.users create admin
curl --fail --silent --show-error "https://$DOMAIN/api/v1/ping"
curl --fail --silent --show-error "https://$DOMAIN/api/v1/ready"
```

После успешного прохождения health-checks войдите через API, загрузите
изображение, запустите обработку и убедитесь, что воркер завершает задачу.
Один раз перезагрузите VPS и убедитесь, что `web`, `worker`, `db`, `redis` и
`caddy` восстанавливаются автоматически:

```bash
docker compose --env-file .env -f compose.prod.yml ps
```

Rollout:

1. Выберите успешный SHA коммита GHCR.
2. Создайте резервные копии базы данных и uploads.
3. Установите `IMAGE_TAG` в `.env` в выбранный SHA.
4. Загрузите образ.
5. Запустите миграции.
6. Пересоздайте `web` и `worker`.
7. Запустите health-checks и один smoke-тест рабочего процесса.

```bash
docker compose --env-file .env -f compose.prod.yml pull
docker compose --env-file .env -f compose.prod.yml run --rm migrate
docker compose --env-file .env -f compose.prod.yml up -d web worker
curl --fail --silent --show-error "https://$DOMAIN/api/v1/ping"
curl --fail --silent --show-error "https://$DOMAIN/api/v1/ready"
```

Rollback:

1. Верните предыдущий `IMAGE_TAG` в `.env`.
2. Загрузите и пересоздайте `web` и `worker`.
3. Восстановите резервную копию базы данных, если миграция не обратно совместима.

```bash
docker compose --env-file .env -f compose.prod.yml pull
docker compose --env-file .env -f compose.prod.yml up -d web worker
```

Резервные копии:

```bash
mkdir -p backups
docker compose --env-file .env -f compose.prod.yml exec -T db \
  pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom \
  > "backups/diplome-$(date +%F).dump"
docker run --rm \
  -v diplome_uploads:/uploads:ro \
  -v "$PWD/backups:/backups" \
  alpine tar -czf "/backups/uploads-backup-$(date +%F).tar.gz" -C / uploads
```

Скопируйте оба файла резервных копий в хранилище вне VPS и храните не менее
семи ежедневных копий для demo-развертывания.

Восстановление:

```bash
docker compose --env-file .env -f compose.prod.yml up -d db redis
docker compose --env-file .env -f compose.prod.yml exec -T db \
  pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists \
  < backups/diplome-YYYY-MM-DD.dump
docker run --rm \
  -v diplome_uploads:/uploads \
  -v "$PWD/backups:/backups:ro" \
  alpine sh -c "rm -rf /uploads/* && tar -xzf /backups/uploads-backup-YYYY-MM-DD.tar.gz -C /"
docker compose --env-file .env -f compose.prod.yml up -d web worker caddy
```

Проверьте восстановленные данные во временной среде, прежде чем полагаться на
процедуру: загруженные файлы должны существовать в uploads volume, метаданные
должны соответствовать строкам базы данных, а API должен возвращать
восстановленные записи недвижимости и задач.
