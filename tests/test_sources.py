import pytest

from reel2note.sources import parse


@pytest.mark.parametrize(("url", "platform", "video_id", "canonical"), [
    ("https://instagram.com/reel/Example/?igsh=example", "instagram", "Example",
     "https://www.instagram.com/reel/Example/"),
    ("https://www.instagram.com/reels/Example/", "instagram", "Example",
     "https://www.instagram.com/reel/Example/"),
    ("https://www.instagram.com/p/Example/?x=1", "instagram", "Example",
     "https://www.instagram.com/p/Example/"),
    ("https://instagram.com/example_creator/reel/Example/?x=1", "instagram", "Example",
     "https://www.instagram.com/reel/Example/"),
    ("https://youtube.com/shorts/Example?feature=share", "youtube", "Example",
     "https://www.youtube.com/shorts/Example"),
    ("https://youtu.be/Example?t=10", "youtube", "Example",
     "https://www.youtube.com/watch?v=Example"),
    ("https://www.youtube.com/watch?feature=share&v=Example&t=10", "youtube", "Example",
     "https://www.youtube.com/watch?v=Example"),
    ("https://www.tiktok.com/@example_creator/video/123?lang=en", "tiktok", "123",
     "https://www.tiktok.com/@example_creator/video/123"),
    ("https://vm.tiktok.com/Example/", "tiktok", "Example", "https://vm.tiktok.com/Example/"),
])
def test_known_source(url, platform, video_id, canonical):
    assert parse(url) == (platform, video_id, canonical)
    assert parse(canonical) == parse(url)


def test_other_source():
    source = parse("https://media.example.com/watch?id=123#top")
    assert source.platform == "other"
    assert source.canonical_url == "https://media.example.com/watch?id=123"
    assert parse(source.canonical_url).key == source.key
    assert parse("https://media.example.com/watch?id=456").key != source.key


@pytest.mark.parametrize("url", ["file:///example", "not-a-url", "https://user@media.example.com"])
def test_invalid_url(url):
    with pytest.raises(ValueError):
        parse(url)
