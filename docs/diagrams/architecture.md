# Архитектура первого этапа

```mermaid
flowchart LR
    Client[Браузер: каталог и HTML5 Video] --> API[FastAPI :8000]
    API --> UI[HTML / CSS / JavaScript]
    Client --> Media[Источник видео HTTP/HTTPS]
    UI --> Captions[Два TextTrack и слои субтитров]
    API --> DB[(PostgreSQL 16)]
    DB --- Videos[Каталог видео и URL]
    DB --- Tracks[WebVTT: original / translation]
```

Браузер воспроизводит видео напрямую. Сервер отдаёт интерфейс, метаданные
и две дорожки WebVTT; видео не проксируется. Демонстрационный ролик
находится в static/demo и обслуживается FastAPI как статический файл.
