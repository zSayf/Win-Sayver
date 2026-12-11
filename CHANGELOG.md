# Changelog

## 3.3.0 (2026-12-10)

Interface and accessibility pass:

- Dark theme drop zone, links and API key dialog follow the theme; System Default follows the Windows light/dark setting.
- Visible keyboard focus on buttons, tabs, check boxes and fields (at least 3:1).
- Clear first-run, empty and stale-data states; one name for "Collect system info"; Results tab explains what to do.
- Analysis Progress visible without scrolling at the default and minimum window sizes.
- Status bar says "model-reported confidence".
- Emoji removed from the interface; new application icon.
- Shortcuts: F5 collects system info, Ctrl+Enter starts analysis (Ctrl+S and Ctrl+A no longer clash with Save and Select All).
- Developer credit moved to Help > About; plain-language help for model settings; specific window subtitle.

Model list and quota use:

- Settings > Model: "Refresh list" fetches every model your key can use from Google, filters out retired, image, speech and embedding models, and sorts stable models first. The list is cached per key (only a fingerprint of the key is stored) and opening Settings sends no request.
- The model picker shows each model's token limits and whether it supports thinking; the thinking budget is disabled for models without it. A saved model missing from Google's list is kept and flagged.
- All screenshots of one problem go in a single request instead of one request each (up to 10; large images are shrunk to fit).
- A 429 quota error no longer triggers retries across other models. Win Sayver waits once only when Google names a short per-minute delay, and otherwise stops with a plain explanation.
- Privacy: computer and user names, serial numbers, processor ID, IP and MAC addresses and user folder names are removed from the diagnostic context before it is sent to Gemini.
- When Google refuses the Google Search tool (many free keys have no search quota for newer models), Win Sayver answers once without search, says so under the result, and skips search for that model for the rest of the session.

## 3.2.0 (2026-10-20)

Repair diagnostic data flow, AI response contracts, concurrency, validation, credential storage, history, packaging and accessible UI states.

All notable changes to Win Sayver will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [3.1.0] - 2025-09-30

### Added
- Auto-save functionality for API keys and configurations
- Enhanced security with automatic encryption of API keys
- Improved user experience with persistent settings across sessions
- Real-time validation feedback for API key configuration
- Professional PyQt6 desktop interface with tabbed layout
- Light/dark theme support with persistent user preferences
- Rich text editor with error description templates
- Progress tracking with real-time updates
- Comprehensive system analysis with hardware, software, and driver detection
- AI-powered error analysis using Google Gemini 2.5 Pro
- Screenshot analysis with multi-image drag & drop support
- Solution history tracking with confidence scoring

### Changed
- Updated installation methods to recommend pre-built executable
- Improved documentation with clearer installation instructions
- Enhanced security documentation with VirusTotal verification
- Optimized performance with sub-5 second system analysis
- Refined AI analysis with Chain-of-Thought reasoning capabilities

### Fixed
- API key storage security issues
- Configuration persistence across application restarts
- UI responsiveness improvements
- Error handling for network connectivity issues

## [3.0.0] - 2024-12-15

### Added
- Initial release with core functionality
- System specification collection engine
- Google Gemini API integration
- Command-line interface
- Basic error analysis capabilities
- Solution generation with step-by-step instructions

[3.1.0]: https://github.com/zSayf/Win-Sayver/releases/tag/v3.1.0