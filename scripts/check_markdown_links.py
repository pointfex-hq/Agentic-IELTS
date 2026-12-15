"""Check local inline Markdown link targets without network access."""

import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit


def broken_links(path: Path, root: Path) -> list[str]:
    """Return missing local targets, ignoring code and remote/fragment-only links."""
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?ms)^```.*?^```[^\n]*", "", text)
    text = re.sub(r"`[^`\n]+`", "", text)
    errors = []
    for match in re.finditer(r"!?\[[^]\n]*\]\(([^)\n]+)\)", text):
        target = match.group(1).strip().split(' "', 1)[0].strip("<>")
        parsed = urlsplit(target)
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        base = root if parsed.path.startswith("/") else path.parent
        destination = base / unquote(parsed.path.lstrip("/"))
        if not destination.exists():
            errors.append(f"{path.relative_to(root)}: missing {target}")
    return errors


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    errors = []
    for name in sorted(set(result.stdout.decode().split("\0"))):
        if name.endswith(".md") and (root / name).is_file():
            errors.extend(broken_links(root / name, root))
    for error in errors:
        print(error)
    print(f"Markdown local link check: {len(errors)} error(s)")
    return bool(errors)


if __name__ == "__main__":
    raise SystemExit(main())
