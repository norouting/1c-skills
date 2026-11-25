#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
"""Клиент вендора к шлюзу размещения облака федерации (protocols/deploy.md). Только стандартная библиотека и
ssh-keygen: каждый запрос подписан ключом участника из реестра (заголовок OAF-Auth, protocols/signing.md).

  oafcloud.py [--gateway URL] --participant <id> --key <файл ключа> <команда>
    info                                   пределы, цены, способы идентификации (без подписи)
    me                                     статус вендора и его приложения
    create <app> <serverless.yaml> [--unit <vendor>/<единица>]   ресурсы под приложение (повторно – новый манифест)
    login <app>                            токен записи в реестр приложения → docker login (токен – в stdin docker)
    deploy <app> (--tag <тег> | --digest sha256:…)               ревизия из своего образа
    check <app> --reference <файл.json> [--runs 3]               пять проверок перед приёмом
    status <app> | rollback <app> | events <app>
    delete <app> --yes                     снести контейнер, реестр и образы

  Конфигурации пользователя (код 1С отдельно от образа исполнителя; бакет – пользователя):
    config list
    config create <id> --builder <вендор>/<приложение>    завести (сборщик раскладывает версии в пакет)
    config push <id> <каталог> [--ref <ветка>] [--full] [--commit]   отправить версию ветки: git – изменения от
                                                         прошлой отправки или ближайшей головы облака (`git diff`),
                                                         без git – по снимку каталога
    config hook <id> <репозиторий>                       post-commit: версия уходит сама после каждого коммита
    config delete-ref <id> <ветка>
    config status <id> | config grant <id> <вендор>/<приложение> | config revoke <id> <вендор>/<приложение>
    config delete <id> --yes | config delete-all --yes   удалить конфигурацию / все и бакет
    call <вендор>/<приложение> <путь> --config <id> [--ref|--version …] [--base <ветка|версия>] [--data <файл>|-]
                                           вызвать приложение на конфигурации; --base – второй снимок «до/после»

Переменные: OAF_CLOUD (адрес шлюза), OAF_PARTICIPANT, OAF_KEY.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "/cloud/v1"


def canonical(doc: dict) -> bytes:
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def fingerprint(key: Path) -> str:
    pub = key.with_name(key.name + ".pub") if key.with_name(key.name + ".pub").exists() else key
    out = subprocess.run(["ssh-keygen", "-lf", str(pub)], capture_output=True, text=True, check=True).stdout
    return out.split()[1]


def sign(key: Path, data: bytes) -> str:
    out = subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key), "-n", "oaf"], input=data,
                         capture_output=True, check=True).stdout.decode()
    return "".join(l for l in out.splitlines() if l and not l.startswith("-----"))


class Client:
    def __init__(self, gateway: str, participant: str, key: Path):
        self.gateway, self.participant, self.key = gateway.rstrip("/"), participant, key

    def call(self, method: str, path: str, body: dict | None = None, signed: bool = True,
             headers: dict[str, str] | None = None) -> dict:
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else b""
        status, _, raw = self.raw(method, path, data, "application/json", signed, headers)
        try:
            out = json.loads(raw)
        except ValueError:
            out = {"error": raw[:300].decode(errors="replace")}
        return out if status < 400 else {"http": status, **out}

    def raw(self, method: str, path: str, data: bytes, ctype: str, signed: bool = True,
            extra: dict[str, str] | None = None) -> tuple[int, dict, bytes]:
        headers = {**(extra or {}), **({"Content-Type": ctype} if data else {})}
        if signed:
            doc = {"v": 1, "method": method, "path": API + path, "participant": self.participant,
                   "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "nonce": secrets.token_hex(12)}
            if data:
                doc["body"] = "sha256:" + hashlib.sha256(data).hexdigest()
            auth = {"doc": doc, "key": fingerprint(self.key), "sig": sign(self.key, canonical(doc))}
            headers["OAF-Auth"] = base64.urlsafe_b64encode(canonical(auth)).decode().rstrip("=")
        req = urllib.request.Request(self.gateway + API + path, data=data or None, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=1200) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers or {}), e.read()


# --- версия конфигурации: что изменилось с прошлой отправки --------------------------------------------------------

DELETED = ".engine-deleted"   # список удалённых путей в архиве дельты (по строке на путь)


def git(d: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-C", str(d), "-c", "core.quotePath=false", *args], capture_output=True, text=True)
    if check and r.returncode:
        raise SystemExit(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip() if r.returncode == 0 else ""


def is_git(d: Path) -> bool:
    return git(d, "rev-parse", "--is-inside-work-tree", check=False) == "true" and \
        Path(git(d, "rev-parse", "--show-toplevel")).resolve() == d.resolve()


def git_blobs(d: Path, rev: str, only: set[str] | None):
    """(путь, содержимое) файлов коммита – через cat-file --batch, без извлечения рабочего дерева."""
    tree = git(d, "ls-tree", "-r", "-z", "--full-tree", rev).split("\0")
    items = []
    for e in tree:
        if not e:
            continue
        meta, path = e.split("\t", 1)
        mode, kind, sha = meta.split()
        if kind == "blob" and mode != "120000" and (only is None or path in only):
            items.append((path, sha))
    p = subprocess.Popen(["git", "-C", str(d), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert p.stdin and p.stdout
    for path, sha in items:
        p.stdin.write(sha.encode() + b"\n")
        p.stdin.flush()
        size = int(p.stdout.readline().split()[2])
        data = p.stdout.read(size)
        p.stdout.read(1)
        yield path, data
    p.stdin.close()
    p.wait()


def snapshot_file(gateway: str, participant: str, cid: str, d: Path) -> Path:
    key = hashlib.sha256(f"{gateway}|{participant}|{cid}|{d.resolve()}".encode()).hexdigest()[:20]
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "oaf-cloud" / f"{key}.json"


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def git_tree_id(entries: dict[str, str]) -> str:
    """Хеш дерева выгрузки по правилам git (git write-tree / snapshot_tree.go): путь → blob hex sha1."""
    def build(node: dict[str, Any]) -> bytes:
        rows: list[tuple[bytes, bytes, bytes, bytes]] = []
        for name, val in node.items():
            raw_name = name.encode("utf-8")
            if isinstance(val, dict):
                oid = build(val)
                rows.append((raw_name + b"/", b"40000", raw_name, oid))
            else:
                rows.append((raw_name, b"100644", raw_name, bytes.fromhex(val)))
        rows.sort(key=lambda r: r[0])
        body = b"".join(mode + b" " + raw_name + b"\x00" + oid for _, mode, raw_name, oid in rows)
        return hashlib.sha1(f"tree {len(body)}\0".encode() + body).digest()

    root: dict[str, Any] = {}
    for path, oid in entries.items():
        cur = root
        parts = path.split("/")
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = oid
    return build(root).hex()


def snapshot(d: Path, old: dict) -> dict:
    """Снимок каталога без git: размер, mtime, git blob sha1; версия – git tree sha1 (совпадает с snapshot_tree.go)."""
    files, prev = {}, old.get("files", {})
    for f in sorted(d.rglob("*")):
        rel = f.relative_to(d).as_posix()
        if not f.is_file() or f.is_symlink() or rel.split("/")[0] == ".git":
            continue
        st = f.stat()
        was = prev.get(rel)
        sha = was[2] if was and len(was) == 3 and len(was[2]) == 40 and was[0] == st.st_size and was[1] == st.st_mtime_ns else \
            git_blob_id(f.read_bytes())
        files[rel] = [st.st_size, st.st_mtime_ns, sha]
    version = git_tree_id({p: v[2] for p, v in files.items()})
    return {"version": version, "files": files}


def archive(entries, deleted: list[str], out: Path) -> str:
    """tar с файлами (и списком удалённых) → zstd, если есть (Python 3.14 или программа zstd), иначе gzip."""
    plain = out.with_suffix(".tar")
    with tarfile.open(plain, "w", format=tarfile.PAX_FORMAT) as t:
        def add(name: str, data: bytes) -> None:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            t.addfile(info, __import__("io").BytesIO(data))
        for path, data in entries:
            add(path, data)
        if deleted:
            add(DELETED, "".join(p + "\n" for p in deleted).encode())
    try:
        from compression import zstd  # type: ignore[import-not-found]  # Python 3.14+
        with open(plain, "rb") as src, zstd.open(out, "wb", level=3) as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        fmt = "tar.zst"
    except ImportError:
        if shutil.which("zstd"):
            subprocess.run(["zstd", "-q", "-3", "-f", "-o", str(out), str(plain)], check=True)
            fmt = "tar.zst"
        else:
            import gzip
            with open(plain, "rb") as src, gzip.open(out, "wb", 6) as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            fmt = "tar.gz"
    plain.unlink()
    return fmt


def branch(d: Path) -> str | None:
    return git(d, "symbolic-ref", "--short", "-q", "HEAD", check=False) or None


def has_commit(d: Path, sha: str) -> bool:
    return subprocess.run(["git", "-C", str(d), "cat-file", "-e", f"{sha}^{{commit}}"],
                          capture_output=True).returncode == 0


def git_base(d: Path, head_commit: str, tracked_commit: str | None, heads: dict[str, str]) -> tuple[str | None, str | None]:
    """От какой версии облака считать изменения: возвращает (base_tree_version, base_commit).
    Версия в облаке – хеш дерева (HEAD^{tree}), совпадает с snapshot_tree.go."""
    head_versions = set(heads.values())
    if tracked_commit and has_commit(d, tracked_commit):
        tt = git(d, "rev-parse", f"{tracked_commit}^{{tree}}", check=False)
        if tt in head_versions:
            return tt, tracked_commit
    if not head_versions:
        return None, None
    out = git(d, "rev-list", "--max-count=5000", "--format=%H %T", head_commit, check=False)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] != "commit" and parts[1] in head_versions:
            return parts[1], parts[0]
    return None, None


def push(c: Client, cid: str, d: Path, full: bool, commit: bool, ref: str | None = None, tries: int = 3) -> dict:
    st = c.call("GET", f"/configs/{cid}")
    if "http" in st:
        return st
    heads = {name: r["version"] for name, r in (st.get("refs") or {}).items()}
    use_git = is_git(d)
    snap_file, snap, old = None, None, {}
    head_commit, base_commit = "", None
    if use_git:
        if commit and git(d, "status", "--porcelain"):
            git(d, "add", "-A")
            git(d, "commit", "-q", "-m", f"oaf-cloud: версия {cid}")
        ref = ref or branch(d)
        if not ref:
            return {"http": 400, "error": "HEAD не на ветке: укажи --ref"}
        track = f"refs/oaf-cloud/{cid}/{ref}"
        head_commit = git(d, "rev-parse", "HEAD")
        version = git(d, "rev-parse", "HEAD^{tree}")
        if full:
            base, base_commit = None, None
        else:
            tracked = git(d, "rev-parse", "--verify", "-q", track, check=False) or None
            base, base_commit = git_base(d, head_commit, tracked, heads)
    else:
        ref = ref or "main"
        snap_file = snapshot_file(c.gateway, c.participant, f"{cid}@{ref}", d)
        old = json.loads(snap_file.read_text()) if snap_file.exists() else {}
        snap = snapshot(d, old)
        version = snap["version"]
        base = old.get("version") if not full and old.get("version") in heads.values() else None

    def done() -> None:
        if use_git:
            git(d, "update-ref", track, head_commit)
        elif snap_file and snap:
            snap_file.parent.mkdir(parents=True, exist_ok=True)
            snap_file.write_text(json.dumps(snap))

    if version in heads.values():   # уже собрана (в этой или другой ветке): ветке – та же цепочка, без отправки
        r = c.call("POST", f"/configs/{cid}/commit", {"version": version, "ref": ref})
        if "http" not in r:
            done()
        return {**r, "ref": ref, "version": version}
    full = full or base is None
    if full:
        changed, deleted = None, []
    elif use_git:
        changed, deleted = set(), []
        diff = git(d, "diff", "--name-status", "-z", "--no-renames", base_commit or base, head_commit).split("\0")
        for st_, path in zip(diff[::2], diff[1::2]):
            (deleted.append if st_ == "D" else changed.add)(path)
    else:
        prev, now_ = old.get("files", {}), snap["files"]
        changed = {p for p, v in now_.items() if p not in prev or prev[p][2] != v[2]}
        deleted = sorted(set(prev) - set(now_))
    entries = git_blobs(d, head_commit, changed) if use_git else \
        ((p, (d / p).read_bytes()) for p in sorted(snap["files"] if changed is None else changed))
    with tempfile.TemporaryDirectory() as tmp:
        arc = Path(tmp) / "version.tar.zst"
        t0 = time.monotonic()
        fmt = archive(entries, deleted, arc)
        size = arc.stat().st_size
        up = c.call("POST", f"/configs/{cid}/upload", {})
        if "http" in up:
            return up
        with open(arc, "rb") as f:
            req = urllib.request.Request(up["url"], data=f, method="PUT",
                                         headers={"Content-Length": str(size),
                                                  "Content-Type": "application/octet-stream"})
            urllib.request.urlopen(req, timeout=3600).read()
        sent = time.monotonic() - t0
    commit_body: dict[str, Any] = {"upload": up["object"], "version": version, "base": base,
                                   "full": full, "format": fmt, "ref": ref}
    if head_commit:
        commit_body["commit"] = head_commit
    r = c.call("POST", f"/configs/{cid}/commit", commit_body)
    if r.get("step") in ("busy", "base") and tries > 1:   # идёт другая сборка или голова сменилась – повторить
        while (c.call("GET", f"/configs/{cid}").get("job") or {}).get("state") == "building":
            time.sleep(1)
        return push(c, cid, d, full, False, ref, tries - 1)
    if "http" in r:
        return r
    while (r.get("job") or {}).get("state") == "building":
        time.sleep(1)
        r = c.call("GET", f"/configs/{cid}")
        if "http" in r:
            return r
    if (r.get("refs") or {}).get(ref, {}).get("version") == version:
        done()
    return {**r, "ref": ref, "sent": {"full": full, "base": base, "files": "все" if changed is None else len(changed),
                                      "deleted": len(deleted), "bytes": size, "format": fmt,
                                      "seconds_to_upload": round(sent, 2)}}


HOOK_BEGIN, HOOK_END = "# >>> oaf-cloud", "# <<< oaf-cloud"


def hook(c: Client, cid: str, d: Path) -> dict:
    """post-commit: версия уходит в облако сама после каждого коммита – в фоне, журнал .git/oaf-cloud.log."""
    if not is_git(d):
        return {"http": 400, "error": f"{d} – не корень репозитория git"}
    hooks = Path(git(d, "rev-parse", "--absolute-git-dir")) / "hooks"
    hooks.mkdir(exist_ok=True)
    f = hooks / "post-commit"
    q = lambda x: "'" + str(x).replace("'", "'\\''") + "'"  # noqa: E731
    cmd = " ".join(q(x) for x in (sys.executable, Path(__file__).resolve(), "--gateway", c.gateway, "--participant",
                                   c.participant, "--key", c.key.resolve(), "config", "push", cid, d.resolve()))
    block = (f"{HOOK_BEGIN} {cid}: версия – в облако 1Yes после коммита (журнал .git/oaf-cloud.log)\n"
             f"( {cmd} >> \"$(git rev-parse --absolute-git-dir)/oaf-cloud.log\" 2>&1 & )\n{HOOK_END} {cid}\n")
    text = f.read_text() if f.exists() else "#!/bin/sh\n"
    text = re.sub(rf"{re.escape(HOOK_BEGIN)} {re.escape(cid)}:.*?{re.escape(HOOK_END)} {re.escape(cid)}\n", "",
                  text, flags=re.S)
    f.write_text(text.rstrip("\n") + "\n" + block)
    f.chmod(0o755)
    return {"config": cid, "hook": str(f), "branch": "ветка – текущая на момент коммита"}


def config_main(c: Client, argv: list[str]) -> dict:
    p = argparse.ArgumentParser(prog="oafcloud.py config")
    p.add_argument("action", choices=("list", "create", "push", "hook", "status", "grant", "revoke", "delete",
                                      "delete-ref", "delete-all"))
    p.add_argument("id", nargs="?")
    p.add_argument("arg", nargs="?")
    p.add_argument("--builder")
    p.add_argument("--full", action="store_true")
    p.add_argument("--commit", action="store_true")
    p.add_argument("--ref", help="ветка (по умолчанию – текущая ветка git, без git – main)")
    p.add_argument("--yes", action="store_true")
    a = p.parse_args(argv)
    if a.action == "list":
        return c.call("GET", "/configs")
    if a.action == "delete-all":
        if not a.yes:
            p.error("удаление необратимо – повтори с --yes")
        return c.call("DELETE", "/configs")
    if not a.id:
        p.error("нужно имя конфигурации")
    path = f"/configs/{a.id}"
    if a.action == "create":
        return c.call("PUT", path, {"builder": a.builder} if a.builder else {})
    if a.action == "push":
        if not a.arg:
            p.error("config push <id> <каталог выгрузки>")
        return push(c, a.id, Path(a.arg), a.full, a.commit, a.ref)
    if a.action == "hook":
        if not a.arg:
            p.error("config hook <id> <репозиторий выгрузки>")
        return hook(c, a.id, Path(a.arg))
    if a.action == "delete-ref":
        if not a.arg:
            p.error("config delete-ref <id> <ветка>")
        return c.call("DELETE", f"{path}/refs/{a.arg}")
    if a.action == "status":
        return c.call("GET", path)
    if a.action in ("grant", "revoke"):
        return c.call("POST", f"{path}/{a.action}", {"app": a.arg})
    if not a.yes:
        p.error("удаление необратимо – повтори с --yes")
    return c.call("DELETE", path)


def call_main(c: Client, argv: list[str]) -> None:
    p = argparse.ArgumentParser(prog="oafcloud.py call")
    p.add_argument("app", help="<вендор>/<приложение>")
    p.add_argument("path")
    p.add_argument("--config", required=True)
    p.add_argument("--ref", help="ветка конфигурации (по умолчанию main)")
    p.add_argument("--version", help="версия – голова какой-либо ветки")
    p.add_argument("--base", help="второй снимок для «до/после»: ветка или версия")
    p.add_argument("--data", help="тело запроса: файл или - (stdin)")
    p.add_argument("--type", default="application/json")
    a = p.parse_args(argv)
    data = (sys.stdin.buffer.read() if a.data == "-" else Path(a.data).read_bytes()) if a.data else b""
    import urllib.parse
    q = urllib.parse.urlencode({"config": a.config, **{k: v for k, v in (("ref", a.ref), ("version", a.version),
                                                                        ("base", a.base)) if v}})
    st, hdrs, out = c.raw("POST", f"/call/{a.app}/{a.path.lstrip('/')}?{q}", data, a.type)
    low = {k.lower(): v for k, v in hdrs.items()}
    print(f"HTTP {st}  {low.get('x-oaf-seconds', '?')} с  {low.get('x-oaf-price', '?')} ₽", file=sys.stderr)
    sys.stdout.buffer.write(out + (b"" if out.endswith(b"\n") else b"\n"))
    sys.exit(0 if st < 400 else 1)


def db_main(c: "Client", argv: list[str]) -> dict:
    """db create <имя> [--throughput RU/с] [--storage ГБ] [--wait] | db limits <имя> [--throughput] [--storage]
    | db grant|revoke <имя> --app <вендор>/<приложение> | db status <имя> | db list | db credentials <имя> [--rotate]
    | db delete <имя> --yes
    – базы участника, сейчас YDB Serverless (https://cloud.1yes.pro/databases)."""
    p = argparse.ArgumentParser(prog="oafcloud.py db")
    p.add_argument("action", choices=("create", "limits", "grant", "revoke", "status", "list", "credentials", "delete"))
    p.add_argument("--app", help="grant/revoke: приложение в облаке, <вендор>/<приложение>")
    p.add_argument("name", nargs="?")
    p.add_argument("--engine", choices=("ydb", "postgres"), help="по умолчанию – что выдаёт облако (ydb)")
    p.add_argument("--plan", choices=("serverless", "shared", "dedicated"))
    p.add_argument("--throughput", type=int, help="ydb: пропускная способность, RU/с")
    p.add_argument("--storage", type=int, help="ydb: объём, ГБ")
    p.add_argument("--size", default="s", choices=("s", "m", "l"), help="размер своего кластера (dedicated)")
    p.add_argument("--wait", action="store_true", help="ждать state = ready (до 20 минут)")
    p.add_argument("--rotate", action="store_true", help="новый пароль; прежний перестаёт действовать")
    p.add_argument("--yes", action="store_true")
    a = p.parse_args(argv)
    if a.action == "list":
        return c.call("GET", "/databases")
    if not a.name:
        p.error("нужно имя базы")
    path = f"/databases/{a.name}"
    limits = {**({"throughput_ru": a.throughput} if a.throughput else {}),
              **({"storage_gb": a.storage} if a.storage else {})}
    if a.action in ("grant", "revoke"):
        if not a.app:
            p.error(f"{a.action}: --app <вендор>/<приложение>")
        return c.call("POST", f"{path}/{a.action}", {"app": a.app})
    if a.action == "limits":
        if not limits:
            p.error("limits: --throughput и/или --storage")
        return c.call("POST", f"{path}/limits", limits)
    if a.action == "create":
        r = c.call("PUT", path, {**limits, **({"engine": a.engine} if a.engine else {}),
                                 **({"plan": a.plan, "size": a.size} if a.plan else {})})
        until = time.time() + 20 * 60
        while a.wait and r.get("state") == "creating" and time.time() < until:
            time.sleep(10)
            r = c.call("GET", path)
        return r
    if a.action == "status":
        return c.call("GET", path)
    if a.action == "credentials":
        return c.call("POST", f"{path}/credentials", {"rotate": a.rotate})
    if not a.yes:
        p.error("снос базы необратим – повтори с --yes")
    return c.call("DELETE", path)


def main() -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("--gateway", default=os.environ.get("OAF_CLOUD", "https://cloud.1yes.pro"))
    p.add_argument("--participant", default=os.environ.get("OAF_PARTICIPANT"))
    p.add_argument("--key", type=Path, default=os.environ.get("OAF_KEY"))
    p.add_argument("command", choices=("info", "me", "create", "login", "deploy", "check", "status", "rollback",
                                       "events", "delete"))
    p.add_argument("app", nargs="?")
    p.add_argument("manifest", nargs="?", type=Path)
    p.add_argument("--unit")
    p.add_argument("--tag")
    p.add_argument("--digest")
    p.add_argument("--reference", type=Path)
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--yes", action="store_true")
    argv = sys.argv[1:]
    sub = next((i for i, x in enumerate(argv) if x in ("config", "call", "db")), None)
    if sub is not None:   # config … / call …: свой разбор после общих флагов
        a = p.parse_args(argv[:sub] + ["me"])
        if not (a.participant and a.key):
            p.error("нужны --participant и --key (или OAF_PARTICIPANT, OAF_KEY)")
        c = Client(a.gateway, a.participant, a.key)
        if argv[sub] == "call":
            call_main(c, argv[sub + 1:])
        r = db_main(c, argv[sub + 1:]) if argv[sub] == "db" else config_main(c, argv[sub + 1:])
        print(json.dumps(r, ensure_ascii=False, indent=1))
        sys.exit(1 if "http" in r or (r.get("job") or {}).get("state") == "failed" else 0)
    a = p.parse_args()
    if a.command != "info" and not (a.participant and a.key):
        p.error("нужны --participant и --key (или OAF_PARTICIPANT, OAF_KEY)")
    if a.command not in ("info", "me") and not a.app:
        p.error("нужно имя приложения")
    c = Client(a.gateway, a.participant or "", a.key or Path("."))
    app = f"/apps/{a.app}"
    if a.command == "info":
        r = c.call("GET", "/info", signed=False)
    elif a.command == "me":
        r = c.call("GET", "/me")
    elif a.command == "create":
        if not a.manifest:
            p.error("create <app> <serverless.yaml>")
        r = c.call("PUT", app, {"manifest": a.manifest.read_text(encoding="utf-8"), "unit": a.unit})
    elif a.command == "login":
        r = c.call("POST", f"{app}/push-token", {})
        if "token" in r:
            run = subprocess.run(["docker", "login", "cr.yandex", "-u", "iam", "--password-stdin"], input=r["token"],
                                 text=True, capture_output=True)
            r = {"registry": r["registry"], "expires": r["expires"], "docker_login": run.returncode == 0,
                 **({"error": run.stderr.strip()[-300:]} if run.returncode else
                    {"next": f"docker build --platform linux/amd64 -t {r['registry']}:<тег> . && "
                             f"docker push {r['registry']}:<тег>"})}
    elif a.command == "deploy":
        r = c.call("POST", f"{app}/deploy", {"tag": a.tag} if a.tag else {"digest": a.digest})
    elif a.command == "check":
        if not a.reference:
            p.error("check <app> --reference <файл.json>: эталонный запрос и ожидаемый ответ (deploy.md)")
        r = c.call("POST", f"{app}/check", {"reference": json.loads(a.reference.read_text()), "runs": a.runs})
    elif a.command in ("status", "events"):
        r = c.call("GET", app + ("/events" if a.command == "events" else ""))
    elif a.command == "rollback":
        r = c.call("POST", f"{app}/rollback", {})
    else:
        if not a.yes:
            p.error("снос необратим – повтори с --yes")
        r = c.call("DELETE", app)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    sys.exit(1 if "http" in r or r.get("ok") is False else 0)


if __name__ == "__main__":
    main()
