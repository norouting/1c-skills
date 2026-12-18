# Доработки конфигурации 1С относительно типовой — `1yes/1c-customization-diff` (`v0.5.0`)

Инвентарь отличий текущей конфигурации от чистой поставки того же релиза, карта доработок по бизнес-операциям и оценка влияния нового релиза поставщика.

- Веб-страница: `https://tools.1yes.pro/federation/1c-customization-diff/`
- Карточка и актуальный `SHA-256` каталога: `https://cloud.1yes.pro/cloud/v1/federation/units/1yes/1c-customization-diff`
- Мастер подключения 1С: `https://tools.1yes.pro/federation/1c/`

## Что умеет
- Точный разбор отличий XML и процедур BSL через update_diff.py без клиентского Git-сервера.
- Выявляет прямые пересечения с новым релизом поставщика и косвенные риски через связи и права ролей.
- Готовит отчёт исполнителя B→C и список зон приёмки для аналитика и тестирования.

## Установка и проверка SHA-256
- **В приложении 1Yes:** `python3 scripts/fed.py install 1yes/1c-customization-diff` (зеркало `cloud.1yes.pro` и GitHub, автоматическая проверка `SHA-256`).
- **Внешний терминальный агент:** `1yes skill install 1yes/1c-customization-diff` (после `curl -fsSL https://cloud.1yes.pro/install.sh | sh`).
- Вручную: возьмите `package.mirror_url` / `package.url` и `package.sha256` из карточки федерации, проверьте контрольную сумму и распакуйте в `~/.1yes-bb/skills/` (или `~/.agents/skills/`).

## Права (закон 3.6)
- **Берёт:** выгрузка конфигурации 1С в файлы (формат конфигуратора) на диске человека; чистые версии поставщика или ревизии локального репозитория
- **Обращается:** удалённый HTTP MCP-исполнитель (только если пользователь настроил remote-mcp или cloud-mcp в .1c-project.json); https://tools.1yes.pro/federation/engine-executor/mcp (облачный MCP-исполнитель — только при выборе cloud-mcp); https://github.com/norouting/1yes-engine (бинарник engine и SHA256SUMS — только при явном выборе локальной установки пользователем); GitHub Releases CDN (скачивание бинарника engine — только при явном выборе локальной установки пользователем); https://cloud.1yes.pro (зеркало архива бинарника engine с проверкой SHA256SUMS при локальной установке)
- **Модели:** никаких
- **Хранит:** инвентарь различий, карту доработок и отчёт исполнителя B→C в рабочей папке человека, .1c-project.json без секретов (добавляется в .git/info/exclude) и реестр доверенных манифестов ~/.config/1yes/trusted-manifests.json (0600, при использовании executor.py); для cloud-mcp адаптер читает без записи уже сохранённый токен ~/.config/1yes/cloud-token.json или активную сессию ~/.config/1yes/bb-session.json. При явном выборе локальной установки сохраняется бинарник engine в ~/.local/bin/engine (или %LOCALAPPDATA%\1yes\bin\engine.exe / %LOCALAPPDATA%\Microsoft\WindowsApps\engine.exe на Windows).
- **Требует:** чтение выгрузок; запись отчёта; Python 3.9+; git для сравнения ревизий; запуск локального engine (local-mcp/local-cli, опционально); отправка изменённых файлов и параметров сценария удалённому исполнителю (при использовании remote-mcp/cloud-mcp); запись .1c-project.json и .git/info/exclude (при подключении исполнителя); скачивание бинарника engine (только при явном выборе локальной установки пользователем)

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0`
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
