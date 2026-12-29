#!/usr/bin/env python3
"""Minimal Lumono project manifest/build prototype.

Supports local-path packages, a local directory registry, package-qualified
imports via --package, lockfiles, and a fingerprint build cache.
"""
import argparse
import hashlib
import io
import json
import stat
import zipfile
import tarfile
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import urlopen

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

SCRIPT_DIR = Path(__file__).resolve().parent


def fail(message):
    print(f"build error: {message}", file=sys.stderr)
    return 1


def load_toml(path):
    if tomllib is None:
        raise RuntimeError("Python 3.11+ tomllib is required")
    with path.open("rb") as f:
        return tomllib.load(f)


def parse_version(text):
    if not isinstance(text, str) or not text:
        raise ValueError(f"invalid version: {text!r}")
    parts = text.split(".")
    if len(parts) < 2 or len(parts) > 3:
        raise ValueError(f"invalid version (expected major.minor[.patch]): {text}")
    nums = []
    for p in parts:
        if not p.isdigit():
            raise ValueError(f"invalid version: {text}")
        nums.append(int(p))
    if len(nums) == 2:
        nums.append(0)
    return tuple(nums)


def clause_matches(version, clause):
    clause = clause.strip()
    if clause in ("", "*"):
        return True
    ops = (">=", "<=", "==", "!=", ">", "<", "^", "~")
    op = ""
    rest = clause
    for candidate in ops:
        if clause.startswith(candidate):
            op = candidate
            rest = clause[len(candidate):].strip()
            break
    if not op:
        op = "=="
        rest = clause
    target = parse_version(rest)
    if op == "==":
        return version == target
    if op == "!=":
        return version != target
    if op == ">=":
        return version >= target
    if op == "<=":
        return version <= target
    if op == ">":
        return version > target
    if op == "<":
        return version < target
    if op == "^":
        if target[0] > 0:
            return version >= target and version[0] == target[0]
        if target[1] > 0:
            return version >= target and version[0] == 0 and version[1] == target[1]
        return version >= target and version[:3] == target[:3]
    if op == "~":
        return version >= target and version[:2] == target[:2]
    return False


def version_matches(version_text, constraint):
    if not constraint:
        return True
    version = parse_version(version_text)
    return all(clause_matches(version, part) for part in constraint.split(","))


def package_identity(root):
    manifest = root / "lumono.toml"
    if not manifest.is_file():
        raise ValueError(f"missing manifest: {manifest}")
    data = load_toml(manifest)
    pkg = data.get("package", {})
    return pkg.get("name"), pkg.get("version")


def normalize_registry_roots(registry_roots):
    if registry_roots is None:
        return []
    if isinstance(registry_roots, (str, Path)):
        registry_roots = [registry_roots]
    roots = []
    for root in registry_roots:
        resolved = Path(root).resolve()
        if resolved not in roots:
            roots.append(resolved)
    return roots


def choose_registry_package(registry_roots, dep_name, constraint):
    roots = normalize_registry_roots(registry_roots)
    if not roots:
        raise ValueError("no registry configured")
    found_base = False
    matches = []
    seen = set()
    for root_index, registry_root in enumerate(roots):
        base = (registry_root / dep_name).resolve()
        if not base.is_dir():
            continue
        found_base = True
        candidates = []
        direct = base
        if (direct / "lumono.toml").is_file():
            candidates.append(direct)
        for child in base.iterdir():
            if child.is_dir() and (child / "lumono.toml").is_file():
                candidates.append(child.resolve())
        for cand in candidates:
            if str(cand) in seen:
                continue
            seen.add(str(cand))
            name, version = package_identity(cand)
            if name != dep_name:
                continue
            if constraint and not version_matches(version, constraint):
                continue
            matches.append((parse_version(version), -root_index, cand))
    if not found_base:
        raise ValueError(f"registry package not found: {dep_name} in {roots}")
    if not matches:
        raise ValueError(
            f"registry dependency {dep_name} has no version satisfying {constraint or '*'}"
        )
    matches.sort(key=lambda item: (item[0], item[1]))
    return matches[-1][2]


def read_package(root, registry_roots=None):
    roots = normalize_registry_roots(registry_roots)
    manifest = root / "lumono.toml"
    if not manifest.is_file():
        raise ValueError(f"missing manifest: {manifest}")
    data = load_toml(manifest)
    pkg = data.get("package")
    if not isinstance(pkg, dict):
        raise ValueError(f"{manifest}: missing [package] table")
    name = pkg.get("name")
    version = pkg.get("version")
    entry = pkg.get("entry")
    if not isinstance(name, str) or not name:
        raise ValueError(f"{manifest}: [package].name must be a non-empty string")
    if not isinstance(version, str) or not version:
        raise ValueError(f"{manifest}: [package].version must be a non-empty string")
    if not isinstance(entry, str) or not entry:
        raise ValueError(f"{manifest}: [package].entry must be a non-empty string")
    entry_path = (root / entry).resolve()
    if not entry_path.is_file():
        raise ValueError(f"{manifest}: entry file not found: {entry_path}")
    deps = data.get("dependencies", {})
    if not isinstance(deps, dict):
        raise ValueError(f"{manifest}: [dependencies] must be a table")
    resolved_deps = []
    for dep_name, spec in deps.items():
        if isinstance(spec, str):
            rel_path = spec
            constraint = ""
        elif isinstance(spec, dict) and isinstance(spec.get("path"), str):
            rel_path = spec["path"]
            constraint = spec.get("version", "")
        elif isinstance(spec, dict) and isinstance(spec.get("version"), str):
            if not roots:
                raise ValueError(
                    f"{manifest}: dependency {dep_name!r} needs a path or --registry"
                )
            constraint = spec["version"]
            dep_root = choose_registry_package(roots, dep_name, constraint)
            resolved_deps.append((dep_name, dep_root, constraint))
            continue
        else:
            raise ValueError(f"{manifest}: dependency {dep_name!r} needs a local path or version")
        dep_root = (root / rel_path).resolve()
        if not dep_root.is_dir():
            raise ValueError(f"{manifest}: dependency path not found: {dep_root}")
        resolved_deps.append((dep_name, dep_root, constraint))
    build = data.get("build", {})
    if not isinstance(build, dict):
        raise ValueError(f"{manifest}: [build] must be a table")
    return {
        "manifest": manifest,
        "root": root,
        "name": name,
        "version": version,
        "entry": entry_path,
        "build": build,
        "dependencies": resolved_deps,
    }

def manifest_registry_roots(root):
    data = load_toml(root / "lumono.toml")
    build = data.get("build", {})
    if not isinstance(build, dict):
        raise ValueError(f"{root / 'lumono.toml'}: [build] must be a table")
    entries = build.get("registries", [])
    if not isinstance(entries, list):
        raise ValueError(f"{root / 'lumono.toml'}: [build].registries must be a list")
    roots = []
    for entry in entries:
        if not isinstance(entry, str) or not entry:
            raise ValueError(f"{root / 'lumono.toml'}: each registry path must be a non-empty string")
        roots.append(entry)
    return roots


