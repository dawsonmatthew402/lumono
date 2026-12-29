#!/usr/bin/env python3
"""Build a minimal Android APK from a Lumono source file.

Pipeline:
  lumoc.exe --target android-arm64/android-x64 --shared --jni ...
  -> generated Java NativeLib + Activity
  -> javac -> d8 -> aapt2 link -> add native libs -> zipalign -> apksigner
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def find_latest(paths: list[Path]) -> Path:
    def key(p: Path):
        return tuple(int(x) for x in p.name.split("-")[-1].split(".") if x.isdigit())

    candidates = [p for p in paths if p.exists()]
    if not candidates:
        raise SystemExit("error: no matching SDK component found")
    return max(candidates, key=key)


def resolve_tools(args) -> dict[str, Path]:
    android_raw = (
        args.android_home
        or os.environ.get("ANDROID_HOME")
        or os.environ.get("ANDROID_SDK_ROOT")
    )
    if not android_raw:
        raise SystemExit(
            "error: Android SDK not found; set ANDROID_HOME/ANDROID_SDK_ROOT or pass --android-home"
        )
    android_home = Path(android_raw)

    java_raw = args.java_home or os.environ.get("JAVA_HOME")
    if java_raw:
        java_home = Path(java_raw)
    else:
        javac_on_path = shutil.which("javac")
        if javac_on_path:
            java_home = Path(javac_on_path).resolve().parent.parent
        else:
            raise SystemExit(
                "error: JDK not found; set JAVA_HOME, add javac to PATH, or pass --java-home"
            )
    build_tools = (
        Path(args.build_tools)
        if args.build_tools
        else find_latest(list((android_home / "build-tools").glob("*")))
    )
    android_jar = (
        Path(args.android_jar)
        if args.android_jar
        else find_latest(list((android_home / "platforms").glob("android-*")))
        / "android.jar"
    )
    tools = {
        "android_home": android_home,
        "java_home": java_home,
        "android_jar": android_jar,
        "d8": build_tools / ("d8.bat" if os.name == "nt" else "d8"),
        "aapt2": build_tools / ("aapt2.exe" if os.name == "nt" else "aapt2"),
        "zipalign": build_tools / ("zipalign.exe" if os.name == "nt" else "zipalign"),
        "apksigner": build_tools
        / ("apksigner.bat" if os.name == "nt" else "apksigner"),
        "javac": java_home / "bin" / ("javac.exe" if os.name == "nt" else "javac"),
        "keytool": java_home / "bin" / ("keytool.exe" if os.name == "nt" else "keytool"),
    }
    for name, path in tools.items():
        if name in {"android_home", "java_home"}:
            continue
        if not path.exists():
            raise SystemExit(f"error: missing Android tool {name}: {path}")
    return tools


def run(cmd: list[str], env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
    print("+ " + " ".join(str(x) for x in cmd))
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env)
    if proc.returncode != 0:
        raise SystemExit(f"error: tool failed with exit code {proc.returncode}")


def tool_cmd(tool: Path, args: list[str]) -> list[str]:
    if tool.suffix.lower() in {".bat", ".cmd"}:
        return ["cmd", "/c", str(tool)] + args
    return [str(tool)] + args


def build_env(tools: dict[str, Path]) -> dict[str, str]:
    env = os.environ.copy()
    env["JAVA_HOME"] = str(tools["java_home"])
    env["ANDROID_HOME"] = str(tools["android_home"])
    env["ANDROID_SDK_ROOT"] = str(tools["android_home"])
    bin_dir = str(tools["java_home"] / "bin")
    env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    return env


def make_debug_keystore(tools: dict[str, Path], env: dict[str, str]) -> Path:
    keystore = Path.home() / ".android" / "debug.keystore"
    if keystore.exists():
        return keystore
    keystore.parent.mkdir(parents=True, exist_ok=True)
    run(
        tool_cmd(
            tools["keytool"],
            [
                "-genkeypair",
                "-keystore",
                str(keystore),
                "-storepass",
                "android",
                "-alias",
                "androiddebugkey",
                "-keypass",
                "android",
                "-keyalg",
                "RSA",
                "-keysize",
                "2048",
                "-validity",
                "10000",
                "-dname",
                "CN=Android Debug,O=Android,C=US",
            ],
        ),
        env=env,
    )
    return keystore


def write_sources(
    src_dir: Path,
    package: str,
    activity: str,
    native_class: str,
    entry: str,
    int_args: list[int],
    label: str,
    lib_name: str,
) -> tuple[Path, Path, Path, Path]:
    pkg_dir = src_dir / package.replace(".", "/")
    pkg_dir.mkdir(parents=True, exist_ok=True)
    native_path = pkg_dir / f"{native_class}.java"
    activity_path = pkg_dir / f"{activity}.java"
    manifest_path = src_dir / "AndroidManifest.xml"
    native_java = f"""package {package};

