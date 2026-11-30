# Тесты Vanessa Automation для 1С — `1yes/1c-vanessa-tests` (`v0.4.2`)

Сценарий тестирования по конфигурации и автотест .feature для Vanessa Automation с шагами, сверенными с её библиотекой.

- Веб-страница: `https://github.com/norouting/1c-skills/blob/main/docs/federation/1c-vanessa-tests/index.md`
- Архив (`v0.4.2`, 2026-11-30): `https://github.com/norouting/1c-skills/releases/download/v0.4.2/1c-vanessa-tests-0.4.2.tar.gz`
- SHA-256: `a4ed091ffc26ea973b23725163587586e95345afd1a6938e58086b09f27c3cc2`
- Карточка навыка: `https://github.com/norouting/1c-skills/blob/main/federation/units/1yes/1c-vanessa-tests/card.yaml`

## Что умеет
- Строит сценарные тесты и `.feature`-файлы для Vanessa Automation по реальным формам, командам и реквизитам конфигурации.
- Сверяет шаги с библиотекой `va_steps.json` (компонент Vanessa Automation, BSD-3-Clause), чтобы тесты сразу исполнялись без синтаксических ошибок.
- Поддерживает прогон через подключённый исполнитель и проверку критичных веток поведения.

## Установка и проверка
```bash
echo "a4ed091ffc26ea973b23725163587586e95345afd1a6938e58086b09f27c3cc2  1c-vanessa-tests-0.4.2.tar.gz" | shasum -a 256 -c -
tar -xzf 1c-vanessa-tests-0.4.2.tar.gz -C ~/.claude/skills/
```

## Права (закон 3.6)
- **Берёт:** задача, решение или правка; выгрузка конфигурации 1С в файлы (формат конфигуратора) на диске человека
- **Обращается:** удалённый HTTP MCP-исполнитель (только если пользователь настроил remote-mcp или cloud-mcp в .1c-project.json)
- **Модели:** никаких
- **Хранит:** файлы сценария и автотеста в рабочей папке человека; секреты не сохраняет
- **Требует:** чтение каталога выгрузки; запись в рабочую папку; запуск python3

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0` (переход в `Apache-2.0` с 2029-11-30)
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
