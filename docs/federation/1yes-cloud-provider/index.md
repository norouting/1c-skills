# Облачный провайдер 1Yes (оплата услуг, облачная индексация графа и запуски) — `1yes/1yes-cloud-provider` (`v0.4.1`)

> Обзор возможностей облака. Для работы с графом используйте клиент из навыка 1c-config-chat.

Навык и CLI-инструменты (cloud_client.py, oafcloud.py) для входа в облако 1Yes, внесения аванса за услуги (стартовый бонус 50 ₽), облачной индексации графа конфигурации 1С, запуска приложений с посекундной оплатой и публикации своих контейнеров.

- Веб-страница: `https://github.com/norouting/1c-skills/blob/main/docs/federation/1yes-cloud-provider/index.md`
- Архив (`v0.4.1`, 2026-11-27): `https://github.com/norouting/1c-skills/releases/download/v0.4.1/1yes-cloud-provider-0.4.1.tar.gz`
- SHA-256: `42fe1d770fbe32ac0f5638d0e217b57a05709955beada9a9f983d2e8d965d794`

## Что умеет
- Вход в аккаунт Облака 1Yes (`cloud_client.py login`) и автоматическое начисление **50 ₽** стартового бонуса новым пользователям.
- Аванс за услуги Облака 1Yes (`wallet`, `topup`, доступная для запусков сумма и история операций).
- Запуск **облачной индексации графа конфигурации 1С** (`graph index`, `graph status`, `graph list`) — см. также страницу сервиса `/federation/graph-index/`.
- Облачный запуск **исполнителя кода 1С** с посекундной тарификацией — см. `/federation/engine-executor/`.

## Установка и проверка
```bash
echo "42fe1d770fbe32ac0f5638d0e217b57a05709955beada9a9f983d2e8d965d794  1yes-cloud-provider-0.4.1.tar.gz" | shasum -a 256 -c -
# Вход в Облако 1Yes и проверка доступной суммы и тарифов
python3 ~/.claude/skills/1yes-cloud-provider/scripts/cloud_client.py login --name "Чат 1С"
python3 ~/.claude/skills/1yes-cloud-provider/scripts/cloud_client.py info
python3 ~/.claude/skills/1yes-cloud-provider/scripts/cloud_client.py wallet
```

## Права (закон 3.6)
- **Берёт:** запросы пользователя к облачным инструментам, адрес git-репозитория конфигурации для индексации графа
- **Обращается:** https://tools.1yes.pro (живые MCP/HTTP-шлюзы исполнителя и графа); https://cloud.1yes.pro; https://app.1yes.pro (вход в аккаунт 1Yes)
- **Модели:** никаких
- **Хранит:** токен доступа ~/.config/1yes/cloud-token.json (права 0600) на компьютере пользователя, до выхода или отзыва
- **Требует:** запуск python3; сетевой доступ к cloud.1yes.pro

## Лицензия и поддержка
- Лицензия: `BUSL-1.1 AND LicenseRef-OAF-AC-1.0` (переход в `Apache-2.0` с 2029-11-27)
- Правообладатель: ООО «Старшип.про» (1Yes)
- Поддержка: `support@1yes.pro` / `crew@1yes.pro`
