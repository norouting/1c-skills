# Навыки 1С для AI-агентов (1Yes)

Открытый набор навыков для работы с конфигурациями 1С без запуска платформы и с подключением исполнителя кода `1yes-engine`.

Версия набора: **`v0.5.0`**.

## Быстрый старт за 1 минуту
- **В приложении 1Yes (`BB`)** или другом AI-агенте: отправьте ссылку на мастер [`https://tools.1yes.pro/federation/1c/`](https://tools.1yes.pro/federation/1c/) (для агента доступна прямая выдача `Accept: text/markdown` и локальная копия [`docs/federation/1c/index.md`](docs/federation/1c/index.md)).
- **Терминальные агенты вне 1Yes:** `curl -fsSL https://cloud.1yes.pro/install.sh | sh && 1yes doctor && 1yes skill install 1yes/1c-config-chat`.

## Навыки пакета

| Навык | Описание |
|---|---|
| [`1yes/1c-config-chat`](skills/1c-config-chat/SKILL.md) | Пошаговый мастер подключения (исходники, облачный граф, облачный или локальный исполнитель, живая база read-only) и точные ответы по конфигурации 1С. |
| [`1yes/1c-developer`](skills/1c-developer/SKILL.md) | Доработка конфигурации 1С и расширений в git-репо со статической проверкой (check.py) и проверкой поведения через подключённый исполнитель. |
| [`1yes/1c-tech-solution`](skills/1c-tech-solution/SKILL.md) | Проектирование доработок 1С в 2–3 вариантах по реальной выгрузке конфигурации с уточняющими вопросами, самопроверкой по коду, обходным путём и инструкцией настройки. |
| [`1yes/1c-query`](skills/1c-query/SKILL.md) | Написание и отладка точных запросов 1С для консоли, модулей и СКД строго по метаданным выгрузки, с границами .Остатки и проверкой штатных отчётов. |
| [`1yes/1c-vanessa-tests`](skills/1c-vanessa-tests/SKILL.md) | Сценарий тестирования и готовый .feature автотест Vanessa Automation по конфигурации с проверкой шагов, реквизитов и сравнением JUnit XML до и после обновления. |
| [`1yes/1c-customization-diff`](skills/1c-customization-diff/SKILL.md) | Инвентарь отличий текущей конфигурации от чистой поставки того же релиза, карта доработок по бизнес-операциям и оценка влияния нового релиза поставщика. |
| [`1yes/1c-vendor-update`](skills/1c-vendor-update/SKILL.md) | Перенос клиентских доработок на новый релиз поставщика в отдельной ветке или копии с двусторонним аудитом (B→C против V→R), сверкой прав и отчётом «до / после». |

### Вложенные инструкции (`references/` внутри навыков)
- `references/executor.md` — установка и подключение исполнителя кода (`cloud-mcp` с автоподхватом сессии 1Yes, `local-mcp`, `remote-mcp`).
- `references/config-source.md` — выгрузка, клонирование и метаданные `scripts/cfg.py`.
- `references/live-base.md` — безопасное read-only подключение к живой базе 1С.

## Лицензия
- `BUSL-1.1 AND LicenseRef-OAF-AC-1.0` (`LICENSE`, `RIDER.md`, `AGENTS.md`).
- Исполнитель `1yes-engine`: https://github.com/norouting/1yes-engine