def is_registry_url(entry):
    return entry.startswith("http://") or entry.startswith("https://") or entry.startswith("file://")


def safe_registry_component(value, label, source):
    if not isinstance(value, str) or not value or value in (".", "..") or "/" in value or "\\" in value:
        raise ValueError(f"{source}: invalid registry {label} {value!r}")
    return value


def materialized_files_match(dest, files):
    if not dest.is_dir():
        return False
    try:
        actual = {}
        for p in dest.rglob("*"):
            if p.is_file():
                actual[p.relative_to(dest).as_posix()] = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    expected = {Path(rel).as_posix(): content for rel, content in files.items()}
    return actual == expected


ARCHIVE_MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024
ARCHIVE_MAX_UNCOMPRESSED_BYTES = 256 * 1024 * 1024
ARCHIVE_MAX_MEMBERS = 10000
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def archive_cache_paths(archive_cache_root, archive_url):
    blobs_dir = Path(archive_cache_root).resolve() / "blobs"
    url_hash = hashlib.sha256(archive_url.encode("utf-8")).hexdigest()[:16]
    pointer_path = Path(archive_cache_root).resolve() / "by-url" / (url_hash + ".json")
    return blobs_dir, pointer_path


def try_read_archive_blob(blobs_dir, digest, expected_sha256=None):
    if not isinstance(digest, str) or not SHA256_HEX_RE.fullmatch(digest):
        return None
    blob_path = Path(blobs_dir) / f"{digest}.zip"
    if not blob_path.is_file():
        return None
    try:
        data = blob_path.read_bytes()
    except OSError:
        return None
    if hashlib.sha256(data).hexdigest() != digest:
        return None
    if expected_sha256 is not None and digest != expected_sha256:
        return None
    return data


def obtain_archive_bytes(archive_url, expected_sha256, archive_cache_root, offline=False):
    """Returns (digest, zip_bytes). Never writes cache entries; caller commits only after staging validation."""
    blobs_dir, pointer_path = archive_cache_paths(archive_cache_root, archive_url)
    if expected_sha256 is not None and (not isinstance(expected_sha256, str) or not SHA256_HEX_RE.fullmatch(expected_sha256)):
        raise ValueError(f"invalid archive_sha256 for {archive_url}: {expected_sha256!r}")

    if offline:
        digest = expected_sha256
        if digest is None:
            if not pointer_path.is_file():
                raise ValueError(f"offline mode: no cached archive for {archive_url} (no cached pointer and no archive_sha256)")
            try:
                meta = json.loads(pointer_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(f"offline mode: invalid cached archive pointer for {archive_url}: {exc}")
            digest = meta.get("sha256") if isinstance(meta, dict) else None
            if not isinstance(digest, str) or not SHA256_HEX_RE.fullmatch(digest):
                raise ValueError(f"offline mode: invalid sha256 in cached archive pointer for {archive_url}")
        data = try_read_archive_blob(blobs_dir, digest, expected_sha256)
        if data is None:
            raise ValueError(f"offline mode: no verified cached archive blob for {archive_url} (sha256={digest})")
        return digest, data

    # Online content-addressed hit: a pinned, verified blob is reused without re-downloading the archive URL.
    if expected_sha256 is not None:
        data = try_read_archive_blob(blobs_dir, expected_sha256, expected_sha256)
        if data is not None:
            return expected_sha256, data

    try:
        with urlopen(archive_url, timeout=30) as response:
            data = response.read(ARCHIVE_MAX_DOWNLOAD_BYTES + 1)
    except Exception as exc:
        raise ValueError(f"archive download failed for {archive_url}: {exc}")
    if len(data) > ARCHIVE_MAX_DOWNLOAD_BYTES:
        raise ValueError(f"archive exceeds {ARCHIVE_MAX_DOWNLOAD_BYTES}-byte download limit: {archive_url}")
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"archive sha256 mismatch for {archive_url}: expected {expected_sha256}, got {digest}")
    return digest, data


def commit_archive_cache(archive_cache_root, archive_url, digest, data):
    blobs_dir, pointer_path = archive_cache_paths(archive_cache_root, archive_url)
    blobs_dir.mkdir(parents=True, exist_ok=True)
    pointer_path.parent.mkdir(parents=True, exist_ok=True)
    blob_path = blobs_dir / f"{digest}.zip"
    need_blob_write = True
    if blob_path.is_file():
        try:
            need_blob_write = hashlib.sha256(blob_path.read_bytes()).hexdigest() != digest
        except OSError:
            need_blob_write = True
    if need_blob_write:
        tmp_blob = blobs_dir / f".tmp-{digest}-{os.getpid()}.zip"
        tmp_blob.write_bytes(data)
        os.replace(tmp_blob, blob_path)
    fmt = detect_archive_format(data, archive_url)
    meta = json.dumps({"url": archive_url, "sha256": digest, "size": len(data), "format": fmt}, sort_keys=True, separators=(",", ":")) + "\n"
    tmp_ptr = pointer_path.with_suffix(".json.tmp")
    tmp_ptr.write_text(meta, encoding="utf-8")
    os.replace(tmp_ptr, pointer_path)


def detect_archive_format(data, label=""):
    if data[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return "zip"
    if data[:2] == b"\x1f\x8b":
        return "tar.gz"
    if len(data) >= 512 and data[257:262] == b"ustar":
        return "tar"
    if label.lower().endswith(".tar"):
        return "tar"
    raise ValueError(f"{label}: archive is not a valid zip, tar, or tar.gz file")


def finalize_archive_tree(work_dir, staged, label):
    if (work_dir / "lumono.toml").is_file():
        pkg_dir = work_dir
    else:
        entries = list(work_dir.iterdir())
        if len(entries) != 1 or not entries[0].is_dir() or not (entries[0] / "lumono.toml").is_file():
            raise ValueError(f"{label}: archive must contain lumono.toml at root or inside one top-level directory")
        pkg_dir = entries[0]
    for child in list(pkg_dir.iterdir()):
        shutil.move(str(child), str(staged / child.name))


def extract_tar_archive(tar_bytes, work_dir, staged, label):
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)
    try:
        try:
            tf = tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:*")
        except (tarfile.TarError, OSError) as exc:
            raise ValueError(f"{label}: archive is not a valid tar archive: {exc}")
        with tf:
            members = tf.getmembers()
            if len(members) > ARCHIVE_MAX_MEMBERS:
                raise ValueError(f"{label}: archive member count exceeds {ARCHIVE_MAX_MEMBERS}-member limit")
            total_uncompressed = sum(max(0, m.size) for m in members)
            if total_uncompressed > ARCHIVE_MAX_UNCOMPRESSED_BYTES:
                raise ValueError(f"{label}: archive uncompressed size exceeds {ARCHIVE_MAX_UNCOMPRESSED_BYTES}-byte limit")
            for m in members:
                name = m.name
                if "\x00" in name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                    raise ValueError(f"{label}: unsafe archive entry path {name!r}")
                clean = name[:-1] if name.endswith("/") else name
                if clean == "":
                    continue
                parts = clean.split("/")
                if any(part in ("", ".", "..") for part in parts):
                    raise ValueError(f"{label}: unsafe archive entry path {name!r}")
                if not (m.isfile() or m.isdir()):
                    raise ValueError(f"{label}: unsupported non-regular archive entry {name!r}")
                target = work_dir.joinpath(*parts)
                if not target.resolve().is_relative_to(work_dir.resolve()):
                    raise ValueError(f"{label}: archive entry escapes extraction root: {name!r}")
                if m.isdir() or name.endswith("/"):
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    member = tf.extractfile(m)
                    if member is None:
                        raise ValueError(f"{label}: cannot read archive member {name!r}")
                    with member:
                        content = member.read(ARCHIVE_MAX_UNCOMPRESSED_BYTES + 1)
                    if len(content) > ARCHIVE_MAX_UNCOMPRESSED_BYTES:
                        raise ValueError(f"{label}: archive member exceeds uncompressed size limit: {name!r}")
                    target.write_bytes(content)
        finalize_archive_tree(work_dir, staged, label)
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir)


