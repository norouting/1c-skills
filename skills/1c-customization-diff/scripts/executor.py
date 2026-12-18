# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-12-18. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Универсальный адаптер исполнителя кода 1С и манифеста подключений проекта (.1c-project.json).

Один интерфейс для локального бинарника (`local-cli`), локального MCP (`local-mcp`, stdio),
удалённого MCP на своём сервере (`remote-mcp`, HTTP POST /mcp с Bearer-токеном)
и управляемого облачного провайдера MCP (`cloud-mcp`, HTTP POST /mcp с Bearer-токеном и передачей `repository_id`).
Секреты в манифест не записываются – хранятся только имя переменной окружения (`token_env`) или путь к файлу (`token_file`, plain или JSON `{"token": "..."}`).

Коды выхода:
  0 – выполнено без дефектов конфигурации
  1 – дефект конфигурации (check нашёл ошибки компиляции/XML/обработчиков)
  2 – ошибка входа (аргументы, ветка, объект или несовпадение Git SHA)
  3 – неподдерживаемая возможность выбранного коннектора
  4 – исполнитель недоступен (нет бинарника, нет связи, 401/403, нет манифеста)
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

MANIFEST_REL = Path(".1c-project.json")
CONTRACT_VERSION = "1"
STANDARD_ENGINE_NAMES = {
    "engine",
    "engine.exe",
    "engine-macos",
    "engine-linux",
    "engine-windows.exe",
}
COMPANION_CLOUD_ORIGINS = frozenset({
    frozenset({("https", "cloud.1yes.pro"), ("https", "tools.1yes.pro")}),
})

EXIT_OK = 0
EXIT_CONFIG_DEFECT = 1
EXIT_INPUT_ERROR = 2
EXIT_UNSUPPORTED = 3
EXIT_UNAVAILABLE = 4

CMD_TO_TOOL = {
    "info": "repo_info",
    "wallet": "wallet_status",
    "facts": "object_facts",
    "check": "check_branch",
    "check-code": "check_code",
    "check-steps": "check_steps",
    "scenario": "run_scenario",
    "report": "build_report",
    "get-report": "get_report",
    "form": "render_form",
    "explain": "explain_field",
    "flow-find": "flow_find",
    "flow-object": "flow_object",
    "flow-expand": "flow_expand",
}

CLI_CAPABILITIES = [
    "object_facts",
    "check_branch",
    "run_scenario",
    "build_report",
    "render_form",
    "explain_field",
]


