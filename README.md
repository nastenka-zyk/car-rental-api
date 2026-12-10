# Автопрокат · сервер

REST API для каталога и бронирования автомобилей. Данные хранятся в SQLite. При первом запуске сервер добавляет четыре демонстрационных автомобиля.

## Локальный запуск

```sh
docker build -t car-rental-api:local .
docker run --rm -p 127.0.0.1:8000:8000 -v rental-data:/data car-rental-api:local
```

Проверка соединения: `curl http://localhost:8000/health`. Для запуска Python напрямую используйте Python 3.13 и команду `python app.py`. Для тестов выполните `python -m unittest -v`.

## API

| Метод | Путь | Действие |
| --- | --- | --- |
| GET | `/health` | Проверить доступность |
| GET | `/cars` | Показать каталог |
| GET | `/cars?start=ГГГГ-ММ-ДД&end=ГГГГ-ММ-ДД` | Показать свободные автомобили |
| POST | `/bookings` | Создать бронь с полями `car_id`, `start`, `end` |
| GET | `/bookings/{code}` | Посмотреть бронь по коду |
| DELETE | `/bookings/{code}` | Отменить бронь по коду |

Дата возврата не оплачивается. Срок аренды от 1 до 30 суток. Код из ответа на создание брони нужен для просмотра и отмены. Его следует сохранить.

Спецификация находится в [docs/openapi.json](docs/openapi.json). Для локального Swagger UI запустите `python -m http.server 8080 --directory docs` и откройте `http://localhost:8080`.

## Публикация

При обновлении `main` GitHub Actions публикует Swagger UI и образ `ghcr.io/nastenka-zyk/car-rental-api:latest`. После первого запуска публикации для пакета GHCR нужно один раз установить видимость Public. Источник GitHub Pages — GitHub Actions.
