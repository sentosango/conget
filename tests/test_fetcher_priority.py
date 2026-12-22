"""Fetcher priority is consistent across CLI and library."""

from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from src.cli.analyze import analyze
from src.cli.fetch import list_available_fetchers, select_best_fetcher
from src.conget import Conget
from src.core.types import FetcherMetadata, FetcherMatch
from src.fetchers.youtube_playlist import YoutubePlaylistFetcher
from src.fetchers.youtube_video import YoutubeVideoFetcher

URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLabcdef123456"


def dummy(name, special=False, priority=0, formats=("json",), matches=True):
    class Fetcher:
        metadata = FetcherMetadata(name, name, special, list(formats), priority=priority)

        def can_fetch(self, url):
            return matches

    return Fetcher


class FetcherPriorityTests(TestCase):
    def setUp(self):
        self.fetchers = {
            "youtube-playlist": YoutubePlaylistFetcher,
            "youtube-video": YoutubeVideoFetcher,
            "default-trafilatura": dummy("default-trafilatura"),
            "default-defuddle": dummy("default-defuddle"),
        }
        self.client = Conget()
        self.client._fetchers_cache = self.fetchers

    def test_video_wins_even_when_playlist_registered_first(self):
        self.assertTrue(YoutubePlaylistFetcher().can_fetch(URL))
        self.assertTrue(YoutubeVideoFetcher().can_fetch(URL))
        self.assertEqual(select_best_fetcher(self.fetchers, URL, "json"), "youtube-video")
        self.assertEqual(self.client.select_fetcher(URL, "json"), "youtube-video")
        self.assertEqual(self.client.select_fetcher("https://youtube.com/playlist?list=PLabcdef123456"), "youtube-playlist")

    def test_all_analysis_paths_use_selection_order(self):
        expected = ["youtube-video", "youtube-playlist", "default-defuddle", "default-trafilatura"]
        self.assertEqual([x["name"] for x in self.client.analyze_url(URL)["available_fetchers"]], expected)
        with patch("src.cli.fetch.get_fetchers", return_value=self.fetchers):
            self.assertEqual([x["name"] for x in list_available_fetchers(URL)], expected)
        output = StringIO()
        with patch("src.cli.analyze.get_fetchers", return_value=self.fetchers), redirect_stdout(output):
            analyze([URL])
        self.assertEqual(sorted(expected, key=output.getvalue().index), expected)

    def test_priority_tiebreak_format_and_special_group(self):
        fetchers = {
            "z": dummy("z", True, 5),
            "a": dummy("a", True, 5),
            "high": dummy("high", True, 10, formats=("text",)),
            "generic": dummy("generic", False, 100),
        }
        self.assertEqual(select_best_fetcher(fetchers, URL, "json"), "a")
        self.assertEqual(select_best_fetcher(fetchers, URL, "text"), "high")
        self.assertEqual(select_best_fetcher(self.fetchers, "https://example.org"), "default-defuddle")

    def test_fetcher_match_comparison(self):
        video = FetcherMatch("youtube-video", True, ["json"], "", priority=10)
        playlist = FetcherMatch("youtube-playlist", True, ["json"], "", priority=5)
        self.assertEqual(sorted([playlist, video]), [video, playlist])
