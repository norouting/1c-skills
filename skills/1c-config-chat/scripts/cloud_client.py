#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-12-18. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Клиент Облака 1Yes для людей и AI-агентов (только стандартная библиотека Python).

Быстрый старт:
  cloud_client.py doctor                                        понятная проверка настройки на русском + следующий шаг
  cloud_client.py login [--name "Мой агент"]                    вход в 1Yes (новым пользователям начисляется 50 ₽ на пробу)
  cloud_client.py status                                        полный JSON-статус (аккаунт, баланс, агенты, навыки, графы)
  cloud_client.py agent-setup all --key-env ONE_YES_LLM_KEY     подключить Claude Code, Codex, Gemini, Grok к подписке 1Yes
  cloud_client.py skill list | search <слово> | install <имя>   найти и поставить навыки/инструменты из каталога федерации
  cloud_client.py engine-install                                скачать, проверить SHA-256 и поставить локальный исполнитель 1С

Кошелёк и облачные инструменты 1С:
  cloud_client.py info                                          актуальные тарифы, приложения и адреса облака
  cloud_client.py wallet | topup <сумма_руб>                    баланс, история и ссылка для внесения аванса
  cloud_client.py run 1yes/engine-executor /scenario --json ... запустить облачный исполнитель 1С
  cloud_client.py mcp-config [1yes/engine-executor]             вывести mcpServers JSON для внешнего агента
  cloud_client.py graph list|index|status|reindex|token|delete  облачная индексация графа конфигурации 1С
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

PRODUCTION_CLOUD_URL = "https://cloud.1yes.pro"
PRODUCTION_GATEWAY_URL = "https://llm.1yes.pro"
DEFAULT_CLOUD_URL = os.environ.get("ONE_YES_CLOUD_URL", PRODUCTION_CLOUD_URL).rstrip("/")
DEFAULT_TOOLS_URL = os.environ.get("ONE_YES_TOOLS_URL", "https://tools.1yes.pro").rstrip("/")
DEFAULT_GATEWAY_URL = os.environ.get("ONE_YES_GATEWAY_URL", PRODUCTION_GATEWAY_URL).rstrip("/")
TOKEN_FILE = Path(os.environ.get("ONE_YES_CLOUD_TOKEN_FILE", str(Path.home() / ".config/1yes/cloud-token.json")))
_DEFAULT_BB_SESSION_FILE = str(Path.home() / ".config/1yes/bb-session.json")
BB_SESSION_FILE = Path(os.environ.get("ONE_YES_BB_SESSION_FILE", _DEFAULT_BB_SESSION_FILE))
AGENT_ENV_FILE = Path(os.environ.get("ONE_YES_AGENT_ENV_FILE", str(Path.home() / ".config/1yes/agent-env.sh")))
WORKPLACE_CLOUD_TOKEN_FALLBACK = Path("/automation-quota/cloud-token")
DEFAULT_ENGINE_REPO = "norouting/1yes-engine"


def _bb_session_path() -> Path:
    env_val = os.environ.get("ONE_YES_BB_SESSION_FILE", "").strip()
    if env_val and str(BB_SESSION_FILE) == _DEFAULT_BB_SESSION_FILE:
        return Path(env_val).expanduser()
    return BB_SESSION_FILE


def _parse_iso_ts(raw: Any) -> float | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def _load_token_entry(
    path: Path,
    *,
    default_source: str,
    expected_url: str,
    allow_plain: bool = False,
) -> tuple[str | None, str | None, str]:
    if not path.is_file():
        return None, None, ""
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None, None, ""
    if not raw:
        return None, None, ""
    if raw.startswith("{"):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return None, None, ""
        if not isinstance(parsed, dict) or not parsed.get("token"):
            return None, None, ""
        exp = _parse_iso_ts(parsed.get("expires_at"))
        if exp is not None and exp <= time.time() + 30:
            return None, None, ""
        saved_url = str(parsed.get("cloud_url") or "").rstrip("/")
        if not saved_url or saved_url != expected_url:
            return None, None, ""
        src = str(parsed.get("source") or default_source)
        return str(parsed["token"]).strip(), (str(parsed["email"]) if parsed.get("email") else None), src
    if not allow_plain:
        return None, None, ""
    # Plain-text single-line token (e.g. /automation-quota/cloud-token with bbc_...)
    src = "workplace" if raw.startswith("bbc_") else default_source
    return raw, None, src


def load_saved_token() -> dict[str, Any] | None:
    if not TOKEN_FILE.exists():
        return None
    try:
        parsed = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None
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


def _is_valid_http_proxy(url: str) -> bool:
    if not url or "\r" in url or "\n" in url or any(ord(ch) < 32 for ch in url):
        return False
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        _ = parsed.port
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.hostname)


def _valid_http_proxies() -> dict[str, str]:
    raw = urllib.request.getproxies()
    valid: dict[str, str] = {}
    for scheme in ("http", "https"):
        raw_val = str(raw.get(scheme) or "")
        if _is_valid_http_proxy(raw_val):
            valid[scheme] = raw_val.strip()
    raw_all = str(raw.get("all") or "")
    if _is_valid_http_proxy(raw_all):
        all_val = raw_all.strip()
        for scheme in ("http", "https"):
            if not str(raw.get(scheme) or "").strip():
                valid[scheme] = all_val
    return valid


def _build_http_opener(*extra_handlers: Any) -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler(_valid_http_proxies()), *extra_handlers)


def _has_socks_proxy() -> bool:
    for scheme, val in urllib.request.getproxies().items():
        key = str(scheme).lower()
        if key == "no":
            continue
        low = str(val or "").strip().lower()
        if not low:
            continue
        if key.startswith("socks") or low.startswith(("socks://", "socks4://", "socks4a://", "socks5://", "socks5h://")):
            return True
    return False


