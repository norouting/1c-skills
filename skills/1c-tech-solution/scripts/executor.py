# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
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
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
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
        os.environ.get("ONE_YES_TRUST_FILE", str(Path.home() / ".config" / "1yes" / "trusted-manifests.json"))
    ).expanduser()


def _is_path_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError):
        return False


def _standard_bin_dirs() -> list[Path]:
    dirs = [
        Path.home() / ".local" / "bin",
        Path("/usr/local/bin"),
        Path("/opt/homebrew/bin"),
        Path("/usr/bin"),
        Path("/bin"),
    ]
    bb_dir = os.environ.get("BB_DATA_DIR", "").strip()
    if bb_dir:
        dirs.append(Path(bb_dir).expanduser() / "bin")
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        dirs.append(Path(local_app) / "Programs" / "1yes")
    out: list[Path] = []
    for d in dirs:
        try:
            if d.is_absolute():
                out.append(d.resolve())
        except OSError:
            continue
    return out


def resolve_binary(binary: str, manifest_path: Path) -> tuple[str, bool]:
    """Resolve the executable once and classify whether it can run without trust."""
    raw = binary.strip() or "engine"
    dirs = {manifest_path.parent.resolve(), Path.cwd().resolve()}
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
        candidates = [directory / name for directory in on_path]
    else:
        candidates = [path]

    for path in candidates:
        try:
            candidate = path.parent.resolve() / path.name
            target = candidate.resolve()
        except (OSError, RuntimeError):
            continue
        outside = _outside_workspace(candidate, dirs, roots) and _outside_workspace(target, dirs, roots)
        standard = (
            path.is_absolute()
            and candidate.name.lower() in STANDARD_ENGINE_NAMES
            and target.name.lower() in STANDARD_ENGINE_NAMES
            and candidate.parent in standard_dirs
            and outside
        )
        if (by_name and not outside) or (implicit and not standard):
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


def _add_to_git_exclude(repo_root: Path, manifest_path: Path) -> None:
    if not _is_path_within(manifest_path, repo_root):
        return
    rel = manifest_path.resolve().relative_to(repo_root.resolve()).as_posix()
    exclude_raw = git_optional(repo_root, "rev-parse", "--git-path", "info/exclude")
    if not exclude_raw:
        return
    exclude_path = Path(exclude_raw)
    if not exclude_path.is_absolute():
        exclude_path = (repo_root / exclude_path).resolve()
    exclude_path.parent.mkdir(parents=True, exist_ok=True)
    existing_text = exclude_path.read_text(encoding="utf-8") if exclude_path.is_file() else ""
    existing_lines = {line.strip() for line in existing_text.splitlines()}
    if rel in existing_lines or f"/{rel}" in existing_lines:
        return
    prefix = "" if (not existing_text or existing_text.endswith("\n")) else "\n"
    with exclude_path.open("a", encoding="utf-8") as fh:
        fh.write(f"{prefix}{rel}\n")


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
    fd = os.open(reg_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(reg, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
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
    conn = (manifest.get("connectors") or {}).get("executor") or {}
    mode = str(conn.get("mode") or "")
    repo_root = (manifest_path.parent / str(project.get("repo_root") or ".")).resolve()
    binary_raw = str(conn.get("binary") or "")
    binary = ""
    requires_trust = mode in ("remote-mcp", "cloud-mcp")
    if mode in ("local-mcp", "local-cli"):
        binary, standard = resolve_binary(binary_raw, manifest_path)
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


def _validate_token_target(target_url: str, cloud_url: str) -> None:
    target = urllib.parse.urlsplit(target_url)
    cloud = urllib.parse.urlsplit(cloud_url)
    t_scheme = target.scheme.lower()
    t_netloc = target.netloc.lower()
    t_host = (target.hostname or "").lower()
    t_path = target.path or ""
    c_scheme = cloud.scheme.lower()
    c_netloc = cloud.netloc.lower()
    c_host = (cloud.hostname or "").lower()
    if (t_scheme, t_netloc) == (c_scheme, c_netloc):
        return
    if (
        c_scheme == "https"
        and c_host == "cloud.1yes.pro"
        and t_scheme == "https"
        and t_host == "tools.1yes.pro"
        and t_path.startswith("/federation/")
    ):
        return
    raise AdapterError(
        EXIT_UNAVAILABLE,
        "untrusted_token_target",
        f"файл токена привязан к {cloud_url} и не может быть отправлен на {target_url}",
    )


def resolve_token(conn: dict[str, Any], *, allow_external_token_file: bool = False) -> str:
    token_file = str(conn.get("token_file") or "").strip()
    if token_file:
        p = Path(token_file).expanduser().resolve()
        if not allow_external_token_file and not _is_path_within(p, _config_root()):
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "untrusted_token_file",
                f"файл токена {p} находится вне ~/.config/ – перенесите его в ~/.config/ "
                f"или подтвердите явно флагом --allow-external-token-file при init/trust",
            )
        if not p.is_file():
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "executor_unavailable",
                f"файл токена не найден: {p}",
            )
        raw = p.read_text(encoding="utf-8").strip()
        if not raw:
            raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"файл токена пуст: {p}")
        if raw.startswith("{"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and parsed.get("token"):
                    cloud_url = str(parsed.get("cloud_url") or "").strip()
                    target_url = str(conn.get("url") or "").strip()
                    if cloud_url and target_url:
                        _validate_token_target(target_url, cloud_url)
                    return str(parsed["token"]).strip()
            except json.JSONDecodeError:
                pass
        return raw
    token_env = str(conn.get("token_env") or "").strip()
    if token_env:
        val = os.environ.get(token_env, "").strip()
        if not val:
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "executor_unavailable",
                f"не задана переменная окружения с токеном: {token_env}",
            )
        return val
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


