"""Offline coverage for playlist language and per-request options."""

import json
import unittest
from unittest.mock import patch

from src.fetchers.youtube_playlist import YoutubePlaylistFetcher


class PlaylistLanguageTests(unittest.TestCase):
    def test_localized_playlist_and_entries_follow_fetch_options(self):
        url = "https://www.youtube.com/playlist?list=UU6gFELhUs82GNPZ7-cKWqaQ"
        localized = {
            "en": ("Uploads from Example", "English description", "English title"),
            "ja": (
                "Example さんのアップロード動画",
                "日本語の説明",
                "日本語のタイトル",
            ),
        }
        for lang, (title, description, video_title) in localized.items():
            with (
                self.subTest(lang=lang),
                patch("src.fetchers.youtube_playlist.YoutubeDL") as youtube_dl,
            ):
                ydl = youtube_dl.return_value.__enter__.return_value
                info = {
                    "title": title,
                    "description": description,
                    "playlist_count": 1,
                    "entries": [{"id": "video123", "title": video_title}],
                }
                ydl.extract_info.return_value = info
                ydl.sanitize_info.return_value = info

                result = YoutubePlaylistFetcher().fetch(
                    url, "json", fetch_options={"lang": lang, "with_list": True}
                )

                opts = youtube_dl.call_args.args[0]
                self.assertEqual(opts["extractor_args"]["youtube"]["lang"], [lang])
                self.assertEqual(opts["extract_flat"], "in_playlist")
                ydl.extract_info.assert_called_once_with(url, download=False)
                data = json.loads(result.content)
                self.assertEqual(data["title"], title)
                self.assertEqual(data["description"], description)
                self.assertEqual(data["videos"][0]["title"], video_title)
                self.assertEqual(result.metadata, data)

    def test_with_list_false_preserves_language_and_omits_entries(self):
        url = "https://www.youtube.com/playlist?list=PLexample"
        with patch("src.fetchers.youtube_playlist.YoutubeDL") as youtube_dl:
            ydl = youtube_dl.return_value.__enter__.return_value
            ydl.sanitize_info.return_value = {
                "title": "再生リスト",
                "entries": [{"id": "video123", "title": "動画"}],
            }
            result = YoutubePlaylistFetcher().fetch(
                url, "json", fetch_options={"lang": "ja", "with_list": False}
            )

        self.assertEqual(
            youtube_dl.call_args.args[0]["extractor_args"]["youtube"]["lang"], ["ja"]
        )
        data = json.loads(result.content)
        self.assertEqual(data["title"], "再生リスト")
        self.assertEqual(data["videos"], [])


if __name__ == "__main__":
    unittest.main()
