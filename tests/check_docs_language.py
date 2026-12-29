import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP_PARTS = {
    ".git", "node_modules", "target", "build", ".gradle",
    "_build", "_build_examples", "_build_templates", "_check_build",
}
HAN_RE = re.compile(r"[\u4e00-\u9fff]")


def main():
    bad = []
    checked = 0
    for path in sorted(ROOT.rglob("*.md")):
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        checked += 1
        in_code = False
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                continue
            prose = re.sub(r"`[^`]*`", "", line)
            if HAN_RE.search(prose):
                bad.append((path.relative_to(ROOT), line_no, line.strip()[:120]))
    if bad:
        print(f"FAIL documentation language: {len(bad)} prose line(s) contain CJK")
        for path, line_no, text in bad[:40]:
            print(f"  {path}:{line_no}: {text}")
        return 1
    print(f"PASS documentation language: {checked} Markdown files, no CJK prose outside code spans/blocks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
