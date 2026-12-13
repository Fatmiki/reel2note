# Contributing

Thanks for your interest in reel2note.

## Development setup

Use Python 3.11 or later and install the development extras in a project-local environment:

```sh
uv venv .venv
uv pip install -e '.[dev]'
.venv/bin/python -m pytest
```

## Guidelines

- Keep tests offline. Use fake URLs, metadata and accounts in fixtures.
- Keep changes focused. Please open an issue before large refactors or new backends.
- Downloads and listings must stay public-only: never add cookies, logins or browser sessions.
- Update the README and CHANGELOG when behaviour changes.
- AI-assisted contributions are welcome if a human has reviewed and tested them.
