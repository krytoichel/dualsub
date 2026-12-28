# Выпуск и демонстрация DualSub

## Чистая копия

На Windows используйте PowerShell и Docker Desktop с Linux-контейнерами. На Linux
подойдёт Docker Engine с Compose. Нужен доступ к реестру образов и PyPI.
Для получения копии нужен Git. Команды сборки выполняются из корня репозитория.

```powershell
git clone https://github.com/krytoichel/dualsub.git dualsub-exam
cd dualsub-exam
git switch --detach refs/tags/lab-6
git rev-parse HEAD
docker compose config --quiet
```

До публикации тега вместо `refs/tags/lab-6` укажите полный SHA слияния в main.
Пустой вывод Compose с кодом 0 означает корректную конфигурацию.
Остановите другие приложения на порту 8000. Для независимой базы используйте
отдельное имя каталога. Не задавайте общий COMPOSE_PROJECT_NAME для двух копий.

## Два режима

1. Выполните `docker compose run --build --rm -T tests`. Контейнер запускает
   `python -m unittest discover -s tests -v` и возвращает код процесса.
   Ожидаются 18 тестов и OK без пропусков. База test-db работает в tmpfs.
2. Выполните `docker compose up --build app`. После готовности PostgreSQL
   запустится Uvicorn. Оставьте окно открытым.
3. Во втором окне из того же каталога выполните команды ниже.

```powershell
curl.exe -i http://localhost:8000/health
curl.exe -i http://localhost:8000/ready
docker compose exec app python /app/scripts/seed_demo.py
docker compose exec app python /app/scripts/create_admin.py
```

Оба ответа должны иметь HTTP 200 и status ok. Скрипт демонстрации печатает адрес
16-секундного видео. Повторный запуск обновит обе его дорожки без дубликата.
Скрипт администратора запросит свободную почту и дважды пароль от 8 символов.
При повторном запуске проекта используйте уже созданную запись.
Обычного пользователя зарегистрируйте отдельно на [главной странице](http://localhost:8000/).

## Файлы для администратора

Сборка создаёт копию тестового ролика с H.264 и тихой дорожкой AAC.
Скачайте файлы во временный каталог, не изменяя репозиторий.

```powershell
curl.exe -f http://localhost:8000/static/demo/upload.mp4 -o "$env:TEMP/dualsub.mp4"
curl.exe -f http://localhost:8000/static/demo/original.vtt -o "$env:TEMP/original.vtt"
curl.exe -f http://localhost:8000/static/demo/translation.vtt -o "$env:TEMP/translation.vtt"
```

Войти администратором → «Добавить видео» → заполнить название и описание,
выбрать dualsub.mp4 → «Сохранить». Запишите адрес /watch/ID. Исправьте
описание кнопкой «Редактировать» без выбора файла и сверьте адрес.
Затем кнопкой «Загрузить субтитры» добавьте английский original.vtt
и русский translation.vtt. До второй дорожки просмотр заблокирован.
На 2-й секунде видны обе строки, на 8,5 секунды обе скрыты.

## Защита и остановка

Откройте [таблицу](04-testing.md#lab6), выберите строку и выполните указанные
действия под соответствующей ролью. Для демонстрации сохранения позиции
остановите видео на паузе, дождитесь подтверждения и выйдите. При повторном входе
откройте тот же ролик. Для проверки разграничения доступа используйте вторую
учётную запись в приватном окне. Для примера автотеста откройте
[test_personal_library](../tests/test_api.py).

Остановить штатный запуск можно через Ctrl+C и `docker compose down`.
Для остановки всех сервисов вместе с тестовой базой выполните
`docker compose --profile test down`. Тома postgres_data и video_data сохранятся.
Флаг -v удаляет эти тома. Для локальных фильмов прежних версий папка
src/dualsub/static/movies подключается только по явной настройке. Для старых
локальных ссылок добавьте в корневой файл .env строку
`DUALSUB_MOVIES=./src/dualsub/static/movies` и перезапустите app.
Docker Desktop может запросить разрешение на чтение этой папки.
В чистой копии используется пустой том legacy_movies. Деморолик и файлы для
защиты находятся в образе. Доступ к каталогам компьютера не требуется.
Смена пароля PostgreSQL в YAML не обновляет пароль ранее созданной базы.
