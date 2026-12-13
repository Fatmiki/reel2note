# reel2note

Paste a public Instagram Reel, YouTube Short or TikTok link and get a Markdown note with the transcript, filed in any folder, including an Obsidian vault. Transcription runs locally with Whisper. No logins, no cookies, and no video is kept.

![reel2note add files a YouTube Short as a Markdown note, and skips it as a duplicate on the second run](docs/demo.gif)

## Features

- One command per link, or a list file of links.
- Local transcription with MLX Whisper on Apple Silicon, faster-whisper on CPU, or whisper.cpp.
- Markdown notes with YAML frontmatter (source URL, author, platform, date, language, duration, tags) that Obsidian shows as properties.
- De-duplication by platform and video ID, so running the same link twice never files it twice.
- Better product names: each reel's caption is used as a hint for Whisper, and a small corrections file fixes recurring mishearings.
- Optional AI clean-up and optional summary through any OpenAI-compatible endpoint, including local ones. Both are off by default.
- `reel2note watch` checks configured accounts for new videos. Instagram account listing is experimental.
- An agent skill for Claude Code, Codex and Hermes, `--json` output, and an optional MCP server.

## Install

Requirements: Python 3.11 or later, and FFmpeg on your PATH.

```sh
git clone https://github.com/Fatmiki/reel2note.git
cd reel2note
uv venv .venv
uv pip install .
source .venv/bin/activate
```

Or with pip: `python3 -m venv .venv && .venv/bin/python -m pip install .`. For MLX Whisper on Apple Silicon, install `'.[mlx]'`. reel2note is not on PyPI yet.

## Quick start

```sh
reel2note config init
reel2note doctor
reel2note add 'https://www.youtube.com/shorts/Example1234' --output ~/Notes/Reels
reel2note add --list examples/links.example.txt
reel2note status
```

Replace the example links with public videos. List files take one link per line and allow blank lines and lines beginning with `#`. Each link prints `FILED`, `SKIPPED duplicate`, or `FAILED`. A batch continues after a link fails and exits with a nonzero status.

See [examples/notes/](examples/notes/) for a note exactly as reel2note writes it.

## Configuration

The default config is `~/.config/reel2note/config.yaml`. Set `REEL2NOTE_CONFIG` or pass `--config` to use a different file. `config init` writes the example settings and preserves any existing config. Relative paths are interpreted from the working directory, except for `corrections_path`, which is relative to the config file.

| Key | Default | Purpose |
| --- | --- | --- |
| `output_dir` | `notes` | Note directory. Override with `--output`. The example config uses `~/Notes/Reels`. |
| `folder_template` | `{platform}/{author}` | Subfolder layout. |
| `filename_template` | `{date} {id}.md` | Markdown filename. |
| `transcription.backend` | `auto` | Uses MLX when installed on Apple Silicon, otherwise faster-whisper. Also accepts `mlx-whisper`, `faster-whisper`, and `whisper-cpp`. |
| `transcription.model` | `small` | Override with `--model`. For whisper.cpp, give the model file path. |
| `transcription.language` | `auto` | Detects language automatically or accepts a language code. |
| `transcription.whisper_cli` | `whisper-cli` | Binary name or path for whisper.cpp. |
| `transcription.context_hint` | `true` | Use reel metadata to prompt Whisper. |
| `transcription.base_hint` | empty | Optional text to put before the reel metadata. |
| `transcription.style_hint` | `Hello, and welcome back.` | A normally written sentence added at the end of the hint, so a lowercase caption does not make Whisper drop capitals and punctuation. Set it to an empty string to turn it off. |
| `corrections_path` | `corrections.yaml` | User-editable correction file beside the config by default. |
| `summary.enabled` | `false` | Opts into sending transcript text to the configured endpoint. |
| `summary.base_url` | empty | OpenAI-compatible API base URL, including any version prefix. |
| `summary.model` | empty | Model name sent to the summary API. |
| `summary.api_key_env` | `OPENAI_API_KEY` | Environment variable name holding the optional API key. |
| `state_path` | `~/.local/state/reel2note/seen.json` | Records links already filed. |
| `rate_limit_seconds` | `5` | Wait between download attempts in a batch. |
| `video_timeout_seconds` | `900` | Maximum worker runtime for each link. |
| `keep_video` | `false` | Keep the downloaded media beside the note. The media may be audio-only. |