def extract_archive(archive_bytes, work_dir, staged, label):
    fmt = detect_archive_format(archive_bytes, label)
    if fmt == "zip":
        extract_zip_archive(archive_bytes, work_dir, staged, label)
    else:
        extract_tar_archive(archive_bytes, work_dir, staged, label)


def extract_zip_archive(zip_bytes, work_dir, staged, label):
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)
    try:
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except (zipfile.BadZipFile, OSError) as exc:
            raise ValueError(f"{label}: archive is not a valid zip file: {exc}")
        with zf:
            infos = zf.infolist()
            total_uncompressed = sum(max(0, zi.file_size) for zi in infos)
            if total_uncompressed > ARCHIVE_MAX_UNCOMPRESSED_BYTES:
                raise ValueError(f"{label}: archive uncompressed size exceeds {ARCHIVE_MAX_UNCOMPRESSED_BYTES}-byte limit")
            for zi in infos:
                name = zi.filename
                if "\x00" in name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                    raise ValueError(f"{label}: unsafe archive entry path {name!r}")
                clean = name[:-1] if name.endswith("/") else name
                if clean == "":
                    continue
                parts = clean.split("/")
                if any(part in ("", ".", "..") for part in parts):
                    raise ValueError(f"{label}: unsafe archive entry path {name!r}")
                ftype = (zi.external_attr >> 16) & 0o170000
                if ftype not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise ValueError(f"{label}: unsupported non-regular archive entry {name!r}")
                target = work_dir.joinpath(*parts)
                if not target.resolve().is_relative_to(work_dir.resolve()):
                    raise ValueError(f"{label}: archive entry escapes extraction root: {name!r}")
                if name.endswith("/"):
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(zi, "r") as member:
                        content = member.read(ARCHIVE_MAX_UNCOMPRESSED_BYTES + 1)
                    if len(content) > ARCHIVE_MAX_UNCOMPRESSED_BYTES:
                        raise ValueError(f"{label}: archive member exceeds uncompressed size limit: {name!r}")
                    target.write_bytes(content)
        finalize_archive_tree(work_dir, staged, label)
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir)


def staged_tree_matches(dest, staged):
    if not dest.is_dir():
        return False

    def tree_bytes(base):
        out = {}
        for p in base.rglob("*"):
            if p.is_file():
                out[p.relative_to(base).as_posix()] = p.read_bytes()
        return out

    try:
        return tree_bytes(dest) == tree_bytes(staged)
    except OSError:
        return False


def materialize_remote_index(root, index_url, data, destination, offline=False):
    packages = data.get("packages", {}) if isinstance(data, dict) else None
    if not isinstance(packages, dict):
        raise ValueError(f"{index_url}: packages must be an object")
    destination = Path(destination)
    staging_root = destination / (".staging-" + hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:12])
    if staging_root.exists():
        shutil.rmtree(staging_root)
    archive_cache_root = destination / "archives"
    pending_archive_commits = []
    staged_names = set()
    try:
        for name, versions in packages.items():
            safe_registry_component(name, "package name", index_url)
            if not isinstance(versions, dict):
                raise ValueError(f"{index_url}: versions for {name} must be an object")
            for version, spec in versions.items():
                safe_registry_component(version, "version", index_url)
                if not isinstance(spec, dict) or not (isinstance(spec.get("files"), dict) or isinstance(spec.get("archive"), str)):
                    raise ValueError(f"{index_url}: {name} {version} needs files or an archive URL")
                staged = staging_root / name / version
                staged.mkdir(parents=True)
                use_archive = not isinstance(spec.get("files"), dict)
                if use_archive:
                    archive_rel_or_url = spec["archive"]
                    if not archive_rel_or_url.strip():
                        raise ValueError(f"{index_url}: {name} {version} archive URL must not be empty")
                    archive_url = urljoin(index_url, archive_rel_or_url)
                    expected_sha = spec.get("archive_sha256")
                    label = f"{index_url}: {name} {version}"
                    digest, zip_bytes = obtain_archive_bytes(archive_url, expected_sha, archive_cache_root, offline=offline)
                    extract_archive(zip_bytes, staging_root / (".extract-" + name + "-" + version), staged, label)
                    pending_archive_commits.append((archive_cache_root, archive_url, digest, zip_bytes))
                else:
                    for rel, content in spec["files"].items():
                        rel_path = Path(rel)
                        if rel_path.is_absolute() or any(part == ".." for part in rel_path.parts):
                            raise ValueError(f"{index_url}: unsafe file path {rel!r}")
                        if not isinstance(content, str):
                            raise ValueError(f"{index_url}: file content must be text")
                        target = staged / rel_path
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(content, encoding="utf-8")
                manifest = staged / "lumono.toml"
                if not manifest.is_file():
                    raise ValueError(f"{index_url}: {name} {version} is missing lumono.toml")
                actual_name, actual_version = package_identity(staged)
                if actual_name != name or actual_version != version:
                    raise ValueError(f"{index_url}: {name} {version} manifest identity mismatch")
                staged_names.add(name)
        root.mkdir(parents=True, exist_ok=True)
        for name in list(packages):
            for version, spec in packages[name].items():
                dest = root / name / version
                use_archive = not isinstance(spec.get("files"), dict)
                matches = staged_tree_matches(dest, staging_root / name / version) if use_archive else materialized_files_match(dest, spec["files"])
                if not matches:
                    if dest.exists():
                        shutil.rmtree(dest)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(staging_root / name / version), str(dest))
        for entry in list(root.iterdir()):
            if not entry.is_dir() or entry.name not in staged_names:
                if entry.is_dir():
                    shutil.rmtree(entry)
                continue
            keep_versions = set(packages[entry.name])
            for vdir in list(entry.iterdir()):
                if vdir.is_dir() and vdir.name not in keep_versions:
                    shutil.rmtree(vdir)
            if not any(p.is_dir() for p in entry.iterdir()):
                entry.rmdir()
        # Commit verified downloads only after the entire index staged and materialized without error.
        for commit_args in pending_archive_commits:
            commit_archive_cache(*commit_args)
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root)
    return root


