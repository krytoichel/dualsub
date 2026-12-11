# Запуск перенесённой реализации

Из корня проекта:

```powershell
docker compose up --build -d
docker compose exec app python /app/scripts/seed_demo.py
```

Каталог: http://localhost:8000/, API: http://localhost:8000/docs.
`/health` проверяет процесс, `/ready` — соединение с БД и таблицу videos.

Сохранены прежние postgres_data, имя БД, пользователь, пароль и порты Compose.
Добавлена DATABASE_URL для приложения. Изменять пароль существующей базы через
POSTGRES_PASSWORD нельзя: он применяется только при первоначальном создании БД.

Dockerfile переносит src и scripts, устанавливает зависимости и запускает
Uvicorn от отдельного пользователя. Для локального запуска без Docker после
установки requirements.txt требуется доступная PostgreSQL:

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:DATABASE_URL = 'postgresql://dualsub:dualsub_dev_password@localhost:5432/dualsub'
python -m uvicorn dualsub.main:app --host 127.0.0.1 --port 8000
```

Пароль в примере соответствует локальному Compose; при другой БД изменить URL.
Остановка без удаления данных: `docker compose down`.
Детали сценариев и ограничения: [README](../README.md), [контракт](interface-contract.md).

## Локальные медиафайлы

Папка `src/dualsub/static` подключена в Compose к приложению в режиме
только чтения. ArtPlayer, интерфейс, фильмы и демонстрационные дорожки читаются с компьютера напрямую;
после добавления видео пересборка образа не нужна. Файлы должны оставаться
в этой папке при работе контейнера. После изменения самой настройки монтирования
выполнить `docker compose up -d --no-build app`.