Templates accept `platform`, `author`, `date`, `id`, and `title`. The date falls back to the filing date when upload date is unavailable. Filename collisions get numeric suffixes.

## Product names in transcripts

Whisper gets a short hint built from `transcription.base_hint`, the uploader name, and the reel caption in that order. reel2note removes URLs and hashtag signs, collapses whitespace, and limits the prompt to 600 characters at a word boundary, keeping `style_hint` at the end. If a hinted transcription fails, reel2note retries once without it. Set `transcription.context_hint` to `false` to disable hints. The note's `context_hint` field shows whether the successful transcription used a hint.

Run `reel2note corrections init` to create an [example corrections file](examples/corrections.example.yaml) at `corrections_path`. The command preserves an existing file. Keep your own short list of recurring mishearings because the per-reel caption already supplies names. The YAML maps misheard phrases to their exact replacements. Matches ignore case, require whole words, and allow spaces or line breaks between words in a phrase.

reel2note applies corrections to the transcript before optional AI clean-up and summarization, leaves the caption as downloaded, and records the replacement count in `corrections_applied`. A missing corrections file is treated as an empty list of rules.

## Optional AI transcript clean-up

Set `cleanup.enabled: true` to let a model fix misheard names, punctuation, and capitalization after the corrections file has been applied. The option works independently of `summary.enabled`.

| Key | Default | Purpose |
| --- | --- | --- |
| `cleanup.enabled` | `false` | Opts into AI transcript clean-up. |
| `cleanup.max_tokens` | `1500` | Maximum number of tokens in the response. |
| `cleanup.timeout_seconds` | `60` | HTTP request timeout in seconds. |
| `cleanup.base_url` | Inherits `summary.base_url` | API base URL, including any version prefix. reel2note appends `/chat/completions`. |
| `cleanup.model` | Inherits `summary.model` | Model name sent with the request. |
| `cleanup.api_key_env` | Inherits `summary.api_key_env` | Name of the optional API key environment variable. |

Use an OpenAI-compatible endpoint. Examples include Ollama, LM Studio, llama.cpp server, OpenAI, Gemini's OpenAI-compatible API, and OpenRouter. With clean-up enabled, reel2note sends the corrected transcript, caption, and author to the endpoint you configure.

The note shows the cleaned text under **Transcript** and keeps the pre-clean-up text in a folded **Raw transcript** section. If the endpoint is missing, the request fails or times out, or the response is rejected, reel2note warns on stderr and files the corrected text under **Transcript**. It rejects empty, chatty, fenced, truncated, or substantially longer or shorter responses.

When enabled, the note records `cleanup_status` (`ok`, `failed`, `rejected`, or `disabled-no-endpoint`), `cleanup_model`, and `cleanup_seconds`. When disabled, these fields and the **Raw transcript** section are omitted.

## Watch public accounts

Add a `watch` list to the YAML config. Each entry needs a platform and handle. Optional `folder` overrides the folder template under the output directory, and `tags` adds frontmatter tags. See [the example config](examples/config.example.yaml).

```sh
uv pip install '.[instagram]'
reel2note watch --dry-run --limit 20 --max-new 3
reel2note watch --only example_creator --json
```

Each account lists up to 20 candidates and files up to three new notes by default. Existing keys and notes use the same duplicate checks as `add`. Dry runs list candidate keys without fetching media. YouTube uses the Shorts tab. TikTok may refuse public listing. Instagram listing is **experimental** and reads video nodes from the public profile and up to three pagination requests. A 401 or 429 defers remaining Instagram accounts until the next run. Other accounts continue. The default account timeout is 1800 seconds, configurable with `account_timeout_seconds`.

A nightly crontab entry can use the installed executable and an explicit config path. Replace the example paths and ensure FFmpeg is on the cron PATH.