def _curl_download_bytes(url: str, timeout: int, max_bytes: int) -> bytes:
    curl_bin = shutil.which("curl")
    if not curl_bin:
        raise RuntimeError("curl не найден")
    proc = subprocess.run(
        [
            curl_bin,
            "-fsSL",
            "--max-time",
            str(int(timeout)),
            "--max-filesize",
            str(int(max_bytes)),
            "--",
            url,
        ],
        capture_output=True,
        env=os.environ.copy(),
        timeout=int(timeout) + 10,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip() or f"код выхода {proc.returncode}"
        raise RuntimeError(f"не удалось скачать {url} через curl: {detail}")
    data = proc.stdout
    if len(data) > max_bytes:
        raise RuntimeError(f"Файл по адресу {url} превышает допустимый размер ({max_bytes // (1024 * 1024)} МБ)")
    return data


def _parse_curl_headers(raw_headers: str) -> dict[str, str]:
    blocks = [blk.strip() for blk in re.split(r"\r?\n\r?\n", raw_headers) if ":" in blk]
    if not blocks:
        return {}
    out: dict[str, str] = {}
    for line in blocks[-1].splitlines():
        if ":" not in line or line.startswith("HTTP/"):
            continue
        key, val = line.split(":", 1)
        out[key.strip().lower()] = val.strip()
    return out


def _curl_http_json(
    url: str,
    *,
    method: str,
    data: bytes | None,
    headers: dict[str, str],
    timeout: int,
) -> tuple[int, dict[str, str], Any]:
    curl_bin = shutil.which("curl")
    if not curl_bin:
        raise urllib.error.URLError("curl не найден")
    if any(ch in url for ch in ("\r", "\n", "\x00")):
        raise ValueError("Недопустимый URL для curl")
    with tempfile.TemporaryDirectory(prefix="1yes-curl-") as td:
        tmp = Path(td)
        cfg_path = tmp / "curl.cfg"
        hdr_path = tmp / "headers.txt"
        body_path = tmp / "body.bin"
        cfg_lines = [f"url = {json.dumps(url)}"]
        for hk, hv in headers.items():
            line = f"{hk}: {hv}"
            if any(ch in line for ch in ("\r", "\n", "\x00")):
                raise ValueError(f"Недопустимый заголовок для curl: {hk}")
            cfg_lines.append(f"header = {json.dumps(line)}")
        fd = os.open(cfg_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(cfg_lines) + "\n")
        cmd = [
            curl_bin,
            "-sS",
            "--max-time",
            str(int(timeout)),
            "-X",
            method,
            "-D",
            str(hdr_path),
            "-o",
            str(body_path),
            "-w",
            "%{http_code}",
            "-K",
            str(cfg_path),
        ]
        if data is not None:
            cmd.extend(["--data-binary", "@-"])
        proc = subprocess.run(
            cmd,
            input=data,
            capture_output=True,
            env=os.environ.copy(),
            timeout=int(timeout) + 10,
        )
        if proc.returncode != 0:
            detail = proc.stderr.decode("utf-8", errors="replace").strip() or f"код выхода {proc.returncode}"
            raise urllib.error.URLError(detail)
        code_raw = proc.stdout.decode("ascii", errors="replace").strip()
        try:
            status = int(code_raw)
        except ValueError as exc:
            raise urllib.error.URLError(f"некорректный HTTP-код curl: {code_raw!r}") from exc
        hdrs = _parse_curl_headers(hdr_path.read_text(encoding="utf-8", errors="replace")) if hdr_path.is_file() else {}
        raw = body_path.read_bytes() if body_path.is_file() else b""
    try:
        return status, hdrs, json.loads(raw.decode("utf-8"))
    except ValueError:
        text = raw.decode("utf-8", errors="replace")
        return status, hdrs, ({"error": text} if status >= 400 else text)


def http_json(
    url: str,
    *,
    method: str = "GET",
    body: Any = None,
    token: str | None = None,
    extra_headers: dict[str, str] | None = None,
    timeout: int = 300,
) -> tuple[int, dict[str, str], Any]:
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _build_http_opener(NoRedirect()).open(req, timeout=timeout) as resp:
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
    except (urllib.error.URLError, OSError):
        if _has_socks_proxy() and shutil.which("curl"):
            return _curl_http_json(
                url,
                method=method,
                data=data,
                headers=headers,
                timeout=timeout,
            )
        raise


def _resolve_token_with_source(base: str) -> tuple[str | None, str | None, str | None, str]:
    """Return (token, email, error_message, source) from env, token file, BB session bridge, or workplace quota."""
    env_tok = (os.environ.get("ONE_YES_CLOUD_TOKEN", "") or os.environ.get("OAF_CLOUD_TOKEN", "")).strip()
    if env_tok:
        expected_url = os.environ.get("ONE_YES_CLOUD_TOKEN_URL", PRODUCTION_CLOUD_URL).rstrip("/")
        if base != expected_url:
            return (
                None,
                None,
                f"Отказ: ONE_YES_CLOUD_TOKEN привязан к {expected_url} и не отправляется на {base}. "
                f"Укажите ONE_YES_CLOUD_TOKEN_URL={base} только после явного подтверждения адреса.",
                "",
            )
        return env_tok, None, None, "env"

    plain_expected = (
        os.environ.get("ONE_YES_CLOUD_TOKEN_URL")
        or os.environ.get("WORKPLACE_URL")
        or os.environ.get("BB_WORKPLACE_URL")
        or PRODUCTION_CLOUD_URL
    ).rstrip("/")

    if TOKEN_FILE.is_file():
        saved = load_saved_token()
        if saved is not None:
            if saved.get("token") and str(saved.get("cloud_url") or "").rstrip("/") == base:
                return str(saved["token"]), saved.get("email"), None, "cloud-token"
        elif base == plain_expected:
            tok, email, src = _load_token_entry(
                TOKEN_FILE, default_source="token-file", expected_url=base, allow_plain=True
            )
            if tok:
                return tok, email, None, src

    tok, email, src = _load_token_entry(
        _bb_session_path(), default_source="bb-desktop", expected_url=base, allow_plain=False
    )
    if tok:
        return tok, email, None, src

    wp_expected = (
        os.environ.get("WORKPLACE_URL")
        or os.environ.get("BB_WORKPLACE_URL")
        or ""
    ).rstrip("/")
    wp_tok_path = Path(os.environ.get("BB_WORKPLACE_CLOUD_TOKEN_FILE") or str(WORKPLACE_CLOUD_TOKEN_FALLBACK))
    if wp_expected and base == wp_expected and wp_tok_path.is_file():
        tok, email, src = _load_token_entry(
            wp_tok_path, default_source="workplace", expected_url=base, allow_plain=True
        )
        if tok:
            return tok, email, None, src

    return None, None, None, ""


def _cli_hint() -> str:
    return (
        "1yes"
        if (
            os.environ.get("ONE_YES_CLI_NAME") == "1yes"
            or Path(sys.argv[0]).name == "1yes"
            or (Path(sys.argv[0]).as_posix() == "/opt/workplace/cloud_client.py" and shutil.which("1yes"))
        )
        else "python3 cloud_client.py"
    )


def _is_bb_session_expired(base: str) -> bool:
    bb_path = _bb_session_path()
    if not bb_path.is_file():
        return False
    try:
        parsed = json.loads(bb_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(parsed, dict) or not parsed.get("token"):
        return False
    saved_url = str(parsed.get("cloud_url") or "").rstrip("/")
    if not saved_url or saved_url != base.rstrip("/"):
        return False
    exp = _parse_iso_ts(parsed.get("expires_at"))
    return exp is not None and exp <= time.time() + 30


def _resolve_optional_token(base: str) -> tuple[str | None, str | None, str | None]:
    tok, email, err, _ = _resolve_token_with_source(base)
    return tok, email, err


def require_token(base: str) -> str:
    tok, _, err = _resolve_optional_token(base)
    if err:
        print(err, file=sys.stderr)
        sys.exit(2)
    if tok:
        return tok
    if _is_bb_session_expired(base):
        print(
            f"Сессия приложения 1Yes истекла — откройте приложение 1Yes (вход обновится сам) или выполните: {_cli_hint()} login",
            file=sys.stderr,
        )
        sys.exit(2)
    print("Не авторизован в Облаке 1Yes. Выполните: cloud_client.py login", file=sys.stderr)
    sys.exit(2)


def _graph_token_path(graph_id: str, explicit_out: str = "") -> Path:
    if explicit_out:
        return Path(explicit_out).expanduser().absolute()
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", graph_id).strip("._") or "graph"
    parent = TOKEN_FILE.parent
    try:
        is_ro_quota = str(TOKEN_FILE.resolve()).startswith("/automation-quota")
    except OSError:
        is_ro_quota = str(TOKEN_FILE).startswith("/automation-quota")
    if is_ro_quota or (parent.exists() and not os.access(parent, os.W_OK)):
        parent = Path.home() / ".config" / "1yes"
    return (parent / "graph-tokens" / f"{safe_id}.json").absolute()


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


def _atomic_write_text(path: Path, text: str, *, secret: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".1yes-tmp-")
    try:
        if secret:
            os.chmod(temporary, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _setup_claude_terminal(gateway_url: str, key: str, home: Path | None = None) -> dict[str, Any]:
    root = home or Path.home()
    claude_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or str(root / ".claude")).expanduser() if home is None else (root / ".claude")
    settings_path = claude_dir / "settings.json"
    current: dict[str, Any] = {}
    if settings_path.is_file():
        try:
            loaded = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Не удалось прочитать {settings_path} как JSON (файл не изменён): {exc}") from None
        if not isinstance(loaded, dict):
            raise RuntimeError(f"{settings_path} должен содержать JSON-объект (файл не изменён)")
        current = loaded
    env_block = dict(current.get("env") or {}) if isinstance(current.get("env"), dict) else {}
    env_block.update({
        "ANTHROPIC_BASE_URL": gateway_url.rstrip("/"),
        "ANTHROPIC_AUTH_TOKEN": key,
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "ENABLE_TOOL_SEARCH": "true",
        "_CLAUDE_CODE_ASSUME_FIRST_PARTY_BASE_URL": "1",
        "ENABLE_PROMPT_CACHING_1H": "1",
    })
    current["env"] = env_block
    _atomic_write_text(settings_path, json.dumps(current, ensure_ascii=False, indent=2) + "\n", secret=True)
    return {"agent": "claude", "path": str(settings_path), "gateway_url": gateway_url.rstrip("/")}


def _parse_toml_header(line: str) -> str | None:
    """Return normalized TOML table/array-of-tables header (without comment) or None."""
    s = line.strip()
    if not s.startswith("["):
        return None
    # Strip trailing comment outside quotes
    in_quote = ""
    escaped = False
    end_idx = len(s)
    for i, ch in enumerate(s):
        if escaped:
            escaped = False
            continue
        if in_quote == '"' and ch == "\\":
            escaped = True
            continue
        if ch in ('"', "'"):
            if not in_quote:
                in_quote = ch
            elif in_quote == ch:
                in_quote = ""
        elif ch == "#" and not in_quote:
            end_idx = i
            break
    core = s[:end_idx].strip()
    if core.startswith("[[") and core.endswith("]]") and len(core) > 4:
        inner = core[2:-2].strip()
        if inner and not inner.startswith('"') and "," not in inner:
            return f"[[{inner}]]"
    if core.startswith("[") and core.endswith("]") and not core.startswith("[[") and len(core) > 2:
        inner = core[1:-1].strip()
        # Reject JSON/TOML array literals like ["a", "b"]
        if inner and "," not in inner:
            return f"[{inner}]"
    return None


def _is_1yes_codex_header(header: str) -> bool:
    if not (header.startswith("[") and header.endswith("]") and not header.startswith("[[")):
        return False
    inner = header[1:-1].strip()
    parts = [p.strip().strip('"').strip("'") for p in inner.split(".")]
    return len(parts) == 2 and parts[0] == "model_providers" and parts[1] == "1yes"


def _setup_codex_terminal(gateway_url: str, key: str, home: Path | None = None) -> dict[str, Any]:
    root = home or Path.home()
    codex_dir = Path(os.environ.get("CODEX_HOME") or str(root / ".codex")).expanduser() if home is None else (root / ".codex")
    codex_path = codex_dir / "config.toml"
    existing = codex_path.read_text(encoding="utf-8") if codex_path.is_file() else ""
    lines = existing.splitlines()
    # Strip any existing [model_providers.1yes] section and top-level model_provider line
    cleaned: list[str] = []
    in_section = False
    skip_1yes = False
    for line in lines:
        stripped = line.strip()
        header = _parse_toml_header(line)
        if header is not None:
            in_section = True
            skip_1yes = _is_1yes_codex_header(header)
            if skip_1yes:
                continue
        if skip_1yes:
            continue
        if not in_section and re.match(r"^model_provider\s*=", stripped):
            continue
        cleaned.append(line)
    # model_provider = "1yes" MUST stay top-level before any [section]
    while cleaned and not cleaned[0].strip():
        cleaned.pop(0)
    while cleaned and not cleaned[-1].strip():
        cleaned.pop()
    base_url = f"{gateway_url.rstrip('/')}/codex"
    section_1yes = [
        "[model_providers.1yes]",
        'name = "1Yes"',
        f'base_url = {json.dumps(base_url)}',
        'wire_api = "responses"',
        f'experimental_bearer_token = {json.dumps(key)}',
        "requires_openai_auth = false",
        "supports_websockets = false",
    ]
    out_lines = ['model_provider = "1yes"']
    if cleaned:
        out_lines.append("")
        out_lines.extend(cleaned)
    out_lines.append("")
    out_lines.extend(section_1yes)
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip() + "\n"
    try:
        import tomllib
        tomllib.loads(body)
    except ImportError:
        pass
    except Exception as exc:
        raise RuntimeError(f"Итоговый {codex_path} оказался некорректным TOML (файл не изменён): {exc}") from None
    _atomic_write_text(codex_path, body, secret=True)
    return {"agent": "codex", "path": str(codex_path), "base_url": base_url}


def _update_agent_env_sh(updates: dict[str, str], env_file: Path | None = None) -> Path:
    target = env_file or Path(os.environ.get("ONE_YES_AGENT_ENV_FILE", str(AGENT_ENV_FILE))).expanduser()
    existing_map: dict[str, str] = {}
    if target.is_file():
        for line in target.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^export\s+([A-Z0-9_]+)=(.*)$", line.strip())
            if m:
                existing_map[m.group(1)] = m.group(2)
    for k, v in updates.items():
        escaped = v.replace("'", "'\"'\"'")
        existing_map[k] = f"'{escaped}'"
    body = "# 1Yes terminal agent environment (sourced by shell)\n" + "\n".join(
        f"export {k}={existing_map[k]}" for k in sorted(existing_map)
    ) + "\n"
    _atomic_write_text(target, body, secret=True)
    return target


def _setup_gemini_terminal(gateway_url: str, key: str, env_file: Path | None = None) -> dict[str, Any]:
    base = f"{gateway_url.rstrip('/')}/gemini"
    target = _update_agent_env_sh({"GEMINI_API_KEY": key, "GOOGLE_GEMINI_BASE_URL": base}, env_file)
    return {"agent": "gemini", "path": str(target), "base_url": base, "hint": f'source "{target}"'}


def _setup_grok_terminal(gateway_url: str, key: str, env_file: Path | None = None) -> dict[str, Any]:
    base = f"{gateway_url.rstrip('/')}/xai/v1"
    target = _update_agent_env_sh(
        {"XAI_API_KEY": key, "GROK_XAI_API_BASE_URL": base, "GROK_MODELS_BASE_URL": base},
        env_file,
    )
    return {"agent": "grok", "path": str(target), "base_url": base, "hint": f'source "{target}"'}


def _agent_dirs(home: Path | None = None) -> tuple[Path, Path]:
    root = home or Path.home()
    claude_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or str(root / ".claude")).expanduser() if home is None else (root / ".claude")
    codex_dir = Path(os.environ.get("CODEX_HOME") or str(root / ".codex")).expanduser() if home is None else (root / ".codex")
    return claude_dir, codex_dir


def _detect_local_agents(home: Path | None = None) -> dict[str, Any]:
    root = home or Path.home()
    claude_dir, codex_dir = _agent_dirs(home)
    claude_cfg = claude_dir / "settings.json"
    codex_cfg = codex_dir / "config.toml"
    env_sh = Path(os.environ.get("ONE_YES_AGENT_ENV_FILE", str(AGENT_ENV_FILE))).expanduser()
    claude_1yes = False
    if claude_cfg.is_file():
        try:
            env = (json.loads(claude_cfg.read_text(encoding="utf-8")) or {}).get("env") or {}
            url = str(env.get("ANTHROPIC_BASE_URL", "")).lower()
            gw_host = (urllib.parse.urlsplit(DEFAULT_GATEWAY_URL).hostname or "").lower()
            claude_1yes = "1yes" in url or (bool(gw_host) and gw_host in url)
        except (OSError, ValueError):
            pass
    wp_sub = os.environ.get("BB_WORKPLACE_SUBSCRIPTION", "").strip().lower() == "oneyes"
    if wp_sub and os.environ.get("BB_WORKPLACE_CLAUDE_MODE", "").strip().lower() != "off":
        claude_1yes = True
    codex_1yes = (
        (codex_cfg.is_file() and 'model_provider = "1yes"' in codex_cfg.read_text(encoding="utf-8", errors="replace"))
        or (codex_dir / ".bb-subscription-ready").is_file()
        or (wp_sub and os.environ.get("BB_WORKPLACE_CODEX_MODE", "").strip().lower() != "off")
    )
    env_text = env_sh.read_text(encoding="utf-8", errors="replace") if env_sh.is_file() else ""
    skills: list[str] = []
    bb_env = os.environ.get("BB_DATA_DIR", "").strip()
    bb_dir = Path(bb_env or str(root / ".1yes-bb")).expanduser()
    skill_roots = [
        root / ".agents/skills",
        claude_dir / "skills",
        codex_dir / "skills",
        root / ".claude/skills",
        root / ".codex/skills",
        bb_dir / "skills",
    ]
    seen_roots: set[Path] = set()
    for d in skill_roots:
        if d in seen_roots:
            continue
        seen_roots.add(d)
        if d.is_dir():
            for child in sorted(d.iterdir()):
                if (child / "SKILL.md").is_file() and child.name not in skills:
                    skills.append(child.name)
    return {
        "claude": {"configured_1yes": claude_1yes, "settings_file": str(claude_cfg)},
        "codex": {"configured_1yes": codex_1yes, "config_file": str(codex_cfg)},
        "gemini": {"configured_1yes": "GOOGLE_GEMINI_BASE_URL" in env_text, "env_file": str(env_sh)},
        "grok": {"configured_1yes": "GROK_XAI_API_BASE_URL" in env_text, "env_file": str(env_sh)},
        "installed_skills": skills,
    }


def _skill_target_dirs(target: str, home: Path | None = None) -> list[Path]:
    root = home or Path.home()
    claude_dir, codex_dir = _agent_dirs(home)
    bb_env = os.environ.get("BB_DATA_DIR", "").strip()
    bb_dir = Path(bb_env or str(root / ".1yes-bb")).expanduser()
    if target == "agents":
        return [root / ".agents" / "skills"]
    if target == "claude":
        return [claude_dir / "skills"]
    if target == "codex":
        return [codex_dir / "skills"]
    if target == "bb":
        return [bb_dir / "skills"]
    # auto: install into ~/.agents/skills + active Claude/Codex/BB config dirs
    dirs: list[Path] = [root / ".agents" / "skills"]
    if claude_dir.is_dir() or not codex_dir.is_dir():
        dirs.append(claude_dir / "skills")
    if codex_dir.is_dir() or shutil.which("codex"):
        dirs.append(codex_dir / "skills")
    if bb_env or (root / ".1yes-bb").is_dir():
        dirs.append(bb_dir / "skills")
    out: list[Path] = []
    for d in dirs:
        if d not in out:
            out.append(d)
    return out


def _catalog_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    raw = data.get("items") if isinstance(data.get("items"), list) else data.get("units")
    return [u for u in (raw or []) if isinstance(u, dict)]


def _validate_download_url(url: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https":
        return
    if parsed.scheme == "http" and host in ("127.0.0.1", "localhost", "::1"):
        return
    raise RuntimeError(f"Недопустимая схема адреса скачивания (ожидается https://): {url}")


def _safe_extract_tar_gz(archive: Path, extracted: Path) -> None:
    extracted_root = extracted.resolve()
    with tarfile.open(archive, "r:gz") as tf:
        members = tf.getmembers()
        safe_members: list[tarfile.TarInfo] = []
        for member in members:
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise RuntimeError(f"Запрещённый тип записи в архиве: {member.name}")
            if not (member.isfile() or member.isdir()):
                raise RuntimeError(f"Неподдерживаемый тип записи в архиве: {member.name}")
            if member.name.startswith("/") or member.name.startswith("\\"):
                raise RuntimeError(f"Абсолютный путь в архиве: {member.name}")
            member_path = (extracted_root / member.name).resolve()
            if not member_path.is_relative_to(extracted_root):
                raise RuntimeError(f"Небезопасный путь в архиве: {member.name}")
            member.mode &= 0o777
            safe_members.append(member)
        if hasattr(tarfile, "data_filter"):
            tf.extractall(extracted_root, members=safe_members, filter="data")
        else:
            tf.extractall(extracted_root, members=safe_members)


def _is_1yes_mcp_url(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if path.endswith((".md", ".txt", ".html")):
        return False
    configured_hosts = {
        (urllib.parse.urlsplit(u).hostname or "").lower()
        for u in (DEFAULT_CLOUD_URL, DEFAULT_TOOLS_URL)
        if u
    }
    return (
        host.endswith(".1yes.pro")
        or host == "1yes.pro"
        or host in configured_hosts
        or host in ("127.0.0.1", "localhost")
    )


def _install_federation_unit(base: str, unit_id: str, target: str = "auto", home: Path | None = None) -> dict[str, Any]:
    clean_id = unit_id.strip().strip("/")
    match: dict[str, Any] | None = None
    if "/" in clean_id:
        ust, _, udata = http_json(f"{base}/cloud/v1/federation/units/{clean_id}")
        if ust == 200 and isinstance(udata, dict) and udata.get("id"):
            match = udata
    if match is None:
        st, _, data = http_json(f"{base}/cloud/v1/federation/catalog")
        if st != 200 or not isinstance(data, dict):
            raise RuntimeError(f"Каталог федерации недоступен ({st})")
        units = _catalog_items(data)
        brief = next(
            (u for u in units if u.get("id") == clean_id or str(u.get("id") or "").endswith("/" + clean_id)),
            None,
        )
        if not brief:
            raise KeyError(f"Единица «{unit_id}» не найдена в каталоге федерации")
        full_id = str(brief["id"])
        if brief.get("package") or brief.get("gateway"):
            match = brief
        else:
            ust, _, udata = http_json(f"{base}/cloud/v1/federation/units/{full_id}")
            if ust != 200 or not isinstance(udata, dict):
                raise RuntimeError(f"Не удалось получить карточку единицы {full_id} ({ust})")
            match = udata
    kind = str(match.get("kind") or "")
    gw = match.get("gateway") or {}
    pkg = match.get("package") or {}
    if kind == "connector" or (gw and not pkg.get("url")):
        mcp_url = str(gw.get("url") or "")
        entry: dict[str, Any] = {"type": "http", "url": mcp_url}
        if mcp_url and _is_1yes_mcp_url(mcp_url):
            entry["headers"] = {"Authorization": "Bearer ${ONE_YES_CLOUD_TOKEN}"}
        return {
            "id": match["id"],
            "kind": kind or "connector",
            "title": match.get("title", ""),
            "mcpServers": {
                re.sub(r"[^a-zA-Z0-9_-]+", "-", str(match["id"])): entry
            } if mcp_url and not mcp_url.lower().endswith((".md", ".txt")) else {},
            **({"guide_url": mcp_url} if mcp_url and mcp_url.lower().endswith((".md", ".txt")) else {}),
        }
    if kind and kind != "skill" and match.get("take"):
        raise RuntimeError(
            f"Единица {match['id']} — это {match.get('kind_ru') or kind}, а не навык агента. "
            f"Инструкция установки: {match['take'].get('command') or match['take'].get('how') or base + '/units/' + str(match['id'])}"
        )
    url = str(pkg.get("url") or "")
    raw_sha = str(pkg.get("sha256") or "").strip().lower()
    expected_sha = raw_sha.removeprefix("sha256:").strip()
    if not url:
        raise RuntimeError(f"У единицы {match['id']} нет ссылки на архив пакета")
    _validate_download_url(url)
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
        raise RuntimeError(f"У единицы {match['id']} отсутствует корректный SHA-256 в карточке")
    mirror_url = str(pkg.get("mirror_url") or "").strip() or f"{base}/cloud/v1/federation/archive/{match['id']}"
    candidates: list[str] = []
    for cand in (mirror_url, url):
        if cand and cand not in candidates:
            _validate_download_url(cand)
            candidates.append(cand)
    blob: bytes | None = None
    actual_sha = ""
    last_exc: Exception | None = None
    for cand in candidates:
        try:
            data = _download_bytes(cand, max_bytes=50 * 1024 * 1024)
            digest = hashlib.sha256(data).hexdigest()
            if digest != expected_sha:
                raise RuntimeError(f"SHA-256 архива не совпал: ожидался {expected_sha}, получен {digest}")
            blob = data
            actual_sha = digest
            break
        except (RuntimeError, OSError, urllib.error.URLError) as exc:
            last_exc = exc
    if blob is None:
        assert last_exc is not None
        raise last_exc
    slug = str(match["id"]).split("/")[-1].strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,80}", slug) or slug in (".", ".."):
        raise RuntimeError(f"Небезопасное имя единицы в каталоге: {match['id']!r}")
    installed_paths: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        archive = tmp / "pkg.tar.gz"
        archive.write_bytes(blob)
        extracted = tmp / "out"
        extracted.mkdir()
        _safe_extract_tar_gz(archive, extracted)
        # Locate skill root containing SKILL.md
        skill_root = extracted
        if not (skill_root / "SKILL.md").is_file():
            candidates = [p.parent for p in extracted.rglob("SKILL.md")]
            if not candidates:
                raise RuntimeError(f"В архиве {match['id']} нет SKILL.md — это не пакет навыка агента")
            skill_root = sorted(candidates, key=lambda p: len(p.parts))[0]
        for target_root in _skill_target_dirs(target, home):
            target_root.mkdir(parents=True, exist_ok=True)
            dest = (target_root / slug).resolve()
            if dest.parent != target_root.resolve():
                raise RuntimeError(f"Небезопасный путь установки: {dest}")
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(skill_root, dest)
            installed_paths.append(str(dest))
    return {
        "id": match["id"],
        "kind": kind or "skill",
        "version": match.get("version", ""),
        "sha256": actual_sha,
        "installed_to": installed_paths,
    }


def _download_bytes(url: str, *, timeout: int = 120, max_bytes: int = 200 * 1024 * 1024) -> bytes:
    _validate_download_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "1yes-cloud-client"})
    try:
        with _build_http_opener().open(req, timeout=timeout) as resp:
            data = resp.read(max_bytes + 1)
    except urllib.error.HTTPError:
        raise
    except (urllib.error.URLError, OSError):
        if _has_socks_proxy() and shutil.which("curl"):
            data = _curl_download_bytes(url, timeout, max_bytes)
        else:
            raise
    if len(data) > max_bytes:
        raise RuntimeError(f"Файл по адресу {url} превышает допустимый размер ({max_bytes // (1024 * 1024)} МБ)")
    return data


