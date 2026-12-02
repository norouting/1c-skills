#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Клиент Облака 1Yes (облачный запуск и аванс за услуги) для агентов и терминала. Только стандартная библиотека Python.

  cloud_client.py info                                          прайс-лист, приложения и эндпоинты облака
  cloud_client.py login [--name "Claude Code"]                  вход через 1Yes (device flow, стартовый бонус для новых пользователей)
  cloud_client.py wallet                                        доступная для запусков сумма, история и ссылка для внесения аванса
  cloud_client.py topup <сумма_руб>                             получить ссылку для внесения аванса через CloudPayments
  cloud_client.py run 1yes/engine-executor /scenario --json ... запустить облачное приложение и показать цену
  cloud_client.py mcp-config [1yes/engine-executor]             вывести mcpServers JSON для внешнего агента
  cloud_client.py graph list|index|status|reindex|token|delete  индексация графа конфигурации 1С в облаке 1Yes
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PRODUCTION_CLOUD_URL = "https://cloud.1yes.pro"
DEFAULT_CLOUD_URL = os.environ.get("ONE_YES_CLOUD_URL", PRODUCTION_CLOUD_URL).rstrip("/")
DEFAULT_TOOLS_URL = os.environ.get("ONE_YES_TOOLS_URL", "https://tools.1yes.pro").rstrip("/")
TOKEN_FILE = Path(os.environ.get("ONE_YES_CLOUD_TOKEN_FILE", str(Path.home() / ".config/1yes/cloud-token.json")))


def load_saved_token() -> dict[str, Any] | None:
    if not TOKEN_FILE.exists():
        return None
    try:
        return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_secret_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".1yes-token-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_token(data: dict[str, Any]) -> None:
    save_secret_json(TOKEN_FILE, data)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def http_json(
    url: str,
    *,
    method: str = "GET",
    body: Any = None,
    token: str | None = None,
    timeout: int = 300,
) -> tuple[int, dict[str, str], Any]:
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as resp:
            raw = resp.read()
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            try:
                return resp.status, hdrs, json.loads(raw.decode("utf-8"))
            except ValueError:
                return resp.status, hdrs, raw.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raw = e.read()
        hdrs = {k.lower(): v for k, v in (e.headers.items() if e.headers else [])}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except ValueError:
            parsed = {"error": raw.decode("utf-8", errors="replace")}
        return e.code, hdrs, parsed


def require_token(base: str) -> str:
    env_tok = os.environ.get("ONE_YES_CLOUD_TOKEN", "").strip()
    if env_tok:
        expected_url = os.environ.get("ONE_YES_CLOUD_TOKEN_URL", PRODUCTION_CLOUD_URL).rstrip("/")
        if base != expected_url:
            print(
                f"Отказ: ONE_YES_CLOUD_TOKEN привязан к {expected_url} и не отправляется на {base}. "
                f"Укажите ONE_YES_CLOUD_TOKEN_URL={base} только после явного подтверждения адреса.",
                file=sys.stderr,
            )
            sys.exit(2)
        return env_tok
    saved = load_saved_token()
    if saved and saved.get("token") and saved.get("cloud_url") == base:
        return str(saved["token"])
    print("Не авторизован в Облаке 1Yes. Выполните: cloud_client.py login", file=sys.stderr)
    sys.exit(2)


def _graph_token_path(graph_id: str, explicit_out: str = "") -> Path:
    if explicit_out:
        return Path(explicit_out).expanduser().absolute()
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", graph_id).strip("._") or "graph"
    return (TOKEN_FILE.parent / "graph-tokens" / f"{safe_id}.json").absolute()


