"""
Streamlink YouTube plugin override for cloud-hosted captures.

The bundled Streamlink plugin resolves streams through YouTube's InnerTube
player API, which can answer LOGIN_REQUIRED ("confirm you're not a bot") from
data-center IPs even when the authenticated web page exposes the live HLS
manifest. This override tries the page's ytInitialPlayerResponse first (HLS
live streams) and falls back to the bundled plugin unchanged when the page
cannot be parsed or has no live HLS manifest.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import re
from pathlib import Path

import streamlink.plugins
from streamlink.plugin import Plugin
from streamlink.plugin.api import useragents
from streamlink.stream.hls import HLSStream

log = logging.getLogger(__name__)


def _load_bundled_youtube_plugin():
    """Load Streamlink's installed youtube.py under a private module name."""
    for base in streamlink.plugins.__path__:
        path = Path(base) / "youtube.py"
        if not path.is_file() or path.resolve() == Path(__file__).resolve():
            continue
        spec = importlib.util.spec_from_file_location("_klypa_bundled_youtube", path)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        plugin_cls = getattr(module, "YouTube", None)
        if plugin_cls is not None:
            return plugin_cls
    raise ImportError("Could not locate Streamlink's bundled YouTube plugin")


try:
    _BundledYouTube = _load_bundled_youtube_plugin()
except Exception as exc:  # pragma: no cover - defensive fallback
    log.warning("Bundled YouTube plugin unavailable: %s", exc)
    _BundledYouTube = Plugin


class YouTube(_BundledYouTube):
    """Page-first YouTube live resolver with the bundled plugin as fallback."""

    _re_player_marker = re.compile(r"ytInitialPlayerResponse\s*=\s*(\{)")

    @classmethod
    def _extract_player_response(cls, html: str) -> dict | None:
        if not html:
            return None
        match = cls._re_player_marker.search(html)
        if not match:
            return None
        try:
            data, _ = json.JSONDecoder().raw_decode(html[match.start(1):])
        except (ValueError, TypeError):
            return None
        return data if isinstance(data, dict) else None

    def _page_live_streams(self, html: str):
        player = self._extract_player_response(html)
        if not player:
            return {}
        playability = player.get("playabilityStatus") or {}
        status = str(playability.get("status") or "").upper()
        if status not in ("", "OK"):
            log.debug("YouTube page playability status: %s (%s)", status, playability.get("reason"))
            return {}

        details = player.get("videoDetails") or {}
        streaming = player.get("streamingData") or {}
        hls_manifest = streaming.get("hlsManifestUrl")
        if not hls_manifest or not details.get("isLive"):
            return {}

        micro = (player.get("microformat") or {}).get("playerMicroformatRenderer") or {}
        self.id = str(details.get("videoId") or "")
        self.author = str(details.get("author") or "")
        self.title = str(details.get("title") or "")
        self.category = str(micro.get("category") or "")

        # Ensure the page's session headers (including --http-header Cookie)
        # are used for the HLS manifest and media requests.
        self.session.http.headers.setdefault("Accept-Language", "en-US,en;q=0.9")
        self.session.http.headers.update({"User-Agent": useragents.CHROME})
        try:
            streams = HLSStream.parse_variant_playlist(
                self.session, hls_manifest, name_key="pixels"
            )
        except Exception as exc:
            log.debug("YouTube HLS manifest failed: %s", exc)
            return {}
        return streams or {}

    def _get_streams(self):
        try:
            if self.matches["channel"] and not self.match["live"]:
                # Let the bundled plugin resolve channel pages without /live.
                return super()._get_streams()
            response = self._get_res(self.url) if hasattr(self, "_get_res") else self.session.http.get(self.url)
            streams = self._page_live_streams(getattr(response, "text", ""))
            if streams:
                log.debug("Using YouTube page HLS streams: %s", ", ".join(sorted(streams)))
                return streams
        except Exception as exc:
            log.debug("YouTube page metadata probe failed: %s", exc)

        if _BundledYouTube is not Plugin:
            return super()._get_streams()
        return {}


__plugin__ = YouTube
