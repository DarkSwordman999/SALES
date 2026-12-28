# Два способа работать с данными SALES

У SALES есть два независимых сценария. В первом проверяем, можно ли воспроизвести отчёт после переноса в другую СУБД. Во втором проверяем, совпадёт ли аналитика с кассой после продажи и возврата.

```mermaid
flowchart TD
    P["PostgreSQL · public"] -->|pg_dump| F["Выгрузка и перевод DDL в T-SQL"]
    F -->|BULK INSERT| M["SQL Server · отчёты и сверка"]
    A["FastAPI · /query"] -->|продажи, возвраты, чтение| O["PostgreSQL · sales_operations"]
    P -->|магазины и товары| V["Представления bridge"]
    O -->|чеки и остатки| V
    V -->|снимок или дельта| C["ClickHouse · sales_flat и stock_flat"]
    A -->|крупные агрегаты| C
    A -->|повторный агрегат| R["Redis · кэш с TTL"]
```

| Вопрос | [Миграция](../migration/) | [Аналитическая копия](../storage/) |
|---|---|---|
| Что переносится? | Исходные таблицы public | Чеки и текущие остатки с названиями из справочников |
| Когда обновляются данные? | При запуске сценария переноса | По расписанию или командой синхронизации |
| Что сравнивается? | Данные и результаты отчётов PostgreSQL и SQL Server | Число строк, суммы и результаты логических запросов с PostgreSQL |
| Где оформляется возврат? | Вне сценария переноса | В транзакции PostgreSQL с восстановлением остатка |

SQL Server не участвует в маршрутизации API. Исторический импорт sales_retail использует другие ключи. Для стенда ClickHouse нужны только Docker Compose и файлы из storage.

## Как проследить один возврат

Используйте новый демостенд. В каталоге `storage` создайте `.env` с двумя строками `SCAN_ROWS=0` и `INTERVAL=0`. Так маленький запрос попадёт в ClickHouse, а синхронизация будет выполняться вручную.

1. Запустите `docker compose up -d --build --wait`, затем `docker compose exec app python -m app sync-full`. В начальных данных один чек на 12,3400 и 99 единиц остатка.
2. Откройте [Swagger UI](http://localhost:8000/docs). Для POST /query выберите Try it out и отправьте запрос ниже дважды за 30 секунд. В обоих ответах metric равен 12.3400. Первый ответ содержит engine=clickhouse, второй — engine=cache.

```json
{"table":"sale","aggregate":"sum","field":"amount","filters":[{"field":"is_return","value":0}]}
```

3. Отправьте через POST /query тело `{"operation":"refund","sale_id":1}`. Первый вызов возвращает refunded=true, повторный — false. Запрос `{"table":"stock","select":["quantity"]}` сразу покажет 100.
4. Добавьте к запросу суммы поле `"transaction":true`. PostgreSQL вернёт null, потому что активных чеков больше нет. До синхронизации обычный запрос ещё может показать прежнюю сумму.
5. Выполните `docker compose exec app python -m app sync-inc` и повторите исходный запрос без transaction. ClickHouse тоже вернёт null. Проверьте `docker compose exec app python -m app verify`. Сверка включает все чеки, поэтому общая сумма чека остаётся 12,3400, а флаг возврата равен 1.
6. Повторите sync-inc. Значение rows для обеих таблиц должно равняться нулю. Остановите стенд командой `docker compose down`. Тома сохраняются.

## Если цифры разошлись

Посмотрите `docker compose logs app` и последние записи журнала в PostgreSQL.

```sql
SELECT table_name, started_at, finished_at, rows, status, detail
FROM bridge.sync_runs ORDER BY id DESC LIMIT 10;
```

Сверьте фильтр возвратов, время последнего успешного запуска и адрес источника. Прежде чем выполнять sync-full, убедитесь, что выбрана нужная копия. Эта команда очищает витрины ClickHouse. Затем снова запустите verify.

[Правила синхронизации](../storage/docs/architecture.md) · [Результаты измерений](../storage/docs/benchmarks.md) · [Изменения](../storage/CHANGELOG.md)