def remote_package_pin(spec):
    payload = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(b"LUMONO_REMOTE_PKG1\0" + payload).hexdigest()


def materialize_remote_registries(urls, destination, offline=False, meta=None):
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    index_cache_dir = destination / "indexes"
    roots = []
    for base in urls:
        url_hash = hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]
        root = destination / url_hash
        index_url = urljoin(base.rstrip("/") + "/", "registry.json")
        index_cache = index_cache_dir / (url_hash + ".json")
        if offline:
            if not index_cache.is_file():
                raise ValueError(f"offline mode: no cached registry index for {base} (expected {index_cache})")
            raw_text = index_cache.read_text(encoding="utf-8")
            data = json.loads(raw_text)
            root = materialize_remote_index(root, index_url, data, destination, offline=True)
        else:
            with urlopen(index_url, timeout=30) as response:
                raw_text = response.read().decode("utf-8")
            data = json.loads(raw_text)
            root = materialize_remote_index(root, index_url, data, destination, offline=False)
            index_cache_dir.mkdir(parents=True, exist_ok=True)
            tmp_cache = index_cache.with_suffix(".json.tmp")
            tmp_cache.write_text(raw_text, encoding="utf-8")
            os.replace(tmp_cache, index_cache)
        if meta is not None:
            pkg_pins = {}
            for pkg_name, versions in data.get("packages", {}).items():
                pkg_pins[pkg_name] = {
                    ver: remote_package_pin(spec) for ver, spec in versions.items()
                }
            meta[str(root.resolve())] = {"url": base, "packages": pkg_pins}
        roots.append(root)
    return roots


def apply_remote_lock_pins(root, packages, meta):
    if not meta:
        return packages
    resolved_roots = [(Path(k).resolve(), v) for k, v in meta.items()]
    for pkg in packages:
        if pkg.get("source") != "registry":
            continue
        raw_p = Path(pkg["path"])
        p_root = raw_p.resolve() if raw_p.is_absolute() else (root / raw_p).resolve()
        for m_root, info in resolved_roots:
            if p_root == m_root or m_root in p_root.parents:
                pin = info["packages"].get(pkg["name"], {}).get(pkg["version"])
                if pin is not None:
                    pkg["registry_url"] = info["url"]
                    pkg["remote_pin"] = pin
                break
    return packages

def rewrite_registry_cache(root, packages, cache_root, copy_files):
    cache_root = Path(cache_root).resolve()
    for pkg in packages:
        if pkg.get("source") != "registry":
            continue
        src = Path(pkg["path"])
        if not src.is_absolute():
            src = (root / src).resolve()
        dest = cache_root / pkg["name"] / pkg["version"] / pkg["checksum"]
        pkg["source_path"] = str(src)
        if copy_files and not dest.is_dir():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dest)
        pkg["path"] = str(dest)
    return cache_root


def resolve_project(root, registry_roots=None):
    roots = normalize_registry_roots(registry_roots)
    packages = []
    visited = set()
    stack = []
    by_name = {}

    def visit(pkg_root, expected_name=None, constraint=""):
        key = str(pkg_root)
        if any(item[0] == key for item in stack):
            chain = " -> ".join([pkg_root.name] + [item[1] for item in reversed(stack)])
            raise ValueError(f"dependency cycle: {chain}")
        pkg = read_package(pkg_root, roots)
        if constraint and not version_matches(pkg["version"], constraint):
            raise ValueError(
                f"dependency {expected_name or pkg['name']} version {pkg['version']} "
                f"does not satisfy {constraint}"
            )
        if key in visited:
            return
        if expected_name is not None:
            # The local path is authoritative; a name mismatch is useful feedback.
            pass
        if pkg["name"] in by_name and by_name[pkg["name"]] != key:
            raise ValueError(f"duplicate package name: {pkg['name']}")
        by_name[pkg["name"]] = key
        stack.append((key, pkg["name"]))
        for dep_name, dep_root, dep_constraint in pkg["dependencies"]:
            visit(dep_root, dep_name, dep_constraint)
        stack.pop()
        visited.add(key)
        if pkg_root == root:
            rel = "."
            source = "local"
        elif any(registry_root in pkg_root.parents or pkg_root == registry_root for registry_root in roots):
            rel = pkg_root.resolve().as_posix()
            source = "registry"
        else:
            rel = pkg_root.relative_to(root).as_posix()
            source = "local"
        packages.append({
            "name": pkg["name"],
            "version": pkg["version"],
            "path": rel,
            "source": source,
            "dependencies": [dep_name for dep_name, _, _ in pkg["dependencies"]],
            **({"checksum": package_checksum(pkg_root)} if pkg_root != root else {}),
        })

    visit(root)
    root_pkg = read_package(root, roots)
    if not packages:
        raise ValueError("manifest contains no packages")
    packages.sort(key=lambda p: (p["name"], p["path"]))
    return root_pkg, packages


def write_lock(root, root_pkg, packages):
    lock_path = root / "lumono.lock"
    lock_path.write_text(render_lock(root_pkg, packages), encoding="utf-8")
    return lock_path


