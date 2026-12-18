#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
"""Stage unsigned manifests or assemble a release from verified author signatures."""
import argparse
import datetime as dt
import gzip
import hashlib
import re
import shutil
import subprocess
import tarfile
import tempfile
from io import BytesIO
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
AUTHOR = "1yes"
RELEASE_URL = "https://github.com/norouting/1c-skills/releases/download"
MANIFEST = "manifest.yaml"
SIGNATURE = "manifest.sig"
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
DEFAULT_CHANGES = "Подпись автора и формат пакета."
UNIT_CHANGES = {
    '1c-config-chat': 'Встроен обновлённый cloud_client.py (автоподхват сессии приложения 1Yes, зеркало архивов и исполнителя в РФ с проверкой SHA-256, корректная работа при HTTP-прокси и SOCKS VPN); единый executor.py с автоподхватом сессии приложения 1Yes и усиленной защитой доверия; обновлён мастер шагов без ссылок на удалённые навыки.',
    '1c-developer': 'Обновлён единый executor.py (защита доверия .1c-project.json, автоподхват сессии приложения 1Yes и облачного токена, умная работа с HTTP/SOCKS прокси); обновлена инструкция безопасной установки исполнителя.',
    '1c-tech-solution': 'Обновлён единый executor.py (защита доверия .1c-project.json, автоподхват сессии приложения 1Yes, умная работа с HTTP/SOCKS прокси) и инструкция references/executor.md.',
    '1c-query': 'Обновлён единый executor.py (защита доверия .1c-project.json, автоподхват сессии приложения 1Yes, умная работа с HTTP/SOCKS прокси) и инструкция references/executor.md.',
    '1c-vanessa-tests': 'Добавлен compare_runs.py для сравнения JUnit XML, проверка пустых сценариев в steps.py, правила подбора контрагентов (va_identity.py), единый executor.py с защитой доверия и автоподхватом сессии приложения 1Yes.',
    '1c-customization-diff': 'Первая публикация навыка в каталоге федерации: инвентарь доработок конфигурации относительно типовой, оценка влияния нового релиза поставщика и отчёт исполнителя B→C.',
    '1c-vendor-update': 'Первая публикация навыка в каталоге федерации: пошаговый перенос доработок на новый релиз поставщика в отдельной копии, двусторонняя сверка слияния, контроль ролей и отчёт исполнителя C→R.',
}


def read_yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def write_yaml(path, value):
    path.write_text(yaml.safe_dump(value, sort_keys=False, allow_unicode=True), encoding="utf-8")


def sha256(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def payload(skill):
    return {
        path.relative_to(skill).as_posix(): sha256(path.read_bytes())
        for path in sorted(skill.rglob("*"))
        if path.is_file() and path not in (skill / MANIFEST, skill / SIGNATURE)
    }


def prepare(stage, version):
    if not VERSION.fullmatch(version):
        raise ValueError("version must be MAJOR.MINOR.PATCH")
    templates = sorted((REPO / "federation" / "units" / AUTHOR).glob("1c-*/card.yaml"))
    if not templates:
        raise ValueError("no skill cards found")

    with tempfile.TemporaryDirectory(dir=stage.parent) as tmp:
        root = Path(tmp) / stage.name
        (root / "cards").mkdir(parents=True)
        (root / "skills").mkdir()
        tracked = subprocess.check_output(["git", "ls-files", "-z", "skills/"], cwd=REPO)
        paths = [Path(name.decode()) for name in tracked.split(b"\0") if name]
        for template in templates:
            name = template.parent.name
            card = read_yaml(template)
            unit = f"{AUTHOR}/{name}"
            if (card["id"], card["author"], card["kind"]) != (unit, AUTHOR, "skill"):
                raise ValueError(f"{template}: card identity mismatch")
            reviewed = card.get("versions") or []
            previous = reviewed[0]["version"]
            is_initial = len(reviewed) == 1 and "package" not in card and previous == version
            if not is_initial and tuple(map(int, version.split("."))) <= tuple(map(int, previous.split("."))):
                raise ValueError(f"{unit}: version must be newer than {previous}")
            source_prefix = Path("skills") / name
            skill = root / source_prefix
            for rel in paths:
                if source_prefix not in rel.parents:
                    continue
                if rel in (source_prefix / MANIFEST, source_prefix / SIGNATURE):
                    continue
                source = REPO / rel
                if source.is_symlink() or not source.is_file():
                    raise ValueError(f"{source}: only regular files are supported")
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, dest)
            for filename in ("LICENSE", "NOTICE"):
                path = skill / filename
                lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
                idx = 0
                if filename == "LICENSE":
                    idx = next(i for i, line in enumerate(lines) if line.startswith("Licensed Work:"))
                old = re.escape(previous)
                lines[idx], count = re.subn(rf"(?<![\d.]){old}(?!\.\d|\d)", version, lines[idx], count=1)
                if not count and not re.search(rf"(?<![\d.]){re.escape(version)}(?!\.\d|\d)", lines[idx]):
                    raise ValueError(f"{path}: release version {previous} missing")
                path.write_text("".join(lines), encoding="utf-8")
            if not (skill / "SKILL.md").is_file():
                raise ValueError(f"{unit}: missing SKILL.md")
            write_yaml(skill / MANIFEST, {
                "v": 1, "id": unit, "version": version, "author": AUTHOR,
                "connections": card.get("connections", []), "files": payload(skill),
            })
            card.pop("package", None)
            write_yaml(root / "cards" / f"{name}.yaml", card)
        root.rename(stage)