def _redact_graph_token_response(data: Any, token_path: Path) -> Any:
    if not isinstance(data, dict):
        return {"token_file": str(token_path)}
    secret_keys = {"token", "access_token", "mcp_token", "secret"}
    out = {k: v for k, v in data.items() if k not in secret_keys}
    mcp_servers = out.get("mcpServers")
    if isinstance(mcp_servers, dict):
        cleaned_servers: dict[str, Any] = {}
        for name, cfg in mcp_servers.items():
            if isinstance(cfg, dict):
                cfg_copy = dict(cfg)
                headers = cfg_copy.get("headers")
                if isinstance(headers, dict):
                    cleaned_headers = {}
                    for hk, hv in headers.items():
                        if hk.lower() == "authorization" and isinstance(hv, str) and "${" not in hv:
                            cleaned_headers[hk] = "Bearer ${ONE_YES_GRAPH_TOKEN}"
                        else:
                            cleaned_headers[hk] = hv
                    cfg_copy["headers"] = cleaned_headers
                cleaned_servers[name] = cfg_copy
            else:
                cleaned_servers[name] = cfg
        out["mcpServers"] = cleaned_servers
    out["token_file"] = str(token_path)
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Клиент Облака 1Yes (облачный запуск и оплата услуг)")
    p.add_argument("--url", default=DEFAULT_CLOUD_URL, help=f"адрес шлюза облака (по умолчанию {DEFAULT_CLOUD_URL})")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="тарифы, приложения и эндпоинты")
    sub.add_parser("apps", help="список облачных приложений")

    lp = sub.add_parser("login", help="войти в 1Yes и получить облачный токен (стартовый бонус новому пользователю)")
    lp.add_argument("--name", default="Агент 1С", help="имя клиента")
    lp.add_argument("--no-wait", action="store_true", help="только выдать ссылку без ожидания")

    sub.add_parser("wallet", help="доступная для запусков сумма и последние списания")

    tp = sub.add_parser("topup", help="создать ссылку для внесения аванса")
    tp.add_argument("amount", type=int, help="сумма аванса в рублях (100..50000 в облаке 1Yes)")

    rp = sub.add_parser("run", help="запустить облачное приложение")
    rp.add_argument("app", help="приложение в формате vendor/name (например 1yes/engine-executor)")
    rp.add_argument("subpath", nargs="?", default="/scenario", help="путь операции (например /scenario)")
    rp.add_argument("--json", dest="json_body", default="{}", help="JSON тела запроса")

    mp = sub.add_parser("mcp-config", help="вывести mcpServers JSON для внешнего агента")
    mp.add_argument("app", nargs="?", default="1yes/engine-executor", help="приложение (по умолчанию 1yes/engine-executor)")

    gp = sub.add_parser("graph", help="индексация графа конфигурации 1С в облаке 1Yes (Graph Builder)")
    gsub = gp.add_subparsers(dest="graph_cmd", required=True)
    gsub.add_parser("list", help="список ваших графов и активных сборок")
    gi = gsub.add_parser("index", help="запустить индексацию конфигурации из git-репозитория в граф")
    gi.add_argument("--title", required=True, help="название конфигурации")
    gi.add_argument("--git-url", required=True, help="HTTPS-адрес git-репозитория конфигурации")
    gi.add_argument("--branch", default="main", help="ветка (по умолчанию main)")
    gi.add_argument("--git-user", default="", help="логин для приватного git (опционально)")
    gi.add_argument("--git-token-env", default="", help="имя переменной окружения с токеном для приватного git (опционально)")
    gs = gsub.add_parser("status", help="проверить статус индексации графа")
    gs.add_argument("id", help="job_id или repo_id")
    gr = gsub.add_parser("reindex", help="переиндексировать граф на новом коммите или повторить после сбоя")
    gr.add_argument("id", help="job_id или repo_id")
    gt = gsub.add_parser("token", help="выпустить MCP-токен доступа к графу, сохранить в файл 0600 и вывести метаданные без секрета")
    gt.add_argument("id", help="job_id или repo_id")
    gt.add_argument("--label", default="1c-graph", help="метка токена")
    gt.add_argument("--out", default="", help="файл для сохранения токена (права 0600; по умолчанию ~/.config/1yes/graph-tokens/<id>.json)")
    gd = gsub.add_parser("delete", help="удалить граф и его копию в облаке")
    gd.add_argument("id", help="job_id или repo_id")

    args = p.parse_args()
    base = args.url.rstrip("/")

    if args.cmd == "info":
        st, _, data = http_json(f"{base}/cloud/v1/info")
        print(json.dumps(data, ensure_ascii=False, indent=2))
        sys.exit(0 if st == 200 else 1)

    if args.cmd == "apps":
        st, _, data = http_json(f"{base}/cloud/v1/apps")
        print(json.dumps(data, ensure_ascii=False, indent=2))
        sys.exit(0 if st == 200 else 1)

    if args.cmd == "login":
        st, _, started = http_json(f"{base}/cloud/v1/auth/start", method="POST", body={"client_name": args.name})
        if st != 200:
            print(json.dumps(started, ensure_ascii=False, indent=2), file=sys.stderr)
            sys.exit(1)
        print(f"Откройте в браузере и войдите в 1Yes:\n  {started['verification_url']}\nКод: {started['user_code']}", flush=True)
        if args.no_wait:
            print(json.dumps(started, ensure_ascii=False, indent=2))
            return
        deadline = time.time() + int(started.get("expires_in", 600))
        while time.time() < deadline:
            time.sleep(int(started.get("interval_s", 2)))
            pst, _, poll = http_json(
                f"{base}/cloud/v1/auth/poll", method="POST", body={"device_code": started["device_code"]},
            )
            if pst != 200:
                print(json.dumps(poll, ensure_ascii=False), file=sys.stderr)
                sys.exit(1)
            status = poll.get("status")
            if status == "pending":
                continue
            if status == "approved":
                save_token({
                    "cloud_url": base,
                    "token": poll["token"],
                    "user_id": poll["user_id"],
                    "email": poll["email"],
                })
                out = {k: v for k, v in poll.items() if k != "token"}
                out["token_file"] = str(TOKEN_FILE)
                print(json.dumps(out, ensure_ascii=False, indent=2))
                return
            print(f"Вход не завершён: {status}", file=sys.stderr)
            sys.exit(1)
        print("Время ожидания входа истекло", file=sys.stderr)
        sys.exit(1)

    if args.cmd == "wallet":
        st, _, data = http_json(f"{base}/cloud/v1/wallet", token=require_token(base))
        print(json.dumps(data, ensure_ascii=False, indent=2))
        sys.exit(0 if st == 200 else 1)

    if args.cmd == "topup":
        st, _, data = http_json(
            f"{base}/cloud/v1/wallet/topup", method="POST", body={"amount_rub": args.amount}, token=require_token(base),
        )
        print(json.dumps(data, ensure_ascii=False, indent=2))
        sys.exit(0 if st == 200 else 1)

    if args.cmd == "run":
        payload = json.loads(args.json_body)
        subpath = "/" + args.subpath.lstrip("/")
        st, hdrs, data = http_json(
            f"{base}/cloud/v1/run/{args.app.strip('/')}{subpath}",
            method="POST",
            body=payload,
            token=require_token(base),
        )
        if st == 402:
            print(json.dumps(data, ensure_ascii=False, indent=2), file=sys.stderr)
            sys.exit(4)
        print(json.dumps(data, ensure_ascii=False, indent=2) if isinstance(data, (dict, list)) else data)
        if hdrs.get("x-1yes-cost-rub"):
            print(
                f"\n[Облако 1Yes] Запуск стоил {hdrs['x-1yes-cost-rub']} ₽ "
                f"({hdrs.get('x-1yes-duration-sec', '?')} с) · доступно для запусков: {hdrs.get('x-1yes-balance-rub', '?')} ₽",
                file=sys.stderr,
            )
        sys.exit(0 if 200 <= st < 300 else 1)

    if args.cmd == "mcp-config":
        app_slug = args.app.strip("/")
        mcp_url = (
            f"{DEFAULT_TOOLS_URL}/federation/engine-executor/mcp"
            if app_slug == "1yes/engine-executor" and (base == PRODUCTION_CLOUD_URL or os.environ.get("ONE_YES_TOOLS_URL"))
            else f"{base}/cloud/v1/mcp/{app_slug}"
        )
        cfg = {
            "mcpServers": {
                "1yes-cloud-executor": {
                    "type": "http",
                    "url": mcp_url,
                    "headers": {"Authorization": "Bearer ${ONE_YES_CLOUD_TOKEN}"},
                }
            }
        }
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return

    if args.cmd == "graph":
        tok = require_token(base)
        if args.graph_cmd == "list":
            st, _, data = http_json(f"{base}/cloud/v1/graphs", token=tok)
            print(json.dumps(data, ensure_ascii=False, indent=2))
            sys.exit(0 if st == 200 else 1)
        if args.graph_cmd == "index":
            payload: dict[str, Any] = {
                "title": args.title,
                "git_url": args.git_url,
                "branch": args.branch,
            }
            if args.git_user:
                payload["git_username"] = args.git_user
            if args.git_token_env:
                gtok = os.environ.get(args.git_token_env, "").strip()
                if not gtok:
                    print(f"Не задана переменная окружения с git-токеном: {args.git_token_env}", file=sys.stderr)
                    sys.exit(2)
                payload["git_token"] = gtok
            st, _, data = http_json(f"{base}/cloud/v1/graphs/index", method="POST", body=payload, token=tok)
            if st == 402:
                print(json.dumps(data, ensure_ascii=False, indent=2), file=sys.stderr)
                sys.exit(4)
            print(json.dumps(data, ensure_ascii=False, indent=2))
            sys.exit(0 if 200 <= st < 300 else 1)
        if args.graph_cmd == "status":
            st, _, data = http_json(f"{base}/cloud/v1/graphs/{args.id}", token=tok)
            print(json.dumps(data, ensure_ascii=False, indent=2))
            sys.exit(0 if st == 200 else 1)
        if args.graph_cmd == "reindex":
            st, _, data = http_json(f"{base}/cloud/v1/graphs/{args.id}/reindex", method="POST", body={}, token=tok)
            if st == 402:
                print(json.dumps(data, ensure_ascii=False, indent=2), file=sys.stderr)
                sys.exit(4)
            print(json.dumps(data, ensure_ascii=False, indent=2))
            sys.exit(0 if 200 <= st < 300 else 1)
        if args.graph_cmd == "token":
            st, _, data = http_json(
                f"{base}/cloud/v1/graphs/{args.id}/token",
                method="POST",
                body={"label": args.label},
                token=tok,
            )
            if 200 <= st < 300:
                out_path = _graph_token_path(args.id, args.out)
                stored = dict(data) if isinstance(data, dict) else {"token": data}
                stored.setdefault("cloud_url", base)
                save_secret_json(out_path, stored)
                print(json.dumps(_redact_graph_token_response(data, out_path), ensure_ascii=False, indent=2))
                sys.exit(0)
            print(json.dumps(data, ensure_ascii=False, indent=2), file=sys.stderr)
            sys.exit(1)
        if args.graph_cmd == "delete":
            st, _, data = http_json(f"{base}/cloud/v1/graphs/{args.id}", method="DELETE", token=tok)
            print(json.dumps(data, ensure_ascii=False, indent=2))
            sys.exit(0 if 200 <= st < 300 else 1)


if __name__ == "__main__":
    main()
