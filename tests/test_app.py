import pytest
from app import format_timestamp, validate_youtube_url


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=abc123",
        "https://youtu.be/abc123?t=20",
        "https://m.youtube.com/watch?v=abc123",
    ],
)
def test_accepts_youtube_links(url):
    assert validate_youtube_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/video",
        "file:///etc/passwd",
        "http://127.0.0.1:8000/",
        "https://youtube.com.evil.example/watch?v=x",
        "https://user:pass@youtube.com/watch?v=x",
        "https://youtube.com:8080/watch?v=x",
    ],
)
def test_rejects_non_youtube_or_suspicious_links(url):
    with pytest.raises(ValueError):
        validate_youtube_url(url)


def test_format_timestamp():
    assert format_timestamp(0) == "00-00-00.000"
    assert format_timestamp(65.432) == "00-01-05.432"
    assert format_timestamp(3661.009) == "01-01-01.009"



@pytest.mark.parametrize(
    "message, expected",
    [
        (
            "Sign in to confirm you're not a bot",
            "verifica aggiuntiva",
        ),
        (
            "HTTP Error 403: Forbidden",
            "HTTP 403",
        ),
        (
            "HTTP Error 429: Too Many Requests",
            "HTTP 429",
        ),
        (
            "This is a members-only video",
            "limitazione specifica",
        ),
        (
            "unsupported URL",
            "non è supportato",
        ),
    ],
)
def test_ytdlp_errors_are_classified(message, expected):
    from app import explain_ytdlp_error

    assert expected in explain_ytdlp_error(RuntimeError(message))


def test_bot_check_does_not_claim_video_is_private():
    from app import explain_ytdlp_error

    message = explain_ytdlp_error(RuntimeError("Sign in to confirm you're not a bot"))
    assert "non dimostra che il video sia privato" in message
