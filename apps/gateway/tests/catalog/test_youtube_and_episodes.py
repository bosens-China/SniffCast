"""Unit tests for Cilixiong metadata, 4kvm episodes, YouTube search, and watched progress."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import main
from backend.catalog.cache import EpisodeProgressStore
from backend.catalog.models import (
    CatalogCard,
    CatalogEpisodeItem,
    CatalogMagnetItem,
    CatalogYouTubeItem,
    strip_season_suffix,
)
from backend.catalog.providers.cilixiong import CilixiongDetailMetadata, parse_cilixiong_detail_html
from backend.catalog.providers.fourkvm import parse_4kvm_detail_html, parse_4kvm_hot_html
from backend.catalog.providers.youtube import _search_youtube_sync, parse_youtube_search_entries, search_youtube
from backend.catalog.service import CatalogService

SAMPLE_CILIXIONG_MOVIE_HTML = """
<html>
<head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Movie",
  "name": "肖申克的救赎",
  "datePublished": "1994-09-10T00:00:00Z",
  "description": "一场谋杀案使银行家安迪蒙冤入狱，他在鲨堡监狱中以希望与毅力重获自由。"
}
</script>
</head>
<body>
  <div class="meta">
    <p>主演：蒂姆·罗宾斯 / 摩根·弗里曼 / 鲍勃·冈顿 / 威廉姆·赛德勒 / 克兰西·布朗 / 吉尔·贝罗斯 / 第七位演员</p>
    <p>上映日期：1994-09-10(多伦多电影节)</p>
    <p>又名：月黑高飞(港) / 刺激1995(台)</p>
    <span class="badge">豆瓣电影Top250</span>
    <span class="badge">IMDB Top250</span>
  </div>
  <div class="mv_down">
    <a href="magnet:?xt=urn:btih:5953ad5284d10d48edb2a3f0b2e665b082d16959">Shawshank.1080p[4.2GB]</a>
  </div>
</body>
</html>
"""

SAMPLE_4KVM_SERIES_HTML = """
<html>
<head>
  <meta name="description" content="改编自刘慈欣同名科幻小说，讲述人类面对三体文明危机的故事。" />
</head>
<body>
  <div class="episodes">
    <a class="btn episode-link" href="/play/ep101" :class="{ active: isEpisodeActive(1, 1) }">第 1 集</a>
    <a class="btn episode-link" href="/play/ep102" :class="{ active: isEpisodeActive(1, 2) }">第 2 集</a>
    <a class="btn episode-link" href="/play/ep102" :class="{ active: isEpisodeActive(1, 2) }">第 2 集</a>
    <a href="/play/ep201" class="episode-link" x-bind:class="isEpisodeActive(2, 1)">S2 第 1 集</a>
    <a class="episode-link" href="/play/ep_fallback">第 12 集</a>
    <a class="other-link" href="/play/ignore_me">忽略</a>
  </div>
