# Security policy

## Supported versions

Only the latest release receives fixes.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private vulnerability reporting on this repository (Security tab, "Report a vulnerability"). Include the version, your operating system, and steps to reproduce.

## Design notes

- reel2note never uses cookies, logins or browser sessions. Downloads and listings use public access only.
- Transcripts stay on your machine unless you enable the optional summary or AI clean-up, which send transcript text to the endpoint you configure.
- API keys are read from an environment variable named in the config. Do not put keys in the config file.
