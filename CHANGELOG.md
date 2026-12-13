# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-13

First release.

### Added

- `reel2note add` files public Instagram Reel, YouTube Short and TikTok links (or a list file) as Markdown notes with YAML frontmatter.
- Local transcription with MLX Whisper on Apple Silicon, faster-whisper, or whisper.cpp.
- De-duplication by platform and video ID, with a locked state file and a check for existing notes.
- Per-reel Whisper context hint built from the uploader and caption, ending with a short style sentence so lowercase captions do not drop capitals and punctuation.
- User-editable corrections file (`reel2note corrections init`) for recurring misheard names, applied as whole-word, case-insensitive replacements. The count is recorded in `corrections_applied`.
- Optional AI transcript clean-up through any OpenAI-compatible endpoint, off by default, with the pre-clean-up text kept in a folded section and fallback to the corrected text on failure.
- Optional summary through any OpenAI-compatible endpoint, off by default.
- `reel2note watch` for configured accounts: YouTube Shorts and TikTok, plus experimental logged-out Instagram listing.
- `reel2note doctor`, `reel2note status`, `reel2note config init`, and `--json` output for agents.
- An agent skill (`skills/reel2note/SKILL.md`) for Claude Code, Codex and Hermes, and an optional stdio MCP server (`reel2note mcp`).
- Downloads never use cookies or logins, and downloaded media is removed after transcription by default.