public final class {native_class} {{
    static {{ System.loadLibrary("{lib_name}"); }}
    private {native_class}() {{}}
    public static native int {entry}({", ".join("int a" + str(i) for i in range(len(int_args)))});
}}
"""
    if int_args:
        call_args = ", ".join(str(x) for x in int_args)
        call_expr = f"{native_class}.{entry}({call_args})"
        shown = f"{entry}(" + ", ".join(str(x) for x in int_args) + ")"
    else:
        call_expr = f"{native_class}.{entry}()"
        shown = f"{entry}()"
    activity_java = f"""package {package};

import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;

public class {activity} extends Activity {{
    @Override
    protected void onCreate(Bundle savedInstanceState) {{
        super.onCreate(savedInstanceState);
        String message;
        try {{
            int value = {call_expr};
            message = "{shown} = " + value;
        }} catch (Throwable t) {{
            message = "{shown} error: " + t;
            Log.e("LumonoApp", message, t);
        }}
        TextView view = new TextView(this);
        view.setText(message);
        view.setTextSize(22);
        view.setPadding(48, 96, 48, 48);
        setContentView(view);
        Log.i("LumonoApp", message);
    }}
}}
"""
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}">
    <uses-sdk android:minSdkVersion="24" android:targetSdkVersion="36" />
    <application
        android:label="{label}"
        android:allowBackup="false"
        android:theme="@android:style/Theme.Material.Light.NoActionBar">
        <activity android:name=".{activity}" android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
"""
    native_path.write_text(native_java, encoding="utf-8")
    activity_path.write_text(activity_java, encoding="utf-8")
    manifest_path.write_text(manifest, encoding="utf-8")
    return native_path, activity_path, manifest_path, src_dir / "classes"


