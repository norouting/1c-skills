# Граф конфигурации 1С — `1yes/graph-index` (`v0.4.2`)

> Облачная индексация доступна в тестовом контуре. Перед запуском проверьте доступность и тариф выбранного облака через GET /cloud/v1/info.

Облачная индексация и структурный граф конфигурации 1С от 1Yes. Строит полную карту метаданных, связей объектов, движений по регистрам, подсистем, функциональных опций, форм, подписок и прав ролей поверх выгрузки или git-репозитория конфигурации — без языковой модели и без домыслов.

- Веб-страница: `https://github.com/norouting/1c-skills/blob/main/docs/federation/graph-index/index.md`
- OpenAPI 3.1 + `x-behavior`: `https://github.com/norouting/1c-skills/blob/main/docs/federation/graph-index/openapi.yaml`
- Мастер подключения инструментов 1С: `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c/index.md` (`index.md`)

## Варианты подключения
1. **Построить через 1Yes (рекомендуем)** — фоновая сборка в Облаке 1Yes (`/cloud/v1/graphs/index`), готовый MCP-эндпоинт графа после завершения.
2. **Пока без индексации графа** — локальный разбор выгрузки через `1yes/1c-config-index` (`cfg.py`; локальный разбор за граф не выдавать).
3. **Технология для себя (физлицо) — скоро**.
4. **Технология для организации — скоро**.

## Эндпоинты и CLI (`tools.1yes.pro` и Облако 1Yes)
- **MCP графа (`tools.1yes.pro`):**
  - `https://tools.1yes.pro/federation/graph-index/mcp/templatize`
  - `https://tools.1yes.pro/federation/graph-index/mcp/entrypoints`
- **HTTP (`https://tools.1yes.pro/federation/graph-index` — работает сейчас, также доступно на `cloud.dev.2yes.pro/cloud/v1/graphs`):**
  - `GET /oaf/v1/quote?unit=1yes/graph-index&op=start_graph_index&payer=human` — оценка стоимости индексации и хранения.
  - `POST /v1/index` (`201`) — запуск фоновой индексации (`title`, `git_url`, опционально `branch`, `git_username`, `git_token`).
  - `GET /v1` — список проиндексированных графов аккаунта.
  - `GET /v1/{id}` — статус задачи индексации и параметры графа.
  - `POST /v1/{id}/reindex` — переиндексация на новом коммите или повтор после сбоя.
  - `POST /v1/{id}/token` — выпуск MCP-токена доступа к графу и готовый `mcpServers` JSON.
  - `DELETE /v1/{id}` — удаление графа и его копии в облаке (останавливает списания за хранение).
  - `POST /v1/charge` — идемпотентное списание за сборку графа (`repo_id`, `operation`, `idempotency_key` / заголовок `Idempotency-Key`, `title`).

CLI через навык `1yes/1c-config-chat`:
```bash
python3 ~/.claude/skills/1c-config-chat/scripts/cloud_client.py login --name "Граф 1С"
python3 ~/.claude/skills/1c-config-chat/scripts/cloud_client.py info
python3 ~/.claude/skills/1c-config-chat/scripts/cloud_client.py graph index --title "Моя 1С" --git-url <git-url> --branch main
python3 ~/.claude/skills/1c-config-chat/scripts/cloud_client.py graph status <id>
python3 ~/.claude/skills/1c-config-chat/scripts/cloud_client.py graph token <id>
python3 ~/.claude/skills/1c-config-chat/scripts/cloud_client.py graph delete <id>
```

## Цена и ориентир (индексация + хранение)
- Стоимость состоит из **индексации/переиндексации** по фактическому времени (**`0.45 ₽ / мин`**, шаг 1 с) и **хранения графа** (**`5.00 ₽ / ГБ·мес`**, посуточное списание). **Запросы к графу — `0 ₽` (включено).** Перед запуском агент обязан показать актуальные тарифы из `GET /cloud/v1/info`.
- **Индексация и переиндексация (`0.45 ₽ / мин`):** ориентир **~1.5–4 ₽** для небольших/средних конфигураций (УНФ, БП, УТ, ЗУП, ДО) и пересборки, **~7–12 ₽** для крупных (КА, ERP, УХ). При сбое сборки — `0 ₽`.
- **Хранение графа (`5.00 ₽ / ГБ·мес`):** ориентир **~3–5 ₽ / мес** (БП, ДО ~0.5–1 ГБ), **~8–14 ₽ / мес** (УТ, ЗУП, УНФ ~1.5–2.8 ГБ) и **~25–42 ₽ / мес** (КА, ERP, УХ ~4.5–8.4 ГБ); при удалении графа списание за хранение прекращается.
- Обязательная оговорка пользователю: *по вашей конфигурации итоговая стоимость индексации и хранения может немного отличаться — зависит от размера, количества модулей, форм и расширений*.
- Новым пользователям при входе начисляется **50 ₽** стартового аванса.

## Данные, хранение и поддержка
- Модели: никаких (детерминированный структурный парсер конфигурации).
- Обращения: `https://cloud.1yes.pro` / `https://cloud.dev.2yes.pro`, указанный git-репозиторий конфигурации.
- Хранит: структурный граф конфигурации в изолированной БД пользователя в Облаке 1Yes и журнал задач.
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`.
