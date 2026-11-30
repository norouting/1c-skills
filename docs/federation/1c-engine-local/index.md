# Локальный исполнитель кода 1С (engine v0.4.2) — `1yes/1c-engine-local` (`v0.4.2`)

Установщик подписанного локального бинарника исполнителя 1С (`engine-macos` universal notarized, `engine-linux`, `engine-windows.exe`) со сверкой `SHA256SUMS` из релиза `norouting/1yes-engine`: компиляция и проверка BSL без Конфигуратора, карточка фактов объекта, прогон сценариев, отчёты «до / после» (включая записи вне формы), рендер форм в PNG с подсветкой правок, происхождение значений полей и граф связей Flow.

- Веб-страница: `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-engine-local/index.md`
- Репозиторий и бинарники: `https://github.com/norouting/1yes-engine`
- **Навык для AI-агента (`SKILL.md`):** `https://github.com/norouting/1yes-engine/blob/main/skills/1yes-engine/SKILL.md` (raw: `https://raw.githubusercontent.com/norouting/1yes-engine/main/skills/1yes-engine/SKILL.md`)
- Архив (`v0.4.2`, 2026-11-30): `https://github.com/norouting/1c-skills/releases/download/v0.4.2/1c-engine-local-0.4.2.tar.gz`
- SHA-256: `a1de07345de1a07bf09ebc0be10b42a55d37cb004afbadedee4917a05453d671`
- Карточка навыка: `https://github.com/norouting/1c-skills/blob/main/federation/units/1yes/1c-engine-local/card.yaml`

## Что умеет (`engine local` и локальный MCP `engine mcp`)

- **Компиляция и проверка кода без Конфигуратора (`check_branch` / `engine local check`, `check_code`, `check_steps`):** компилирует BSL-модули (синтаксис, неопределённые переменные и процедуры, параметры вызовов), проверяет тонкий клиент, загрузку XML, запросы по метаданным, обработчики форм и перехваты расширений (`&Перед`/`&После`/`&Вместо`/`&ИзменениеИКонтроль`). Уже работает на хорошем рабочем уровне, но часть редких случаев платформы ещё дорабатывается — вывод честно перечисляет раздел «Не проверено».
- **Карточка фактов объекта (`object_facts` / `engine local facts`):** за секунды снимает 6 видов фактов (`required`, `register`, `read`, `write`, `validation`, `movement`) с точными `path:line` и перехватами расширений; учитывает сохранённые правки рабочей папки до коммита.
- **Прогон сценариев (`run_scenario` / `engine local scenario`):** исполняет жизненный цикл объекта без базы (открыть форму, `data`, `change`, `press`, `write`, `post`, профиль базы, `assume`) — показывает обработчики, отказы, движения и решения.
- **Отчёты «до / после» (`build_report` + `get_report` / `engine local report`):** сравнивает поведение объекта на ветке с `main` и отдельно показывает места записи **вне формы** (обмены, регламентные задания, обработки), которые тоже заденет правка.
- **Рендер форм (`render_form` / `engine local form`):** собирает форму как её увидит пользователь — дерево видимости, скрытые элементы с причинами, **картинку PNG** (с `--branch` добавленное и изменённое подсвечено) и JSON холста редактора «Формы» 1Yes.
- **Откуда значение поля (`explain_field` / `engine local explain`) и граф связей Flow (`flow_find`, `flow_object`, `flow_expand`):** пошаговый расчёт поля и карта связей объекта.

## Быстрые примеры запуска

```bash
# Компиляция и проверка ветки против main
engine local check ~/erp --branch feat/order-ship-date

# Карточка фактов объекта (видит незакоммиченные файлы)
engine local facts ~/erp Документ.ЗаказКлиента

# Прогон сценария на main
engine local scenario ~/erp Документ.ЗаказКлиента \
  --args '{"data": {"Организация": "ООО Ромашка"}, "change": [["Партнер", "Клиент1"]], "post": true}'

# Отчёт «до / после» (форма + места записи вне формы)
engine local report ~/erp Документ.ЗаказКлиента --branch feat/order-ship-date \
  --args '{"post": true, "data": {"Дата": "10.12.2026", "ДатаОтгрузки": "01.12.2026"}}'

# Рендер формы с подсветкой правок ветки (PNG + JSON холста)
engine local form ~/erp Документ.ЗаказКлиента --branch feat/order-ship-date --out ./out/forms

# Локальный MCP для AI-агента (13 инструментов)
engine mcp --repo myerp=~/erp
```

Полная инструкция, все 13 MCP-инструментов и методика проверок — в [`skills/1yes-engine/SKILL.md`](https://github.com/norouting/1yes-engine/blob/main/skills/1yes-engine/SKILL.md).

## Установка и проверка
```bash
echo "a1de07345de1a07bf09ebc0be10b42a55d37cb004afbadedee4917a05453d671  1c-engine-local-0.4.2.tar.gz" | shasum -a 256 -c -
tar -xzf 1c-engine-local-0.4.2.tar.gz -C ~/.claude/skills/
python3 ~/.claude/skills/1c-engine-local/scripts/install_engine.py
```

## Права (закон 3.6)
- **Берёт:** локальный git-репозиторий конфигурации 1С на компьютере пользователя
- **Обращается:** https://github.com/norouting/1yes-engine (скачивание бинарника engine v0.4.2 и SHA256SUMS)
- **Модели:** никаких
- **Хранит:** бинарник исполнителя ~/.local/bin/engine (и $BB_DATA_DIR/bin/engine) на компьютере пользователя
- **Требует:** запуск python3; скачивание бинарника engine под текущую ОС

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0` (переход в `Apache-2.0` с 2029-11-30)
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
