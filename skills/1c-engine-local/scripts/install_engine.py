#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
"""Скачивает и проверяет по SHA256SUMS локальный бинарник engine v0.4.2 из norouting/1yes-engine."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

FED_REPO = os.environ.get("ONE_YES_ENGINE_REPO", "norouting/1yes-engine")
RELEASE_TAG = "v0.4.2"


def _asset_for_os() -> tuple[str, str]:
    sysname = platform.system().lower()
    if sysname == "darwin":
        return "engine-macos", "engine"
    if sysname == "linux":
        return "engine-linux", "engine"
    if sysname == "windows":
        return "engine-windows.exe", "engine.exe"
    raise RuntimeError(f"Unsupported OS: {sysname}")


def _expected_sha(sums_path: Path, asset: str) -> str:
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[-1] == asset:
            return parts[0].lower()
    raise RuntimeError(f"{asset} not found in {sums_path}")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _download(asset: str, dest: Path) -> None:
    url = f"https://github.com/{FED_REPO}/releases/download/{RELEASE_TAG}/{asset}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(urllib.request.Request(url, headers={"User-Agent": "oaf-engine-installer/1.0"}), timeout=180) as resp:
        dest.write_bytes(resp.read())


def main() -> None:
    here = Path(__file__).resolve()
    sums_path = here.parents[1] / "SHA256SUMS"
    asset, bin_name = _asset_for_os()
    expected = _expected_sha(sums_path, asset)

    targets: list[Path] = [Path.home() / ".local" / "bin" / bin_name]
    bb_data = os.environ.get("BB_DATA_DIR")
    if bb_data:
        targets.insert(0, Path(bb_data) / "bin" / bin_name)

    primary = targets[0]
    downloaded = False
    if primary.is_file() and _sha256(primary) == expected:
        pass
    else:
        with tempfile.TemporaryDirectory(prefix="oaf-engine-") as tmp:
            tmp_bin = Path(tmp) / asset
            _download(asset, tmp_bin)
            got = _sha256(tmp_bin)
            if got != expected:
                raise RuntimeError(f"SHA256 mismatch for {asset}: expected {expected}, got {got}")
            for t in targets:
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(tmp_bin, t)
                if platform.system().lower() != "windows":
                    t.chmod(0o755)
            downloaded = True

    for t in targets[1:]:
        if not t.is_file() or _sha256(t) != expected:
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(primary, t)
            if platform.system().lower() != "windows":
                t.chmod(0o755)

    ver = subprocess.run([str(primary), "--version"], capture_output=True, text=True, check=False)
    print(json.dumps({
        "ok": ver.returncode == 0,
        "asset": asset,
        "binary": str(primary),
        "all_paths": [str(t) for t in targets],
        "sha256": f"sha256:{expected}",
        "downloaded": downloaded,
        "version": (ver.stdout.strip() or ver.stderr.strip()),
    }, ensure_ascii=False, indent=2))
    if ver.returncode != 0:
        sys.exit(ver.returncode)


if __name__ == "__main__":
    main()
