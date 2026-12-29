#!/usr/bin/env python3
"""Build a reproducible Windows x64 release package (.zip) for GitHub Releases.

Outputs under --out-dir (default: dist/):
  - lumono-<version>-windows-x64.zip
  - SHA256SUMS.txt

The archive bundles the native toolchain, runtime, stdlib, examples, templates,
legal notices, PowerShell install/uninstall scripts, and double-clickable
Install-Lumono.cmd / Uninstall-Lumono.cmd helpers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

BUNDLE_FILES = [
    "lumoc.exe",
    "lumono_self.exe",
    "runtime.lum",
    "lumono.cmd",
    "lumono_open.cmd",
    "register_lumono_filetype.cmd",
    "unregister_lumono_filetype.cmd",
    "lumono_interp.py",
    "lumono_self.lum",
    "lumono_build.py",
    "lumono_diag.py",
    "lumono_fmt.py",
    "lumono_doc.py",
    "lumono_test.py",
    "lumono_obj.py",
    "lumono_android.py",
    "install_lumono.ps1",
    "uninstall_lumono.ps1",
    "hello_world.lum",
    "selfhost_demo.lum",
    "README.md",
    "ACKNOWLEDGMENTS.txt",
    "LICENSE",
    "DISCLAIMER.md",
    "THIRD_PARTY_NOTICES.md",
]

BUNDLE_DIRS = [
    "lib",
    "examples",
    "templates",
]

SKIP_DIR_NAMES = {
    "__pycache__",
    "_build",
    "_build_examples",
    "_build_templates",
    "_check_build",
    ".git",
}

SKIP_SUFFIXES = {".pyc", ".pyo", ".exe", ".dll", ".obj", ".tmp"}

INSTALL_CMD = """@echo off
setlocal
set "PKG=%~dp0"
set "NO_PAUSE=0"
if /I "%~1"=="--no-pause" set "NO_PAUSE=1"

echo ==================================================
echo  Lumono Installer (Windows x64 - Per-User)
echo ==================================================
echo.
echo Target directory : %LOCALAPPDATA%\\Programs\\Lumono
echo Options          : Add to user PATH, include examples, register .lum
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%PKG%install_lumono.ps1" -AddToPath -IncludeExamples
if errorlevel 1 (
  echo.
  echo [Lumono] Installation failed.
  if "%NO_PAUSE%"=="0" pause
  exit /b 1
)

echo.
echo Verifying installed file checksums...
powershell -NoProfile -ExecutionPolicy Bypass -File "%PKG%install_lumono.ps1" -Verify
if errorlevel 1 (
  echo.
  echo [Lumono] Post-install checksum verification failed.
  if "%NO_PAUSE%"=="0" pause
  exit /b 1
)

echo.
echo Installation complete!
echo Open a new terminal and run:
echo   lumoc.exe --targets
echo   lumono.cmd "%LOCALAPPDATA%\\Programs\\Lumono\\examples\\features\\basics\\basic.lum"
echo.
if "%NO_PAUSE%"=="0" pause
exit /b 0
"""

UNINSTALL_CMD = """@echo off
setlocal
set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=%LOCALAPPDATA%\\Programs\\Lumono"
set "NO_PAUSE=0"
if /I "%~2"=="--no-pause" set "NO_PAUSE=1"
if /I "%~1"=="--no-pause" (
  set "TARGET=%LOCALAPPDATA%\\Programs\\Lumono"
  set "NO_PAUSE=1"
)