def _default_engine_install_dir() -> Path:
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            return Path(local_app) / "1yes" / "bin"
    return Path.home() / ".local" / "bin"


def _detect_local_engine() -> str | None:
    found = shutil.which("engine")
    if found:
        return found
    candidates = [
        _default_engine_install_dir() / ("engine.exe" if sys.platform == "win32" else "engine"),
        Path.home() / ".local" / "bin" / "engine",
        Path.home() / ".local" / "bin" / "engine.exe",
        Path("/opt/1yes/rental/bin/engine"),
    ]
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def _engine_asset_name() -> tuple[str, str]:
    sysname = sys.platform.lower()
    arch = platform.machine().lower()
    if sysname == "darwin":
        return "engine-macos", "engine"
    if sysname.startswith("linux"):
        if arch not in ("x86_64", "amd64"):
            raise RuntimeError(f"готовый бинарник engine-linux собран для x86_64 (обнаружена архитектура {arch}); используйте облачный исполнитель 1Yes")
        return "engine-linux", "engine"
    if sysname in ("win32", "cygwin", "msys"):
        if arch and arch not in ("x86_64", "amd64"):
            raise RuntimeError(f"готовый бинарник engine-windows.exe собран для x86_64 (обнаружена архитектура {arch})")
        return "engine-windows.exe", "engine.exe"
    raise RuntimeError(f"неподдерживаемая платформа: {sys.platform} ({arch})")