def build_apk(args) -> Path:
    src = Path(args.input).resolve()
    if not src.exists():
        raise SystemExit(f"error: input not found: {src}")
    if not args.package:
        raise SystemExit("error: --package is required")
    tools = resolve_tools(args)
    env = build_env(tools)
    lib_name = args.library_name
    package = args.package
    jni_class = args.jni_class
    jni = f"{package}.{jni_class}" if "." not in jni_class else jni_class
    out = Path(args.output).resolve() if args.output else src.with_suffix(".apk")
    out.parent.mkdir(parents=True, exist_ok=True)

    work = Path(tempfile.mkdtemp(prefix="lumono_android_"))
    print(f"work: {work}")

    arm_so = work / "liblumono_arm64.so"
    x64_so = work / "liblumono_x64.so"
    lumoc = Path(args.compiler).resolve() if args.compiler else ROOT / "lumoc.exe"
    for target, so in (("android-arm64", arm_so), ("android-x64", x64_so)):
        run(
            [
                str(lumoc),
                str(src),
                "-o",
                str(so),
                "--target",
                target,
                "--shared",
                "--jni",
                jni,
            ],
            env=env,
        )

    npath, apath, manifest, classes = write_sources(
        work / "java",
        package,
        args.activity,
        jni_class,
        args.entry,
        args.arg,
        args.label or args.activity,
        lib_name,
    )
    classes.mkdir(parents=True, exist_ok=True)
    run(
        tool_cmd(
            tools["javac"],
            [
                "-source",
                "8",
                "-target",
                "8",
                "-Xlint:-options",
                "-classpath",
                str(tools["android_jar"]),
                "-d",
                str(classes),
                str(npath),
                str(apath),
            ],
        ),
        env=env,
    )

    dex_dir = work / "dex"
    dex_dir.mkdir()
    class_files = [str(p) for p in classes.rglob("*.class")]
    run(
        tool_cmd(
            tools["d8"],
            [
                "--lib",
                str(tools["android_jar"]),
                "--output",
                str(dex_dir),
            ]
            + class_files,
        ),
        env=env,
    )
    dex = dex_dir / "classes.dex"
    if not dex.exists():
        raise SystemExit("error: d8 did not produce classes.dex")

    base_apk = work / "base.apk"
    run(
        tool_cmd(
            tools["aapt2"],
            [
                "link",
                "-o",
                str(base_apk),
                "--manifest",
                str(manifest),
                "-I",
                str(tools["android_jar"]),
            ],
        ),
        env=env,
    )
    with zipfile.ZipFile(base_apk, "a") as z:
        z.write(dex, "classes.dex")
        z.write(arm_so, f"lib/arm64-v8a/lib{lib_name}.so", compress_type=zipfile.ZIP_STORED)
        z.write(x64_so, f"lib/x86_64/lib{lib_name}.so", compress_type=zipfile.ZIP_STORED)

    aligned = work / "aligned.apk"
    run(
        tool_cmd(
            tools["zipalign"],
            ["-f", "-P", "16", "4", str(base_apk), str(aligned)],
        ),
        env=env,
    )
    keystore = make_debug_keystore(tools, env)
    run(
        tool_cmd(
            tools["apksigner"],
            [
                "sign",
                "--ks",
                str(keystore),
                "--ks-pass",
                "pass:android",
                "--key-pass",
                "pass:android",
                "--ks-key-alias",
                "androiddebugkey",
                "--out",
                str(out),
                str(aligned),
            ],
        ),
        env=env,
    )
    print(f"built: {out} ({out.stat().st_size} bytes)")
    if args.keep:
        print(f"kept work dir: {work}")
    else:
        shutil.rmtree(work, ignore_errors=True)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Lumono source (.lum)")
    parser.add_argument("-o", "--output", help="output APK (default: <input>.apk)")
    parser.add_argument("--package", required=True, help="Android package, e.g. com.example.app")
    parser.add_argument("--activity", default="MainActivity", help="generated activity class")
    parser.add_argument("--jni-class", default="NativeLib", help="generated native class")
    parser.add_argument("--entry", default="compute", help="Lumono JNI function to call")
    parser.add_argument("--arg", type=int, action="append", default=[], help="integer entry argument (repeatable)")
    parser.add_argument("--label", help="Android app label (default: activity name)")
    parser.add_argument("--library-name", default="lumono_app", help="native library base name")
    parser.add_argument("--compiler", help="lumoc.exe path")
    parser.add_argument("--android-home", help="Android SDK root")
    parser.add_argument("--java-home", help="JDK home")
    parser.add_argument("--build-tools", help="Android build-tools directory")
    parser.add_argument("--android-jar", help="android.jar path")
    parser.add_argument("--keep", action="store_true", help="keep temporary build directory")
    args = parser.parse_args()
    if "." in args.jni_class:
        raise SystemExit("error: --jni-class must be a simple Java class name without dots")
    if len(args.arg) > 4:
        raise SystemExit("error: at most 4 --arg values are supported by the x64 JNI backend")
    build_apk(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
