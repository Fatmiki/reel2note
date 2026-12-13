from reel2note.cleanup import check_result


def test_transcript_starting_with_here_is_not_commentary():
    original = "Here's how to get it completely free, and it takes less than 30 seconds."
    assert check_result(original, original) is None


def test_added_commentary_is_still_rejected():
    assert check_result("Here is the cleaned transcript: hello there friends", "hello there friends") == "added commentary"