</body>
</html>
"""


class CatalogMetadataAndYouTubeTests(unittest.TestCase):
    def test_cilixiong_detail_json_ld_and_labeled_metadata(self) -> None:
        magnets, meta = parse_cilixiong_detail_html(SAMPLE_CILIXIONG_MOVIE_HTML)
        self.assertEqual(len(magnets), 1)
        self.assertIn("银行家安迪", meta.synopsis)
        self.assertEqual(meta.release_date, "1994-09-10(多伦多电影节)")
        self.assertEqual(meta.aliases, "月黑高飞(港) / 刺激1995(台)")
        self.assertEqual(len(meta.cast), 6)
        self.assertEqual(meta.cast[0], "蒂姆·罗宾斯")
        self.assertIn("豆瓣电影Top250", meta.tags)
        self.assertIn("IMDB Top250", meta.tags)

    def test_4kvm_detail_synopsis_and_multi_season_episodes(self) -> None:
        synopsis, episodes, seasons = parse_4kvm_detail_html(SAMPLE_4KVM_SERIES_HTML, "https://www.4kvm.net")
        self.assertIn("三体文明危机", synopsis)
        self.assertEqual(seasons, [1, 2])
        self.assertEqual(len(episodes), 4)
        self.assertEqual(episodes[0].season, 1)
        self.assertEqual(episodes[0].episode, 1)
        self.assertEqual(episodes[0].url, "https://www.4kvm.net/play/ep101")
        self.assertEqual(episodes[2].season, 2)
        self.assertEqual(episodes[2].episode, 1)
        self.assertEqual(episodes[2].label, "S2 第 1 集")
        self.assertEqual(episodes[3].season, 1)
        self.assertEqual(episodes[3].episode, 12)

    def test_4kvm_alpine_arrow_click_and_svg_number_badge_regressions(self) -> None:
        alpine_html = """
        <html><head><meta name="description" content="大奉打更人简介" /></head><body>
          <a @click="$nextTick(() => $el.scrollIntoView({ behavior: 'smooth' }))"
             href="/play/ep_a1"
             :class="{ active: isEpisodeActive(1, 1) }"
             class="px-3 py-1 episode-link">第 1 集</a>
          <a @click="select(() => true)" href="/play/ep_a2" class="episode-link" :class="isEpisodeActive(1, 2)">第 2 集</a>
        </body></html>
        """
        synopsis, eps, seasons = parse_4kvm_detail_html(alpine_html, "https://www.4kvm.net")
        self.assertEqual(synopsis, "大奉打更人简介")
        self.assertEqual(seasons, [1])
        self.assertEqual([e.url for e in eps], ["https://www.4kvm.net/play/ep_a1", "https://www.4kvm.net/play/ep_a2"])

        ranked_home_html = """
        <section><h2>今天热播</h2>
          <a href="/play/rank7">
            <img src="/static/images/numbers/7.svg" alt="排行7" />
            <img data-src="https://img.example.com/real-poster.jpg" src="/static/images/placeholder.svg" alt="真实电影" />
            <h3>真实电影</h3>
          </a>
        </section>
        """
        hot = parse_4kvm_hot_html(ranked_home_html, "https://www.4kvm.net")
        self.assertEqual(len(hot), 1)
        self.assertIn("real-poster.jpg", hot[0].poster_url)
        self.assertNotIn("numbers/7.svg", hot[0].poster_url)

    def test_cilixiong_synopsis_strips_escaped_wp_comments_and_html_tags(self) -> None:
        wp_html = """
        <html><head><script type="application/ld+json">
        {"@type": "Movie", "actor": [{"name": null}, {"name": "吴京"}],
         "description": "&lt;!-- wp:paragraph --&gt;&lt;p&gt;太空探险与人类救赎。&lt;/p&gt;&lt;!-- /wp:paragraph --&gt;"}
        </script></head><body>
          <nav><a href="/top250/">豆瓣电影Top250</a><a href="/imdb/">IMDB Top250</a></nav>
          <main><p>普通影片详情</p></main>
        </body></html>
        """
        _, meta = parse_cilixiong_detail_html(wp_html)
        self.assertEqual(meta.synopsis, "太空探险与人类救赎。")
        self.assertEqual(meta.cast, ["吴京"])
        self.assertEqual(meta.tags, [])

    def test_youtube_search_entry_normalization_and_poster_proxy(self) -> None:
        raw_entries = [
            {
                "id": "abc123XYZ01",
                "title": "深度评测 2026 旗舰显卡",
                "channel": "科技频道",
                "duration": 1845.2,
                "view_count": 125000,
                "thumbnails": [{"url": "https://i.ytimg.com/vi/abc123XYZ01/mqdefault.jpg"}],
            },
            {
                "id": "noThumb0123",
                "title": "无缩略图视频",
                "uploader": "创作者B",
                "duration": 620,
                "view_count": None,
            },
            {
                "id": "UC_x5XG1OV2P6uZZ5FSM9Ttw",
                "ie_key": "YoutubeTab",
                "title": "某官方频道",
                "url": "https://www.youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw",
            },
            {"id": "customChan", "title": "手柄频道", "url": "https://www.youtube.com/@somechannel"},
            {"id": "UC1234567890123456789012", "title": "纯UC频道ID"},
            {
                "id": "PL999",
                "_type": "playlist",
                "title": "完整合集",
                "uploader": "合集UP",
                "playlist_count": 18,
                "url": "https://www.youtube.com/playlist?list=PL999",
            },
        ]
        items = parse_youtube_search_entries(raw_entries, limit=12)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].url, "https://www.youtube.com/watch?v=abc123XYZ01")
        self.assertEqual(items[0].duration_sec, 1845)
        self.assertEqual(items[0].view_count, 125000)
        self.assertTrue(items[0].thumbnail_url.startswith("/api/catalog/poster?url="))
        self.assertIn("hqdefault.jpg", items[1].thumbnail_url)

    def test_youtube_sync_always_passes_explicit_empty_proxy_on_direct(self) -> None:
        captured: dict[str, object] = {}

        class _FakeYdl:
            def __init__(self, opts: dict[str, object]) -> None:
                captured.update(opts)

            def __enter__(self) -> _FakeYdl:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

            def extract_info(self, *_args: object, **_kwargs: object) -> dict[str, object]:
                return {"entries": []}

        with patch("backend.catalog.providers.youtube.yt_dlp.YoutubeDL", _FakeYdl):
            _search_youtube_sync("demo", 5, None)
        self.assertIn("proxy", captured)
        self.assertEqual(captured["proxy"], "")

    def test_episode_progress_store_mark_unmark_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            progress_file = Path(tmp) / "episode_progress.json"
            store = EpisodeProgressStore(progress_file)
            p1 = store.mark_watched("4kvm:https://www.4kvm.net/play/s1", "https://www.4kvm.net/play/ep1", "第 1 集")
            self.assertEqual(p1.watched_urls, ["https://www.4kvm.net/play/ep1"])
            self.assertEqual(p1.last_episode_label, "第 1 集")

            p2 = store.mark_watched("4kvm:https://www.4kvm.net/play/s1", "https://www.4kvm.net/play/ep2", "第 2 集")
            self.assertEqual(len(p2.watched_urls), 2)
            self.assertEqual(p2.last_episode_url, "https://www.4kvm.net/play/ep2")

            # Omitting label on a NEW episode URL must NOT reuse previous episode's label
            p3 = store.mark_watched("4kvm:https://www.4kvm.net/play/s1", "https://www.4kvm.net/play/ep3", "")
            self.assertEqual(p3.last_episode_url, "https://www.4kvm.net/play/ep3")
            self.assertEqual(p3.last_episode_label, "")
            store.unmark_watched("4kvm:https://www.4kvm.net/play/s1", "https://www.4kvm.net/play/ep3")
            store.mark_watched("4kvm:https://www.4kvm.net/play/s1", "https://www.4kvm.net/play/ep2", "第 2 集")

            reloaded = EpisodeProgressStore(progress_file)
            got = reloaded.get("4kvm:https://www.4kvm.net/play/s1")
            self.assertEqual(got.watched_urls, ["https://www.4kvm.net/play/ep1", "https://www.4kvm.net/play/ep2"])
            self.assertEqual(got.last_episode_label, "第 2 集")

            unmarked = reloaded.unmark_watched("4kvm:https://www.4kvm.net/play/s1", "https://www.4kvm.net/play/ep2")
            self.assertEqual(unmarked.watched_urls, ["https://www.4kvm.net/play/ep1"])
            self.assertEqual(unmarked.last_episode_url, "https://www.4kvm.net/play/ep1")

    def test_strip_season_suffix_variants_and_non_seasonal_titles(self) -> None:
        cases = [
            ("庆余年 第二季", "庆余年"),
            ("庆余年第二季", "庆余年"),
            ("三体 第一季", "三体"),
            ("权力的游戏 第八季", "权力的游戏"),
            ("某剧 第12季", "某剧"),
            ("庆余年 (第二季)", "庆余年"),
            ("庆余年（第2季）", "庆余年"),
            ("Dark Season 2", "Dark"),
            ("Dark - Season 02", "Dark"),
            ("Dark (Season 3)", "Dark"),
            ("Dark S02", "Dark"),
            ("Dark S2", "Dark"),
            ("庆余年 S02", "庆余年"),
            ("庆余年", "庆余年"),
            ("流浪地球2", "流浪地球2"),
            ("PS2", "PS2"),
            ("第二十条", "第二十条"),
            ("第二季", ""),
            ("", ""),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(strip_season_suffix(raw), expected)


class CatalogYouTubeAndProgressServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_youtube_uses_gateway_route_resolver_and_invalidates_on_error(self) -> None:
        fake_entries = [{"id": "yt001234567", "title": "演示视频", "channel": "测试号", "duration": 1500}]
        with (
            patch(
                "backend.catalog.providers.youtube._resolve_youtube_route",
                new=AsyncMock(side_effect=[("http://127.0.0.1:7890", "proxy"), (None, "direct")]),
            ),
            patch("backend.catalog.providers.youtube.invalidate_http_route", return_value=1) as mock_inv,
            patch(
                "backend.catalog.providers.youtube._search_youtube_sync",
                side_effect=[TimeoutError("slow proxy"), fake_entries],
            ) as mock_sync,
        ):
            items = await search_youtube("演示", limit=5)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].id, "yt001234567")
            mock_inv.assert_called_once()
            self.assertEqual(mock_sync.call_count, 2)

    async def test_three_source_search_degrades_when_youtube_fails(self) -> None:
        card_4kvm = CatalogCard(id="4kvm:1", source="4kvm", title="三体", detail_url="https://www.4kvm.net/play/1")
        with (
            patch("backend.catalog.service.search_4kvm", new=AsyncMock(return_value=[card_4kvm])),
            patch("backend.catalog.service.search_cilixiong", new=AsyncMock(return_value=[])),
            patch("backend.catalog.service.search_youtube", new=AsyncMock(side_effect=RuntimeError("yt blocked"))),
        ):
            svc = CatalogService(cache_file=None, progress_file=None, check_torrserver=AsyncMock(return_value=True))
            res = await svc.search("三体")
            self.assertEqual(len(res.online_items), 1)
            self.assertEqual(res.youtube_items, [])
            self.assertIn("youtube", res.errors)
            self.assertNotIn("4kvm", res.errors)

        yt_item = CatalogYouTubeItem(id="v1", title="三体解析", url="https://www.youtube.com/watch?v=v1", duration_sec=1400)
        with (
            patch("backend.catalog.service.search_4kvm", new=AsyncMock(return_value=[card_4kvm])),
            patch("backend.catalog.service.search_cilixiong", new=AsyncMock(return_value=[])),
            patch("backend.catalog.service.search_youtube", new=AsyncMock(return_value=[yt_item])),
        ):
            svc_ok = CatalogService(cache_file=None, progress_file=None, check_torrserver=AsyncMock(return_value=True))
            res_ok = await svc_ok.search("三体")
            self.assertEqual(len(res_ok.youtube_items), 1)
            self.assertEqual(res_ok.errors, {})

    async def test_cached_detail_always_overlays_live_watched_progress(self) -> None:
        episodes = [
            CatalogEpisodeItem(id="4kvm:e1", season=1, episode=1, label="第 1 集", url="https://www.4kvm.net/play/e1"),
            CatalogEpisodeItem(id="4kvm:e2", season=1, episode=2, label="第 2 集", url="https://www.4kvm.net/play/e2"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            svc = CatalogService(
                cache_file=None,
                progress_file=Path(tmp) / "episode_progress.json",
                check_torrserver=AsyncMock(return_value=False),
            )
            with (
                patch("backend.catalog.service.validate_public_http_url_async", new=AsyncMock(side_effect=lambda u: u)),
                patch(
                    "backend.catalog.service.fetch_4kvm_detail",
                    new=AsyncMock(return_value=("精彩剧集简介", episodes, [1])),
                ) as mock_4kvm,
                patch("backend.catalog.service.search_cilixiong", new=AsyncMock(return_value=[])),
            ):
                d1 = await svc.resolve_item(title="三体", source="4kvm", detail_url="https://www.4kvm.net/play/s1")
                self.assertEqual(d1.media_kind, "drama")
                self.assertEqual(len(d1.episodes), 2)
                self.assertEqual(d1.watched_episode_urls, [])
                self.assertEqual(mock_4kvm.await_count, 1)

                svc.mark_episode_watched(
                    series_key=d1.series_key,
                    episode_url="https://www.4kvm.net/play/e2",
                    episode_label="第 2 集",
                )
                d2 = await svc.resolve_item(title="三体", source="4kvm", detail_url="https://www.4kvm.net/play/s1")
                self.assertEqual(mock_4kvm.await_count, 1)
                self.assertEqual(d2.watched_episode_urls, ["https://www.4kvm.net/play/e2"])
                self.assertEqual(d2.last_watched_episode_url, "https://www.4kvm.net/play/e2")
                self.assertEqual(d2.last_watched_episode_label, "第 2 集")

    async def test_weak_drama_not_hijacking_and_failed_4kvm_detail_not_cached(self) -> None:
        weak_drama = CatalogCard(
            id="4kvm:d1", source="4kvm", title="风云无间道番外特别剧集篇", detail_url="https://www.4kvm.net/play/d1", media_kind="drama"
        )
        svc = CatalogService(cache_file=None, progress_file=None, check_torrserver=AsyncMock(return_value=False))
        with (
            patch("backend.catalog.service.validate_public_http_url_async", new=AsyncMock(side_effect=lambda u: u)),
            patch("backend.catalog.service.fetch_cilixiong_detail", new=AsyncMock(return_value=([], CilixiongDetailMetadata(synopsis="电影简介")))),
            patch("backend.catalog.service.search_4kvm", new=AsyncMock(return_value=[weak_drama])),
            patch("backend.catalog.service.fetch_4kvm_detail", new=AsyncMock()) as mock_detail,
        ):
            res = await svc.resolve_item(title="无间道", source="cilixiong", detail_url="https://www.cilixiong.org/movie/1.html")
            self.assertEqual(res.episodes, [])
            mock_detail.assert_not_awaited()

        with (
            patch("backend.catalog.service.validate_public_http_url_async", new=AsyncMock(side_effect=lambda u: u)),
            patch("backend.catalog.service.fetch_4kvm_detail", new=AsyncMock(side_effect=RuntimeError("502"))) as mock_fail,
            patch("backend.catalog.service.search_cilixiong", new=AsyncMock(return_value=[])),
        ):
            await svc.resolve_item(title="故障剧", source="4kvm", detail_url="https://www.4kvm.net/play/fail1")
            await svc.resolve_item(title="故障剧", source="4kvm", detail_url="https://www.4kvm.net/play/fail1")
            self.assertEqual(mock_fail.await_count, 2)

    async def test_watched_route_persists_and_rejects_invalid_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            svc = CatalogService(
                cache_file=None,
                progress_file=Path(tmp) / "episode_progress.json",
                check_torrserver=AsyncMock(return_value=False),
            )
            with (
                patch("backend.catalog.routes.catalog_service", svc),
                patch.object(main.dlna_controller, "start", new_callable=AsyncMock),
                patch.object(main.dlna_controller, "stop", new_callable=AsyncMock),
                patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
                patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
                patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
                patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
                patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
                TestClient(main.app) as client,
            ):
                r_bad = client.post(
                    "/api/catalog/watched",
                    json={"series_key": "4kvm:s1", "episode_url": "javascript:alert(1)", "episode_label": "第 1 集"},
                )
                self.assertEqual(r_bad.status_code, 400)

                r_ok = client.post(
                    "/api/catalog/watched",
                    json={
                        "series_key": "4kvm:s1",
                        "episode_url": "https://www.4kvm.net/play/e1",
                        "episode_label": "第 1 集",
                    },
                )
                self.assertEqual(r_ok.status_code, 200)
                body = r_ok.json()
                self.assertEqual(body["watched_urls"], ["https://www.4kvm.net/play/e1"])
                self.assertEqual(body["last_episode_label"], "第 1 集")

                r_unmark = client.post(
                    "/api/catalog/watched",
                    json={
                        "series_key": "4kvm:s1",
                        "episode_url": "https://www.4kvm.net/play/e1",
                        "watched": False,
                    },
                )
                self.assertEqual(r_unmark.status_code, 200)
                self.assertEqual(r_unmark.json()["watched_urls"], [])

    async def test_youtube_paginated_search_and_spa_fallback_routes(self) -> None:
        all_yt = [
            CatalogYouTubeItem(
                id=f"vid_{i:07d}",
                title=f"视频 {i}",
                url=f"https://www.youtube.com/watch?v=vid_{i:07d}",
                duration_sec=1500,
            )
            for i in range(25)
        ]

        async def _fake_yt(query: str, *, limit: int = 18) -> list[CatalogYouTubeItem]:
            return all_yt[:limit]

        svc = CatalogService(cache_file=None, progress_file=None, check_torrserver=AsyncMock(return_value=True))
        with (
            patch("backend.catalog.service.search_4kvm", new=AsyncMock(return_value=[])),
            patch("backend.catalog.service.search_cilixiong", new=AsyncMock(return_value=[])),
            patch("backend.catalog.service.search_youtube", new=AsyncMock(side_effect=_fake_yt)),
        ):
            first = await svc.search("综艺")
            self.assertEqual(len(first.youtube_items), 18)
            self.assertTrue(first.youtube_has_more)

            second = await svc.search_youtube_page("综艺", offset=18, limit=18)
            self.assertEqual(len(second.items), 7)
            self.assertFalse(second.has_more)
            self.assertEqual(second.items[0].id, "vid_0000018")

        with (
            patch("backend.catalog.routes.catalog_service", svc),
            patch("backend.main._is_dev_mode", return_value=True),
            patch.object(main.dlna_controller, "start", new_callable=AsyncMock),
            patch.object(main.dlna_controller, "stop", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
            patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
            TestClient(main.app) as client,
        ):
            r_page = client.get("/api/catalog/search/youtube?q=综艺&offset=18&limit=18")
            self.assertEqual(r_page.status_code, 200)
            self.assertEqual(len(r_page.json()["items"]), 7)
            self.assertEqual(client.get("/search?q=demo").status_code, 200)
            self.assertEqual(client.get("/detail?title=demo").status_code, 200)
            self.assertEqual(client.get("/api/nonexistent").status_code, 404)
            self.assertEqual(client.get("/missing.js").status_code, 404)

    async def test_seasonal_4kvm_drama_falls_back_to_base_title_on_cilixiong(self) -> None:
        s2_magnets = [
            CatalogMagnetItem(
                uri="magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                info_hash="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                display_name="庆余年.第二季.全36集.4K[74.8G]",
                size_label="74.8G",
            )
        ]
        cili_card = CatalogCard(
            id="cilixiong:drama:100",
            source="cilixiong",
            title="庆余年",
            year="2019",
            rating="7.9",
            detail_url="https://www.cilixiong.org/drama/100.html",
            media_kind="drama",
        )
        cili_dark = CatalogCard(
            id="cilixiong:drama:200",
            source="cilixiong",
            title="Dark",
            year="2017",
            rating="8.9",
            detail_url="https://www.cilixiong.org/drama/200.html",
            media_kind="drama",
        )
        seen_queries: list[str] = []

        async def _fake_search_cili(_base_url: str, query: str) -> list[CatalogCard]:
            seen_queries.append(query)
            if query == "庆余年":
                return [cili_card]
            if query in ("Dark Season 2", "Dark"):
                return [cili_dark]
            return []

        svc = CatalogService(cache_file=None, progress_file=None, check_torrserver=AsyncMock(return_value=True))
        with (
            patch("backend.catalog.service.validate_public_http_url_async", new=AsyncMock(side_effect=lambda u: u)),
            patch("backend.catalog.service.fetch_4kvm_detail", new=AsyncMock(return_value=("第二季简介", [], [2]))),
            patch("backend.catalog.service.search_cilixiong", new=AsyncMock(side_effect=_fake_search_cili)),
            patch(
                "backend.catalog.service.fetch_cilixiong_detail",
                new=AsyncMock(return_value=(s2_magnets, CilixiongDetailMetadata(synopsis="庆余年系列完整简介"))),
            ),
        ):
            detail = await svc.resolve_item(
                title="庆余年 第二季",
                source="4kvm",
                detail_url="https://www.4kvm.net/play/qyn2",
                year="2024",
            )
            self.assertEqual(seen_queries, ["庆余年 第二季", "庆余年"])
            self.assertEqual(len(detail.magnet_links), 1)
            self.assertEqual(detail.magnet_links[0].size_label, "74.8G")
            self.assertEqual(detail.rating, "7.9")
            self.assertEqual(detail.year, "2024")
            self.assertEqual(detail.synopsis, "庆余年系列完整简介")

            # Score < 45 on full seasonal title ("Dark Season 2" 2019 vs "Dark" 2017 scores 43) also falls back cleanly
            seen_queries.clear()
            dark_detail = await svc.resolve_item(
                title="Dark Season 2",
                source="4kvm",
                detail_url="https://www.4kvm.net/play/dark2",
                year="2019",
            )
            self.assertEqual(seen_queries, ["Dark Season 2", "Dark"])
            self.assertEqual(len(dark_detail.magnet_links), 1)
            self.assertEqual(dark_detail.rating, "8.9")

            # Non-seasonal title returning no match should not issue a duplicate search
            seen_queries.clear()
            miss = await svc.resolve_item(
                title="冷门新剧",
                source="4kvm",
                detail_url="https://www.4kvm.net/play/unknown",
                year="2025",
            )
            self.assertEqual(seen_queries, ["冷门新剧"])
            self.assertEqual(miss.magnet_links, [])

    async def test_search_history_persistence_dedup_and_routes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist_file = Path(tmp) / "search_history.json"
            svc = CatalogService(
                cache_file=None,
                progress_file=None,
                search_history_file=hist_file,
                check_torrserver=AsyncMock(return_value=True),
            )
            with (
                patch("backend.catalog.service.search_4kvm", new=AsyncMock(return_value=[])),
                patch("backend.catalog.service.search_cilixiong", new=AsyncMock(return_value=[])),
                patch("backend.catalog.service.search_youtube", new=AsyncMock(return_value=[])),
            ):
                await svc.search("庆余年")
                await svc.search("Interstellar")
                await svc.search("interstellar")

            reloaded = CatalogService(
                cache_file=None,
                progress_file=None,
                search_history_file=hist_file,
                check_torrserver=AsyncMock(return_value=True),
            )
            listed = reloaded.list_search_history()
            self.assertEqual([it.query for it in listed.items], ["interstellar", "庆余年"])

            with (
                patch("backend.catalog.routes.catalog_service", reloaded),
                patch.object(main.dlna_controller, "start", new_callable=AsyncMock),
                patch.object(main.dlna_controller, "stop", new_callable=AsyncMock),
                patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
                patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
                patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
                patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
                patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
                TestClient(main.app) as client,
            ):
                r_get = client.get("/api/catalog/search-history")
                self.assertEqual(r_get.status_code, 200)
                self.assertEqual([it["query"] for it in r_get.json()["items"]], ["interstellar", "庆余年"])

                r_del_one = client.delete("/api/catalog/search-history?q=庆余年")
                self.assertEqual(r_del_one.status_code, 200)
                self.assertEqual([it["query"] for it in r_del_one.json()["items"]], ["interstellar"])

                r_del_all = client.delete("/api/catalog/search-history")
                self.assertEqual(r_del_all.status_code, 200)
                self.assertEqual(r_del_all.json()["items"], [])


if __name__ == "__main__":
    unittest.main()
