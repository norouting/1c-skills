# Мастер подключения инструментов 1С (1Yes)

> Облачный исполнитель и индексация графа доступны участникам пилота. Проверьте доступ и тариф на https://cloud.1yes.pro/cloud/v1/info перед запуском.

> Это лёгкая мастер-инструкция для человека и AI-агента — **не отдельный навык**: устанавливать её не нужно, агент читает эту страницу по ссылке и подключает только те навыки и инструменты, которые реально нужны пользователю (при желании инструкцию можно сохранить себе локально).
>
> Веб-страница: `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c/index.md`

## Как провести настройку чата и работы с конфигурацией 1С (4 шага)

Не пропускай шаги, пока пользователь сам не попросит пропустить настройку. В карточках выбора рекомендуемый вариант всегда ставь **первым** с русской пометкой **`(рекомендуем)`**.

### Шаг 1 из 4. Конфигурация 1С
Выясни, где лежит конфигурация пользователя:
- локальная папка выгрузки конфигуратора в файлы (`src/cf`, расширения `src/cfe/...`);
- ссылка на git-репозиторий (GitLab, GitHub или свой Git — агент может склонировать локально; токены и пароли в чат не просить);
- архив (`.zip`/`.rar`) или `.cf`/`.cfe`.

### Шаг 2 из 4. Индексация графа конфигурации (опционально)
Граф конфигурации — полная структурная карта объектов, связей, движений по регистрам, подсистем, функциональных опций, форм и прав ролей поверх исходников (особенно полезно для ERP, КА, УХ, БП).

Варианты для пользователя:
1. **Построить через 1Yes (рекомендуем)** — запуск через Облако 1Yes (`/cloud/v1/graphs/index` / `cloud_client.py graph index`). Перед запуском обязательно покажи пользователю актуальные тарифы из `GET /cloud/v1/info`: индексация и переиндексация — **`0.45 ₽/мин`** по фактическому времени (ориентир **~1.5–4 ₽** для БП/УНФ/УТ/ДО и пересборки, **~7–12 ₽** для КА/ERP/УХ); хранение графа — **`5.00 ₽/ГБ·мес`** посуточно (ориентир **~3–5 ₽/мес** БП/ДО, **~8–14 ₽/мес** УТ/ЗУП/УНФ, **~25–42 ₽/мес** ERP); **запросы к графу — `0 ₽`**, и предупреди: *«по вашей конфигурации итоговая стоимость индексации и хранения может немного отличаться — зависит от размера, количества модулей и расширений»*. При удалении графа хранение не списывается; сборка идёт фоном (3–25 мин), чат не блокируется. Подробное описание и контракт: `https://github.com/norouting/1c-skills/blob/main/docs/federation/graph-index/index.md`.
2. **Пока без индексации графа** — работа напрямую по файлам выгрузки (`cfg.py`; локальный разбор файлов за граф не выдавать).
3. **Технология для себя (физлицо) — скоро** — запуск пайплайна построения и работы с графом у себя.
4. **Технология для организации — скоро** — корпоративный пайплайн и граф в контуре компании.

### Шаг 3 из 4. Исполнитель кода 1С (опционально)
Исполняет код 1С **без запуска платформы 1С и без базы**: снимает карточку фактов объекта (`object_facts`), прогоняет сценарии форм и проведения (`run_scenario`), проверяет правки ветки (`check_branch`) и строит отчёт «до / после».

Варианты для пользователя:
1. **В облаке 1Yes (рекомендуем)** — без установки и нагрузки на компьютер; новым пользователям при входе начисляется **50 ₽** стартового бонуса, тарификация посекундная (ориентир **~0.30–0.50 ₽** за прогон). После каждого запуска сообщай пользователю точную стоимость и сумму, доступную для запусков. Живой MCP: `https://cloud.1yes.pro/cloud/v1/mcp/1yes/engine-executor`, описание и контракт: `https://github.com/norouting/1c-skills/blob/main/docs/federation/engine-executor/index.md`.
2. **Локально на компьютере** — установка подписанного бинарника `engine` (macOS universal notarized, Linux, Windows) через пакет `1yes/1c-engine-local` + настройка `.1c-project.json` через `1yes/1c-executor-setup`.
3. **Пока без исполнителя** — работа только по исходникам.

