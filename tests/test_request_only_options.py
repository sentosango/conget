"""Config behavior for options scoped to one fetch request."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import tomlkit

from src.core.config import (
    generate_config_template,
    merge_cli_options,
    regenerate_config,
    upgrade_config,
)
from src.fetchers.vk_wall import VKWallFetcher


class RequestOnlyOptionsTests(TestCase):
    def setUp(self):
        self.enterContext(patch(
            "src.core.registry.get_fetchers", return_value={"vk-wall": VKWallFetcher},
        ))
        self.config_dir = Path(self.enterContext(TemporaryDirectory()))
        self.config = self.config_dir / "config.toml"
        self.enterContext(patch("src.core.config.get_config_dir", return_value=self.config_dir))

    def test_cli_uses_persistent_options_and_ignores_request_only_config_key(self):
        self.config.write_text(
            '[vk-wall]\nlimit = 7\ncontinuation = { cursor = "from-config" }\n',
            encoding="utf-8",
        )
        self.assertEqual(merge_cli_options("vk-wall", None), {"limit": 7, "skip_pinned": False})
        explicit = {"cursor": "from-response"}
        self.assertEqual(
            merge_cli_options("vk-wall", {"continuation": explicit, "limit": 4}),
            {"continuation": explicit, "limit": 4, "skip_pinned": False},
        )

    def test_template_and_regeneration_do_not_write_request_only_options(self):
        self.assertNotIn("continuation", tomlkit.parse(generate_config_template())["vk-wall"])
        regenerate_config()
        config = tomlkit.parse(self.config.read_text(encoding="utf-8"))["vk-wall"]
        self.assertEqual(dict(config), {"limit": 20, "skip_pinned": False})

    def test_upgrade_does_not_add_request_only_options(self):
        self.config.write_text("[vk-wall]\nlimit = 7\n", encoding="utf-8")
        upgraded, _ = upgrade_config()
        config = tomlkit.parse(self.config.read_text(encoding="utf-8"))["vk-wall"]
        self.assertTrue(upgraded)
        self.assertEqual(dict(config), {"limit": 7, "skip_pinned": False})