def pack(skill, archive, files):
    with archive.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed, \
            tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(files):
            path = skill / name
            data = path.read_bytes()
            entry = tarfile.TarInfo(f"{skill.name}/{name}")
            entry.size = len(data)
            entry.mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
            tar.addfile(entry, BytesIO(data))


def finalize(stage, out, participant, release_date):
    if participant["id"] != AUTHOR or not participant.get("keys"):
        raise ValueError(f"expected the {AUTHOR} participant record from the official registry")
    day = release_date.isoformat()
    keys = [
        key["sign"] for key in participant["keys"]
        if not key.get("use") and str(key["since"]) <= day <= str(key.get("until", dt.date.max))
    ]
    if not keys:
        raise ValueError("no participant signing keys at the release date")
    templates = sorted((stage / "cards").glob("*.yaml"))
    skills = stage / "skills"
    if not templates or {path.stem for path in templates} != {path.name for path in skills.iterdir()}:
        raise ValueError("staged skills and card templates must correspond one to one")

    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        tmp = Path(tmp)
        release = tmp / out.name
        assets = release / "release"
        cards = release / "registry" / "units" / AUTHOR
        assets.mkdir(parents=True)
        cards.mkdir(parents=True)
        allowed = tmp / "allowed_signers"
        allowed.write_text("".join(f'{AUTHOR} namespaces="oaf" {key}\n' for key in keys), encoding="utf-8")
        sums = []
        versions = set()
        for template in templates:
            name = template.stem
            card = read_yaml(template)
            skill = skills / name
            manifest = read_yaml(skill / MANIFEST)
            files = payload(skill)
            if (manifest["v"], manifest["id"], manifest["author"]) != (1, card["id"], AUTHOR):
                raise ValueError(f"{name}: manifest identity mismatch")
            if manifest["connections"] != card.get("connections", []) or manifest["files"] != files:
                raise ValueError(f"{name}: payload or connections differ from the signed manifest")
            verify = subprocess.run(
                ["ssh-keygen", "-Y", "verify", "-f", str(allowed), "-I", AUTHOR, "-n", "oaf",
                 "-s", str(skill / SIGNATURE)],
                input=(skill / MANIFEST).read_bytes(), capture_output=True,
            )
            if verify.returncode:
                raise ValueError(f"{name}: missing or invalid author signature")
            version = manifest["version"]
            if not VERSION.fullmatch(version):
                raise ValueError(f"{name}: invalid manifest version")
            versions.add(version)
            archive_name = f"{name}-{version}.tar.gz"
            archive = assets / archive_name
            pack(skill, archive, [*files, MANIFEST, SIGNATURE])
            digest = sha256(archive.read_bytes())
            sums.append(f'{digest.removeprefix("sha256:")}  {archive_name}\n')
            card["package"] = {"url": f"{RELEASE_URL}/v{version}/{archive_name}", "sha256": digest}
            reviewed = card.get("versions", [])
            if reviewed and reviewed[0]["version"] == version:
                if str(reviewed[0]["date"]) > day:
                    raise ValueError(f"{name}: release predates the reviewed card")
                reviewed[0]["date"] = day
            else:
                card["versions"] = [{
                    "version": version, "date": release_date.isoformat(),
                    "changes": release_changes(name, version),
                    "rights_wider": True,
                }, *reviewed]
            (cards / name).mkdir()
            write_yaml(cards / name / "card.yaml", card)
        if len(versions) != 1:
            raise ValueError("all skills must have the same version")
        (assets / "SHA256SUMS").write_text("".join(sums), encoding="utf-8")
        release.rename(out)


def release_changes(name, version):
    return UNIT_CHANGES.get(name, DEFAULT_CHANGES)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    staging = commands.add_parser("prepare")
    staging.add_argument("version")
    staging.add_argument("out", type=Path)
    release = commands.add_parser("finalize")
    release.add_argument("stage", type=Path)
    release.add_argument("out", type=Path)
    release.add_argument("--participant", type=Path, required=True)
    release.add_argument("--date", type=dt.date.fromisoformat, required=True)
    args = parser.parse_args()
    if args.out.exists() or args.out.is_symlink():
        parser.error(f"output already exists: {args.out}")
    try:
        if args.action == "prepare":
            prepare(args.out, args.version)
        else:
            finalize(args.stage, args.out, read_yaml(args.participant), args.date)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(args.out)


if __name__ == "__main__":
    main()
