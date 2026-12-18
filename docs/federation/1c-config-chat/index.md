# Чат с конфигурацией 1С — `1yes/1c-config-chat` (`v0.5.0`)

Пошаговый мастер подключения (исходники, облачный граф, облачный или локальный исполнитель, живая база read-only) и точные ответы по конфигурации 1С.

- Веб-страница: `https://tools.1yes.pro/federation/1c-config-chat/`
- Карточка и актуальный `SHA-256` каталога: `https://cloud.1yes.pro/cloud/v1/federation/units/1yes/1c-config-chat`
- Мастер подключения 1С: `https://tools.1yes.pro/federation/1c/`

## Что умеет
- Проводит пользователя по 4 понятным шагам с рекомендуемым вариантом первым.
- Автоматически подхватывает вход в Облако 1Yes из приложения 1Yes (или предлагает вход / открытие приложения при истечении сессии).
- Содержит встроенные скрипты cfg.py, executor.py и cloud_client.py (умная работа с прокси, зеркало архивов и исполнителя с проверкой SHA-256).

## Установка и проверка SHA-256
- **В приложении 1Yes:** `python3 scripts/fed.py install 1yes/1c-config-chat` (зеркало `cloud.1yes.pro` и GitHub, автоматическая проверка `SHA-256`).
- **Внешний терминальный агент:** `1yes skill install 1yes/1c-config-chat` (после `curl -fsSL https://cloud.1yes.pro/install.sh | sh`).
- Вручную: возьмите `package.mirror_url` / `package.url` и `package.sha256` из карточки федерации, проверьте контрольную сумму и распакуйте в `~/.1yes-bb/skills/` (или `~/.agents/skills/`).

## Права (закон 3.6)
- **Берёт:** выгрузка конфигурации 1С в файлы (формат конфигуратора) на диске человека; вопросы пользователя по конфигурации 1С; по выбору пользователя: адрес и ветка Git, токен доступа к приватному Git для облачной индексации; выборки настроек и данных живой базы 1С (только на чтение, если шлюз подключён пользователем)
- **Обращается:** https://cloud.1yes.pro; https://tools.1yes.pro (облачный исполнитель и MCP графа); https://app.1yes.pro (вход в аккаунт 1Yes); адреса облака и инструментов, выбранные пользователем через ONE_YES_CLOUD_URL и ONE_YES_TOOLS_URL; git-репозиторий конфигурации, указанный пользователем (GitLab/GitHub/Git); удалённый HTTP MCP-исполнитель или шлюз живой базы 1С (если подключены пользователем); https://github.com/norouting/1yes-engine (бинарник engine и SHA256SUMS — только при явном выборе локальной установки пользователем); GitHub Releases CDN (скачивание бинарника engine — только при явном выборе локальной установки пользователем); https://cloud.1yes.pro (каталог и зеркало архивов федерации, зеркало бинарника engine с проверкой SHA256SUMS, облачный исполнитель и графы); https://api.github.com/repos/norouting/1yes-engine (метаданные релиза engine — только при явном выборе локальной установки пользователем); https://llm.1yes.pro (или ONE_YES_GATEWAY_URL — только при явном вызове agent-setup пользователем)
- **Модели:** никаких
- **Хранит:** локальный клон выгрузки; .1c-project.json без секретов (добавляется в .git/info/exclude); реестр доверенных манифестов ~/.config/1yes/trusted-manifests.json (0600); токен входа в Облако 1Yes вместе с user_id и email в ~/.config/1yes/cloud-token.json (0600, либо по пути из ONE_YES_CLOUD_TOKEN_FILE); выпущенный MCP-токен графа в ~/.config/1yes/graph-tokens/<id>.json (0600). По запросу пользователя облако хранит построенный граф, выпущенный токен графа и параметры подключения источника, включая переданный для приватного Git токен. Срок хранения зависит от удаления пользователем. При явном выборе локальной установки пользователем сохраняется бинарник engine в ~/.local/bin/engine (или %LOCALAPPDATA%\1yes\bin\engine.exe (или %LOCALAPPDATA%\Microsoft\WindowsApps\engine.exe) на Windows). Для режима cloud-mcp адаптер без записи читает уже сохранённый токен ~/.config/1yes/cloud-token.json или активную сессию приложения 1Yes в ~/.config/1yes/bb-session.json. При явном вызове skill install сохраняются скачанные навыки в ~/.agents/skills, ~/.claude/skills, ~/.codex/skills и $BB_DATA_DIR/skills (~/.1yes-bb/skills), а при явном вызове agent-setup — настройки терминальных агентов (~/.claude/settings.json, ~/.codex/config.toml, ~/.config/1yes/agent-env.sh).
- **Требует:** чтение каталога выгрузки; запуск python3; запуск локального engine (local-mcp/local-cli, опционально); отправка файлов --code-file/--feature-file удалённому исполнителю (при использовании remote-mcp/cloud-mcp); запись .1c-project.json и .git/info/exclude (при подключении исполнителя); скачивание бинарника engine (только при явном выборе локальной установки пользователем)

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0`
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
