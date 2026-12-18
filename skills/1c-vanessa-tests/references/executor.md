# Исполнитель кода 1С: установка, подключение, команды и методика проверок

Инструкция для агента по установке и подключению исполнителя кода 1С (`engine` / удалённый MCP) к git-репо конфигурации и фиксации настроек в манифесте `.1c-project.json`. Рабочие навыки (`1c-config-chat`, `1c-developer`, `1c-query`, `1c-tech-solution`, `1c-vanessa-tests`, `1c-customization-diff`, `1c-vendor-update`) читают этот манифест и работают одинаково, независимо от того, где запущен исполнитель.

`<папка навыка>` — каталог текущего навыка (где лежит `SKILL.md` и `scripts/executor.py`). Нужен Python 3.9+.

## Четыре режима подключения

| Режим | Когда выбирать | Как работает |
|---|---|---|
| **Облачный провайдер MCP (`cloud-mcp`, рекомендуем)** | Нужен быстрый старт без установки и нагрузки на свой компьютер — все тяжёлые вычисления идут в облаке с посекундной оплатой только за реальные запуски. | Адаптер обращается по `HTTP /mcp` с Bearer-токеном (из `--token-env`, файла `--token-file`, сохранённого `~/.config/1yes/cloud-token.json` или живой сессии приложения 1Yes в `~/.config/1yes/bb-session.json`), передаёт идентификатор конфигурации и поддерживает проверку доступной для запусков суммы (`run wallet`). |
| **Локальный MCP (`local-mcp`)** | Исходники нельзя передавать наружу, а исполнитель `engine` работает локально рядом с git-репо. | Адаптер запускает `engine mcp --repo ...` по `stdio`. Сеть не нужна, исходники не покидают машину. |
| **Свой сервер / доступ извне (`remote-mcp`)** | Исполнитель запущен на выделенном сервере клиента (или на другом ПК) и нужен доступ с ноутбука, телефона или облачного агента. | Сервер запускает `engine mcp --repo имя=/путь --addr 127.0.0.1:8797 --token-file ~/.config/engine/executor.token` и публикует `/mcp` по HTTPS/VPN или через туннель. Секрет в манифест не попадает — только имя переменной окружения (`--token-env`) или путь к файлу (`--token-file`). |
| **Локальный CLI (`local-cli`)** | Прежняя сборка бинарника `engine` без подкоманды `mcp`. | Вызовы идут через `engine local <команда>`. |

## Установка локального бинарника `engine` (только при выборе локального режима)

Если пользователь выбрал `local-mcp` или `remote-mcp`, сначала проверь, установлен ли уже бинарник:

```bash
engine version
```