def _parse_sha256sums(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, fname = parts[0].lower(), parts[1].lstrip("*").strip()
        if re.fullmatch(r"[0-9a-f]{64}", digest):
            out[Path(fname).name] = digest
    return out


def _fetch_verified_engine(sums_url: str, asset_url: str, asset_name: str) -> tuple[bytes, str]:
    sums_text = _download_bytes(sums_url).decode("utf-8")
    sums = _parse_sha256sums(sums_text)
    expected_sha = sums.get(asset_name)
    if not expected_sha:
        raise RuntimeError(f"в SHA256SUMS нет отпечатка для {asset_name}")

    binary_bytes = _download_bytes(asset_url)
    actual_sha = hashlib.sha256(binary_bytes).hexdigest().lower()
    if actual_sha != expected_sha:
        raise RuntimeError(f"SHA-256 {asset_name} не совпал: ожидался {expected_sha}, получен {actual_sha}")
    return binary_bytes, actual_sha


def _install_local_engine(
    *,
    version: str = "latest",
    install_dir: str = "",
    repo: str = DEFAULT_ENGINE_REPO,
    base_url: str = "",
    cloud_url: str = "",
) -> dict[str, Any]:
    asset_name, target_name = _engine_asset_name()
    dest_dir = Path(install_dir).expanduser() if install_dir else _default_engine_install_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)

    resolved_tag = version
    binary_bytes: bytes | None = None
    actual_sha = ""
    if base_url:
        root = base_url.rstrip("/")
        binary_bytes, actual_sha = _fetch_verified_engine(f"{root}/SHA256SUMS", f"{root}/{asset_name}", asset_name)
    else:
        if cloud_url and repo == DEFAULT_ENGINE_REPO:
            mirror_root = f"{cloud_url.rstrip('/')}/cloud/v1/engine/releases/{urllib.parse.quote(version)}"
            try:
                binary_bytes, actual_sha = _fetch_verified_engine(
                    f"{mirror_root}/SHA256SUMS",
                    f"{mirror_root}/{asset_name}",
                    asset_name,
                )
            except (RuntimeError, OSError, UnicodeDecodeError, urllib.error.URLError):
                binary_bytes = None
        if binary_bytes is None:
            api_url = (
                f"https://api.github.com/repos/{repo}/releases/latest"
                if version == "latest"
                else f"https://api.github.com/repos/{repo}/releases/tags/{urllib.parse.quote(version)}"
            )
            gh_headers = {"Accept": "application/vnd.github+json", "User-Agent": "1yes-cloud-client"}
            gh_tok = os.environ.get("GITHUB_TOKEN", "").strip()
            if gh_tok:
                gh_headers["Authorization"] = f"Bearer {gh_tok}"
            sums_url = ""
            asset_url = ""
            try:
                req = urllib.request.Request(api_url, headers=gh_headers)
                with _build_http_opener().open(req, timeout=30) as resp:
                    rel = json.loads(resp.read().decode("utf-8"))
                resolved_tag = str(rel.get("tag_name") or version)
                assets = {str(a.get("name") or ""): str(a.get("browser_download_url") or "") for a in (rel.get("assets") or [])}
                sums_url = assets.get("SHA256SUMS", "")
                asset_url = assets.get(asset_name, "")
            except (urllib.error.URLError, OSError, ValueError):
                # Fallback to direct GitHub release download URLs (not subject to 60 req/hr API rate limit)
                dl_base = (
                    f"https://github.com/{repo}/releases/latest/download"
                    if version == "latest"
                    else f"https://github.com/{repo}/releases/download/{urllib.parse.quote(version)}"
                )
                sums_url = f"{dl_base}/SHA256SUMS"
                asset_url = f"{dl_base}/{asset_name}"
            if not sums_url or not asset_url:
                raise RuntimeError(f"в релизе {resolved_tag} не найдены {asset_name} и SHA256SUMS")
            binary_bytes, actual_sha = _fetch_verified_engine(sums_url, asset_url, asset_name)

    dest = dest_dir / target_name
    fd, tmp_path = tempfile.mkstemp(dir=dest_dir, prefix=f".{target_name}-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(binary_bytes)
        os.chmod(tmp_path, 0o755)
        os.replace(tmp_path, dest)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)

    if sys.platform == "darwin":
        subprocess.run(["xattr", "-d", "com.apple.quarantine", str(dest)], capture_output=True, check=False)

    version_out = ""
    try:
        proc = subprocess.run([str(dest), "version"], capture_output=True, text=True, timeout=15)
        if proc.returncode == 0:
            version_out = proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass

    path_entries = [str(Path(p).expanduser()) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    in_path = str(dest_dir) in path_entries or shutil.which(target_name) == str(dest)
    return {
        "installed": str(dest),
        "asset": asset_name,
        "release": resolved_tag,
        "sha256": actual_sha,
        "engine_version": version_out,
        "in_path": in_path,
    }


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    p = argparse.ArgumentParser(description="Клиент Облака 1Yes (облачный запуск и оплата услуг)")
    p.add_argument("--url", default=DEFAULT_CLOUD_URL, help=f"адрес шлюза облака (по умолчанию {DEFAULT_CLOUD_URL})")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="тарифы, приложения и эндпоинты")
    sub.add_parser("apps", help="список облачных приложений")

    lp = sub.add_parser("login", help="войти в 1Yes и получить облачный токен (стартовый бонус новому пользователю)")
    lp.add_argument("--name", default="Агент 1С", help="имя клиента")
    lp.add_argument("--no-wait", action="store_true", help="только выдать ссылку без ожидания")

    sub.add_parser("wallet", help="доступная для запусков сумма и последние списания")
    sub.add_parser("status", help="единая JSON-сводка: аккаунт, кошелёк, графы, терминальные агенты и навыки федерации")
    dp = sub.add_parser("doctor", help="простая проверка настройки простым языком + что сделать дальше")
    dp.add_argument("--json", action="store_true", help="вывести результат диагностики в формате JSON")

    tp = sub.add_parser("topup", help="создать ссылку для внесения аванса")
    tp.add_argument("amount", type=int, help="сумма аванса в целых рублях; допустимый диапазон определяет облако")

    ap = sub.add_parser("agent-setup", help="подключить терминального агента (Claude Code, Codex, Gemini, Grok) к шлюзу 1Yes")
    ap.add_argument("agent", choices=("claude", "codex", "gemini", "grok", "all"), help="какого агента настроить")
    ap.add_argument("--key", default="", help="ключ sk-1yes-... (предпочтительнее --key-env)")
    ap.add_argument("--key-env", default="ONE_YES_LLM_KEY", help="переменная окружения с ключом sk-1yes-...")
    ap.add_argument("--gateway-url", default=DEFAULT_GATEWAY_URL, help=f"адрес шлюза моделей (по умолчанию {DEFAULT_GATEWAY_URL})")

    sp = sub.add_parser("skill", help="поиск и установка навыков и коннекторов из каталога федерации")
    ssub = sp.add_subparsers(dest="skill_cmd", required=True)
    ssub.add_parser("list", help="список единиц в каталоге федерации")
    ss = ssub.add_parser("search", help="поиск единиц по запросу")
    ss.add_argument("query", help="поисковый запрос")
    si = ssub.add_parser("install", help="скачать, проверить SHA-256 и установить навык или получить MCP-конфиг")
    si.add_argument("unit", help="идентификатор единицы (например 1yes/1c-developer или 1c-developer)")
    si.add_argument("--target", choices=("auto", "agents", "claude", "codex", "bb"), default="auto", help="куда установить навык")

    rp = sub.add_parser("run", help="запустить облачное приложение")
    rp.add_argument("app", help="приложение в формате vendor/name (например 1yes/engine-executor)")
    rp.add_argument("subpath", nargs="?", default="/scenario", help="путь операции (например /scenario)")
    rp.add_argument("--json", dest="json_body", default="{}", help="JSON тела запроса")
    rp.add_argument("--idempotency-key", default="", help="ключ идемпотентности (по умолчанию генерируется автоматически)")

    mp = sub.add_parser("mcp-config", help="вывести mcpServers JSON для внешнего агента")
    mp.add_argument("app", nargs="?", default="1yes/engine-executor", help="приложение (по умолчанию 1yes/engine-executor)")

    ep = sub.add_parser("engine-install", help="скачать, проверить SHA-256 и поставить локальный исполнитель 1С (engine)")
    ep.add_argument("--version", default="latest", help="версия релиза (по умолчанию latest)")
    ep.add_argument("--dir", default="", help="каталог установки (по умолчанию ~/.local/bin)")
    ep.add_argument("--repo", default=DEFAULT_ENGINE_REPO, help=f"репозиторий релизов (по умолчанию {DEFAULT_ENGINE_REPO})")
    ep.add_argument("--base-url", default="", help="прямой URL каталога с бинарниками и SHA256SUMS (для зеркал и тестов)")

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
    gt = gsub.add_parser("token", help="выпустить MCP-токен доступа к графу и вывести mcpServers JSON")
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

    if args.cmd == "doctor":
        tok, email, tok_err, auth_source = _resolve_token_with_source(base)
        bb_expired = (not tok) and (not tok_err) and _is_bb_session_expired(base)
        local = _detect_local_agents()
        local_engine = _detect_local_engine()
        cli_hint = _cli_hint()
        wallet_info: dict[str, Any] | None = None
        graphs: list[dict[str, Any]] = []
        auth_valid = bool(tok)
        auth_expired = False
        cloud_offline = False
        if tok:
            try:
                wst, _, wdata = http_json(f"{base}/cloud/v1/wallet", token=tok, timeout=10)
                if wst == 200 and isinstance(wdata, dict):
                    wallet_info = wdata
                    if not email and wdata.get("email"):
                        email = str(wdata["email"])
                elif wst in (401, 403):
                    auth_valid = False
                    auth_expired = True
            except (urllib.error.URLError, TimeoutError, OSError):
                cloud_offline = True
            if auth_valid and not cloud_offline:
                try:
                    gst, _, gdata = http_json(f"{base}/cloud/v1/graphs", token=tok, timeout=10)
                    if gst == 200 and isinstance(gdata, dict):
                        graphs = [g for g in (gdata.get("graphs") or []) if isinstance(g, dict)]
                except (urllib.error.URLError, TimeoutError, OSError):
                    cloud_offline = True

        if args.json:
            doc_out: dict[str, Any] = {
                "cloud_url": base,
                "logged_in": auth_valid,
                "auth_source": auth_source,
                "email": email,
                "auth_expired": auth_expired,
                "cloud_offline": cloud_offline,
                "local_engine": local_engine,
                "local_agents": local,
            }
            if bb_expired:
                doc_out["bb_session_expired"] = True
            if tok_err:
                doc_out["token_warning"] = tok_err
            if wallet_info:
                doc_out["wallet"] = {
                    "balance_rub": wallet_info.get("balance_rub"),
                    "topup_url": wallet_info.get("topup_url"),
                }
            if graphs:
                doc_out["graphs"] = graphs
            print(json.dumps(doc_out, ensure_ascii=False, indent=2))
            sys.exit(0)

        agent_labels = [("claude", "Claude Code"), ("codex", "Codex"), ("gemini", "Gemini"), ("grok", "Grok")]
        ready_agents = [label for key, label in agent_labels if local[key]["configured_1yes"]]
        missing_agents = [label for key, label in agent_labels if not local[key]["configured_1yes"]]
        skills = local.get("installed_skills") or []

        lines = [
            "Проверка настройки 1Yes",
            "───────────────────────",
        ]
        if auth_expired:
            lines.append("1. Вход в Облако 1Yes:    ⚠️  сессия истекла или отозвана — войдите заново")
        elif auth_valid:
            who = f" ({email})" if email else ""
            via = {
                "bb-desktop": " автоматически через приложение 1Yes",
                "workplace": " автоматически в облачном агенте 1Yes",
            }.get(auth_source, "")
            suffix = " · облако сейчас недоступно" if cloud_offline else ""
            lines.append(f"1. Вход в Облако 1Yes:    ✅ выполнен{via}{who}{suffix}")
        elif tok_err:
            lines.append(f"1. Вход в Облако 1Yes:    ⚠️  {tok_err}")
        elif bb_expired:
            lines.append(
                f"1. Вход в Облако 1Yes:    ⚠️  Сессия приложения 1Yes истекла — откройте приложение 1Yes "
                f"(вход обновится сам) или выполните: {cli_hint} login"
            )
        else:
            lines.append("1. Вход в Облако 1Yes:    ❌ не выполнен")

        if wallet_info:
            bal = wallet_info.get("balance_rub", "0.00")
            topup_url = wallet_info.get("topup_url") or f"{base}/wallet"
            mark = "✅" if float(str(bal).replace(",", ".")) > 0 else "⚠️"
            lines.append(f"2. Баланс для запусков:   {mark} {bal} ₽ (баланс: {topup_url})")
        elif cloud_offline:
            lines.append(f"2. Баланс для запусков:   ⚠️  облако {base} сейчас недоступно")
        else:
            lines.append(f"2. Баланс для запусков:   — станет виден после входа ({base}/wallet)")

        if ready_agents:
            tail = f" · не настроены: {', '.join(missing_agents)}" if missing_agents else ""
            lines.append(f"3. Терминальные агенты:   ✅ {', '.join(ready_agents)}{tail}")
        else:
            lines.append("3. Терминальные агенты:   — пока не подключены к подписке 1Yes")

        if skills:
            lines.append(f"4. Навыки федерации:      ✅ {', '.join(skills)}")
        else:
            lines.append("4. Навыки федерации:      — пока не установлены")

        if graphs:
            ready_g = [str(g.get("title") or g.get("repo_id")) for g in graphs if g.get("state") == "ready"]
            other_g = [str(g.get("title") or g.get("repo_id")) for g in graphs if g.get("state") != "ready"]
            if ready_g:
                summary = f"{len(ready_g)} готов(ых) ({', '.join(ready_g[:3])})"
                if other_g:
                    summary += f", ещё в работе: {len(other_g)}"
                lines.append(f"5. Графы 1С:              ✅ {summary}")
            else:
                lines.append(f"5. Графы 1С:              ⏳ в работе: {len(other_g)} ({', '.join(other_g[:3])})")
        else:
            lines.append("5. Графы 1С:              — пока нет (можно построить по желанию)")

        if local_engine:
            lines.append(f"6. Локальный исполнитель: ✅ установлен ({local_engine})")
        else:
            lines.append("6. Локальный исполнитель: — не установлен (нужен только для локального режима без облака)")

        next_steps: list[str] = []
        if not auth_valid:
            if bb_expired:
                next_steps.append(
                    "  • Сессия приложения 1Yes истекла — откройте приложение 1Yes (вход обновится сам) или выполните:\n"
                    f"    {cli_hint} login"
                )
            else:
                next_steps.append(
                    "  • Войти в 1Yes (новым пользователям автоматически начисляется стартовый бонус):\n"
                    f"    {cli_hint} login"
                )
        if not ready_agents:
            next_steps.append(
                "  • Подключить терминальных агентов (Claude Code, Codex, Gemini, Grok) к подписке 1Yes:\n"
                f"    ONE_YES_LLM_KEY=sk-1yes-... {cli_hint} agent-setup all"
            )
        if (local["gemini"]["configured_1yes"] and not os.environ.get("GOOGLE_GEMINI_BASE_URL")) or (
            local["grok"]["configured_1yes"] and not os.environ.get("GROK_XAI_API_BASE_URL")
        ):
            env_file = local["gemini"]["env_file"]
            next_steps.append(
                f"  • Подгрузить переменные для Gemini/Grok в текущей оболочке:\n    source \"{env_file}\""
            )
        if not skills:
            next_steps.append(
                "  • Поставить навык для работы с 1С (или посмотреть каталог: skill list):\n"
                f"    {cli_hint} skill install 1yes/1c-config-chat"
            )
        if not local_engine and auth_source != "workplace":
            next_steps.append(
                "  • (По желанию) Поставить локальный исполнитель 1С одной командой:\n"
                f"    {cli_hint} engine-install"
            )
        lines.append("")
        if next_steps:
            lines.append("Что сделать дальше:")
            lines.extend(next_steps)
        else:
            lines.append("Всё готово к работе. Справочник для 1С: https://tools.1yes.pro/federation/1c/")
        print("\n".join(lines))
        sys.exit(0)

    if args.cmd == "status":
        tok, email, tok_err, auth_source = _resolve_token_with_source(base)
        out: dict[str, Any] = {
            "cloud_url": base,
            "logged_in": bool(tok),
            "auth_source": auth_source,
            "email": email,
            "local_engine": _detect_local_engine(),
            "local_agents": _detect_local_agents(),
        }
        if tok_err:
            out["token_warning"] = tok_err
        if not tok and not tok_err and _is_bb_session_expired(base):
            out["bb_session_expired"] = True
        if tok:
            try:
                wst, _, wdata = http_json(f"{base}/cloud/v1/wallet", token=tok, timeout=10)
                if wst == 200 and isinstance(wdata, dict):
                    if not out["email"] and wdata.get("email"):
                        out["email"] = wdata.get("email")
                    out["wallet"] = {
                        "balance_rub": wdata.get("balance_rub"),
                        "topup_url": wdata.get("topup_url"),
                    }
                elif wst in (401, 403):
                    out["logged_in"] = False
                    out["auth_expired"] = True
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                out["cloud_unreachable"] = str(exc)
            if out["logged_in"] and "cloud_unreachable" not in out:
                try:
                    gst, _, gdata = http_json(f"{base}/cloud/v1/graphs", token=tok, timeout=10)
                    if gst == 200 and isinstance(gdata, dict):
                        out["graphs"] = [
                            {
                                "job_id": g.get("job_id"),
                                "repo_id": g.get("repo_id"),
                                "title": g.get("title"),
                                "state": g.get("state"),
                                "billing_source": g.get("billing_source"),
                            }
                            for g in (gdata.get("graphs") or [])
                        ]
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    out["cloud_unreachable"] = str(exc)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(0)

    if args.cmd == "agent-setup":
        key = args.key.strip() or os.environ.get(args.key_env, "").strip()
        if not key or not re.fullmatch(r"sk-1yes-[A-Za-z0-9_-]{20,}", key):
            print(
                f"Укажите действующий ключ sk-1yes-... через переменную {args.key_env} или --key.",
                file=sys.stderr,
            )
            sys.exit(2)
        gw = args.gateway_url.rstrip("/")
        targets = ("claude", "codex", "gemini", "grok") if args.agent == "all" else (args.agent,)
        results = []
        try:
            for agent_name in targets:
                if agent_name == "claude":
                    results.append(_setup_claude_terminal(gw, key))
                elif agent_name == "codex":
                    results.append(_setup_codex_terminal(gw, key))
                elif agent_name == "gemini":
                    results.append(_setup_gemini_terminal(gw, key))
                elif agent_name == "grok":
                    results.append(_setup_grok_terminal(gw, key))
        except (RuntimeError, OSError) as exc:
            print(f"Ошибка настройки агента: {exc}", file=sys.stderr)
            sys.exit(1)
        print(json.dumps({"configured": results}, ensure_ascii=False, indent=2))
        sys.exit(0)

    if args.cmd == "skill":
        if args.skill_cmd in ("list", "search"):
            st, _, data = http_json(f"{base}/cloud/v1/federation/catalog")
            if st != 200 or not isinstance(data, dict):
                print(json.dumps(data, ensure_ascii=False, indent=2), file=sys.stderr)
                sys.exit(1)
            units = _catalog_items(data)
            if args.skill_cmd == "search":
                q = args.query.strip().lower()
                units = [
                    u for u in units
                    if q in json.dumps(u, ensure_ascii=False).lower()
                ]
            summary = [
                {
                    "id": u.get("id"),
                    "kind": u.get("kind"),
                    "version": u.get("version"),
                    "title": u.get("title"),
                    "summary": u.get("summary"),
                }
                for u in units
            ]
            print(json.dumps({"count": len(summary), "units": summary}, ensure_ascii=False, indent=2))
            sys.exit(0)
        if args.skill_cmd == "install":
            try:
                res = _install_federation_unit(base, args.unit, target=args.target)
                print(json.dumps(res, ensure_ascii=False, indent=2))
                sys.exit(0)
            except (KeyError, RuntimeError, OSError, tarfile.TarError) as exc:
                print(f"Ошибка установки: {exc}", file=sys.stderr)
                sys.exit(1)

    if args.cmd == "topup":
        st, _, data = http_json(
            f"{base}/cloud/v1/wallet/topup", method="POST", body={"amount_rub": args.amount}, token=require_token(base),
        )
        print(json.dumps(data, ensure_ascii=False, indent=2))
        sys.exit(0 if st == 200 else 1)

    if args.cmd == "run":
        payload = json.loads(args.json_body)
        subpath = "/" + args.subpath.lstrip("/")
        idem = args.idempotency_key.strip() or f"cli-{uuid.uuid4().hex}"
        st, hdrs, data = http_json(
            f"{base}/cloud/v1/run/{args.app.strip('/')}{subpath}",
            method="POST",
            body=payload,
            token=require_token(base),
            extra_headers={"Idempotency-Key": idem},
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

    if args.cmd == "engine-install":
        try:
            res = _install_local_engine(
                version=args.version,
                install_dir=args.dir,
                repo=args.repo,
                base_url=args.base_url,
                cloud_url=base,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            if not res["in_path"]:
                parent_dir = Path(res["installed"]).parent
                if sys.platform == "win32":
                    print(
                        f"\nДобавьте папку в PATH (PowerShell):\n  [Environment]::SetEnvironmentVariable('Path', $env:Path + ';{parent_dir}', 'User')",
                        file=sys.stderr,
                    )
                else:
                    print(
                        f"\nДобавьте в PATH (например в ~/.zshrc или ~/.bashrc):\n  export PATH=\"{parent_dir}:$PATH\"",
                        file=sys.stderr,
                    )
            sys.exit(0)
        except (RuntimeError, OSError, urllib.error.URLError, subprocess.SubprocessError) as exc:
            print(f"Ошибка установки локального исполнителя: {exc}", file=sys.stderr)
            sys.exit(1)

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
            st, _, data = http_json(
                f"{base}/cloud/v1/graphs/index",
                method="POST",
                body=payload,
                token=tok,
                extra_headers={"Idempotency-Key": f"graph-{uuid.uuid4().hex}"},
            )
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
