"""Package one verified executable and record file integrity."""
import hashlib
import json
import runpy
import shutil
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    version = runpy.run_path(str(ROOT / "win_sayver_poc" / "version.py"))["__version__"]
    executable = ROOT / "dist" / "WinSayver.exe"
    evidence = ROOT / "dist" / "build-validation.json"
    if not executable.is_file() or not evidence.is_file():
        raise RuntimeError("Run the verified build before preparing a release")
    validation = json.loads(evidence.read_text(encoding="utf-8"))
    if validation.get("tests") != "passed" or validation.get("executable_smoke") != "passed" or validation.get("exe_sha256") != digest(executable):
        raise RuntimeError("Executable differs from the verified build; rebuild before packaging")
    release = ROOT / "release" / f"v{version}"
    release.mkdir(parents=True, exist_ok=True)
    files = [executable, evidence] + [ROOT / name for name in ("README.md", "LICENSE", "CHANGELOG.md", "requirements-lock.txt")]
    for path in files:
        shutil.copy2(path, release / path.name)
    manifest = {path.name: digest(release / path.name) for path in files}
    (release / "SHA256SUMS.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    archive = ROOT / f"WinSayver-v{version}.zip"
    with ZipFile(archive, "w", ZIP_DEFLATED) as target:
        for path in sorted(release.iterdir()):
            if path.is_file() and path.suffix.lower() != ".zip":  # never pack an older archive
                target.write(path, path.name)
    with ZipFile(archive) as target:
        assert hashlib.sha256(target.read("WinSayver.exe")).hexdigest() == digest(executable)
    assert digest(executable) == digest(release / "WinSayver.exe")
    # Keep the legacy unversioned location consistent with the current build.
    for path in release.iterdir():
        if path.is_file():
            shutil.copy2(path, ROOT / "release" / path.name)
    assert digest(executable) == digest(ROOT / "release" / "WinSayver.exe")
    print(f"Verified release {archive}")


if __name__ == "__main__":
    main()