def render_lock(root_pkg, packages):
    lock = {
        "lock_version": 1,
        "root_package": root_pkg["name"],
        "packages": packages,
    }
    return json.dumps(lock, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def source_fingerprint(root, root_pkg, packages, target, output_path, compiler=None, runtime=None, options=None):
    digest = hashlib.sha256()
    files = []
    for pkg in packages:
        source_path = pkg.get("source_path", pkg["path"])
        pkg_root = root if source_path == "." else (root / source_path).resolve()
        manifest = pkg_root / "lumono.toml"
        if manifest.is_file():
            files.append(manifest)
        files.extend(sorted(pkg_root.rglob("*.lum")))
    seen = set()
    for path in sorted(files, key=lambda p: str(p)):
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        digest.update(key.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    digest.update(str(target).encode("utf-8"))
    digest.update(b"\0")
    digest.update(str(output_path).encode("utf-8"))
    digest.update(b"\0")
    if compiler is not None:
        digest.update(b"compiler\0")
        digest.update(Path(compiler).read_bytes())
        digest.update(b"\0")
    if runtime is not None:
        digest.update(b"runtime\0")
        digest.update(Path(runtime).read_bytes())
        digest.update(b"\0")
    if options is not None:
        digest.update(b"options\0")
        digest.update(str(options).encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def package_checksum(pkg_root):
    digest = hashlib.sha256()
    files = []
    manifest = pkg_root / "lumono.toml"
    if manifest.is_file():
        files.append(manifest)
    files.extend(sorted(pkg_root.rglob("*.lum")))
    seen = set()
    for path in sorted(files, key=lambda p: str(p)):
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        digest.update(key.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


MC_CACHE_NAME_RE = re.compile(r"^mc_[0-9a-f]{64}\.lumcache$")
MC_CACHE_BODY_MAGIC = b"L6:S15:LUMONO_MODCACHE"


def resolve_module_cache_dir(raw):
    if raw is None or not str(raw).strip():
        raise ValueError("--module-cache directory must not be empty")
    path = Path(raw).resolve()
    if path == Path(path.anchor):
        raise ValueError(f"refusing filesystem root as module cache directory: {path}")
    return path


def mc_entry_is_safe(entry, cache_root):
    try:
        if entry.is_symlink():
            return False
        return entry.is_file() and entry.parent == cache_root and entry.resolve().parent == cache_root
    except OSError:
        return False


def mc_entry_is_valid(entry):
    try:
        data = entry.read_bytes()
    except OSError:
        return False
    if len(data) < 66 or data[64:65] != b"\n":
        return False
    body = data[65:]
    return data[:64] == hashlib.sha256(body).hexdigest().encode("ascii") and body.startswith(MC_CACHE_BODY_MAGIC)


def module_cache_stat(raw_dir):
    cache_root = resolve_module_cache_dir(raw_dir)
    report = {
        "dir": str(cache_root),
        "namespace": "mc_<64-hex>.lumcache",
        "exists": cache_root.exists(),
        "entries": 0,
        "bytes": 0,
        "valid_entries": 0,
        "corrupt_entries": 0,
        "skipped": 0,
    }
    if not cache_root.exists():
        return report
    if not cache_root.is_dir():
        raise ValueError(f"module cache path is not a directory: {cache_root}")
    for entry in sorted(cache_root.iterdir(), key=lambda p: p.name):
        if not MC_CACHE_NAME_RE.fullmatch(entry.name):
            report["skipped"] += 1
            continue
        if not mc_entry_is_safe(entry, cache_root):
            report["skipped"] += 1
            continue
        try:
            report["bytes"] += entry.stat().st_size
        except OSError:
            pass
        report["entries"] += 1
        if mc_entry_is_valid(entry):
            report["valid_entries"] += 1
        else:
            report["corrupt_entries"] += 1
    return report


def module_cache_clear(raw_dir):
    cache_root = resolve_module_cache_dir(raw_dir)
    report = {
        "dir": str(cache_root),
        "namespace": "mc_<64-hex>.lumcache",
        "exists": cache_root.exists(),
        "removed": 0,
        "bytes_freed": 0,
        "failed": 0,
        "skipped": 0,
        "errors": [],
    }
    if not cache_root.exists():
        return report
    if not cache_root.is_dir():
        raise ValueError(f"module cache path is not a directory: {cache_root}")
    for entry in sorted(cache_root.iterdir(), key=lambda p: p.name):
        if not MC_CACHE_NAME_RE.fullmatch(entry.name):
            report["skipped"] += 1
            continue
        if not mc_entry_is_safe(entry, cache_root):
            report["skipped"] += 1
            continue
        try:
            size = entry.stat().st_size
            entry.unlink()
            report["removed"] += 1
            report["bytes_freed"] += size
        except OSError as exc:
            report["failed"] += 1
            report["errors"].append({"file": entry.name, "error": str(exc)})
    return report


def package_compiler_args(root, packages):
    result = []
    for pkg in packages:
        pkg_root = root if pkg["path"] == "." else (root / pkg["path"]).resolve()
        result.extend(["--package", f"{pkg['name']}={pkg_root}"])
    return result


def canonical_interface_material(export_sigs):
    norm = []
    for rec in export_sigs:
        if not isinstance(rec, list) or len(rec) != 5 or not isinstance(rec[0], str) or not isinstance(rec[1], str):
            raise ValueError("probe export_sigs record has unexpected shape")
        name, kind, list1, list2, extra = rec
        if not isinstance(extra, str) or not isinstance(list1, list) or not isinstance(list2, list):
            raise ValueError("probe export_sigs record has unexpected field types")
        if kind == "class":
            m_list = sorted(list1, key=lambda m: m[0])
            f_list = sorted(list2, key=lambda f: f[0])
            norm.append([name, kind, m_list, f_list, extra])
        else:
            norm.append([name, kind, list1, list2, extra])
    norm.sort(key=lambda r: r[0])
    return json.dumps(norm, ensure_ascii=False, separators=(",", ":"))


def canonical_interface_sha256(export_sigs):
    return hashlib.sha256(canonical_interface_material(export_sigs).encode("utf-8")).hexdigest()


def module_fingerprint_report(root, root_pkg, packages, target, target_options, compiler, runtime, state_path):
    pkg_args = package_compiler_args(root, packages)
    cmd = [str(compiler), str(root_pkg["entry"]), "--module-cache-probe"] + pkg_args
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        lines = [ln for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
        detail = lines[-1] if lines else f"exit code {proc.returncode}"
        raise ValueError(f"module cache probe failed: {detail}")
    probe = None
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                candidate = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(candidate, dict) and candidate.get("format") == 1 and "modules" in candidate:
                probe = candidate
                break
    if probe is None:
        raise ValueError("module cache probe produced no valid format=1 JSON report")

    compiler_hash = hashlib.sha256(Path(compiler).read_bytes()).hexdigest()
    runtime_hash = hashlib.sha256(Path(runtime).read_bytes()).hexdigest()
    options_text = json.dumps(target_options, ensure_ascii=False, sort_keys=True)
    modules_by_id = {}
    modules = []
    for m in probe["modules"]:
        src_hash = m["source_sha256"]
        mat = f"LUMONO_MODFP1|{src_hash}|{compiler_hash}|{target}|{options_text}"
        fp = hashlib.sha256(mat.encode("utf-8")).hexdigest()
        interface_sha = canonical_interface_sha256(m["export_sigs"])
        rec = {
            "path": m["path"],
            "is_entry": bool(m["is_entry"]),
            "source_bytes": m["source_bytes"],
            "source_sha256": src_hash,
            "ast_sha256": m["ast_sha256"],
            "interface_sha256": interface_sha,
            "export_sigs": m["export_sigs"],
            "fingerprint": fp,
            "exports": m["exports"],
            "dependencies": [],
        }
        modules_by_id[m["id"]] = rec
        modules.append(rec)
    edges = []
    for ed in probe["edges"]:
        src_path = modules_by_id[ed["from"]]["path"]
        dst_path = modules_by_id[ed["to"]]["path"]
        modules_by_id[ed["from"]]["dependencies"].append(dst_path)
        edges.append({"from": src_path, "to": dst_path, "kind": ed["kind"], "spec": ed["spec"]})
    by_path = {r["path"]: r for r in modules}
    for rec in modules:
        rec["dependencies"] = sorted(set(rec["dependencies"]))
    for rec in modules:
        ctx = {
            "self": rec["interface_sha256"],
            "deps": [by_path[d]["interface_sha256"] for d in rec["dependencies"]],
        }
        rec["interface_context_sha256"] = hashlib.sha256(
            json.dumps(ctx, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    graph_material = {
        "format": 1,
        "entry": probe["entry"],
        "target": target,
        "options": target_options,
        "compiler_sha256": compiler_hash,
        "runtime_sha256": runtime_hash,
        "package_map": [item.split("=", 1) for item in pkg_args[1::2]],
        "order": [modules_by_id[mid]["path"] for mid in probe["order"]],
        "modules": [{"path": m["path"], "source_sha256": m["source_sha256"], "fingerprint": m["fingerprint"]} for m in sorted(modules, key=lambda r: r["path"])],
        "edges": edges,
    }
    graph_fp = hashlib.sha256(json.dumps(graph_material, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()

    prev_modules = {}
    prev_interfaces = {}
    state_exists = state_path.is_file()
    if state_exists:
        try:
            prev = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(prev.get("modules"), dict):
                prev_modules = prev["modules"]
            if isinstance(prev.get("interfaces"), dict):
                prev_interfaces = prev["interfaces"]
        except (OSError, ValueError):
            prev_modules = {}
            prev_interfaces = {}
    cur_fps = {m["path"]: m["fingerprint"] for m in modules}
    added = sorted(p for p in cur_fps if p not in prev_modules)
    removed = sorted(p for p in prev_modules if p not in cur_fps)
    changed = sorted(p for p in cur_fps if p in prev_modules and prev_modules[p] != cur_fps[p])
    unchanged = sorted(p for p in cur_fps if p in prev_modules and prev_modules[p] == cur_fps[p])
    cur_ifs = {m["path"]: m["interface_sha256"] for m in modules}
    if_added = sorted(p for p in cur_ifs if p not in prev_interfaces)
    if_removed = sorted(p for p in prev_interfaces if p not in cur_ifs)
    if_changed = sorted(p for p in cur_ifs if p in prev_interfaces and prev_interfaces[p] != cur_ifs[p])
    if_unchanged = sorted(p for p in cur_ifs if p in prev_interfaces and prev_interfaces[p] == cur_ifs[p])
    if_affected_set = set(if_added) | set(if_changed)
    grew = True
    while grew:
        grew = False
        for rec in modules:
            path = rec["path"]
            if path not in if_affected_set and any(d in if_affected_set for d in rec["dependencies"]):
                if_affected_set.add(path)
                grew = True
    if_affected = sorted(if_affected_set)
    return {
        "mode": "dry-run",
        "graph_fingerprint": graph_fp,
        "module_count": len(modules),
        "modules": modules,
        "edges": edges,
        "interface_affected": if_affected,
        "state": {
            "path": str(state_path),
            "exists": state_exists,
            "added": added,
            "removed": removed,
            "changed": changed,
            "unchanged": unchanged,
            "interface": {
                "added": if_added,
                "removed": if_removed,
                "changed": if_changed,
                "unchanged": if_unchanged,
            },
        },
    }


def save_module_fingerprint_state(report, state_path):
    payload = {
        "format": 1,
        "graph_fingerprint": report["graph_fingerprint"],
        "modules": {m["path"]: m["fingerprint"] for m in report["modules"]},
        "interfaces": {m["path"]: m["interface_sha256"] for m in report["modules"]},
    }
    tmp_path = state_path.with_name(state_path.name + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp_path, state_path)


def affected_module_paths(report):
    """Modules whose sources changed since saved state plus their transitive dependents."""
    state = report["state"]
    affected = set(state["added"]) | set(state["changed"])
    deps = {m["path"]: m["dependencies"] for m in report["modules"]}
    grew = True
    while grew:
        grew = False
        for path, path_deps in deps.items():
            if path not in affected and any(dep in affected for dep in path_deps):
                affected.add(path)
                grew = True
    return sorted(affected)


def target_command(target, build, args):
    mode = args.mode or build.get("mode", "exe")
    if target == "windows-x64":
        return []
    if target == "windows-x86":
        return []
    if target.startswith("linux-"):
        return ["--shared"] if mode == "shared" else ["--exe"]
    if target.startswith("android-"):
        if mode != "shared":
            raise ValueError("android targets require mode = \"shared\"")
        jni = args.jni or build.get("jni")
        if not jni:
            raise ValueError("android shared builds require --jni or [build].jni")
        return ["--shared", "--jni", str(jni)]
    raise ValueError(f"unsupported target: {target}")


def typecheck_options(args, build):
    mode = args.typecheck if args.typecheck is not None else build.get("typecheck")
    if mode is None:
        return []
    if mode == "error":
        return ["--typecheck=error"]
    if mode == "warn":
        return ["--typecheck"]
    raise ValueError(f"[build].typecheck must be 'warn' or 'error', got {mode!r}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build a Lumono project from lumono.toml")
    parser.add_argument("--manifest", default="lumono.toml")
    parser.add_argument("--target")
    parser.add_argument("--output")
    parser.add_argument("--mode", choices=("exe", "shared"))
    parser.add_argument("--jni")
    parser.add_argument("--compiler")
    parser.add_argument("--runtime")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--lock-only", action="store_true")
    parser.add_argument("--locked", action="store_true", help="verify lumono.lock matches the manifests without rewriting it")
    parser.add_argument("--explain", action="store_true", help="show resolved packages, lock state, fingerprint, and cache state without building")
    parser.add_argument("--json", action="store_true", help="with --explain, --check, or --module-fingerprints, print the report as JSON")
    parser.add_argument("--module-fingerprints", action="store_true", help="dry-run per-module and import-graph fingerprints via lumoc --module-cache-probe; never builds or rewrites lock/build caches")
    parser.add_argument("--save-module-state", action="store_true", help="with --module-fingerprints, persist current per-module fingerprints to .lumono-module-cache.json for future delta reports")
    parser.add_argument("--incremental", action="store_true", help="opt-in per-module incremental build entry: report affected modules, reuse a per-project or --module-cache raw-AST cache, and persist per-module fingerprints after a successful build")
    parser.add_argument("--no-cache", action="store_true", help="ignore/refresh the incremental build cache")
    parser.add_argument("--registry", action="append", help="local directory registry for version-only dependencies; repeat to search multiple registries")
    parser.add_argument("--registry-cache", help="copy resolved registry packages into this cache directory and build from the cached copies")
    parser.add_argument("--offline", action="store_true", help="do not fetch remote registry indexes; reuse cached registry.json and materialized packages")
    parser.add_argument("--typecheck", nargs="?", const="warn", choices=("warn", "error"), help="enable lumoc typechecking (default warn; error fails on type diagnostics)")
    parser.add_argument("--module-cache", metavar="DIR", help="pass a cross-process lumoc raw-AST module cache directory to the compiler (frontend parse reuse only)")
    parser.add_argument("--module-interface-cache", metavar="DIR", help="pass an opt-in lumoc export interface header cache directory (skips export signature derivation on sidecar hits)")
    mc_maint = parser.add_mutually_exclusive_group()
    mc_maint.add_argument("--module-cache-stat", action="store_true", help="with --module-cache DIR, print read-only JSON cache entry/byte/validity stats and exit (no manifest required)")
    mc_maint.add_argument("--module-cache-clear", action="store_true", help="with --module-cache DIR, delete only mc_<64-hex>.lumcache files directly inside DIR and print a JSON report")
    args = parser.parse_args(argv)

    if args.module_cache_stat or args.module_cache_clear:
        if args.module_cache is None:
            return fail("--module-cache-stat/--module-cache-clear require --module-cache DIR")
        try:
            if args.module_cache_stat:
                report = module_cache_stat(args.module_cache)
            else:
                report = module_cache_clear(args.module_cache)
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 1 if report.get("failed", 0) else 0
        except Exception as exc:
            return fail(str(exc))

    manifest = Path(args.manifest)
    if manifest.is_dir():
        manifest = manifest / "lumono.toml"
    manifest = manifest.resolve()
    try:
        root = manifest.parent
        env_registry = os.environ.get("LUMONO_REGISTRY", "")
        raw_registry_entries = (args.registry or []) + manifest_registry_roots(root) + [part for part in env_registry.split(os.pathsep) if part]
        registry_roots = []
        remote_registry_urls = []
        for entry in raw_registry_entries:
            if is_registry_url(entry):
                remote_registry_urls.append(entry)
            else:
                path = Path(entry)
                if not path.is_absolute():
                    path = root / path
                registry_roots.append(path.resolve())
        remote_meta = {}
        if remote_registry_urls:
            remote_cache = (Path(args.registry_cache).resolve() / "remote") if args.registry_cache else (root / ".lumono-registry-cache" / "remote")
            registry_roots.extend(materialize_remote_registries(remote_registry_urls, remote_cache, args.offline, meta=remote_meta))
        root_pkg, packages = resolve_project(root, registry_roots)
        apply_remote_lock_pins(root, packages, remote_meta)
        if args.registry_cache:
            copy_files = not (args.check or args.explain or args.lock_only or args.module_fingerprints)
            rewrite_registry_cache(root, packages, args.registry_cache, copy_files)
        build = root_pkg["build"]
        resolved_typecheck = typecheck_options(args, build)
        target = args.target or build.get("target", "windows-x64")
        output = args.output or build.get("output")
        if not output:
            output = f"build/{root_pkg['name']}.exe" if target.startswith("windows") else f"build/{root_pkg['name']}.out"
        output_path = Path(output)
        if not output_path.is_absolute():
            output_path = (root / output_path).resolve()
        lock_path = root / "lumono.lock"
        lock_text = render_lock(root_pkg, packages)
        if args.locked:
            if not lock_path.is_file():
                raise ValueError(f"lockfile not found: {lock_path}")
            if lock_path.read_text(encoding="utf-8") != lock_text:
                raise ValueError("lockfile is stale; run without --locked to refresh it")
            if not args.explain:
                print(f"lock ok: {lock_path}")
        if args.save_module_state and not args.module_fingerprints:
            raise ValueError("--save-module-state requires --module-fingerprints")
        if args.incremental and (args.check or args.lock_only or args.explain or args.module_fingerprints):
            raise ValueError("--incremental is a build mode and cannot be combined with --check, --lock-only, --explain, or --module-fingerprints")
        if args.module_fingerprints:
            if args.check or args.lock_only or args.explain:
                raise ValueError("--module-fingerprints is a standalone dry-run report and cannot be combined with --check, --lock-only, or --explain")
            compiler = Path(args.compiler).resolve() if args.compiler else SCRIPT_DIR / "lumoc.exe"
            if not compiler.is_file():
                raise ValueError(f"compiler not found: {compiler}")
            runtime = Path(args.runtime).resolve() if args.runtime else SCRIPT_DIR / "runtime.lum"
            if not runtime.is_file():
                raise ValueError(f"runtime not found: {runtime}")
            target_options = target_command(target, build, args)
            target_options.extend(resolved_typecheck)
            mf_state_path = root / ".lumono-module-cache.json"
            mf_report = module_fingerprint_report(root, root_pkg, packages, target, target_options, compiler, runtime, mf_state_path)
            if args.save_module_state:
                save_module_fingerprint_state(mf_report, mf_state_path)
            if args.json:
                print(json.dumps(mf_report, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(f"module-fingerprints: {root_pkg['name']} {root_pkg['version']} (dry-run, modules={mf_report['module_count']})")
                print(f"graph_fingerprint: {mf_report['graph_fingerprint']}")
                for m in sorted(mf_report["modules"], key=lambda r: r["path"]):
                    print(f"module: {m['path']} fingerprint={m['fingerprint']} source_sha256={m['source_sha256']} interface={m['interface_sha256']}")
                st = mf_report["state"]
                print(f"module delta: +{len(st['added'])} -{len(st['removed'])} ~{len(st['changed'])} ={len(st['unchanged'])} (state exists={st['exists']})")
                ist = st["interface"]
                print(f"module interface delta: +{len(ist['added'])} -{len(ist['removed'])} ~{len(ist['changed'])} ={len(ist['unchanged'])} interface_affected={len(mf_report['interface_affected'])}")
            return 0
        if args.check:
            if args.json:
                if not lock_path.is_file():
                    check_lock_state = "missing"
                elif lock_path.read_text(encoding="utf-8") != lock_text:
                    check_lock_state = "stale"
                else:
                    check_lock_state = "current"
                check_options = target_command(target, build, args)
                check_options.extend(resolved_typecheck)
                print(json.dumps({
                    "root": {"name": root_pkg["name"], "version": root_pkg["version"]},
                    "target": target,
                    "dest": str(output_path),
                    "lock": {"path": str(lock_path), "state": check_lock_state},
                    "typecheck": resolved_typecheck,
                    "options": check_options,
                    "packages": [pkg["name"] for pkg in packages],
                    "package_details": [
                        {
                            "name": pkg["name"],
                            "version": pkg["version"],
                            "source": pkg["source"],
                            "path": pkg["path"],
                            "checksum": pkg.get("checksum", ""),
                            "entry": str(pkg.get("entry", "")),
                            "dependencies": pkg.get("dependencies", []),
                        }
                        for pkg in packages
                    ],
                    "registries": [str(path) for path in normalize_registry_roots(registry_roots)],
                    "remote_registries": remote_registry_urls,
                    "offline": bool(args.offline),
                }, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(f"project ok: {root_pkg['name']} {root_pkg['version']} target={target} packages={len(packages)}")
            return 0
        if args.explain:
            compiler = Path(args.compiler).resolve() if args.compiler else SCRIPT_DIR / "lumoc.exe"
            if not compiler.is_file():
                raise ValueError(f"compiler not found: {compiler}")
            runtime = Path(args.runtime).resolve() if args.runtime else SCRIPT_DIR / "runtime.lum"
            if not runtime.is_file():
                raise ValueError(f"runtime not found: {runtime}")
            target_options = target_command(target, build, args)
            target_options.extend(resolved_typecheck)
            fingerprint = source_fingerprint(
                root, root_pkg, packages, target, output_path,
                compiler, runtime, target_options,
            )
            if not lock_path.is_file():
                lock_state = "missing"
            elif lock_path.read_text(encoding="utf-8") != lock_text:
                lock_state = "stale"
            else:
                lock_state = "current"
            cache_path = root / ".lumono-cache.json"
            if args.no_cache:
                cache_state = "disabled"
            elif cache_path.is_file() and output_path.is_file():
                try:
                    cached = json.loads(cache_path.read_text(encoding="utf-8"))
                    cache_state = "hit" if cached.get("fingerprint") == fingerprint else "miss"
                except Exception:
                    cache_state = "miss"
            else:
                cache_state = "miss"
            resolved_registries = normalize_registry_roots(registry_roots)
            if args.json:
                print(json.dumps({
                    "root": {"name": root_pkg["name"], "version": root_pkg["version"]},
                    "target": target,
                    "output": str(output_path),
                    "lock": {"path": str(lock_path), "state": lock_state},
                    "packages": packages,
                    "fingerprint": fingerprint,
                    "cache": {"path": str(cache_path), "state": cache_state},
                    "compiler": str(compiler),
                    "runtime": str(runtime),
                    "options": target_options,
                    "registries": [str(path) for path in resolved_registries],
                    "remote_registries": remote_registry_urls,
                    "offline": bool(args.offline),
                }, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(f"explain: {root_pkg['name']} {root_pkg['version']}")
                print(f"target: {target}")
                print(f"output: {output_path}")
                print(f"lock: {lock_path} ({lock_state})")
                for registry in resolved_registries:
                    print(f"registry: {registry}")
                for remote in remote_registry_urls:
                    print(f"remote_registry: {remote}")
                for pkg in packages:
                    deps = ",".join(pkg["dependencies"]) if pkg["dependencies"] else "-"
                    print(f"package: {pkg['name']} {pkg['version']} source={pkg['source']} path={pkg['path']} deps={deps}")
                print(f"fingerprint: {fingerprint}")
                print(f"cache: {cache_state}")
            return 0
        lock_path.write_text(lock_text, encoding="utf-8")
        print(f"locked: {lock_path}")
        if args.lock_only:
            return 0
        compiler = Path(args.compiler).resolve() if args.compiler else SCRIPT_DIR / "lumoc.exe"
        if not compiler.is_file():
            raise ValueError(f"compiler not found: {compiler}")
        runtime = Path(args.runtime).resolve() if args.runtime else SCRIPT_DIR / "runtime.lum"
        if not runtime.is_file():
            raise ValueError(f"runtime not found: {runtime}")
        target_options = target_command(target, build, args)
        target_options.extend(resolved_typecheck)
        cmd = [str(compiler), str(root_pkg["entry"]), "-o", str(output_path), "--target", target]
        cmd.extend(package_compiler_args(root, packages))
        cmd.extend(target_options)
        if target == "windows-x64":
            cmd.extend(["--runtime", str(runtime)])
        mc_dir = None
        if args.module_cache is not None:
            if not args.module_cache.strip():
                raise ValueError("--module-cache directory must not be empty")
            mc_dir = Path(args.module_cache)
            if not mc_dir.is_absolute():
                mc_dir = (root / mc_dir).resolve()
            mc_dir.mkdir(parents=True, exist_ok=True)
        elif args.incremental:
            mc_dir = (root / ".lumono-modcache").resolve()
            mc_dir.mkdir(parents=True, exist_ok=True)
        if mc_dir is not None:
            compiler_hash = hashlib.sha256(compiler.read_bytes()).hexdigest()
            cmd.extend(["--module-cache", str(mc_dir), "--module-cache-key", compiler_hash])
        if args.module_interface_cache is not None:
            if not args.module_interface_cache.strip():
                raise ValueError("--module-interface-cache directory must not be empty")
            if_dir = Path(args.module_interface_cache)
            if not if_dir.is_absolute():
                if_dir = (root / if_dir).resolve()
            if if_dir == Path(if_dir.anchor):
                raise ValueError(f"refusing filesystem root as module interface cache directory: {if_dir}")
            if_dir.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--module-interface-cache", str(if_dir)])
            if mc_dir is None:
                compiler_hash = hashlib.sha256(compiler.read_bytes()).hexdigest()
                cmd.extend(["--module-cache-key", compiler_hash])
        inc_report = None
        if args.incremental:
            mf_state_path = root / ".lumono-module-cache.json"
            inc_report = module_fingerprint_report(root, root_pkg, packages, target, target_options, compiler, runtime, mf_state_path)
            affected = affected_module_paths(inc_report)
            st = inc_report["state"]
            if args.json:
                print(json.dumps({
                    "mode": "incremental",
                    "module_count": inc_report["module_count"],
                    "graph_fingerprint": inc_report["graph_fingerprint"],
                    "module_cache": str(mc_dir),
                    "state": st,
                    "affected": affected,
                }, ensure_ascii=False, sort_keys=True))
            else:
                print(f"incremental: modules={inc_report['module_count']} graph={inc_report['graph_fingerprint']}")
                print(f"incremental: delta +{len(st['added'])} -{len(st['removed'])} ~{len(st['changed'])} ={len(st['unchanged'])}")
                print(f"incremental: affected={len(affected)}")
                for p in affected:
                    print(f"incremental: affected_module {p}")
        cache_path = root / ".lumono-cache.json"
        fingerprint = source_fingerprint(
            root, root_pkg, packages, target, output_path,
            compiler, runtime, target_options,
        )
        if not args.no_cache and cache_path.is_file() and output_path.is_file():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if cached.get("fingerprint") == fingerprint:
                    if inc_report is not None:
                        save_module_fingerprint_state(inc_report, root / ".lumono-module-cache.json")
                    print(f"up to date: {output_path}")
                    return 0
            except Exception:
                pass
        output_path.parent.mkdir(parents=True, exist_ok=True)
        print("build:", " ".join(cmd))
        result = subprocess.run(cmd, cwd=str(root))
        if result.returncode != 0:
            return result.returncode
        cache_path.write_text(json.dumps({
            "cache_version": 1,
            "fingerprint": fingerprint,
            "target": target,
            "output": str(output_path),
            "entry": str(root_pkg["entry"]),
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if inc_report is not None:
            save_module_fingerprint_state(inc_report, root / ".lumono-module-cache.json")
        print(f"built: {output_path}")
        return 0
    except Exception as exc:
        return fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
