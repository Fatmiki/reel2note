from reel2note.corrections import EXAMPLE, apply_corrections
import yaml


def test_joined_spellings():
    text, count = apply_corrections("get chatgptpro and AIAgent harnesses", yaml.safe_load(EXAMPLE))
    assert text == "get ChatGPT Pro and AI agent harnesses"
    assert count == 2