### Шаг 4 из 4. Живая база 1С (опционально, только чтение)
Подключение к живой базе 1С для чтения включённых функциональных опций, констант и точечных данных: база никуда не выгружается, запросы работают **только на чтение и строго с правами текущего пользователя 1С** (правила — в навыке `1yes/1c-base-link`).

---

## Каталог навыков и инструментов 1С (`v0.4.3`)

- Реестр карточек и лицензий: `https://github.com/1yes-pro/federation`
- Релиз архивов навыков: `https://github.com/norouting/1c-skills/releases/tag/v0.4.3`
- Релиз бинарников `engine`: `https://github.com/norouting/1yes-engine/releases/tag/v0.4.2`

| Единица | Назначение | Страница / архив (`v0.4.3`) |
| --- | --- | --- |
| `1yes/engine-executor` | Облачный исполнитель кода 1С (`object_facts`, `run_scenario`) | `https://github.com/norouting/1c-skills/blob/main/docs/federation/engine-executor/index.md` |
| `1yes/graph-index` | Граф конфигурации 1С: фоновая облачная индексация + MCP графа | `https://github.com/norouting/1c-skills/blob/main/docs/federation/graph-index/index.md` |
| `1yes/1c-config-chat` | Чат с конфигурацией 1С | `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-config-chat/index.md` (`1c-config-chat-0.4.3.tar.gz`) |
| `1yes/1c-developer` | Разработчик 1С | `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-developer/index.md` (`1c-developer-0.4.3.tar.gz`) |
| `1yes/1c-tech-solution` | Техническое решение 1С | `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-tech-solution/index.md` (`1c-tech-solution-0.4.3.tar.gz`) |
| `1yes/1c-executor-setup` | Подключение исполнителя кода 1С | `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-executor-setup/index.md` (`1c-executor-setup-0.4.3.tar.gz`) |
| `1yes/1c-engine-local` | Локальный исполнитель кода 1С (engine v0.4.2) | `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-engine-local/index.md` (`1c-engine-local-0.4.3.tar.gz`) |
| `1yes/1c-query` | Запросы 1С и отчёты СКД | `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-query/index.md` (`1c-query-0.4.3.tar.gz`) |
| `1yes/1c-vanessa-tests` | Тесты Vanessa Automation для 1С | `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-vanessa-tests/index.md` (`1c-vanessa-tests-0.4.3.tar.gz`) |
| `1yes/1c-config-index` | Исходники и индекс конфигурации 1С | `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-config-index/index.md` (`1c-config-index-0.4.3.tar.gz`) |
| `1yes/1c-base-link` | Подключение к живой базе 1С (только чтение) | `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-base-link/index.md` (`1c-base-link-0.4.3.tar.gz`) |

### Как поставить нужный навык (с проверкой SHA-256)

В ББ попросите агента установить `1yes/1c-config-chat` из реестра федерации. ББ проверяет SHA-256 архива и устанавливает навык в `~/.1yes-bb/skills/`. Для ручной установки в другом агенте выполните следующие шаги.

1. Открой страницу нужной единицы из таблицы (`https://tools.1yes.pro/federation/<unit>/` с `Accept: text/markdown`) — на ней сразу указаны URL архива, точный `SHA-256` и права (те же значения лежат в `registry/units/1yes/<unit>/card.yaml` реестра `1yes-pro/federation`).
2. Скачай архив `<unit>-0.4.3.tar.gz`, сверь `shasum -a 256` и распакуй в папку навыков агента (`~/.claude/skills/` или `~/.codex/skills/`):
   ```bash
   tar -xzf <unit>-0.4.3.tar.gz -C ~/.claude/skills/
   ```
3. Для облачных запусков и индексации графа используй `1yes/1c-config-chat`:
   ```bash
   python3 ~/.claude/skills/1c-config-chat/scripts/cloud_client.py login --name "Чат 1С"
   python3 ~/.claude/skills/1c-config-chat/scripts/cloud_client.py info
   ```

## Лицензия и поддержка
- Навыки 1С: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0` (переход в `Apache-2.0` через 3 года, правообладатель ООО «Старшип.про» / 1Yes).
- Локальный исполнитель `1yes-engine`: `BUSL-1.1` (подробно: `https://github.com/norouting/1c-skills/blob/main/docs/federation/engine-executor/index.md`).
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`.
