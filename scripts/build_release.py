"""Build the Windows source package from the verified public-file manifest."""
import hashlib
import json
import zipfile
from pathlib import Path, PurePosixPath

from build_manifest import ROOT, lines


def build():
    manifest = ROOT / "SHA256SUMS.txt"
    expected = "\n".join(lines()) + "\n"
    if manifest.read_text(encoding="utf-8") != expected:
        raise ValueError("Source manifest differs; regenerate it before packaging")
    version = json.loads((ROOT / "release-verification.json").read_text(encoding="utf-8"))["version"]
    if not all(part.isdigit() for part in version.split(".")) or len(version.split(".")) != 3:
        raise ValueError("Expected a numeric major.minor.patch version")
    package_root = f"Codex-Antigravity-Collab-v{version}"
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    archive = output / f"{package_root}-Windows.zip"
    paths = [line.split("  ", 1)[1] for line in expected.splitlines()] + ["SHA256SUMS.txt"]
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for relative in sorted(paths):
            path = PurePosixPath(relative)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError(f"Unsafe archive path: {relative}")
            entry = zipfile.ZipInfo(f"{package_root}/{relative}", date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            bundle.writestr(entry, (ROOT / relative).read_bytes(), compresslevel=9)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    checksum = archive.with_suffix(archive.suffix + ".sha256")
    checksum.write_bytes(f"{digest}  {archive.name}\n".encode("ascii"))
    print(f"Built {archive.name}: {archive.stat().st_size} bytes")
    print(f"SHA256 {digest}")
    return archive


if __name__ == "__main__":
    build()
