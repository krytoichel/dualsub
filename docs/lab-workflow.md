# Создание отдельной ветки lab-N

Команды выполняются в PowerShell из Git-клона проекта. В выданной папке `.git`
отсутствует; если клон уже есть, сначала перейти в него. Иначе:

```powershell
git clone https://github.com/krytoichel/dualsub.git dualsub-lab-3
cd dualsub-lab-3
```

Адрес взят из README; при необходимости заменить адресом своего репозитория.
Проверить `git status`: свои изменения сохранить до переключения ветки.

```powershell
git switch main
git pull --ff-only origin main
git switch -c lab-3
```

После создания ветки перенести подготовленные файлы в соответствующие каталоги
клона, включая `src`, `scripts`, `tests`, `docs`, `requirements.txt`, `Dockerfile`,
`compose.yaml`, README и CHANGELOG. Каталог `.git`, окружения, кэши и локальные
данные БД не копировать. Если клон уже содержит новые изменения, совместить их,
а не заменять файлы вслепую. Затем проверить список изменений:

```powershell
git diff --check
git status --short
git diff
```

Для другой ЛР заменить номер: например, `git switch -c lab-4`. Если ветка уже
существует, использовать `git switch lab-3`. Инструкция ограничена созданием
отдельной ветки: задача 3 ЛР3 по текущему заданию не выполняется.