Если `engine` не найден, получи **явное согласие пользователя** на скачивание бинарника из релиза [`norouting/1yes-engine`](https://github.com/norouting/1yes-engine/releases/latest) (`engine-macos`, `engine-linux`, `engine-windows.exe`) со сверкой `SHA256SUMS`. Если есть терминальный CLI `1yes`, запусти `1yes engine-install`, либо (если установлен `1c-config-chat`) `python3 <папка 1c-config-chat>/scripts/cloud_client.py engine-install` (поддерживает российское зеркало с проверкой SHA-256). Иначе установи вручную в изолированном временном каталоге:

### macOS и Linux

```bash
ASSET="engine-macos"   # для Linux: ASSET="engine-linux"
BASE="https://github.com/norouting/1yes-engine/releases/latest/download"  # в РФ без VPN: https://cloud.1yes.pro/cloud/v1/engine/releases/latest
TMP="$(mktemp -d)"

curl -fsSL "$BASE/$ASSET" -o "$TMP/$ASSET"
curl -fsSL "$BASE/SHA256SUMS" -o "$TMP/SHA256SUMS"
(cd "$TMP" && if command -v sha256sum >/dev/null 2>&1; then sha256sum -c SHA256SUMS --ignore-missing; else shasum -a 256 -c SHA256SUMS --ignore-missing; fi)

mkdir -p ~/.local/bin
install -m 755 "$TMP/$ASSET" ~/.local/bin/engine
rm -rf "$TMP"

~/.local/bin/engine version
```

### Windows (PowerShell)

```powershell
$base = "https://github.com/norouting/1yes-engine/releases/latest/download"  # в РФ без VPN: https://cloud.1yes.pro/cloud/v1/engine/releases/latest
$tmp  = Join-Path $env:TEMP ("1yes-engine-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmp | Out-Null
$bin  = Join-Path $tmp "engine-windows.exe"
$sums = Join-Path $tmp "SHA256SUMS"

Invoke-WebRequest "$base/engine-windows.exe" -OutFile $bin
Invoke-WebRequest "$base/SHA256SUMS" -OutFile $sums
$expected = ((Get-Content $sums | Where-Object { $_ -match '\s+engine-windows\.exe$' } | Select-Object -First 1) -split '\s+')[0].ToLower()
$actual   = (Get-FileHash $bin -Algorithm SHA256).Hash.ToLower()
if (-not $expected -or $actual -ne $expected) { Remove-Item -Recurse -Force $tmp; throw "SHA-256 mismatch" }

$dir = Join-Path $env:LOCALAPPDATA "1yes\bin"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
Move-Item -Force $bin (Join-Path $dir "engine.exe")
Remove-Item -Recurse -Force $tmp
& (Join-Path $dir "engine.exe") version
```

## Порядок подключения

1. **Определить репо и режим.** Спроси человека путь к git-репо конфигурации 1С (с `Configuration.xml` в корне или `src/cf/`) и выбранный режим: **облачный провайдер (рекомендуем, `cloud-mcp`)**, локально на этой машине (`local-mcp` / `local-cli`) или свой удалённый сервер (`remote-mcp`).
   - Если у клиента вообще нет Git-репозитория (конфигурация в Хранилище 1С, на диске просто каталоги выгрузок), создай отдельную локальную рабочую папку с `git init` и коммитом нужной выгрузки (никакой Git-сервер не нужен) и подключай `executor.py init` к ней.
   - При переходе с локального режима на удалённый сервер или внешний сервис **обязательно** получи явное подтверждение человека, какие исходники и куда передаются.
   - **Безопасность чужого `.1c-project.json`:** `executor.py init` автоматически добавляет `.1c-project.json` в `.git/info/exclude`. Если в клонированном репозитории или выше по каталогам уже лежит чужой `.1c-project.json` (отслеживается git или создан не этим пользователем), **перед первым использованием покажи человеку его `mode`, `url`, `binary`, `repo_root`, `src` (и `profile`, `state`, `token_file`, если указаны)** и получи явное согласие (`executor.py trust --manifest <путь>` или пересоздание через `executor.py init`). Внешний `--token-file` вне `~/.config/` разрешается только с `--allow-external-token-file` после подтверждения пользователя.
2. **Инициализация и проверка SHA.** Запусти:
   - Облачный провайдер (рекомендуем; для облака 1Yes адаптер сам подхватывает токен из `~/.config/1yes/cloud-token.json` или активной сессии приложения 1Yes в `~/.config/1yes/bb-session.json` — без ручного копирования ключей):
     ```bash
     python3 <папка навыка>/scripts/executor.py init --repo <репо> --mode cloud-mcp \
       --url https://tools.1yes.pro/federation/engine-executor/mcp --repository-id <имя>
     ```
     *(при необходимости можно явно передать `--token-file ~/.config/1yes/cloud-token.json` или `--token-env ONE_YES_CLOUD_TOKEN`)*.
   - Локальный MCP:
     ```bash
     python3 <папка навыка>/scripts/executor.py init --repo <репо> --mode local-mcp
     ```
   - Свой сервер / удалённый MCP (токен хранится в окружении, не в аргументе командной строки):
     ```bash
     python3 <папка навыка>/scripts/executor.py init --repo <репо> --mode remote-mcp \
       --url https://<адрес>/mcp --repository-id <имя> --token-env ENGINE_MCP_TOKEN
     ```
   - Если `engine` лежит не в `PATH`, передай `--binary /путь/к/engine`.
3. **Запуск коннектора на своём сервере (если выбран `remote-mcp`).**
   На сервере с git-репо конфигурации создай файл токена с правами `0600` и запусти:
   ```bash
   engine mcp --repo <имя>=<путь-к-репо> --addr 127.0.0.1:8797 --token-file /путь/к/executor.token
   ```
   - Для доступа снаружи пробрось `127.0.0.1:8797` через обратный прокси с TLS или туннель.
   - Для отзыва доступа достаточно перезаписать или очистить `executor.token` — старый токен перестанет приниматься сразу без перезапуска процесса.
4. **Контрольная проверка и конфиг для харнеса:**
   ```bash
   python3 <папка навыка>/scripts/executor.py status --repo <репо>
   python3 <папка навыка>/scripts/executor.py mcp-config --repo <репо>
   ```

## Поддерживаемые инструменты коннектора (`engine mcp`)

Для конкретного подключения смотри `capabilities` в выводе `status`. Сервис может предоставлять только факты и сценарий. Для отчётов по двум версиям проверь поддержку `build_report` и параметров выбора ревизии.
- `repo_info` — актуальный Git SHA, ветки, версия и список возможностей;
- `object_facts` — быстрая кешируемая карточка фактов объекта: `required`, `register`, `read`, `write`, `validation`, `movement` (включая модули расширений и вызываемых помощников) с точными `path:line`, `procedure`, `field`, `value`, `conditions`;
- `check_branch` — проверка ветки (компиляция BSL, XML, обработчики, тонкий клиент, расширения, запросы);
- `check_code` и `check_steps` — проверка произвольного BSL-кода и `.feature` сценариев Vanessa;
- `run_scenario`, `build_report`, `get_report` — прогон сценариев (открытие формы, изменение полей, кнопки, запись, проведение) и отчёты «до / после» по ветке;
- `render_form` и `explain_field` — рендер формы (дерево, PNG прямо в MCP-ответе, JSON холста) и источник значения поля;
- `flow_find`, `flow_object`, `flow_expand` — поиск и схемы связей объектов Flow.

### Карточка фактов объекта (`object_facts`)

```bash
python3 <папка навыка>/scripts/executor.py run facts --repo <репо> --object Документ.ЗаказКлиента [--kind write|validation|movement] [--query Поле] [--offset 0 --limit 50] [--refresh]
```
*(напрямую без манифеста: `engine local facts <репо> Документ.ЗаказКлиента [--refresh]`)*.

- `required` — обязательные реквизиты шапки и табличных частей из метаданных XML;
- `register` — все регистры движений объекта из метаданных XML;
- `read` — какие поля/реквизиты/признаки читаются в обработчиках объекта;
- `write` — где и при каких условиях заполняется или перезаписывается поле (модуль объекта, вызываемые помощники и **модули расширений**);
- `validation` — проверки при записи и проведении (`Отказ = Истина` и условия `conditions`, при которых операция отменяется);
- `movement` — какие движения формируются при проведении и при каких условиях.

Факты — это точные указатели: ключевые условия дочитывай в коде по `path:line`, а отсутствие записи не доказывает отсутствие логики (проверяй `Grep`).

## Методика проверок (как не обмануть себя)

1. **Сначала `object_facts` и «как сейчас», потом правка.** До внесения изменений сними `object_facts`, а затем прогони `run_scenario` на исходной ветке — видны реальные обработчики, ветвления и обязательные реквизиты.
2. **Минимум три типа сценариев после `check_branch`:** положительный (правило правки срабатывает), отрицательный (обычный кейс не сломан) и по отдельному сценарию на каждое оговорённое исключение (обмен, вид операции, разрешённые действия).
3. **Ловушка ложной проверки:** если сценарий оборвался раньше кода правки на типовой проверке заполнения (напр. не заполнены обязательные колонки ТЧ `Товары` в `data`) — это не проверка правила; дополни `data` и повтори.
4. **Правила `assume` (когда в отчёте `?`):** подставляй в `assume` только внешние входы из базы (`Константы.<Имя>.Получить()`, `Выборка.Следующий(): true`, поля `Выборка.<Поле>`, `РезультатЗапроса.Пустой(): false`), но **никогда** не подставляй вычисляемый результат собственного кода правки — это подмена проверки ответом.
5. **Контроль покрытия и границы:** при «Перехваты не применяются» сначала почини аннотацию/имя/состав расширения; следи за `изменённых процедур N, исполнены M` (`M < N` значит часть правки не исполнялась); права/РЛС, реальные запросы к базе, фоновые задания и обработчики ожидания честно выноси в «Проверить в базе».

## Диагностика ошибок

Адаптер `executor.py` возвращает различимые коды выхода:

- `0` — проверка пройдена, дефектов конфигурации нет.
- `1` — **дефект конфигурации** (`check` нашёл ошибки компиляции, XML, обработчиков или запросов).
- `2` — **ошибка входа** (неверные аргументы, нет ветки/объекта, несовпадение `expected_sha` / `pinned_sha`).
- `3` — **неподдерживаемая возможность** (подключённый коннектор не поддерживает запрошенную операцию).
- `4` — **исполнитель недоступен** (нет бинарника, нет связи, 401/403, отозван токен, не создан манифест).

Если исполнитель недоступен, не подменяй его молча другим сервисом — покажи причину и отметь, какие проверки остались невыполненными.