def _mcp_http_call(url: str, token: str, repository_id: str, req: dict[str, Any]) -> dict[str, Any]:
    target = url
    if repository_id:
        parsed = urllib.parse.urlsplit(url)
        q = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        if "repository_id" not in q:
            q["repository_id"] = [repository_id]
            target = urllib.parse.urlunsplit(
                (parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(q, doseq=True), parsed.fragment)
            )
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        target,
        data=json.dumps(req, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace").strip()
        if exc.code in (401, 403):
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "executor_unavailable",
                f"удалённый MCP отклонил доступ ({exc.code}): {body}",
            ) from exc
        if exc.code == 402:
            raise AdapterError(
                EXIT_UNAVAILABLE,
                "insufficient_balance",
                f"недостаточно средств у облачного MCP (402): {body}",
            ) from exc
        raise AdapterError(
            EXIT_UNAVAILABLE,
            "executor_unavailable",
            f"ошибка HTTP {exc.code} от удалённого MCP: {body}",
        ) from exc
    except urllib.error.URLError as exc:
        raise AdapterError(
            EXIT_UNAVAILABLE,
            "executor_unavailable",
            f"удалённый MCP недоступен ({target}): {exc.reason}",
        ) from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", f"некорректный ответ MCP: {raw[:200]}") from exc


def build_local_mcp_cmd(conn: dict[str, Any], project: dict[str, Any], manifest_path: Path) -> list[str]:
    binary = str(conn["binary"])
    repo_root = (manifest_path.parent / str(project.get("repo_root") or ".")).resolve()
    alias = str(project.get("repository_id") or project.get("name") or repo_root.name)
    cmd = [binary, "mcp", "--repo", f"{alias}={repo_root}"]
    if project.get("main"):
        cmd += ["--main", str(project["main"])]
    src = str(project.get("src") or "").strip()
    if src and src not in (".", "src/cf"):
        cmd += ["--src", src]
    if conn.get("profile"):
        cmd += ["--profile", str(conn["profile"])]
    if conn.get("state"):
        cmd += ["--state", str(conn["state"])]
    return cmd


