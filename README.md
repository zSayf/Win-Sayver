# Win Sayver

Windows troubleshooting app. It collects your system information, takes a screenshot of the problem and a short description, and asks Google Gemini for a diagnosis with ordered fix steps and a risk level for each step.

It never runs repair commands itself. You review each step and decide.

## Download

Get `WinSayver-v3.3.0.zip` from [Releases](https://github.com/zSayf/Win-Sayver/releases/latest), unzip it and run `WinSayver.exe`. Windows 10 or 11. You need your own Gemini API key from Google AI Studio.

## How to use

1. **Collect system info** (F5): hardware, Windows, installed programs, drivers, storage and network.
2. Describe the problem and add screenshots (up to 10 per analysis).
3. **Start analysis** (Ctrl+Enter) and read the steps in Results.

In Settings, **Refresh list** loads every Gemini model your key can use. Opening Settings sends nothing to Google.

## Privacy

- Sent to Gemini: your screenshots, your description and the diagnostic data.
- Removed before sending: computer and user names, domain/workgroup, hardware and Windows serial numbers, processor ID, IP and MAC addresses, and the user folder name in paths. The System Info tab still shows them, on your computer only.
- Stored locally: system snapshots in `%LOCALAPPDATA%\WinSayver`, preferences in `%USERPROFILE%\.winsayver`. The API key is encrypted with a key protected by Windows DPAPI.

## Run from source

Requires Python 3.11 or newer on Windows.

- `run_win_sayver.bat` creates the environment, installs `requirements.txt` and starts the app.
- Tests: `python -m pip install -r requirements-dev.txt`, then `python -m pytest`.
- Build: `build_exe.bat` runs the tests and builds `dist\WinSayver.exe` with PyInstaller. `prepare_release.bat` packages the verified build into a ZIP with SHA-256 checksums.

The executable is not code-signed, so Windows SmartScreen may warn on first run.

## License

MIT. Made by Seif Elsayed.
