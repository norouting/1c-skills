# Тесты Vanessa Automation для 1С — `1yes/1c-vanessa-tests` (`v0.4.3`)

Сценарий тестирования по конфигурации и автотест .feature для Vanessa Automation с шагами, сверенными с её библиотекой.

- Веб-страница: `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-vanessa-tests/index.md`
- Архив (`v0.4.3`, 2026-12-01): `https://github.com/norouting/1c-skills/releases/download/v0.4.3/1c-vanessa-tests-0.4.3.tar.gz`
- SHA-256: `791d6604f977ae61042c370dd7c2d7947b8108768fb1dbbc2f27fcde406d221d`
- Карточка навыка: `https://github.com/1yes-pro/federation/blob/main/registry/units/1yes/1c-vanessa-tests/card.yaml`

## Что умеет
- Строит сценарные тесты и `.feature`-файлы для Vanessa Automation по реальным формам, командам и реквизитам конфигурации.
- Сверяет шаги с библиотекой `va_steps.json` (компонент Vanessa Automation, BSD-3-Clause), чтобы тесты сразу исполнялись без синтаксических ошибок.
- Поддерживает прогон через подключённый исполнитель и проверку критичных веток поведения.

## Установка и проверка
```bash
echo "791d6604f977ae61042c370dd7c2d7947b8108768fb1dbbc2f27fcde406d221d  1c-vanessa-tests-0.4.3.tar.gz" | shasum -a 256 -c -
tar -xzf 1c-vanessa-tests-0.4.3.tar.gz -C ~/.claude/skills/
```

## Права (закон 3.6)
- **Берёт:** задача, решение или правка; выгрузка конфигурации 1С в файлы (формат конфигуратора) на диске человека
- **Обращается:** удалённый HTTP MCP-исполнитель (только если пользователь настроил remote-mcp или cloud-mcp в .1c-project.json)
- **Модели:** никаких
- **Хранит:** файлы сценария и автотеста в рабочей папке человека; секреты не сохраняет
- **Требует:** чтение каталога выгрузки; запись в рабочую папку; запуск python3

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0` (переход в `Apache-2.0` с 2029-11-27)
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
