# Подключение исполнителя кода 1С — `1yes/1c-executor-setup` (`v0.4.3`)

Настраивает универсальный коннектор исполнителя кода 1С (локальный stdio MCP, удалённый HTTP MCP или CLI), проверяет версию, возможности и Git SHA и сохраняет манифест .1c-project.json для рабочих навыков.

- Веб-страница: `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-executor-setup/index.md`
- Архив (`v0.4.3`, 2026-12-01): `https://github.com/norouting/1c-skills/releases/download/v0.4.3/1c-executor-setup-0.4.3.tar.gz`
- SHA-256: `9f714f9a7e1976960cdb568e3a4df714016d9ca9d1b7026bf54cf62c4aa54eaa`
- Карточка навыка: `https://github.com/1yes-pro/federation/blob/main/registry/units/1yes/1c-executor-setup/card.yaml`

## Что умеет
- Подключает исполнитель кода 1С к git-репозиторию конфигурации в нужном режиме: облачный (`cloud-mcp`, рекомендуем), локальный (`local-mcp` через `1yes/1c-engine-local`), удалённый HTTP MCP или CLI.
- Проверяет версию исполнителя, список доступных инструментов (`object_facts`, `run_scenario`, `check_branch`, `render_form`) и Git SHA.
- Сохраняет чистый проектный манифест `.1c-project.json` без секретов — токены остаются в окружении или защищённом файле.

## Установка и проверка
```bash
echo "9f714f9a7e1976960cdb568e3a4df714016d9ca9d1b7026bf54cf62c4aa54eaa  1c-executor-setup-0.4.3.tar.gz" | shasum -a 256 -c -
tar -xzf 1c-executor-setup-0.4.3.tar.gz -C ~/.claude/skills/
python3 ~/.claude/skills/1c-executor-setup/scripts/executor.py status --repo /path/to/1c-repo
```

## Права (закон 3.6)
- **Берёт:** путь к git-репо выгрузки конфигурации; параметры локального бинарника или удалённого коннектора
- **Обращается:** https://cloud.1yes.pro (при выборе облачного исполнителя); удалённый HTTP MCP-сервер пользователя (при выборе remote-mcp)
- **Модели:** никаких
- **Хранит:** манифест .1c-project.json без секретов в корне проекта; токены остаются в переменных окружения или файле пользователя
- **Требует:** чтение git-репо конфигурации; запись .1c-project.json; запуск python3

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0` (переход в `Apache-2.0` с 2029-11-27)
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