def probe_connector(
    conn: dict[str, Any],
    project: dict[str, Any],
    manifest_path: Path,
    *,
    allow_external_token_file: bool = False,
) -> dict[str, Any]:
    mode = conn["mode"]
    if mode == "local-cli":
        binary = str(conn["binary"])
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
    if not conn:
        raise AdapterError(EXIT_UNAVAILABLE, "executor_unavailable", "в манифесте нет коннектора executor")

    tool_name = CMD_TO_TOOL.get(cmd_name)
    if not tool_name:
        raise AdapterError(EXIT_UNSUPPORTED, "unsupported_capability", f"неизвестная операция: {cmd_name}")

    caps = conn.get("capabilities") or []
    if caps and tool_name not in caps:
        raise AdapterError(
            EXIT_UNSUPPORTED,
            "unsupported_capability",
            f"подключённый исполнитель ({conn.get('mode')}) не поддерживает {tool_name}; доступно: {', '.join(caps)}",
        )

    mode = conn.get("mode")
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
        reply = _mcp_http_call(
            str(conn["url"]),
            token,
            repo_id,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool_name, "arguments": mcp_args}},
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

    result = reply.get("result") or {}
    text = "".join(c.get("text", "") for c in result.get("content", []) if isinstance(c, dict))
    if result.get("isError"):
        raise classify_mcp_error(text)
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
    binary = str(conn["binary"])
    repo_root = (manifest_path.parent / str(project.get("repo_root") or ".")).resolve()
    info = detect_git_info(repo_root, str(args_dict.get("main") or project.get("main") or ""))

    expected_sha = str(args_dict.get("expected_sha") or "").strip().lower()
    if expected_sha:
        target_ref = str(args_dict.get("branch") or "") or (info["head"] if cmd_name in ("check", "report") else info["main"])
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
        if conn.get("state"):
            cmd += ["--state", str(conn["state"])]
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
        cmd += ["--profile", str(conn["profile"])]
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
        _add_to_git_exclude(git_root, manifest_path)
    record_manifest_trust(manifest_path, manifest, allow_external_token_file=allow_ext_tf)

    out = {
        "manifest": str(manifest_path),
        "project": project,
        "executor": conn,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return EXIT_OK


def cmd_trust(args: argparse.Namespace) -> int:
    manifest_path = find_manifest(args.manifest, args.repo)
    manifest = load_manifest(manifest_path)
    project = manifest.get("project") or {}
    conn = (manifest.get("connectors") or {}).get("executor") or {}
    token_file = str(conn.get("token_file") or "").strip()
    allow_ext_tf = bool(args.allow_external_token_file)
    if token_file:
        p = Path(token_file).expanduser().resolve()
        if not allow_ext_tf and not _is_path_within(p, _config_root()):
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
    pinned = str(project.get("pinned_sha") or "")
    actual = probe["head_sha"] or probe["main_sha"]
    sha_matches = (not pinned) or (not actual) or actual.startswith(pinned) or pinned.startswith(actual)
    result = {
        "status": "ready" if sha_matches else "sha_mismatch",
        "manifest": str(manifest_path),
        "mode": conn.get("mode"),
        "repository_id": project.get("repository_id"),
        "pinned_sha": pinned,
        "actual_sha": actual,
        "main_sha": probe["main_sha"],
        "dirty": probe["dirty"],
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
    name = f"1c-executor-{project.get('repository_id') or project.get('name') or 'default'}"
    if mode == "local-mcp":
        cmd = build_local_mcp_cmd(conn, project, manifest_path)
        entry = {"command": cmd[0], "args": cmd[1:]}
    elif mode in ("remote-mcp", "cloud-mcp"):
        url = str(conn.get("url") or "")
        repo_id = str(project.get("repository_id") or "")
        if repo_id and "repository_id=" not in url:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}repository_id={urllib.parse.quote(repo_id)}"
        headers: dict[str, str] = {}
        if conn.get("token_env"):
            headers["Authorization"] = f"Bearer ${{{conn['token_env']}}}"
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
    if args.args_json:
        try:
            extra = json.loads(args.args_json)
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

    pt = sub.add_parser("trust", help="подтвердить доверие к существующему .1c-project.json после показа пользователю")
    pt.add_argument("--repo", default="", help="каталог проекта для поиска манифеста")
    pt.add_argument("--manifest", default="", help="явный путь к .1c-project.json")
    pt.add_argument("--allow-external-token-file", action="store_true", help="явно разрешить token-file вне ~/.config/")
    pt.set_defaults(func=cmd_trust)

    ps = sub.add_parser("status", help="проверить доступность исполнителя и совпадение SHA")
    ps.add_argument("--repo", default="", help="каталог проекта для поиска манифеста")
    ps.add_argument("--manifest", default="", help="явный путь к .1c-project.json")
    ps.set_defaults(func=cmd_status)

    pm = sub.add_parser("mcp-config", help="вывести фрагмент mcpServers для подключения в агентную среду")
    pm.add_argument("--repo", default="", help="каталог проекта для поиска манифеста")
    pm.add_argument("--manifest", default="", help="явный путь к .1c-project.json")
    pm.set_defaults(func=cmd_mcp_config)

    pr = sub.add_parser("run", help="выполнить операцию через подключённый коннектор")
    pr.add_argument("op", choices=tuple(CMD_TO_TOOL.keys()))
    pr.add_argument("--repo", default="", help="каталог проекта")
    pr.add_argument("--manifest", default="", help="явный путь к .1c-project.json")
    pr.add_argument("--object", default="", help="объект 1С («Документ.Имя»)")
    pr.add_argument("--branch", default="", help="ветка с правкой")
    pr.add_argument("--main", default="", help="основная ветка")
    pr.add_argument("--expected-sha", default="", help="ожидаемый Git SHA")
    pr.add_argument("--strict-sha", action="store_true", help="сверить фактический SHA с pinned_sha из манифеста")
    pr.add_argument("--args", dest="args_json", default="", help="JSON-параметры сценария")
    pr.add_argument("--field", default="", help="поля формы через запятую (для explain)")
    pr.add_argument("--out", default="", help="каталог вывода PNG и JSON формы (для form)")
    pr.add_argument("--include-canvas", action="store_true", help="вернуть JSON холста формы (для form)")
    pr.add_argument("--include-json", action="store_true", help="вернуть полный JSON схемы (для flow-object)")
    pr.add_argument("--code-file", default="", help="файл BSL-кода (для check-code)")
    pr.add_argument("--client", action="store_true", help="клиентский контекст BSL (для check-code)")
    pr.add_argument("--feature-file", default="", help="файл .feature Vanessa (для check-steps)")
    pr.add_argument("--query", default="", help="поисковый запрос (для flow-find)")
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