```cron
0 2 * * * /opt/reel2note/.venv/bin/reel2note watch --config /etc/reel2note/config.yaml
```

## Agent skill and JSON output

Copy the directory `skills/reel2note/` into the client's skill folder, preserving its name. Use `~/.claude/skills/` for Claude Code, `~/.codex/skills/` for Codex, or `~/.hermes/skills/` for Hermes. Make the installed executable available on PATH.

Both `add --json` and `watch --json` write one object per link to stdout. Fields are `status`, `key`, `path`, and `error`. Unavailable values are null. Status values are FILED, SKIPPED, FAILED, and (for watch previews) WOULD_FILE. Account errors go to stderr and set a nonzero exit code.

## MCP over stdio

Install with `uv pip install '.[mcp]'`. Set the executable path for your installation and use an absolute output directory in your reel2note config. The server exposes `add_link`, `search_notes`, `get_note`, and `status`. Search returns paths relative to the configured output directory. The optional output override for filing is scoped to that directory.

Claude Code project configuration in `.mcp.json`

```json
{"mcpServers":{"reel2note":{"type":"stdio","command":"/opt/reel2note/.venv/bin/reel2note","args":["mcp","--config","/etc/reel2note/config.yaml"]}}}
```

Codex configuration in `~/.codex/config.toml`

```toml
[mcp_servers.reel2note]
command = "/opt/reel2note/.venv/bin/reel2note"
args = ["mcp", "--config", "/etc/reel2note/config.yaml"]
```

Hermes configuration in `~/.hermes/config.yaml`

```yaml
mcp_servers:
  reel2note:
    command: /opt/reel2note/.venv/bin/reel2note
    args: [mcp, --config, /etc/reel2note/config.yaml]
```

## Use it from your chat agent (Telegram, Slack, Discord…)

Share a public Reel, Short or TikTok link with your chat agent, in Telegram, Slack, Discord, WhatsApp, iMessage or whatever chat app your agent lives in, and the note lands in your Obsidian vault. Telegram is the example below:

1. You send the link to your agent, for example "File this reel: <link>".
2. The agent runs `reel2note add` for that link, using the [agent skill](#agent-skill-and-json-output) or the [MCP server](#mcp-over-stdio).
3. reel2note downloads the audio without logins, transcribes it locally, and writes the Markdown note to the output folder in your config, such as a folder in your vault.
4. The agent reads the note and replies in the chat with where it was filed and a short summary.

This works with any agent that can run commands or MCP tools on the computer where reel2note is installed, such as Hermes, OpenClaw or Claude-based agents, whichever chat app it is connected to. Point the agent's reel2note config at your vault, and teach it, for example in its skill, to pass the link it receives to reel2note.

## FAQ

**Does anything leave my computer?** Not with the default settings. Downloads come from the platform, transcription runs locally, and notes are written locally. Only the optional summary and AI clean-up send transcript text, and only to the endpoint you configure.

**Why does the first run take longer?** The transcription model is downloaded once and cached. Later runs reuse it.

**A download fails with an error from yt-dlp.** Platforms change often and sometimes rate-limit logged-out requests. Update yt-dlp (`uv pip install -U yt-dlp`) and try again later. reel2note does not use cookies or logins, and private or restricted posts are out of scope.

**Can I re-file a link?** Not directly. A link that is already filed is skipped. To file it again, delete its note and remove its entry from the seen file (`state_path`).

**Which platforms work?** Instagram Reels, YouTube Shorts and TikTok links are the target. Normal YouTube links and other sites that yt-dlp supports may also work.

## Privacy and legal

Use reel2note for personal use and respect platform terms and applicable rights. Downloads use public access by design, without cookies or logins. Transcripts stay local with the default settings. If you enable summaries or AI clean-up, transcript text goes to the API endpoint you configure. The first use of a transcription model may download its weights. Notes link to the source. reel2note has no video hosting and removes downloaded media by default.

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and [CHANGELOG.md](CHANGELOG.md).

## Licence

[MIT](LICENSE).

## Built with AI agents

This project was built with the help of AI coding agents and reviewed by a human.
