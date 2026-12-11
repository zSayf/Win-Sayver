"""Package every runtime module of the existing desktop application."""
from pathlib import Path
import runpy
from setuptools import setup
ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "win_sayver_poc"
requirements = [line.split(" #", 1)[0].strip() for line in
    (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.lstrip().startswith("#")]
modules = sorted(p.stem for p in SOURCE.glob("*.py")
    if not p.stem.startswith("test_") and not p.stem.endswith("_backup"))
setup(name="win-sayver", version=runpy.run_path(str(SOURCE/"version.py"))["__version__"],
    description="Windows troubleshooting assistant with Gemini analysis",
    long_description=(ROOT/"README.md").read_text(encoding="utf-8"),
    long_description_content_type="text/markdown", author="Win Sayver Team",
    url="https://github.com/zSayf/Win-Sayver", license="MIT", python_requires=">=3.11",
    py_modules=modules, package_dir={"": "win_sayver_poc"}, install_requires=requirements,
    # The window icon; main_gui looks for it under <prefix>/share/win-sayver/assets.
    data_files=[("share/win-sayver/assets", ["assets/icon.png", "assets/icon.ico"])],
    extras_require={"dev": ["pytest>=8,<10", "pytest-qt>=4.5,<5", "pytest-cov>=6,<8"],
    "build": ["build>=1.2", "pyinstaller>=6.16,<7"]},
    entry_points={"console_scripts": ["win-sayver=main_gui:main", "winsayver=main_gui:main"]},
    classifiers=["Operating System :: Microsoft :: Windows", "Programming Language :: Python :: 3.11"],
    zip_safe=False)
