# Lumono Installer Requirements

Status: **first PowerShell install/uninstall scripts implemented, including reinstall cleanup of files owned by the previous manifest and manifest-based SHA-256 verification (`-Verify`); packaged installer is still planned**. This file remains the checklist for packaging and release hardening.

## Installer Deliverables

- Install the native Lumono toolchain and runtime:
  - `lumoc.exe`
  - `runtime.lum`
  - `lumono_self.exe`
  - `lumono.cmd`
  - `lumono_open.cmd`
  - optional Python bootstrap fallback: `lumono_interp.py`, `lumono_self.lum`
  - optional examples, templates, and documentation
- The native Windows x64 path must run without Python, Node, .NET, or a JVM.
- Put installed commands in a documented install directory and, if requested, add that directory to `PATH`.
- Include an uninstaller and a versioned upgrade path.

## Registry and File Association

The installer must create the `.lum` association, not only copy files.

- Register a ProgID such as `LumonoSource` with description `Lumono source file`.
- Register `.lum` to open with `lumono_open.cmd` (or the installed equivalent) and pass `"%1"` as the file argument.
- Use per-user registration (HKCU) for per-user installs, or HKLM for all-users installs; match the installer scope.
- Do not silently overwrite an existing user-selected editor association unless the user confirms.
- Refresh Explorer associations after install (`ie4uinit.exe -show` or the installer's supported shell-notify method).
- Uninstall must remove only the registry entries created by the installer and must not delete user `.lum` files or user-chosen editor associations.

Reference manual scripts:

- `register_lumono_filetype.cmd`
- `unregister_lumono_filetype.cmd`
- `install_lumono.ps1` (copies native toolchain/runtime, writes `install_manifest.json`, optional file association and user PATH)
- `uninstall_lumono.ps1` (removes manifest-listed files, restores/removes association only when owned, cleans empty install directory)

Example:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install_lumono.ps1 -InstallDir "$env:LOCALAPPDATA\Programs\Lumono" -AddToPath
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\Lumono\uninstall_lumono.ps1"
```

The scripts support `-SkipAssociation`, `-ForceAssociation`, `-IncludeExamples`, and custom `-InstallDir`. The current implementation is script-based; MSI/MSIX/EXE packaging, clean-machine acceptance, and upgrade signing remain pending.

### Manifest Integrity and Path Containment (verified)

- `-Verify` validates every `files_sha256` entry: expected hashes must be 64 hex digits (`BADHASH` otherwise), missing/unreadable files report `MISSING`, digest mismatches report `MISMATCH`, an empty `files_sha256` table fails verification, and invalid manifest JSON exits `1` with a clean `verify error`.
- All manifest-relative paths used by `-Verify`, uninstall deletion, and reinstall cleanup of previous-manifest files pass through `Resolve-ContainedPath`: rooted paths, embedded NUL or `:` characters, malformed paths, and resolved paths outside `<InstallDir>`\ (trailing-separator check, preventing sibling-prefix escapes like `../inst_evil/keep.txt` or `sub/../../inst_evil/keep2.txt`) are rejected. `-Verify` reports unsafe entries as `UNSAFE` and exits `1`; uninstall and reinstall cleanup skip unsafe entries without deleting anything outside the install root and without aborting cleanup of legitimate owned files. Uninstall also handles invalid manifest JSON with a clean `uninstall error` exit `1`.
- Manifest SHA-256 checksums detect accidental corruption or post-install file edits against the recorded manifest; they are not cryptographic publisher authentication because `install_manifest.json` itself is unsigned.

### Code-Signing Blocker Evidence (re-audited on Windows build host)

Upgrade/installer signing is currently **blocked by missing host tooling and certificates** (never faked or bypassed with ad-hoc self-signed release certificates):

- `Get-Command signtool.exe` -> absent from `PATH`.
- `Test-Path 'C:\Program Files (x86)\Windows Kits\10\bin'` -> `False` (Windows SDK signing tools directory not installed).
- `Get-ChildItem Cert:\CurrentUser\My` -> 8 certificates present, **0** with Code Signing Enhanced Key Usage (`1.3.6.1.5.5.7.3.3`).

Minimal next steps to unblock signed packaging: install Windows SDK signing tools (`signtool.exe`) or `Microsoft.Windows.SDK.BuildTools` package, obtain a real code-signing certificate (or hardware-token/Azure Trusted Signing credential) with private key, sign `lumoc.exe`, `lumono_self.exe`, and release scripts/installer with a timestamp server, and add `Get-AuthenticodeSignature` signature-status verification to the release gate (keeping `-Verify` manifest hash checks as a complementary integrity layer). Clean-machine acceptance (installing on a clean user account without Python per `Acceptance Checks`) also remains unperformed because it requires a separate clean VM/account gate.

## Runtime Environment

- Ensure `lumono.cmd` can locate `lumono_self.exe`, `lumono_interp.py`, `lumono_self.lum`, and `runtime.lum` relative to the install directory.
- Ensure `lumoc.exe` can find `runtime.lum` for the full Windows x64 path.
- Verify the native interpreter works even if Python is not installed.
- Keep `lumono_self.exe` and `lumoc.exe` synchronized with the installed runtime files.
- Record the fixed-point build and regression version for each installer release.

## Acceptance Checks

Before releasing an installer:

1. Install on a clean user account without Python.
2. Double-click a `.lum` file and confirm `lumono_open.cmd` runs and pauses.
3. Run `lumoc.exe program.lum program.exe runtime.lum` and execute the result.
4. Run `lumono_self.exe` through `lumono.cmd`.
5. Verify `HKCU\Software\Classes\.lum` or the HKLM equivalent and the open command.
6. Uninstall and confirm the association is removed while user source files remain.
7. Reinstall/upgrade and confirm no duplicate or stale registry keys.
