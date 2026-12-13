import re
from bisect import bisect_left

import yaml


EXAMPLE = """\
# Map each misheard phrase to the exact spelling you want.
# Matches ignore case and allow extra whitespace between words.
"cloud code": Claude Code
"Olama": Ollama
"Chatchapiti": ChatGPT
"chat GPT": ChatGPT
"11 labs": ElevenLabs
"eleven labs": ElevenLabs
"anti-gravity": Antigravity
"Javis": Jarvis
"token honk": token hog
"gate keeping": gatekeeping
"gay keeping": gatekeeping
"home assistant": Home Assistant
"echo show": Echo Show
"chatgpt": ChatGPT
"11labs": ElevenLabs
"clod": Claude
"AIAgents": AI agents
"chatgptpro": ChatGPT Pro
"AIAgent": AI agent
"""


def load_corrections(path):
    try:
        corrections = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (yaml.YAMLError, UnicodeError) as error:
        raise ValueError("corrections file contains invalid YAML") from error
    if not isinstance(corrections, dict):
        raise ValueError("corrections file must contain a YAML mapping")
    if any(not isinstance(key, str) or not key.strip() or not isinstance(value, str)
           for key, value in corrections.items()):
        raise ValueError("corrections file requires non-empty string keys and string values")
    return corrections


def apply_corrections(text, corrections):
    if not corrections:
        return text, 0

    rules = []
    for key in sorted(corrections, key=len, reverse=True):
        phrase = r"\s+".join(re.escape(word) for word in key.split())
        rules.append((re.compile(phrase + r"(?!\w)", re.IGNORECASE), corrections[key]))
    alternatives = "|".join(pattern.pattern for pattern, _ in rules)
    starts = re.compile(r"(?<!\w)(?=" + alternatives + ")", re.IGNORECASE)

    # Collect candidates from the original text, including matches that start inside another match.
    candidates = [[] for _ in rules]
    for start in starts.finditer(text):
        for matches, (pattern, replacement) in zip(candidates, rules):
            match = pattern.match(text, start.start())
            if match:
                matches.append((match.start(), match.end(), replacement))

    spans = []
    for matches in candidates:
        for start, end, replacement in matches:
            index = bisect_left(spans, (start,))
            if index and spans[index - 1][1] > start:
                continue
            if index < len(spans) and spans[index][0] < end:
                continue
            spans.insert(index, (start, end, replacement))

    parts = []
    previous = 0
    for start, end, replacement in spans:
        parts.extend((text[previous:start], replacement))
        previous = end
    parts.append(text[previous:])
    return "".join(parts), len(spans)
