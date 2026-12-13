from reel2note.config import Transcription
from reel2note.corrections import EXAMPLE, apply_corrections, load_corrections
from reel2note.transcribe import build_hint
import yaml


def test_style_hint_appended_after_caption():
    assert build_hint(Transcription(style_hint="Hi there."), {"caption": "hello world"}) == "hello world. Hi there."


def test_new_example_rules_fix_observed_spellings():
    rules = yaml.safe_load(EXAMPLE)
    text, count = apply_corrections("get chatgpt pro, 11labs, clod and AIAgents", rules)
    assert text == "get ChatGPT pro, ElevenLabs, Claude and AI agents"
    assert count == 4
