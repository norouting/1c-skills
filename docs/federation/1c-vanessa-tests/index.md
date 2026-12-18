# Тесты Vanessa Automation для 1С — `1yes/1c-vanessa-tests` (`v0.5.0`)

Сценарий тестирования и готовый .feature автотест Vanessa Automation по конфигурации с проверкой шагов, реквизитов и сравнением JUnit XML до и после обновления.

- Веб-страница: `https://tools.1yes.pro/federation/1c-vanessa-tests/`
- Карточка и актуальный `SHA-256` каталога: `https://cloud.1yes.pro/cloud/v1/federation/units/1yes/1c-vanessa-tests`
- Мастер подключения 1С: `https://tools.1yes.pro/federation/1c/`

## Что умеет
- Сверяет формулировки шагов с библиотекой Vanessa (va_steps.json) и формы через cfg.py.
- Включает compare_runs.py для разбора регрессий между двумя прогонами JUnit XML и va_identity.py для подбора контрагентов.
- Проверяет пустые сценарии и динамическое поведение через подключённый исполнитель.

## Установка и проверка SHA-256
- **В приложении 1Yes:** `python3 scripts/fed.py install 1yes/1c-vanessa-tests` (зеркало `cloud.1yes.pro` и GitHub, автоматическая проверка `SHA-256`).
- **Внешний терминальный агент:** `1yes skill install 1yes/1c-vanessa-tests` (после `curl -fsSL https://cloud.1yes.pro/install.sh | sh`).
- Вручную: возьмите `package.mirror_url` / `package.url` и `package.sha256` из карточки федерации, проверьте контрольную сумму и распакуйте в `~/.1yes-bb/skills/` (или `~/.agents/skills/`).

## Права (закон 3.6)
- **Берёт:** задача, решение или правка; выгрузка конфигурации 1С в файлы (формат конфигуратора) на диске человека
- **Обращается:** удалённый HTTP MCP-исполнитель (только если пользователь настроил remote-mcp или cloud-mcp в .1c-project.json); https://tools.1yes.pro/federation/engine-executor/mcp (облачный MCP-исполнитель — только при выборе cloud-mcp); git-репозиторий конфигурации, указанный пользователем (GitLab/GitHub/Git — при клонировании по references/config-source.md); https://github.com/norouting/1yes-engine (бинарник engine и SHA256SUMS — только при явном выборе локальной установки пользователем); GitHub Releases CDN (скачивание бинарника engine — только при явном выборе локальной установки пользователем)
- **Модели:** никаких
- **Хранит:** .1c-project.json без секретов (добавляется в .git/info/exclude); файлы сценария и автотеста в рабочей папке пользователя и реестр доверенных манифестов ~/.config/1yes/trusted-manifests.json (0600, при использовании executor.py). Подключённый исполнитель может кэшировать факты объекта. При явном выборе локальной установки пользователем сохраняется бинарник engine в ~/.local/bin/engine (или %LOCALAPPDATA%\1yes\bin\engine.exe (или %LOCALAPPDATA%\Microsoft\WindowsApps\engine.exe) на Windows). Для режима cloud-mcp адаптер без записи читает уже сохранённый токен ~/.config/1yes/cloud-token.json или активную сессию приложения 1Yes в ~/.config/1yes/bb-session.json.
- **Требует:** чтение каталога выгрузки; запись в рабочую папку; запуск python3; запуск локального engine (local-mcp/local-cli, опционально); отправка файлов --code-file/--feature-file удалённому исполнителю (при использовании remote-mcp/cloud-mcp); запись .1c-project.json и .git/info/exclude (при подключении исполнителя); скачивание бинарника engine (только при явном выборе локальной установки пользователем)

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0`
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
