# SALES · PostgreSQL, ClickHouse и Redis

[Защищённое развёртывание на Linux](deploy/README.md) использует отдельный проект Compose. Команды ниже предназначены только для демонстрации. Порты, токены и способы запуска этих профилей различаются.

MVP для кассового контура SALES. Запускайте команды из каталога `storage` репозитория SALES в Docker Compose v2. Для демонстрации достаточно настроек по умолчанию. Приложение доступно только на локальном порту 8000.

[Схема проекта и пример возврата](../docs/data-paths.md) · [Журнал изменений](CHANGELOG.md)

[CDC, мониторинг, обновление и восстановление](docs/operations.md) · [Нагрузочный тест](docs/history.md)

## Кластер и отказоустойчивость

[Стенд с Patroni и HAProxy](ha/) проверяет переключение PostgreSQL и возврат узлов при непрерывных продажах через два API. Запускается отдельной командой на одноразовом Linux-хосте. С демостендом и защищённым профилем общих томов нет.

## Запуск

```sh
docker compose up -d --build
docker compose logs app
docker compose exec app python -m app init-db
docker compose exec app python -m app sync-full
docker compose exec app python -m app sync-inc
docker compose exec app python -m app verify
curl http://localhost:8000/health
```

Дождитесь сообщения о запуске Uvicorn. При старте app уже выполняет init-db. Повторный запуск допустим. Интерфейс запросов и схемы тел доступны на http://localhost:8000/docs. POST /sync принимает параметр mode со значениями sync-full, sync-inc или verify. Команда verify завершается с ошибкой при расхождении. Состояние видно в bridge.state и bridge.sync_runs.

Для демонстрации маршрутов задайте SCAN_ROWS=0 в .env перед запуском. Дважды отправьте один запрос за 30 секунд после синка. Первый ответ содержит engine=clickhouse, второй engine=cache. Смена поколения при синке сбрасывает попадания. При стандартном пороге 10000 маленькая демобаза обслуживается PostgreSQL.

```json
{"table":"sale","aggregate":"sum","field":"amount","filters":[{"field":"is_return","value":0}],"group_by":["store_id"],"order_by":["-metric"],"limit":10}
```

Примеры отдельных тел POST /query для кассы и чтения. Для возврата подставьте sale_id из ответа на продажу.

```json
{"operation":"sell","store_id":1,"product_id":1,"terminal_id":"A","receipt_no":"A-101","quantity":1}
```
```json
{"operation":"refund","sale_id":2}
```
```json
{"table":"stock","select":["quantity"],"filters":[{"field":"store_id","value":1},{"field":"product_id","value":1}]}
```

## Контракт

Реестр app/registry.py определяет поля, типы, имена представлений, ключи, стратегию и SLA. sale содержит sale_id, sale_date (UTC), store_id, product_id, quantity, amount, is_return, updated_at и названия. stock содержит пару кодов, quantity, updated_at и названия. store и product содержат код и название. NULL в названии заменяется пустой строкой.

Продажа фиксирует цену чека. Полный возврат меняет состояние исходной строки один раз и восстанавливает остаток. Количество и сумма остаются положительными. Для выручки по действующим чекам фильтруйте is_return=0. Частичные возвраты и история состояний в API отсутствуют.

Поддерживаются select, filters через AND (=, !=, <, <=, >, >=, is_null, not_null), один агрегат sum/min/max/avg над quantity или amount либо count по полю или *, group_by и order_by по выходным полям с префиксом минус для DESC. limit от 1 до 10000, по умолчанию 1000. Для стабильной выборки задавайте полный порядок. Дата в ISO, время с часовым поясом, денежные значения передавайте строкой. AVG округляется до 6 знаков, суммы денег возвращаются строками с 4 знаками. Без групп пустой набор даёт count=0, остальные агрегаты NULL. Нет SQL, пользовательских JOIN и выражений.

Точечные чтения, справочники, записи и transaction=true идут в PostgreSQL. Флаг задаёт чтение канона в одной транзакции. Для агрегата по свежей витрине оценивается число строк через EXPLAIN PostgreSQL до группировки. При оценке от SCAN_ROWS выбирается ClickHouse. TTL задаётся в секундах, 0 отключает кэш. При ошибках Redis работает локальный кэш процесса. Каждый запрос пишет JSON с query_id, engine, reason и latency_ms.

## Подключение к SALES

Сверено с README, docs/database.md, DATA/create_tables и operations/install.sql исходного проекта. demo/02.sql — копия исходного установщика. Compose создаёт упрощённые справочники и одно тестовое списание на пустом томе. У исторического sales_retail собственные идентификаторы, а public."ПРОДАЖА" не имеет уникального чека. Эти наборы не импортируются.

Для подключения используйте копию SALES с установленным sales_operations. Передайте app через compose override PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD. Адрес должен быть доступен из app и ClickHouse. Для отдельного стенда используйте собственные тома и проект Compose. Не применяйте demo/*.sql к существующей базе. init-db меняет обе кассовые таблицы, добавляет триггеры в том числе к справочникам и создаёт bridge. Требуются права владельца. Сначала проверьте резервную копию. Демопароли, передача реквизитов в табличную функцию и отключённая по умолчанию проверка токена подходят только для изолированного стенда.

## Проверка на отдельном демостенде

Тесты меняют остатки и чеки. В .env задайте INTERVAL=0 для отключения расписания и SCAN_ROWS=0. Для независимых томов используйте отдельное имя проекта Compose. Порт 8000 должен быть свободен.

```sh
docker compose up -d --build
docker compose exec app python -m pytest -q
docker compose exec -e TEST_PG=1 -e TEST_CH=1 app python -m pytest tests/test_integration.py tests/test_resilience.py -q
docker compose exec app python -m app verify
docker compose exec -e BENCH_DEMO=1 app python -m app benchmark
docker compose down
```

Бенчмарк добавляет 201000 синтетических чеков без списания остатков и перезаписывает docs/benchmarks.md. Для повторного замера берите свежий стенд. GitHub Actions запускает тесты при push и PR, при push и ручном запуске дополнительно формирует отчёт.

[Устройство синхронизации](docs/architecture.md) · [Результаты](docs/benchmarks.md)
