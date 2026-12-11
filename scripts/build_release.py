"""Build after offline tests pass; never kill unrelated processes."""
import json
import subprocess
import sys
import tempfile
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    subprocess.run([sys.executable, "-m", "pytest", "tests", "win_sayver_poc/test_basic.py", "-q"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory(prefix="winsayver-build-") as scratch:
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--workpath", scratch, "WinSayver.spec"], cwd=ROOT, check=True)
    output = ROOT / "dist" / "WinSayver.exe"
    if not output.is_file():
        raise RuntimeError("Executable missing after build")
    smoke_report = ROOT / "specs" / "001-repair-diagnostics" / "executable-smoke.json"
    smoke_report.unlink(missing_ok=True)
    process = subprocess.Popen([str(output), "--smoke-test", str(smoke_report)], cwd=ROOT)
    try:
        code = process.wait(timeout=90)
    except subprocess.TimeoutExpired:
        # Only this newly spawned test process tree is terminated on deadline.
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
        else:
            process.kill()
        raise
    if code:
        raise RuntimeError(f"Executable self-check failed ({code}); inspect {smoke_report}.log")
    if not json.loads(smoke_report.read_text(encoding="utf-8")).get("success"):
        raise RuntimeError("Executable smoke test did not succeed")
    (ROOT / "dist" / "build-validation.json").write_text(json.dumps({
        "tests": "passed", "executable_smoke": "passed", "python": sys.version, "signing": "unsigned; publisher certificate required",
        "exe_sha256": hashlib.sha256(output.read_bytes()).hexdigest()
    }, indent=2), encoding="utf-8")
    print(f"Built {output}")


if __name__ == "__main__":
    main()
