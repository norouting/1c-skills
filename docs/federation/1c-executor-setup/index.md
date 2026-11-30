# Подключение исполнителя кода 1С — `1yes/1c-executor-setup` (`v0.4.2`)

Настраивает универсальный коннектор исполнителя кода 1С (локальный stdio MCP, удалённый HTTP MCP или CLI), проверяет версию, возможности и Git SHA и сохраняет манифест .1c-project.json для рабочих навыков.

- Веб-страница: `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-executor-setup/index.md`
- Архив (`v0.4.2`, 2026-11-30): `https://github.com/norouting/1c-skills/releases/download/v0.4.2/1c-executor-setup-0.4.2.tar.gz`
- SHA-256: `f18cc2cccc5b08f8ab3eaa47ab9281c9a6db0a8c2d19a87e6a9f325805f2d410`
- Карточка навыка: `https://github.com/norouting/1c-skills/blob/main/federation/units/1yes/1c-executor-setup/card.yaml`

## Что умеет
- Подключает исполнитель кода 1С к git-репозиторию конфигурации в нужном режиме: облачный (`cloud-mcp`, рекомендуем), локальный (`local-mcp` через `1yes/1c-engine-local`), удалённый HTTP MCP или CLI.
- Проверяет версию исполнителя, список доступных инструментов (`object_facts`, `run_scenario`, `check_branch`, `render_form`) и Git SHA.
- Сохраняет чистый проектный манифест `.1c-project.json` без секретов — токены остаются в окружении или защищённом файле.

## Установка и проверка
```bash
echo "f18cc2cccc5b08f8ab3eaa47ab9281c9a6db0a8c2d19a87e6a9f325805f2d410  1c-executor-setup-0.4.2.tar.gz" | shasum -a 256 -c -
tar -xzf 1c-executor-setup-0.4.2.tar.gz -C ~/.claude/skills/
python3 ~/.claude/skills/1c-executor-setup/scripts/executor.py status --repo /path/to/1c-repo
```

## Права (закон 3.6)
- **Берёт:** путь к git-репо выгрузки конфигурации; параметры локального бинарника или удалённого коннектора
- **Обращается:** https://cloud.1yes.pro (при выборе облачного исполнителя); удалённый HTTP MCP-сервер пользователя (при выборе remote-mcp)
- **Модели:** никаких
- **Хранит:** манифест .1c-project.json без секретов в корне проекта; токены остаются в переменных окружения или файле пользователя
- **Требует:** чтение git-репо конфигурации; запись .1c-project.json; запуск python3

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0` (переход в `Apache-2.0` с 2029-11-30)
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