if not exist "%TARGET%\\uninstall_lumono.ps1" (
  echo [Lumono] uninstall_lumono.ps1 not found in: %TARGET%
  if "%NO_PAUSE%"=="0" pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%TARGET%\\uninstall_lumono.ps1" -InstallDir "%TARGET%"
set "RC=%ERRORLEVEL%"
echo.
if "%NO_PAUSE%"=="0" pause
exit /b %RC%
"""


def make_install_txt(version: str, lumoc_sha256: str, lumoc_size: int) -> str:
    return f"""Lumono {version} (Windows x64 Release Package)
==================================================

Quick Install (Per-User, No Administrator Rights Required)
----------------------------------------------------------
1. Extract this entire ZIP archive to a folder.
2. Double-click `Install-Lumono.cmd`.
   This installs Lumono to `%LOCALAPPDATA%\\Programs\\Lumono`, adds it to your
   user PATH, registers the `.lum` file association, copies examples/templates,
   and verifies every installed file against its SHA-256 manifest.
3. Open a new terminal and test:
     lumoc.exe --targets
     lumono.cmd hello_world.lum

Custom PowerShell Install
-------------------------
  powershell -NoProfile -ExecutionPolicy Bypass -File .\\install_lumono.ps1 ^
    -InstallDir "C:\\Tools\\Lumono" -AddToPath -IncludeExamples

  Optional flags:
    -SkipAssociation   Do not register the `.lum` file association
    -ForceAssociation  Replace an existing `.lum` association
    -Verify            Verify SHA-256 checksums in an installed directory

Uninstall
---------
Double-click `Uninstall-Lumono.cmd`, or run:
  powershell -NoProfile -ExecutionPolicy Bypass -File "%LOCALAPPDATA%\\Programs\\Lumono\\uninstall_lumono.ps1"

Unsigned Binary / Windows SmartScreen Notice
--------------------------------------------
This preview release is NOT signed with a commercial Authenticode code-signing
certificate. Windows SmartScreen may display an "Unknown publisher" warning,
and some antivirus scanners may flag freshly built native PE executables.

You can verify integrity independently:
1. Check `SHA256SUMS.txt` against every extracted file.
2. Expected `lumoc.exe`:
     Size   : {lumoc_size} bytes
     SHA256 : {lumoc_sha256}
3. Clone the source repository and verify the byte-identical self-hosting
   fixed point yourself:
     lumoc.exe lumoc.lum lumoc_check.exe runtime.lum
     fc /b lumoc.exe lumoc_check.exe

License
-------
Licensed under MITNC-1.0 (see LICENSE). Third-party notices and disclaimer are
included in THIRD_PARTY_NOTICES.md and DISCLAIMER.md.
"""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_selfhost_fixed_point() -> tuple[int, str]:
    lumoc = ROOT / "lumoc.exe"
    src = ROOT / "lumoc.lum"
    rt = ROOT / "runtime.lum"
    for req in (lumoc, src, rt):
        if not req.is_file():
            raise SystemExit(f"error: missing required file for self-host check: {req}")

    orig_size = lumoc.stat().st_size
    orig_sha = sha256_file(lumoc)
    with tempfile.TemporaryDirectory(prefix="lumono_rel_fp_") as td:
        rebuilt = Path(td) / "lumoc_check.exe"
        proc = subprocess.run(
            [str(lumoc), str(src), str(rebuilt), str(rt)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not rebuilt.is_file():
            raise SystemExit(
                f"error: self-host compile failed (exit {proc.returncode}): {proc.stdout}{proc.stderr}"
            )
        new_sha = sha256_file(rebuilt)
        if new_sha != orig_sha:
            raise SystemExit(
                f"error: self-host fixed point mismatch!\n  lumoc.exe: {orig_sha}\n  rebuilt  : {new_sha}"
            )
    return orig_size, orig_sha


def collect_entries(
    version: str, lumoc_size: int, lumoc_sha: str, fixed_point_verified: bool
) -> list[tuple[str, bytes]]:
    entries: dict[str, bytes] = {}

    for rel in BUNDLE_FILES:
        src = ROOT / rel
        if not src.is_file():
            raise SystemExit(f"error: required bundle file missing: {rel}")
        entries[rel.replace("\\", "/")] = src.read_bytes()

    for dir_name in BUNDLE_DIRS:
        base = ROOT / dir_name
        if not base.is_dir():
            raise SystemExit(f"error: required bundle directory missing: {dir_name}")
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel_parts = path.relative_to(ROOT).parts
            if any(part in SKIP_DIR_NAMES for part in rel_parts):
                continue
            if path.suffix.lower() in SKIP_SUFFIXES:
                continue
            rel_posix = path.relative_to(ROOT).as_posix()
            entries[rel_posix] = path.read_bytes()

    # Generated Windows helper wrappers (CRLF) and release docs
    entries["Install-Lumono.cmd"] = INSTALL_CMD.replace("\n", "\r\n").encode("utf-8")
    entries["Uninstall-Lumono.cmd"] = UNINSTALL_CMD.replace("\n", "\r\n").encode("utf-8")
    entries["INSTALL.txt"] = (
        make_install_txt(version, lumoc_sha, lumoc_size)
        .replace("\n", "\r\n")
        .encode("utf-8")
    )

    meta = {
        "name": "lumono",
        "version": version,
        "target": "windows-x64",
        "signed": False,
        "lumoc_bytes": lumoc_size,
        "lumoc_sha256": lumoc_sha,
        "selfhost_fixed_point_verified": fixed_point_verified,
        "file_count": len(entries) + 2,  # + RELEASE_META.json + SHA256SUMS.txt
    }
    entries["RELEASE_META.json"] = (json.dumps(meta, indent=2) + "\n").encode("utf-8")

    # Package-internal SHA256SUMS.txt covering every other file in the archive
    sum_lines = [f"{sha256_bytes(entries[k])}  {k}" for k in sorted(entries)]
    entries["SHA256SUMS.txt"] = ("\n".join(sum_lines) + "\n").encode("utf-8")

    return [(k, entries[k]) for k in sorted(entries)]


def write_deterministic_zip(zip_path: Path, prefix: str, entries: list[tuple[str, bytes]]) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    fixed_time = (2026, 12, 29, 0, 0, 0)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, data in entries:
            info = zipfile.ZipInfo(f"{prefix}/{rel}", date_time=fixed_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="0.1.0-preview", help="release version label")
    parser.add_argument("--out-dir", default="dist", help="output directory (default: dist)")
    parser.add_argument(
        "--skip-fixed-point",
        action="store_true",
        help="skip rebuilding lumoc.lum to verify the byte-identical fixed point",
    )
    args = parser.parse_args()

    if args.skip_fixed_point:
        lumoc = ROOT / "lumoc.exe"
        lumoc_size = lumoc.stat().st_size
        lumoc_sha = sha256_file(lumoc)
        fp_verified = False
    else:
        lumoc_size, lumoc_sha = verify_selfhost_fixed_point()
        fp_verified = True
        print(f"Verified self-host fixed point: {lumoc_size} bytes ({lumoc_sha})")

    prefix = f"lumono-{args.version}-windows-x64"
    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    zip_path = out_dir / f"{prefix}.zip"
    sums_path = out_dir / "SHA256SUMS.txt"

    entries = collect_entries(args.version, lumoc_size, lumoc_sha, fp_verified)
    write_deterministic_zip(zip_path, prefix, entries)

    zip_sha = sha256_file(zip_path)
    zip_size = zip_path.stat().st_size
    sums_path.write_text(f"{zip_sha}  {zip_path.name}\n", encoding="utf-8")

    print(f"Built release archive: {zip_path} ({zip_size} bytes, {len(entries)} files)")
    print(f"Archive SHA-256      : {zip_sha}")
    print(f"Checksums written to : {sums_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