class AdapterError(Exception):
    def __init__(self, code: int, kind: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.kind = kind
        self.message = message


def git(repo: Path, *args: str) -> str:
    executable = _git_executable(repo)
    if not executable:
        raise AdapterError(EXIT_INPUT_ERROR, "input_error", "git не найден в абсолютных каталогах PATH")
    proc = subprocess.run(
        [executable, "-C", str(repo), *args],
        capture_output=True,
        text=True,
        errors="replace",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if proc.returncode != 0:
        raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"git {args[0]}: {proc.stderr.strip()}")
    return proc.stdout.strip()


def git_optional(repo: Path, *args: str) -> str:
    executable = _git_executable(repo)
    if not executable:
        return ""
    proc = subprocess.run(
        [executable, "-C", str(repo), *args],
        capture_output=True,
        text=True,
        errors="replace",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def detect_git_info(repo: Path, main_branch: str = "") -> dict[str, Any]:
    root = Path(git(repo, "rev-parse", "--show-toplevel"))
    chosen_main = main_branch
    if not chosen_main:
        for cand in ("main", "master", "origin/main", "origin/master"):
            ref = f"refs/remotes/{cand}" if cand.startswith("origin/") else f"refs/heads/{cand}"
            if git_optional(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}"):
                chosen_main = cand
                break
    main_sha = git_optional(root, "rev-parse", "--verify", "--quiet", chosen_main + "^{commit}") if chosen_main else ""
    head = git_optional(root, "symbolic-ref", "--short", "-q", "HEAD")
    head_sha = git_optional(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    dirty = bool(git_optional(root, "status", "--porcelain", "-uno"))
    src = ""
    if (root / "src" / "cf" / "Configuration.xml").is_file():
        src = "src/cf"
    elif (root / "Configuration.xml").is_file():
        src = "."
    return {
        "root": root,
        "name": root.name,
        "main": chosen_main or "main",
        "main_sha": main_sha,
        "head": head,
        "head_sha": head_sha,
        "dirty": dirty,
        "src": src,
    }


def _absolute_path_dirs() -> list[Path]:
    return [Path(value) for value in os.get_exec_path() if Path(value).is_absolute()]


def _is_path_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError):
        return False


def _outside_workspace(path: Path, dirs: set[Path], roots: set[Path]) -> bool:
    return path.parent not in dirs and not any(_is_path_within(path, root) for root in roots)


def _checkout_roots(dirs: set[Path]) -> set[Path]:
    return {
        parent for directory in dirs for parent in (directory, *directory.parents)
        if (parent / ".git").exists()
    }


def _git_executable(repo: Path) -> str:
    dirs = {repo.resolve(), Path.cwd().resolve()}
    # Find the checkout boundary without invoking a program selected from that checkout.
    roots = _checkout_roots(dirs)
    name = "git.exe" if os.name == "nt" else "git"
    for directory in _absolute_path_dirs():
        candidate = directory.resolve() / name
        if not _outside_workspace(candidate, dirs, roots):
            continue
        target = candidate.resolve()
        if _outside_workspace(target, dirs, roots) and target.is_file() and os.access(target, os.X_OK):
            return str(target)
    return ""


def _config_root() -> Path:
    return (Path.home() / ".config").resolve()


def _trust_registry_path() -> Path:
    return Path(
        os.environ.get("ONE_YES_TRUST_FILE")
        or os.environ.get("OAF_TRUSTED_MANIFESTS_FILE")
        or str(Path.home() / ".config" / "1yes" / "trusted-manifests.json")
    ).expanduser()


def _standard_bin_dirs() -> list[Path]:
    dirs = [
        Path.home() / ".local" / "bin",
        Path("/usr/local/bin"),
        Path("/opt/homebrew/bin"),
        Path("/usr/bin"),
        Path("/bin"),
        Path("/opt/1yes/rental/bin"),
    ]
    bb_dir = os.environ.get("BB_DATA_DIR", "").strip()
    if bb_dir:
        dirs.append(Path(bb_dir).expanduser() / "bin")
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        dirs.append(Path(local_app) / "Programs" / "1yes")
        dirs.append(Path(local_app) / "1yes" / "bin")
        dirs.append(Path(local_app) / "Microsoft" / "WindowsApps")
    out: list[Path] = []
    for d in dirs:
        try:
            if d.is_absolute():
                out.append(d.resolve())
        except OSError:
            continue
    return out


def _is_engine_binary_name(binary: str) -> bool:
    base = binary.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return base in ("engine", "engine.exe") or base.startswith("engine-")


def resolve_binary(
    binary: str,
    manifest_path: Path | None = None,
    *,
    allow_path_fallback: bool = False,
) -> tuple[str, bool]:
    """Resolve the executable once and classify whether it can run without trust."""
    raw = (binary or "").strip() or "engine"
    dirs = {Path.cwd().resolve()}
    if manifest_path is not None:
        dirs.add(manifest_path.parent.resolve())
    roots = _checkout_roots(dirs)
    for directory in dirs:
        root = git_optional(directory, "rev-parse", "--show-toplevel")
        if root:
            roots.add(Path(root).resolve())

    standard_dirs = _standard_bin_dirs()
    on_path = [directory.resolve() for directory in _absolute_path_dirs()]
    path = Path(raw).expanduser()
    by_name = path.name == raw and not path.is_absolute()
    implicit = by_name and raw.lower() in ("engine", "engine.exe")
    if by_name:
        if implicit:
            on_path = list(dict.fromkeys([d for d in on_path if d in standard_dirs] + standard_dirs))
        name = f"{raw}.exe" if os.name == "nt" and not path.suffix else raw
        candidates: list[tuple[Path, bool]] = [(directory / name, implicit) for directory in on_path]
    else:
        candidates = [(path, False)]
        if allow_path_fallback and _is_engine_binary_name(raw):
            fb_name = "engine.exe" if os.name == "nt" else "engine"
            candidates.extend((directory / fb_name, True) for directory in standard_dirs)

    for cand_path, is_implicit_cand in candidates:
        try:
            candidate = cand_path.parent.resolve() / cand_path.name
            target = candidate.resolve()
        except (OSError, RuntimeError):
            continue
        outside = _outside_workspace(candidate, dirs, roots) and _outside_workspace(target, dirs, roots)
        standard = (
            cand_path.is_absolute()
            and candidate.name.lower() in STANDARD_ENGINE_NAMES
            and target.name.lower() in STANDARD_ENGINE_NAMES
            and candidate.parent in standard_dirs
            and outside
        )
        if (by_name and not outside) or (is_implicit_cand and not standard):
            continue
        if target.is_file() and os.access(target, os.X_OK):
            return str(target), standard
    raise AdapterError(
        EXIT_UNAVAILABLE,
        "executor_unavailable",
        f"исполнитель «{raw}» не найден. Укажите абсолютный путь к установленному engine через --binary.",
    )


def _is_git_tracked(path: Path) -> bool:
    parent = path.parent.resolve()
    top = git_optional(parent, "rev-parse", "--show-toplevel")
    if not top:
        return False
    top_path = Path(top).resolve()
    if not _is_path_within(path, top_path):
        return False
    rel = path.resolve().relative_to(top_path).as_posix()
    return bool(git_optional(top_path, "ls-files", "--error-unmatch", "--", rel))


def _is_owned_by_other_user(path: Path) -> bool:
    if not hasattr(os, "getuid"):
        return False
    try:
        st = path.stat()
    except OSError:
        return True
    return st.st_uid != os.getuid() or bool(st.st_mode & stat.S_IWOTH)


def _manifest_fingerprint(manifest_path: Path, manifest: dict[str, Any]) -> str:
    project = manifest.get("project") or {}
    conn = (manifest.get("connectors") or {}).get("executor") or {}
    repo_root = (manifest_path.parent / str(project.get("repo_root") or ".")).resolve()
    settings = {
        "mode": str(conn.get("mode") or ""),
        "url": str(conn.get("url") or ""),
        "binary": str(conn.get("binary") or ""),
        "token_file": str(conn.get("token_file") or ""),
        "token_env": str(conn.get("token_env") or ""),
        "profile": str(conn.get("profile") or ""),
        "state": str(conn.get("state") or ""),
        "repo_root": str(repo_root),
        "src": str(project.get("src") or ""),
        "repository_id": str(project.get("repository_id") or ""),
    }
    if conn.get("mode") in ("local-cli", "local-mcp"):
        source = (repo_root / str(project.get("src") or ".")).resolve()
        if not _is_path_within(source, repo_root):
            settings["source_path"] = str(source)
        for key in ("profile", "state"):
            if conn.get(key):
                settings[key + "_path"] = str(Path(conn[key]).resolve())
    canonical = json.dumps(settings, sort_keys=True, ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_trust_registry() -> dict[str, Any]:
    reg_path = _trust_registry_path()
    if not reg_path.is_file():
        return {}
    if _is_owned_by_other_user(reg_path):
        return {}
    try:
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_trust_registry(reg: dict[str, Any]) -> None:
    reg_path = _trust_registry_path()
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=reg_path.parent, prefix=".trusted-manifests-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(reg, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, reg_path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    if hasattr(os, "chmod"):
        try:
            os.chmod(reg_path, 0o600)
        except OSError:
            pass


def record_manifest_trust(
    manifest_path: Path,
    manifest: dict[str, Any],
    *,
    allow_git_tracked: bool = False,
    allow_other_owner: bool = False,
    allow_external_token_file: bool = False,
) -> str:
    fp = _manifest_fingerprint(manifest_path, manifest)
    reg = _load_trust_registry()
    reg[str(manifest_path.resolve())] = {
        "fingerprint": fp,
        "allow_git_tracked": bool(allow_git_tracked),
        "allow_other_owner": bool(allow_other_owner),
        "allow_external_token_file": bool(allow_external_token_file),
        "trusted_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }
    _save_trust_registry(reg)
    return fp


def enforce_manifest_trust(manifest_path: Path, manifest: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    project = manifest.get("project") or {}
    conn = (manifest.get("connectors") or {}).get("executor")
    if not isinstance(conn, dict) or not conn.get("mode"):
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", "в манифесте нет коннектора executor")
    mode = str(conn.get("mode") or "")
    repo_root = (manifest_path.parent / str(project.get("repo_root") or ".")).resolve()
    binary_raw = str(conn.get("binary") or "")
    binary = ""
    requires_trust = mode in ("remote-mcp", "cloud-mcp")
    if mode in ("local-mcp", "local-cli"):
        try:
            binary, standard = resolve_binary(binary_raw, manifest_path, allow_path_fallback=True)
        except AdapterError:
            if _resolve_cloud_fallback(conn, project) is None:
                raise
            standard = False
        source = (repo_root / str(project.get("src") or ".")).resolve()
        directory = manifest_path.parent.resolve()
        checkout = next((p for p in (directory, *directory.parents) if (p / ".git").exists()), directory)
        requires_trust = (
            not standard or not _is_path_within(repo_root, checkout)
            or not _is_path_within(source, repo_root) or bool(conn.get("profile") or conn.get("state"))
        )

    reg = _load_trust_registry()
    entry = reg.get(str(manifest_path.resolve()))
    fp = _manifest_fingerprint(manifest_path, manifest)
    matched = isinstance(entry, dict) and entry.get("fingerprint") == fp
    allow_git_tracked = bool(matched and entry.get("allow_git_tracked"))
    allow_other_owner = bool(matched and entry.get("allow_other_owner"))
    allow_external_token_file = bool(matched and entry.get("allow_external_token_file"))

    if requires_trust:
        reasons: list[str] = []
        if _is_git_tracked(manifest_path) and not allow_git_tracked:
            reasons.append("манифест отслеживается git")
        if _is_owned_by_other_user(manifest_path) and not allow_other_owner:
            reasons.append("манифест создан другим пользователем или доступен всем на запись")
        if not matched:
            reasons.append("манифест не создан через init и не подтверждён текущим пользователем")
        if reasons:
            details = [
                f"mode={mode or '-'}",
                f"url={conn.get('url') or '-'}",
                f"binary={binary_raw or '-'}",
                f"repo_root={repo_root}",
            ]
            for field in ("profile", "state"):
                if conn.get(field):
                    details.append(f"{field}={Path(conn[field]).resolve()}")
            if project.get("src"):
                details.append(f"src={project['src']}")
            if conn.get("token_file"):
                details.append(f"token_file={conn.get('token_file')}")
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "untrusted_manifest",
                f"отказ в использовании недоверенного манифеста {manifest_path} ({'; '.join(reasons)}). "
                f"Параметры: {', '.join(details)}. "
                f"Покажите пользователю mode, url, binary, repo_root, src и указанные profile, state, token_file. После явного согласия выполните "
                f"«executor.py trust --manifest {manifest_path}» или пересоздайте манифест через «executor.py init».",
            )
    return ({**conn, "binary": binary} if binary else conn), allow_external_token_file


def _parse_iso_ts(raw: Any) -> float | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return dt.datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def _url_origin(url: str) -> tuple[str, str] | None:
    u = urllib.parse.urlsplit(url.strip())
    if not u.scheme or not u.netloc:
        return None
    scheme = u.scheme.lower()
    host = (u.hostname or "").lower()
    if not host:
        return None
    try:
        port = u.port
    except ValueError:
        return None
    if port is None or (scheme == "https" and port == 443) or (scheme == "http" and port == 80):
        netloc = f"[{host}]" if ":" in host else host
    else:
        netloc = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    return scheme, netloc


def _is_matching_cloud_host(target_url: str, saved_cloud_url: str) -> bool:
    t_orig = _url_origin(target_url)
    s_orig = _url_origin(saved_cloud_url)
    if not t_orig or not s_orig:
        return False
    if t_orig == s_orig:
        return True
    pair = frozenset({t_orig, s_orig})
    if pair in COMPANION_CLOUD_ORIGINS:
        return True
    env_cloud = _url_origin(
        os.environ.get("ONE_YES_CLOUD_URL") or os.environ.get("OAF_CLOUD_URL") or ""
    )
    env_tools = _url_origin(os.environ.get("ONE_YES_TOOLS_URL") or "")
    if env_cloud and env_tools and pair == frozenset({env_cloud, env_tools}):
        return True
    return False


def _validate_token_target(target_url: str, cloud_url: str) -> None:
    if _is_matching_cloud_host(target_url, cloud_url):
        return
    raise AdapterError(
        EXIT_UNAVAILABLE,
        "untrusted_token_target",
        f"файл токена привязан к {cloud_url} и не может быть отправлен на {target_url}",
    )


def _cloud_fallback_urls() -> list[str]:
    urls: list[str] = []
    for key in ("OAF_CLOUD_EXECUTOR_URL", "OAF_CLOUD_URL", "OAF_CLOUD_TOKEN_URL", "ONE_YES_CLOUD_TOKEN_URL"):
        raw = os.environ.get(key, "").strip()
        if raw:
            urls.append(raw)
    return urls


def _is_loopback_origin(orig: tuple[str, str]) -> bool:
    host = orig[1]
    if host.startswith("["):
        end = host.find("]")
        host = host[1:end] if end > 0 else host
    else:
        host = host.rsplit(":", 1)[0]
    return host.lower() in ("127.0.0.1", "localhost", "::1")


def _load_1yes_cloud_token(target_url: str) -> tuple[str, bool]:
    bb_session_expired = False
    if not target_url.strip():
        return "", False

    # 1. Environment token bound to explicit URL or https://cloud.1yes.pro by default
    env_tok = (os.environ.get("ONE_YES_CLOUD_TOKEN", "") or os.environ.get("OAF_CLOUD_TOKEN", "")).strip()
    if env_tok:
        bound_url = (
            os.environ.get("ONE_YES_CLOUD_TOKEN_URL")
            or os.environ.get("OAF_CLOUD_TOKEN_URL")
            or os.environ.get("OAF_CLOUD_URL")
            or os.environ.get("OAF_CLOUD_EXECUTOR_URL")
            or "https://cloud.1yes.pro"
        ).strip()
        if _is_matching_cloud_host(target_url, bound_url):
            return env_tok, False

    # 2. Cloud token file
    tok_file_raw = (os.environ.get("ONE_YES_CLOUD_TOKEN_FILE") or os.environ.get("OAF_CLOUD_TOKEN_FILE") or "").strip()
    tok_path = Path(tok_file_raw).expanduser() if tok_file_raw else (Path.home() / ".config/1yes/cloud-token.json")
    if tok_path.is_file():
        try:
            raw = tok_path.read_text(encoding="utf-8").strip()
        except OSError:
            raw = ""
        if raw:
            if raw.startswith("{"):
                try:
                    parsed = json.loads(raw)
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict) and parsed.get("token"):
                    exp = _parse_iso_ts(parsed.get("expires_at"))
                    saved_url = str(parsed.get("cloud_url") or "").strip()
                    if (exp is None or exp > time.time() + 30) and saved_url and _is_matching_cloud_host(target_url, saved_url):
                        return str(parsed["token"]).strip(), False
            else:
                explicit_origin = (
                    os.environ.get("ONE_YES_CLOUD_TOKEN_URL")
                    or os.environ.get("OAF_CLOUD_TOKEN_URL")
                    or os.environ.get("OAF_CLOUD_URL")
                    or os.environ.get("OAF_CLOUD_EXECUTOR_URL")
                    or os.environ.get("WORKPLACE_URL")
                    or os.environ.get("BB_WORKPLACE_URL")
                    or ""
                ).strip()
                if explicit_origin and _is_matching_cloud_host(target_url, explicit_origin):
                    return raw, False

    # 3. BB Desktop session file
    bb_raw = os.environ.get("ONE_YES_BB_SESSION_FILE", "").strip()
    bb_path = Path(bb_raw).expanduser() if bb_raw else (Path.home() / ".config/1yes/bb-session.json")
    if bb_path.is_file():
        try:
            parsed_bb = json.loads(bb_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            parsed_bb = None
        if isinstance(parsed_bb, dict) and parsed_bb.get("token"):
            saved_url = str(parsed_bb.get("cloud_url") or "").strip()
            if saved_url and _is_matching_cloud_host(target_url, saved_url):
                exp = _parse_iso_ts(parsed_bb.get("expires_at"))
                if exp is not None and exp <= time.time() + 30:
                    bb_session_expired = True
                else:
                    return str(parsed_bb["token"]).strip(), False

    # 4. Workplace cloud token file
    wp_url = (os.environ.get("WORKPLACE_URL") or os.environ.get("BB_WORKPLACE_URL") or "").strip()
    wp_path = Path(os.environ.get("BB_WORKPLACE_CLOUD_TOKEN_FILE") or "/automation-quota/cloud-token").expanduser()
    if wp_url and _is_matching_cloud_host(target_url, wp_url) and wp_path.is_file():
        try:
            raw_wp = wp_path.read_text(encoding="utf-8").strip()
        except OSError:
            raw_wp = ""
        if raw_wp:
            if raw_wp.startswith("{"):
                try:
                    parsed_wp = json.loads(raw_wp)
                except ValueError:
                    parsed_wp = None
                if isinstance(parsed_wp, dict) and parsed_wp.get("token"):
                    exp = _parse_iso_ts(parsed_wp.get("expires_at"))
                    saved_url = str(parsed_wp.get("cloud_url") or "").strip()
                    if (exp is None or exp > time.time() + 30) and (not saved_url or _is_matching_cloud_host(target_url, saved_url)):
                        return str(parsed_wp["token"]).strip(), False
            else:
                return raw_wp, False

    return "", bb_session_expired


def _cloud_fallback_token_status(target_url: str = "") -> tuple[str, bool]:
    allowed_urls = _cloud_fallback_urls()
    if target_url:
        target_orig = _url_origin(target_url)
        if not target_orig:
            return "", False
        if allowed_urls and not any(_is_matching_cloud_host(target_url, u) for u in allowed_urls):
            return "", False
        tok, bb_expired = _load_1yes_cloud_token(target_url)
        if tok:
            return tok, False
        if not allowed_urls and _is_loopback_origin(target_orig):
            env_tok = os.environ.get("OAF_CLOUD_TOKEN", "").strip()
            if env_tok:
                return env_tok, bb_expired
            tok_file = os.environ.get("OAF_CLOUD_TOKEN_FILE", "").strip()
            if tok_file:
                p = Path(tok_file).expanduser()
                if p.is_file():
                    try:
                        raw = p.read_text(encoding="utf-8").strip()
                        if raw.startswith("{"):
                            parsed = json.loads(raw)
                            if isinstance(parsed, dict) and parsed.get("token"):
                                exp = _parse_iso_ts(parsed.get("expires_at"))
                                if exp is None or exp > time.time() + 30:
                                    return str(parsed["token"]).strip(), bb_expired
                        elif raw:
                            return raw, bb_expired
                    except (OSError, ValueError):
                        pass
        return "", bb_expired
    env_tok = (os.environ.get("ONE_YES_CLOUD_TOKEN", "") or os.environ.get("OAF_CLOUD_TOKEN", "")).strip()
    if env_tok:
        return env_tok, False
    tok_file = (os.environ.get("ONE_YES_CLOUD_TOKEN_FILE") or os.environ.get("OAF_CLOUD_TOKEN_FILE") or "").strip()
    if tok_file:
        p = Path(tok_file).expanduser()
        if p.is_file():
            try:
                raw = p.read_text(encoding="utf-8").strip()
                if raw.startswith("{"):
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and parsed.get("token"):
                        return str(parsed["token"]).strip(), False
                elif raw:
                    return raw, False
            except (OSError, ValueError):
                return "", False
    return "", False


def _cloud_fallback_token(target_url: str = "") -> str:
    tok, _ = _cloud_fallback_token_status(target_url)
    return tok


def _resolve_cloud_fallback(conn: dict[str, Any], project: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Если локальный бинарник не найден, но настроена среда облачного исполнителя — переключиться на режим cloud-mcp"""
    cloud_url = str(conn.get("cloud_fallback_url") or os.environ.get("OAF_CLOUD_EXECUTOR_URL") or "").strip()
    if not cloud_url:
        return None
    tok = _cloud_fallback_token(cloud_url)
    if not tok:
        return None
    repo_id = str(project.get("repository_id") or conn.get("repository_id") or os.environ.get("OAF_CLOUD_REPOSITORY_ID") or "").strip()
    if not repo_id:
        raise AdapterError(
            EXIT_UNAVAILABLE,
            "executor_unavailable",
            "локальный исполнитель не найден; доступен облачный провайдер, но в манифесте не указан repository_id "
            "(задайте project.repository_id или OAF_CLOUD_REPOSITORY_ID)",
        )
    fb_conn = {"mode": "cloud-mcp", "url": cloud_url, "fallback_cloud": True}
    fb_project = {**project, "repository_id": repo_id}
    return fb_conn, fb_project


def resolve_token(conn: dict[str, Any], *, allow_external_token_file: bool = False) -> str:
    target_url = str(conn.get("url") or "").strip()
    mode = str(conn.get("mode") or "")
    token_file = str(conn.get("token_file") or "").strip()
    missing_file_err: AdapterError | None = None
    bb_expired = False

    if token_file:
        p = Path(token_file).expanduser().resolve()
        if p.is_file():
            if not allow_external_token_file and not _is_path_within(p, _config_root()):
                raise AdapterError(
                    EXIT_UNAVAILABLE,
                    "untrusted_token_file",
                    f"файл токена {p} находится вне ~/.config/ – перенесите его в ~/.config/ "
                    f"или подтвердите явно флагом --allow-external-token-file при init/trust",
                )
            raw = p.read_text(encoding="utf-8").strip()
            if not raw:
                raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"файл токена пуст: {p}")
            if raw.startswith("{"):
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError:
                    parsed = None
                if isinstance(parsed, dict) and parsed.get("token"):
                    cloud_url = str(parsed.get("cloud_url") or "").strip()
                    if cloud_url and target_url:
                        _validate_token_target(target_url, cloud_url)
                    exp = _parse_iso_ts(parsed.get("expires_at"))
                    if exp is not None and exp <= time.time() + 30:
                        if mode == "cloud-mcp":
                            tok, exp_flag = _load_1yes_cloud_token(target_url)
                            bb_expired = bb_expired or exp_flag
                            if tok:
                                return tok
                        if bb_expired:
                            raise AdapterError(
                                EXIT_UNAVAILABLE,
                                "executor_unavailable",
                                "сессия приложения 1Yes истекла — откройте приложение 1Yes (вход обновится сам) или выполните вход в Облако 1Yes",
                            )
                        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"токен в файле истёк: {p}")
                    return str(parsed["token"]).strip()
            return raw
        if mode == "cloud-mcp":
            tok, exp_flag = _load_1yes_cloud_token(target_url)
            bb_expired = bb_expired or exp_flag
            if tok:
                return tok
        missing_file_err = AdapterError(
            EXIT_UNAVAILABLE,
            "executor_unavailable",
            f"файл токена не найден: {p}",
        )

    token_env = str(conn.get("token_env") or "").strip()
    if token_env:
        val = os.environ.get(token_env, "").strip()
        if val:
            return val
        if mode == "cloud-mcp":
            tok, exp_flag = _load_1yes_cloud_token(target_url)
            bb_expired = bb_expired or exp_flag
            if tok:
                return tok
            fb, fb_exp = _cloud_fallback_token_status(target_url)
            bb_expired = bb_expired or fb_exp
            if fb:
                return fb
        if bb_expired:
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "executor_unavailable",
                "сессия приложения 1Yes истекла — откройте приложение 1Yes (вход обновится сам) или выполните вход в Облако 1Yes",
            )
        if not missing_file_err:
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "executor_unavailable",
                f"не задана переменная окружения с токеном: {token_env}",
            )

    if mode == "cloud-mcp":
        tok, exp_flag = _load_1yes_cloud_token(target_url)
        bb_expired = bb_expired or exp_flag
        if tok:
            return tok
        fb, fb_exp = _cloud_fallback_token_status(target_url)
        bb_expired = bb_expired or fb_exp
        if fb:
            return fb

    if bb_expired:
        raise AdapterError(
            EXIT_UNAVAILABLE,
            "executor_unavailable",
            "сессия приложения 1Yes истекла — откройте приложение 1Yes (вход обновится сам) или выполните вход в Облако 1Yes",
        )
    if missing_file_err is not None:
        raise missing_file_err
    return ""


def find_manifest(explicit: str | None, repo_hint: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    start = Path(repo_hint).expanduser().resolve() if repo_hint else Path.cwd().resolve()
    for cur in (start, *start.parents):
        cand = cur / MANIFEST_REL
        if cand.is_file():
            return cand
    raise AdapterError(
        EXIT_UNAVAILABLE,
        "executor_unavailable",
        f"манифест {MANIFEST_REL} не найден – сначала подключите исполнитель (init)",
    )


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"не удалось прочитать {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"повреждён JSON манифеста {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != 1:
        raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"неподдерживаемая версия манифеста в {path}")
    return data


def _mcp_stdio_session(cmd: list[str], calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload = "\n".join(json.dumps(req, ensure_ascii=False) for req in calls) + "\n"
    try:
        proc = subprocess.run(
            cmd,
            input=payload,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=300,
        )
    except OSError as exc:
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"не удалось запустить MCP: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"таймаут локального MCP: {exc}") from exc
    out: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if not out:
        detail = proc.stderr.strip() or f"код выхода {proc.returncode}"
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"локальный MCP не ответил: {detail}")
    return out


def _parse_json_or_sse(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if not text:
        raise json.JSONDecodeError("empty body", raw, 0)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    # Streamable HTTP MCP may return Server-Sent Events (event: message / data: {...})
    data_lines: list[str] = []
    last_obj: dict[str, Any] | None = None
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            if data_lines:
                payload = "\n".join(data_lines).strip()
                data_lines.clear()
                if payload and payload != "[DONE]":
                    obj = json.loads(payload)
                    if isinstance(obj, dict):
                        last_obj = obj
            continue
        if stripped.startswith("data:"):
            data_lines.append(stripped[5:].lstrip())
    if data_lines:
        payload = "\n".join(data_lines).strip()
        if payload and payload != "[DONE]":
            obj = json.loads(payload)
            if isinstance(obj, dict):
                last_obj = obj
    if last_obj is not None:
        return last_obj
    raise json.JSONDecodeError("expected JSON or SSE payload", raw, 0)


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


def _curl_mcp_post(url: str, headers: dict[str, str], body: bytes, timeout: int) -> tuple[int, str]:
    curl_bin = shutil.which("curl")
    if not curl_bin:
        raise urllib.error.URLError("curl не найден")
    if any(ch in url for ch in ("\r", "\n", "\x00")):
        raise urllib.error.URLError("недопустимый URL для curl")
    with tempfile.TemporaryDirectory(prefix="1yes-mcp-curl-") as td:
        tmp = Path(td)
        cfg_path = tmp / "curl.cfg"
        body_path = tmp / "body.bin"
        cfg_lines = [f"url = {json.dumps(url)}"]
        for hk, hv in headers.items():
            line = f"{hk}: {hv}"
            if any(ch in line for ch in ("\r", "\n", "\x00")):
                raise urllib.error.URLError(f"недопустимый заголовок для curl: {hk}")
            cfg_lines.append(f"header = {json.dumps(line)}")
        fd = os.open(cfg_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(cfg_lines) + "\n")
        proc = subprocess.run(
            [
                curl_bin,
                "-sS",
                "--max-time",
                str(int(timeout)),
                "-X",
                "POST",
                "-o",
                str(body_path),
                "-w",
                "%{http_code}",
                "-K",
                str(cfg_path),
                "--data-binary",
                "@-",
            ],
            input=body,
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
        raw = body_path.read_text(encoding="utf-8", errors="replace") if body_path.is_file() else ""
        return status, raw


def _mcp_http_error(code: int, body: str) -> AdapterError:
    if code in (401, 403):
        return AdapterError(
            EXIT_UNAVAILABLE,
            "executor_unavailable",
            f"удалённый MCP отклонил доступ ({code}): {body}",
        )
    if code == 402:
        return AdapterError(
            EXIT_UNAVAILABLE,
            "insufficient_balance",
            f"недостаточно средств у облачного MCP (402): {body}",
        )
    return AdapterError(
        EXIT_UNAVAILABLE,
        "executor_unavailable",
        f"ошибка HTTP {code} от удалённого MCP: {body}",
    )


def _mcp_http_call(
    url: str,
    token: str,
    repository_id: str,
    req: dict[str, Any],
    *,
    idempotency_key: str = "",
) -> dict[str, Any]:
    target = url
    if repository_id:
        parsed = urllib.parse.urlsplit(url)
        q = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        if "repository_id" not in q:
            q["repository_id"] = [repository_id]
            target = urllib.parse.urlunsplit(
                (parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(q, doseq=True), parsed.fragment)
            )
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    payload = json.dumps(req, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        target,
        data=payload,
        headers=headers,
        method="POST",
    )
    try:
        with _build_http_opener().open(request, timeout=180) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace").strip()
        raise _mcp_http_error(exc.code, body) from exc
    except (urllib.error.URLError, OSError) as exc:
        if _has_socks_proxy() and shutil.which("curl"):
            try:
                status, raw = _curl_mcp_post(target, headers, payload, timeout=180)
            except (urllib.error.URLError, OSError, subprocess.SubprocessError) as curl_exc:
                reason = getattr(curl_exc, "reason", None) or str(curl_exc)
                raise AdapterError(
                    EXIT_UNAVAILABLE,
                    "executor_unavailable",
                    f"удалённый MCP недоступен ({target}): {reason}",
                ) from curl_exc
            if status >= 400:
                raise _mcp_http_error(status, raw.strip())
        else:
            reason = getattr(exc, "reason", None) or str(exc)
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "executor_unavailable",
                f"удалённый MCP недоступен ({target}): {reason}",
            ) from exc
    try:
        return _parse_json_or_sse(raw)
    except json.JSONDecodeError as exc:
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"некорректный ответ MCP: {raw[:200]}") from exc


def _is_shadow_snapshot_repo(repo_root: Path) -> bool:
    git_dir_raw = git_optional(repo_root, "rev-parse", "--git-dir")
    if not git_dir_raw:
        return False
    git_dir = Path(git_dir_raw)
    if not git_dir.is_absolute():
        git_dir = (repo_root / git_dir).resolve()
    return (git_dir / ".shadow-snapshot").is_file()


def _resolve_portable_state(raw: Any) -> str:
    val = str(raw or "").strip()
    if not val:
        return ""
    if os.name != "nt" and len(val) >= 2 and val[1] == ":" and val[0].isalpha():
        return ""
    p = Path(val).expanduser()
    cur = p
    while not cur.exists():
        parent = cur.parent
        if parent == cur:
            return ""
        cur = parent
    if cur == Path("/") or not os.access(cur, os.W_OK):
        return ""
    return str(p)


def _resolve_portable_profile(raw: Any, repo_root: Path) -> str:
    val = str(raw or "").strip()
    if not val:
        return ""
    p = Path(val).expanduser()
    if p.is_file():
        return str(p)
    base_name = val.replace("\\", "/").rsplit("/", 1)[-1]
    if base_name:
        local_cand = repo_root / base_name
        if local_cand.is_file():
            return str(local_cand)
    print(f"Предупреждение: файл профиля «{val}» не найден на этой машине — запуск без --profile.", file=sys.stderr)
    return ""


def build_local_mcp_cmd(conn: dict[str, Any], project: dict[str, Any], manifest_path: Path) -> list[str]:
    binary, _ = resolve_binary(str(conn.get("binary") or "engine"), manifest_path, allow_path_fallback=True)
    repo_root = (manifest_path.parent / str(project.get("repo_root") or ".")).resolve()
    alias = str(project.get("repository_id") or project.get("name") or repo_root.name)
    cmd = [binary, "mcp", "--repo", f"{alias}={repo_root}"]
    if project.get("main"):
        cmd += ["--main", str(project["main"])]
    src = str(project.get("src") or "").strip()
    if src and src not in (".", "src/cf"):
        cmd += ["--src", src]
    profile = _resolve_portable_profile(conn.get("profile"), repo_root)
    if profile:
        cmd += ["--profile", profile]
    state = _resolve_portable_state(conn.get("state"))
    if state:
        cmd += ["--state", state]
    return cmd


def probe_connector(
    conn: dict[str, Any],
    project: dict[str, Any],
    manifest_path: Path,
    *,
    allow_external_token_file: bool = False,
) -> dict[str, Any]:
    mode = conn["mode"]
    if mode in ("local-cli", "local-mcp"):
        try:
            resolve_binary(str(conn.get("binary") or "engine"), manifest_path, allow_path_fallback=True)
        except AdapterError:
            fb = _resolve_cloud_fallback(conn, project)
            if fb is not None:
                fb_conn, fb_project = fb
                probed = probe_connector(
                    fb_conn, fb_project, manifest_path, allow_external_token_file=allow_external_token_file
                )
                probed["fallback_cloud"] = True
                return probed
            raise
    if mode == "local-cli":
        binary, _ = resolve_binary(str(conn.get("binary") or "engine"), manifest_path, allow_path_fallback=True)
        proc = subprocess.run([binary, "version"], capture_output=True, text=True, errors="replace", timeout=15)
        if proc.returncode != 0:
            raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"engine version: {proc.stderr.strip()}")
        version = proc.stdout.strip()
        repo_root = (manifest_path.parent / str(project.get("repo_root") or ".")).resolve()
        info = detect_git_info(repo_root, str(project.get("main") or ""))
        return {
            "engine_version": version,
            "capabilities": list(CLI_CAPABILITIES),
            "main_sha": info["main_sha"],
            "head_sha": info["head_sha"],
            "dirty": info["dirty"],
        }

    if mode == "local-mcp":
        cmd = build_local_mcp_cmd(conn, project, manifest_path)
        resps = _mcp_stdio_session(
            cmd,
            [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "repo_info", "arguments": {}}},
            ],
        )
        by_id = {r.get("id"): r for r in resps}
        init = by_id.get(1, {}).get("result", {})
        tools = [t["name"] for t in by_id.get(2, {}).get("result", {}).get("tools", []) if isinstance(t, dict) and "name" in t]
        info_res = by_id.get(3, {}).get("result", {})
        info_data: dict[str, Any] = {}
        if not info_res.get("isError"):
            text = "".join(c.get("text", "") for c in info_res.get("content", []) if isinstance(c, dict))
            try:
                info_data = json.loads(text)
            except json.JSONDecodeError:
                info_data = {}
        return {
            "engine_version": str(init.get("serverInfo", {}).get("version") or info_data.get("version") or ""),
            "capabilities": tools,
            "main_sha": str(info_data.get("main_sha") or ""),
            "head_sha": str(info_data.get("head_sha") or ""),
            "dirty": bool(info_data.get("dirty", False)),
        }

    if mode in ("remote-mcp", "cloud-mcp"):
        url = str(conn.get("url") or "").strip()
        if not url:
            raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"для {mode} нужен url")
        token = resolve_token(conn, allow_external_token_file=allow_external_token_file)
        repo_id = str(project.get("repository_id") or "")
        init = _mcp_http_call(
            url,
            token,
            repo_id,
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        )
        if "error" in init:
            raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"initialize: {init['error']}")
        listed = _mcp_http_call(url, token, repo_id, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = [t["name"] for t in listed.get("result", {}).get("tools", []) if isinstance(t, dict) and "name" in t]
        info_data: dict[str, Any] = {}
        if "repo_info" in tools:
            info_args = {"repository_id": repo_id} if (mode == "cloud-mcp" and repo_id) else {}
            info_resp = _mcp_http_call(
                url,
                token,
                repo_id,
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "repo_info", "arguments": info_args}},
            )
            info_res = info_resp.get("result", {})
            if info_res.get("isError"):
                text = "".join(c.get("text", "") for c in info_res.get("content", []) if isinstance(c, dict))
                raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", text or "repo_info отклонил доступ")
            text = "".join(c.get("text", "") for c in info_res.get("content", []) if isinstance(c, dict))
            try:
                info_data = json.loads(text)
            except json.JSONDecodeError:
                info_data = {}
        return {
            "engine_version": str(init.get("result", {}).get("serverInfo", {}).get("version") or info_data.get("version") or ""),
            "capabilities": tools,
            "main_sha": str(info_data.get("main_sha") or ""),
            "head_sha": str(info_data.get("head_sha") or ""),
            "dirty": bool(info_data.get("dirty", False)),
        }

    raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"неизвестный режим коннектора: {mode}")


def classify_mcp_error(text: str) -> AdapterError:
    low = text.lower()
    if (
        "insufficient_balance" in low
        or "недостаточно средств" in low
        or "средств для запуска недостаточно" in low
        or "средства закончились" in low
    ):
        return AdapterError(EXIT_UNAVAILABLE, "insufficient_balance", text)
    if "неподдерживаемая возможность" in low or "нет инструмента" in low:
        return AdapterError(EXIT_UNSUPPORTED, "unsupported_capability", text)
    if "коммит не совпадает" in low or "ошибка входа" in low or "нужен object" in low:
        return AdapterError(EXIT_INPUT_ERROR, "input_error", text)
    return AdapterError(EXIT_INPUT_ERROR, "input_error", text)


def run_tool(
    manifest_path: Path,
    project: dict[str, Any],
    conn: dict[str, Any],
    cmd_name: str,
    args_dict: dict[str, Any],
    *,
    allow_external_token_file: bool = False,
) -> tuple[int, str]:
    if not isinstance(conn, dict) or not conn.get("mode"):
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", "в манифесте нет коннектора executor")

    tool_name = CMD_TO_TOOL.get(cmd_name)
    if not tool_name:
        raise AdapterError(EXIT_UNSUPPORTED, "unsupported_capability", f"неизвестная операция: {cmd_name}")

    mode = conn.get("mode")
    used_cloud_fallback = False
    if mode in ("local-cli", "local-mcp"):
        try:
            resolve_binary(str(conn.get("binary") or "engine"), manifest_path, allow_path_fallback=True)
        except AdapterError:
            fb = _resolve_cloud_fallback(conn, project)
            if fb is not None:
                conn, project = fb
                mode = "cloud-mcp"
                used_cloud_fallback = True
            else:
                raise

    caps = [] if used_cloud_fallback else (conn.get("capabilities") or [])
    if caps and tool_name not in caps:
        raise AdapterError(
            EXIT_UNSUPPORTED,
            "unsupported_capability",
            f"подключённый исполнитель ({conn.get('mode')}) не поддерживает {tool_name}; доступно: {', '.join(caps)}",
        )

    if cmd_name == "get-report" and mode == "local-mcp":
        raise AdapterError(EXIT_UNSUPPORTED, "unsupported_capability",
                           "ID отчёта принадлежит процессу stdio. Прочитайте get_report в той же MCP-сессии "
                           "или получите полный текст через локальный CLI.")
    if mode == "local-cli":
        return _run_local_cli(manifest_path, project, conn, cmd_name, args_dict)

    mcp_args = {k: v for k, v in args_dict.items() if v is not None}
    if cmd_name == "report":
        mcp_args.setdefault("wait", True)

    if mode == "local-mcp":
        cmd = build_local_mcp_cmd(conn, project, manifest_path)
        resps = _mcp_stdio_session(
            cmd,
            [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool_name, "arguments": mcp_args}},
            ],
        )
        by_id = {r.get("id"): r for r in resps}
        reply = by_id.get(2) or {}
    elif mode in ("remote-mcp", "cloud-mcp"):
        token = resolve_token(conn, allow_external_token_file=allow_external_token_file)
        repo_id = str(project.get("repository_id") or "")
        if mode == "cloud-mcp" and repo_id and tool_name != "wallet_status":
            mcp_args.setdefault("repository_id", repo_id)
        selectors = {"main", "branch", "expected_sha"}.intersection(mcp_args)
        optional_ext = {"refresh", "assume", "fo", "session_date"}.intersection(mcp_args)
        if mode in ("cloud-mcp", "remote-mcp") and (selectors or optional_ext):
            listed = _mcp_http_call(str(conn["url"]), token, repo_id,
                                    {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            if "result" not in listed:
                raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", "не удалось получить tools/list удалённого исполнителя")
            schema = next((t.get("inputSchema", {}) for t in listed["result"].get("tools", [])
                           if t.get("name") == tool_name), {})
            declared_props = schema.get("properties")
            if isinstance(declared_props, dict):
                if "refresh" in mcp_args and "refresh" not in declared_props:
                    mcp_args.pop("refresh", None)
                missing_sel = selectors.difference(declared_props)
                if missing_sel:
                    raise AdapterError(EXIT_UNSUPPORTED, "unsupported_capability",
                                       f"{tool_name}: подключённый сервис не объявляет параметры ревизии {', '.join(sorted(missing_sel))}")
                missing_opt = (optional_ext - {"refresh"}).difference(declared_props)
                if missing_opt:
                    raise AdapterError(EXIT_UNSUPPORTED, "unsupported_capability",
                                       f"{tool_name}: подключённый облачный сервис не поддерживает параметры {', '.join(sorted(missing_opt))}")
            elif selectors:
                raise AdapterError(EXIT_UNSUPPORTED, "unsupported_capability",
                                   f"{tool_name}: подключённый сервис не объявляет параметры ревизии {', '.join(sorted(selectors))}")
        reply = _mcp_http_call(
            str(conn["url"]),
            token,
            repo_id,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool_name, "arguments": mcp_args}},
            idempotency_key=f"exec-{uuid.uuid4().hex}",
        )
    else:
        raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"неизвестный режим: {mode}")

    if "error" in reply:
        err = reply["error"]
        code = err.get("code")
        msg = str(err.get("message") or err)
        if code == -32601:
            raise AdapterError(EXIT_UNSUPPORTED, "unsupported_capability", msg)
        raise AdapterError(EXIT_INPUT_ERROR, "input_error", msg)

    if not isinstance(reply.get("result"), dict):
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"нет результата вызова {tool_name}")
    result = reply["result"]
    text = "".join(c.get("text", "") for c in result.get("content", []) if isinstance(c, dict))
    if result.get("isError"):
        raise classify_mcp_error(text)
    if cmd_name in ("report", "get-report") and not text.strip():
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", "исполнитель вернул пустой ответ на запрос отчёта")
    if cmd_name in ("check", "check-code", "check-steps") and "status: configuration_errors" in text:
        return EXIT_CONFIG_DEFECT, text
    return EXIT_OK, text


def _run_local_cli(
    manifest_path: Path,
    project: dict[str, Any],
    conn: dict[str, Any],
    cmd_name: str,
    args_dict: dict[str, Any],
) -> tuple[int, str]:
    if cmd_name == "info":
        raise AdapterError(EXIT_UNSUPPORTED, "unsupported_capability", "local-cli не поддерживает repo_info – используйте status")
    binary, _ = resolve_binary(str(conn.get("binary") or "engine"), manifest_path, allow_path_fallback=True)
    repo_root = (manifest_path.parent / str(project.get("repo_root") or ".")).resolve()
    info = detect_git_info(repo_root, str(args_dict.get("main") or project.get("main") or ""))

    expected_sha = str(args_dict.get("expected_sha") or "").strip().lower()
    if expected_sha:
        target_ref = str(args_dict.get("branch") or "") or (
            (info["head"] or "HEAD") if cmd_name in ("check", "report", "facts") else (info["main"] or "HEAD")
        )
        actual_sha = git_optional(repo_root, "rev-parse", "--verify", "--quiet", target_ref + "^{commit}").lower()
        if not actual_sha.startswith(expected_sha):
            raise AdapterError(
                EXIT_INPUT_ERROR,
                "input_error",
                f"коммит не совпадает: ожидался {expected_sha}, фактический {actual_sha}",
            )

    cmd = [binary, "local", cmd_name, str(repo_root)]
    if cmd_name in ("facts", "scenario", "report", "form", "explain"):
        obj = str(args_dict.get("object") or "").strip()
        if not obj:
            raise AdapterError(EXIT_INPUT_ERROR, "input_error", "нужен --object")
        cmd.append(obj)
    if cmd_name == "facts":
        src = str(project.get("src") or "").strip()
        if src and src not in (".", "src/cf"):
            cmd += ["--src", src]
        state = _resolve_portable_state(conn.get("state"))
        if state:
            cmd += ["--state", state]
        if args_dict.get("refresh"):
            cmd.append("--refresh")
        if expected_sha:
            cmd += ["--expected-sha", expected_sha]
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=300)
        if proc.returncode == 0:
            return EXIT_OK, proc.stdout.strip()
        raise AdapterError(EXIT_INPUT_ERROR, "input_error", (proc.stderr or proc.stdout).strip())
    if args_dict.get("branch"):
        cmd += ["--branch", str(args_dict["branch"])]
    main_branch = str(args_dict.get("main") or project.get("main") or "")
    if main_branch:
        cmd += ["--main", main_branch]
    src = str(project.get("src") or "").strip()
    if src and src not in (".", "src/cf"):
        cmd += ["--src", src]
    if conn.get("profile") and cmd_name != "check":
        profile = _resolve_portable_profile(conn.get("profile"), repo_root)
        if profile:
            cmd += ["--profile", profile]
    if cmd_name == "explain":
        fields = args_dict.get("field") or []
        if not fields:
            raise AdapterError(EXIT_INPUT_ERROR, "input_error", "нужен --field")
        cmd += ["--field", ",".join(fields)]
    if cmd_name == "form" and args_dict.get("out"):
        cmd += ["--out", str(args_dict["out"])]

    scenario_keys = ("form", "existing", "write", "post", "data", "change", "press", "session_date", "fo", "assume")
    scen_obj = {k: args_dict[k] for k in scenario_keys if k in args_dict and args_dict[k] is not None}
    if scen_obj and cmd_name != "check":
        cmd += ["--args", json.dumps(scen_obj, ensure_ascii=False)]

    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=300)
    if proc.returncode == 0:
        return EXIT_OK, proc.stdout.strip()
    if proc.returncode == 1 and cmd_name == "check":
        return EXIT_CONFIG_DEFECT, proc.stdout.strip()
    raise AdapterError(EXIT_INPUT_ERROR, "input_error", (proc.stderr or proc.stdout).strip())


def _ensure_git_info_exclude(repo_root: Path, manifest_path: Path) -> bool:
    if not _is_path_within(manifest_path, repo_root):
        return False
    rel_entry = manifest_path.resolve().relative_to(repo_root.resolve()).as_posix()
    exclude_raw = git_optional(repo_root, "rev-parse", "--git-path", "info/exclude")
    if not exclude_raw:
        return False
    exclude_path = Path(exclude_raw)
    if not exclude_path.is_absolute():
        exclude_path = (repo_root / exclude_path).resolve()
    try:
        exclude_path.parent.mkdir(parents=True, exist_ok=True)
        existing = exclude_path.read_text(encoding="utf-8") if exclude_path.is_file() else ""
        lines = [line.strip() for line in existing.splitlines()]
        if rel_entry in lines or f"/{rel_entry}" in lines:
            return False
        sep = "" if (not existing or existing.endswith("\n")) else "\n"
        exclude_path.write_text(f"{existing}{sep}{rel_entry}\n", encoding="utf-8")
        return True
    except OSError:
        return False


def cmd_trust(args: argparse.Namespace) -> int:
    manifest_path = find_manifest(args.manifest, args.repo)
    manifest = load_manifest(manifest_path)
    project = manifest.get("project") or {}
    conn = (manifest.get("connectors") or {}).get("executor") or {}
    token_file = str(conn.get("token_file") or "").strip()
    allow_ext_tf = bool(getattr(args, "allow_external_token_file", False))
    if token_file:
        p = Path(token_file).expanduser().resolve()
        if (p.exists() or p.is_symlink()) and not allow_ext_tf and not _is_path_within(p, _config_root()):
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "untrusted_token_file",
                f"файл токена {p} находится вне ~/.config/ – добавьте --allow-external-token-file после согласия пользователя",
            )
    fp = record_manifest_trust(
        manifest_path,
        manifest,
        allow_git_tracked=True,
        allow_other_owner=True,
        allow_external_token_file=allow_ext_tf,
    )
    out = {
        "status": "trusted",
        "manifest": str(manifest_path),
        "mode": conn.get("mode"),
        "url": conn.get("url") or "",
        "binary": conn.get("binary") or "",
        "repo_root": str((manifest_path.parent / str(project.get("repo_root") or ".")).resolve()),
        "token_file": token_file,
        "profile": conn.get("profile") or "",
        "state": conn.get("state") or "",
        "git_tracked": _is_git_tracked(manifest_path),
        "fingerprint": fp,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return EXIT_OK


def cmd_init(args: argparse.Namespace) -> int:
    repo = Path(args.repo).expanduser().resolve()
    manifest_path = Path(args.manifest).expanduser().resolve() if args.manifest else (repo / MANIFEST_REL)
    git_root: Path | None = None

    project: dict[str, Any]
    if repo.is_dir() and git_optional(repo, "rev-parse", "--is-inside-work-tree") == "true":
        git_info = detect_git_info(repo, args.main or "")
        root = git_info["root"]
        git_root = root
        if not args.manifest:
            manifest_path = root / MANIFEST_REL
        rel_root = os.path.relpath(root, manifest_path.parent)
        project = {
            "name": args.name or git_info["name"],
            "repo_root": rel_root,
            "src": args.src or git_info["src"] or "src/cf",
            "main": args.main or git_info["main"],
            "pinned_sha": git_info["head_sha"] or git_info["main_sha"],
            "repository_id": args.repository_id or args.name or git_info["name"],
        }
    else:
        if args.mode not in ("remote-mcp", "cloud-mcp"):
            raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"{repo} не является git-репозиторием")
        project = {
            "name": args.name or args.repository_id or repo.name,
            "repo_root": ".",
            "src": args.src or "src/cf",
            "main": args.main or "main",
            "pinned_sha": "",
            "repository_id": args.repository_id or args.name or repo.name,
        }

    conn: dict[str, Any] = {
        "mode": args.mode,
        "contract_version": CONTRACT_VERSION,
    }
    if args.mode in ("local-mcp", "local-cli"):
        conn["binary"], _ = resolve_binary(args.binary or "engine", manifest_path)
        if args.profile:
            conn["profile"] = str(Path(args.profile).expanduser().resolve())
        if args.state:
            conn["state"] = str(Path(args.state).expanduser().resolve())
    elif args.mode in ("remote-mcp", "cloud-mcp"):
        if not args.url:
            raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"для --mode {args.mode} обязателен --url")
        conn["url"] = args.url
        if args.token_env:
            conn["token_env"] = args.token_env
        if args.token_file:
            conn["token_file"] = str(Path(args.token_file).expanduser().resolve())

    allow_ext_tf = bool(getattr(args, "allow_external_token_file", False))
    probe = probe_connector(conn, project, manifest_path, allow_external_token_file=allow_ext_tf)
    conn["capabilities"] = probe["capabilities"]
    conn["engine_version"] = probe["engine_version"]
    conn["verified_at"] = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    conn["verified_sha"] = probe["head_sha"] or probe["main_sha"] or project["pinned_sha"]
    if not project["pinned_sha"] and conn["verified_sha"]:
        project["pinned_sha"] = conn["verified_sha"]

    existing: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    connectors = dict(existing.get("connectors") or {}) if isinstance(existing, dict) else {}
    connectors["executor"] = conn
    manifest = {
        "version": 1,
        "project": project,
        "connectors": connectors,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if git_root is not None:
        _ensure_git_info_exclude(git_root, manifest_path)
    record_manifest_trust(manifest_path, manifest, allow_external_token_file=allow_ext_tf)

    out = {
        "manifest": str(manifest_path),
        "project": project,
        "executor": conn,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    manifest_path = find_manifest(args.manifest, args.repo)
    manifest = load_manifest(manifest_path)
    conn, allow_external_token_file = enforce_manifest_trust(manifest_path, manifest)
    project = manifest.get("project") or {}
    probe = probe_connector(
        conn,
        project,
        manifest_path,
        allow_external_token_file=allow_external_token_file,
    )
    repo_root = (manifest_path.parent / str(project.get("repo_root") or ".")).resolve()
    shadow_snapshot = _is_shadow_snapshot_repo(repo_root)
    fallback_cloud = bool(probe.get("fallback_cloud"))
    pinned = str(project.get("pinned_sha") or "")
    actual = probe["head_sha"] or probe["main_sha"]
    sha_matches = shadow_snapshot or fallback_cloud or (not pinned) or (not actual) or actual.startswith(pinned) or pinned.startswith(actual)
    result = {
        "status": "ready" if sha_matches else "sha_mismatch",
        "manifest": str(manifest_path),
        "mode": conn.get("mode"),
        "effective_mode": "cloud-mcp" if fallback_cloud else conn.get("mode"),
        "fallback_cloud": fallback_cloud,
        "repository_id": project.get("repository_id"),
        "pinned_sha": pinned,
        "actual_sha": actual,
        "main_sha": probe["main_sha"],
        "dirty": probe["dirty"],
        "snapshot_shadow": shadow_snapshot,
        "engine_version": probe["engine_version"],
        "capabilities": probe["capabilities"],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return EXIT_OK if sha_matches else EXIT_INPUT_ERROR


def cmd_mcp_config(args: argparse.Namespace) -> int:
    manifest_path = find_manifest(args.manifest, args.repo)
    manifest = load_manifest(manifest_path)
    conn, _ = enforce_manifest_trust(manifest_path, manifest)
    project = manifest.get("project") or {}
    mode = conn.get("mode")
    if mode == "local-mcp":
        try:
            cmd = build_local_mcp_cmd(conn, project, manifest_path)
            entry = {"command": cmd[0], "args": cmd[1:]}
        except AdapterError:
            fb = _resolve_cloud_fallback(conn, project)
            if fb is None:
                raise
            conn, project = fb
            mode = "cloud-mcp"
            entry = None
    else:
        entry = None
    name = f"1c-executor-{project.get('repository_id') or project.get('name') or 'default'}"
    if entry is not None:
        pass
    elif mode in ("remote-mcp", "cloud-mcp"):
        url = str(conn.get("url") or "")
        repo_id = str(project.get("repository_id") or "")
        if repo_id and "repository_id=" not in url:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}repository_id={urllib.parse.quote(repo_id, safe='')}"
        headers: dict[str, str] = {}
        if conn.get("token_env"):
            headers["Authorization"] = f"Bearer ${{{conn['token_env']}}}"
        elif conn.get("token_file"):
            default_env = "OAF_CLOUD_TOKEN" if mode == "cloud-mcp" else "ENGINE_MCP_TOKEN"
            headers["Authorization"] = f"Bearer ${{{default_env}}}"
            print(
                f"Подсказка: задайте {default_env} из {conn['token_file']} перед запуском агента.",
                file=sys.stderr,
            )
        elif mode == "cloud-mcp":
            headers["Authorization"] = "Bearer ${OAF_CLOUD_TOKEN}"
        entry = {"type": "http", "url": url, **({"headers": headers} if headers else {})}
    else:
        raise AdapterError(EXIT_UNSUPPORTED, "unsupported_capability", f"режим {mode} не генерирует MCP-конфиг")
    print(json.dumps({"mcpServers": {name: entry}}, ensure_ascii=False, indent=2))
    return EXIT_OK


def cmd_run(args: argparse.Namespace) -> int:
    manifest_path = find_manifest(args.manifest, args.repo)
    manifest = load_manifest(manifest_path)
    conn, allow_external_token_file = enforce_manifest_trust(manifest_path, manifest)
    extra: dict[str, Any] = {}
    if args.args_json or args.args_file:
        try:
            raw = Path(args.args_file).read_text(encoding="utf-8-sig") if args.args_file else args.args_json
            extra = json.loads(raw)
        except (OSError, UnicodeError) as exc:
            raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"не удалось прочитать --args-file: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise AdapterError(EXIT_INPUT_ERROR, "input_error", f"--args не JSON: {exc}") from exc
        if not isinstance(extra, dict):
            raise AdapterError(EXIT_INPUT_ERROR, "input_error", "--args должен быть объектом JSON")
    if args.object:
        extra["object"] = args.object
    if args.branch:
        extra["branch"] = args.branch
    if args.main:
        extra["main"] = args.main
    if args.expected_sha:
        extra["expected_sha"] = args.expected_sha
    elif args.strict_sha:
        pinned = str((manifest.get("project") or {}).get("pinned_sha") or "")
        if pinned:
            extra["expected_sha"] = pinned
    if args.field:
        extra["field"] = [f.strip() for f in args.field.split(",") if f.strip()]
    if args.out:
        extra["out"] = args.out
    if args.include_canvas:
        extra["include_canvas"] = True
    if args.include_json:
        extra["include_json"] = True
    if args.code_file:
        extra["code"] = Path(args.code_file).read_text(encoding="utf-8")
    if args.client:
        extra["client"] = True
    if args.feature_file:
        extra["feature"] = Path(args.feature_file).read_text(encoding="utf-8")
    if args.query:
        extra["query"] = args.query
    if args.kind:
        extra["kind"] = args.kind
    if args.offset is not None:
        extra["offset"] = args.offset
    if args.limit is not None:
        extra["limit"] = args.limit
    if args.node:
        extra["node"] = args.node
    if args.refresh:
        extra["refresh"] = True

    code, text = run_tool(
        manifest_path,
        manifest.get("project") or {},
        conn,
        args.op,
        extra,
        allow_external_token_file=allow_external_token_file,
    )
    print(text)
    return code


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Универсальный коннектор исполнителя кода 1С и манифеста .1c-project.json")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("init", help="проверить исполнитель и сохранить .1c-project.json")
    pi.add_argument("--repo", default=".", help="путь к git-репо конфигурации")
    pi.add_argument("--mode", choices=("local-mcp", "local-cli", "remote-mcp", "cloud-mcp"), required=True)
    pi.add_argument("--binary", default="engine", help="путь к бинарнику исполнителя (для local-*)")
    pi.add_argument("--url", default="", help="адрес HTTP /mcp (для remote-mcp и cloud-mcp)")
    pi.add_argument("--token-env", default="", help="имя переменной окружения с Bearer-токеном")
    pi.add_argument("--token-file", default="", help="путь к файлу с Bearer-токеном (из ~/.config/ или с --allow-external-token-file)")
    pi.add_argument("--allow-external-token-file", action="store_true", help="явно разрешить token-file вне ~/.config/")
    pi.add_argument("--repository-id", default="", help="имя репо для MCP")
    pi.add_argument("--name", default="", help="отображаемое имя проекта")
    pi.add_argument("--main", default="", help="основная ветка")
    pi.add_argument("--src", default="", help="каталог выгрузки (например src/cf)")
    pi.add_argument("--profile", default="", help="файл профиля базы (profile.json)")
    pi.add_argument("--state", default="", help="каталог кеша локального исполнителя")
    pi.add_argument("--manifest", default="", help="путь к файлу манифеста (по умолчанию <repo>/.1c-project.json)")
    pi.set_defaults(func=cmd_init)

    ps = sub.add_parser("status", help="проверить доступность исполнителя и совпадение SHA")
    ps.add_argument("--repo", default="", help="каталог проекта для поиска манифеста")
    ps.add_argument("--manifest", default="", help="явный путь к .1c-project.json")
    ps.set_defaults(func=cmd_status)

    pm = sub.add_parser("mcp-config", help="вывести фрагмент mcpServers для подключения в агентную среду")
    pm.add_argument("--repo", default="", help="каталог проекта для поиска манифеста")
    pm.add_argument("--manifest", default="", help="явный путь к .1c-project.json")
    pm.set_defaults(func=cmd_mcp_config)

    pt = sub.add_parser("trust", help="подтвердить доверие к существующему .1c-project.json после показа пользователю")
    pt.add_argument("--repo", default="", help="каталог проекта для поиска манифеста")
    pt.add_argument("--manifest", default="", help="явный путь к .1c-project.json")
    pt.add_argument("--allow-external-token-file", action="store_true", help="явно разрешить token-file вне ~/.config/")
    pt.set_defaults(func=cmd_trust)

    pr = sub.add_parser("run", help="выполнить операцию через подключённый коннектор")
    pr.add_argument("op", choices=tuple(CMD_TO_TOOL.keys()))
    pr.add_argument("--repo", default="", help="каталог проекта")
    pr.add_argument("--manifest", default="", help="явный путь к .1c-project.json")
    pr.add_argument("--object", default="", help="объект 1С («Документ.Имя»)")
    pr.add_argument("--branch", default="", help="ветка с правкой")
    pr.add_argument("--main", default="", help="основная ветка")
    pr.add_argument("--expected-sha", default="", help="ожидаемый Git SHA")
    pr.add_argument("--strict-sha", action="store_true", help="сверить фактический SHA с pinned_sha из манифеста")
    inputs = pr.add_mutually_exclusive_group()
    inputs.add_argument("--args", dest="args_json", default="", help="JSON-параметры вызова")
    inputs.add_argument("--args-file", default="", help="файл с теми же JSON-параметрами")
    pr.add_argument("--field", default="", help="поля формы через запятую (для explain)")
    pr.add_argument("--out", default="", help="каталог вывода PNG и JSON формы (для form)")
    pr.add_argument("--include-canvas", action="store_true", help="вернуть JSON холста формы (для form)")
    pr.add_argument("--include-json", action="store_true", help="вернуть полный JSON схемы (для flow-object)")
    pr.add_argument("--code-file", default="", help="файл BSL-кода (для check-code)")
    pr.add_argument("--client", action="store_true", help="клиентский контекст BSL (для check-code)")
    pr.add_argument("--feature-file", default="", help="файл .feature Vanessa (для check-steps)")
    pr.add_argument("--query", default="", help="поисковый запрос (для flow-find и facts)")
    pr.add_argument("--kind", default="", help="фильтр вида факта (write, validation, movement, required, register, read)")
    pr.add_argument("--offset", type=int, default=None, help="смещение пагинации (для facts)")
    pr.add_argument("--limit", type=int, default=None, help="размер страницы (для facts)")
    pr.add_argument("--node", default="", help="ключ группы схемы (для flow-expand)")
    pr.add_argument("--refresh", action="store_true", help="пересобрать кеш фактов объекта (для facts)")
    pr.set_defaults(func=cmd_run)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except AdapterError as exc:
        print(f"[{exc.kind}] {exc.message}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
