# Обновление доработанной конфигурации 1С — `1yes/1c-vendor-update` (`v0.5.0`)

Перенос клиентских доработок на новый релиз поставщика в отдельной ветке или копии с двусторонним аудитом (B→C против V→R), сверкой прав и отчётом «до / после».

- Веб-страница: `https://tools.1yes.pro/federation/1c-vendor-update/`
- Карточка и актуальный `SHA-256` каталога: `https://cloud.1yes.pro/cloud/v1/federation/units/1yes/1c-vendor-update`
- Мастер подключения 1С: `https://tools.1yes.pro/federation/1c/`

## Что умеет
- Двусторонний аудит объединения через update_diff.py выявляет потерянные правки клиента и поставщика.
- Контролирует роли/права и факты объектов до и после обновления.
- Строит отчёт исполнителя C→R и проверяет ветку до запуска на платформе 1С.

## Установка и проверка SHA-256
- **В приложении 1Yes:** `python3 scripts/fed.py install 1yes/1c-vendor-update` (зеркало `cloud.1yes.pro` и GitHub, автоматическая проверка `SHA-256`).
- **Внешний терминальный агент:** `1yes skill install 1yes/1c-vendor-update` (после `curl -fsSL https://cloud.1yes.pro/install.sh | sh`).
- Вручную: возьмите `package.mirror_url` / `package.url` и `package.sha256` из карточки федерации, проверьте контрольную сумму и распакуйте в `~/.1yes-bb/skills/` (или `~/.agents/skills/`).

## Права (закон 3.6)
- **Берёт:** прежняя типовая, клиентская и новая типовая конфигурации; тестовая копия для запуска 1С
- **Обращается:** удалённый HTTP MCP-исполнитель (только если пользователь настроил remote-mcp или cloud-mcp в .1c-project.json); https://tools.1yes.pro/federation/engine-executor/mcp (облачный MCP-исполнитель — только при выборе cloud-mcp); https://github.com/norouting/1yes-engine (бинарник engine и SHA256SUMS — только при явном выборе локальной установки пользователем); GitHub Releases CDN (скачивание бинарника engine — только при явном выборе локальной установки пользователем); https://cloud.1yes.pro (зеркало архива бинарника engine с проверкой SHA256SUMS при локальной установке)
- **Модели:** никаких
- **Хранит:** ветку/копию кандидата обновления в рабочей папке человека, решения по конфликтам, .1c-project.json без секретов (добавляется в .git/info/exclude), реестр доверенных манифестов ~/.config/1yes/trusted-manifests.json (0600, при использовании executor.py) и отчёт исполнителя C→R; для cloud-mcp адаптер читает без записи уже сохранённый токен ~/.config/1yes/cloud-token.json или активную сессию ~/.config/1yes/bb-session.json. При явном выборе локальной установки сохраняется бинарник engine в ~/.local/bin/engine (или %LOCALAPPDATA%\1yes\bin\engine.exe / %LOCALAPPDATA%\Microsoft\WindowsApps\engine.exe на Windows).
- **Требует:** чтение исходников; запись в изолированную копию; Python 3.9+; git для слияния в репозитории; платформа 1С для проверки на данных; запуск локального engine (local-mcp/local-cli, опционально); отправка изменённых файлов и параметров сценария удалённому исполнителю (при использовании remote-mcp/cloud-mcp); запись .1c-project.json и .git/info/exclude (при подключении исполнителя); скачивание бинарника engine (только при явном выборе локальной установки пользователем)

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0`
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
