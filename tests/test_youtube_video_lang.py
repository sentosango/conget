import unittest
from unittest.mock import patch

from src.fetchers.youtube_video import YoutubeVideoFetcher, _localize


def page(body):
    items = [
        {
            "videoPrimaryInfoRenderer": {
                "title": {"runs": [{"text": "New "}, {"text": "title"}]}
            }
        },
        {"videoSecondaryInfoRenderer": {"attributedDescription": body}},
    ]
    return {
        "contents": {
            "twoColumnWatchNextResults": {"results": {"results": {"contents": items}}}
        }
    }


class VideoLanguageTests(unittest.TestCase):
    def test_config_and_override(self):
        for options, expected in [({}, "en"), ({"lang": "ja"}, "ja")]:
            with (
                patch(
                    "src.core.config.get_config",
                    return_value={"youtube-video": {"lang": "en"}},
                ),
                patch("src.fetchers.youtube_video.YoutubeDL") as factory,
            ):
                ydl = factory.return_value.__enter__.return_value

                def extract(*args, **kwargs):
                    ydl.add_info_extractor.call_args.args[0].initial_data = page(
                        {"content": "Translated"}
                    )
                    return {"title": "Original"}

                ydl.extract_info.side_effect = extract
                ydl.sanitize_info.side_effect = lambda data: data
                result = YoutubeVideoFetcher().fetch(
                    "https://youtu.be/NxXIm8IbeVk", "json", options
                )
                self.assertEqual(
                    factory.call_args.args[0]["extractor_args"]["youtube"]["lang"],
                    [expected],
                )
                self.assertEqual(result.metadata["title"], "New title")
                self.assertEqual(result.metadata["description"], "Translated")

    def test_missing_and_malformed_data(self):
        info = {"title": "Original", "description": "Original description"}
        _localize(info, None)
        self.assertEqual(info["title"], "Original")
        _localize(info, page({"content": "Broken", "commandRuns": [None]}))
        self.assertEqual(info["description"], "Original description")

    def test_links_after_emoji(self):
        def run(start, size, url):
            return {
                "startIndex": start,
                "length": size,
                "onTap": {
                    "innertubeCommand": {
                        "commandMetadata": {"webCommandMetadata": {"url": url}}
                    }
                },
            }

        info = {}
        _localize(
            info,
            page(
                {
                    "content": "🐈 / abc https://ex... #cat",
                    "commandRuns": [
                        run(
                            3,
                            5,
                            "https://www.youtube.com/redirect?q=https%3A%2F%2Fexample.org%2Fabc",
                        ),
                        run(9, 13, "https://example.org/full"),
                        run(23, 4, "/hashtag/cat"),
                    ],
                }
            ),
        )
        self.assertEqual(
            info["description"],
            "🐈 https://example.org/abc https://example.org/full #cat",
        )
