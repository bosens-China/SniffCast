"""Tests for CatalogService caching, partial degradation, cross-source resolution, and FastAPI routes."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.catalog.models import CatalogCard, CatalogMagnetItem
from backend.catalog.providers.cilixiong import CilixiongDetailMetadata
from backend.catalog.providers.http import fetch_html, fetch_image_bytes, probe_site_reachability
from backend.catalog.service import CatalogService
from backend.main import app
from backend.network.cache import RouteDecision
from backend.sniff.models import SsrfBlockedError


def _card(source: str, cid: str, title: str, url: str, year: str = "2023", rating: str = "") -> CatalogCard:
    return CatalogCard(
        id=cid,
        source="4kvm" if source == "4kvm" else "cilixiong",
        title=title,
        year=year,
        rating=rating,
        detail_url=url,
    )


class CatalogServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_feed_disk_cache_and_stale_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "catalog_cache.json"
            sample_cards = [_card("cilixiong", "cilixiong:movie:1", "肖申克的救赎", "https://www.cilixiong.org/movie/1.html", "1994", "9.7")]

            with patch(
                "backend.catalog.providers.fetch_cilixiong_top250",
                new=AsyncMock(return_value=(sample_cards, True, 11, False)),
            ) as mock_fetch:
                svc = CatalogService(cache_file=cache_file, check_torrserver=AsyncMock(return_value=False))
                res1 = await svc.get_feed("douban_top250", page=1)
                self.assertFalse(res1.cached)
                self.assertTrue(res1.has_more)
                self.assertEqual(res1.total_pages, 11)
                self.assertFalse(res1.torrserver_available)
                self.assertEqual(len(res1.items), 1)
                self.assertEqual(mock_fetch.await_count, 1)

                # New instance loads from disk cache without hitting upstream
                svc2 = CatalogService(cache_file=cache_file, check_torrserver=AsyncMock(return_value=True))
                res2 = await svc2.get_feed("douban_top250", page=1)
                self.assertTrue(res2.cached)
                self.assertEqual(res2.total_pages, 11)
                self.assertTrue(res2.torrserver_available)
                self.assertEqual(res2.items[0].title, "肖申克的救赎")
                self.assertEqual(mock_fetch.await_count, 1)

            # Force refresh failure falls back to cached items with an error notice
            with patch(
                "backend.catalog.providers.fetch_cilixiong_top250",
                new=AsyncMock(side_effect=RuntimeError("upstream down")),
            ):
                res3 = await svc2.get_feed("douban_top250", page=1, refresh=True)
                self.assertTrue(res3.cached)
                self.assertEqual(res3.total_pages, 11)
                self.assertEqual(len(res3.items), 1)
                self.assertIn("缓存", res3.error or "")

            hot_cards = [_card("4kvm", "4kvm:hot1", "热播片", "https://www.4kvm.net/play/hot1")]
            with patch("backend.catalog.providers.fetch_4kvm_hot", new=AsyncMock(return_value=hot_cards)) as mock_hot:
                res_hot = await svc2.get_feed("hot", page=1)
                self.assertEqual(len(res_hot.items), 1)
                mock_hot.assert_awaited_once()
                self.assertIsNotNone(mock_hot.await_args)
                assert mock_hot.await_args is not None
                self.assertEqual(mock_hot.await_args.kwargs.get("limit"), 50)
                self.assertIn(":p50:", cache_file.read_text(encoding="utf-8"))

            # Partial degraded feed is returned immediately without poisoning the 6-hour disk cache
            with patch(
                "backend.catalog.providers.fetch_cilixiong_top250",
                new=AsyncMock(return_value=(sample_cards, True, 8, True)),
            ) as mock_partial:
                res_partial1 = await svc2.get_feed("douban_top250", page=2)
                self.assertFalse(res_partial1.cached)
                self.assertEqual(len(res_partial1.items), 1)
                self.assertEqual(res_partial1.total_pages, 8)

                res_partial2 = await svc2.get_feed("douban_top250", page=2)
                self.assertFalse(res_partial2.cached)
                self.assertEqual(mock_partial.await_count, 2)
                self.assertNotIn("douban_top250:p50:2:", cache_file.read_text(encoding="utf-8"))

    async def test_search_degrades_gracefully_when_one_source_fails(self) -> None:
        online = [_card("4kvm", "4kvm:abc", "流浪地球2", "https://www.4kvm.net/play/abc")]
        with (
            patch("backend.catalog.service.search_4kvm", new=AsyncMock(return_value=online)),
            patch("backend.catalog.service.search_cilixiong", new=AsyncMock(side_effect=RuntimeError("timeout"))),
            patch("backend.catalog.service.search_youtube", new=AsyncMock(return_value=[])),
        ):
            svc = CatalogService(cache_file=None, progress_file=None, check_torrserver=AsyncMock(return_value=True))
            res = await svc.search("流浪地球2")
            self.assertEqual(len(res.online_items), 1)
            self.assertEqual(len(res.magnet_items), 0)
            self.assertEqual(len(res.youtube_items), 0)
            self.assertIn("cilixiong", res.errors)
            self.assertNotIn("4kvm", res.errors)

    async def test_resolve_from_cilixiong_pairs_4kvm_online_and_magnets(self) -> None:
        magnets = [
            CatalogMagnetItem(
                uri="magnet:?xt=urn:btih:5953ad5284d10d48edb2a3f0b2e665b082d16959",
                info_hash="5953ad5284d10d48edb2a3f0b2e665b082d16959",
                display_name="Wandering.Earth.2.1080p[3.48G]",
                size_label="3.48G",
            )
        ]
        kvm_matches = [
            _card("4kvm", "4kvm:1", "流浪地球", "https://www.4kvm.net/play/1", "2019"),
            _card("4kvm", "4kvm:2", "流浪地球2", "https://www.4kvm.net/play/2", "2023"),
        ]
        with (
            patch("backend.catalog.service.validate_public_http_url_async", new=AsyncMock(side_effect=lambda u: u)),
            patch(
                "backend.catalog.service.fetch_cilixiong_detail",
                new=AsyncMock(return_value=(magnets, CilixiongDetailMetadata(synopsis="太阳即将毁灭"))),
            ),
            patch("backend.catalog.service.search_4kvm", new=AsyncMock(return_value=kvm_matches)),
            patch("backend.catalog.service.fetch_4kvm_detail", new=AsyncMock(return_value=("", [], []))),
        ):
            svc = CatalogService(cache_file=None, progress_file=None, check_torrserver=AsyncMock(return_value=False))
            detail = await svc.resolve_item(
                title="流浪地球2",
                source="cilixiong",
                detail_url="https://www.cilixiong.org/movie/2959.html",
                year="2023",
                rating="8.3",
            )
            self.assertEqual(detail.online_items[0].title, "流浪地球2")
            self.assertEqual(len(detail.magnet_links), 1)
            self.assertEqual(detail.synopsis, "太阳即将毁灭")
            self.assertFalse(detail.torrserver_available)

    async def test_resolve_rejects_mismatched_origin_and_empty_title(self) -> None:
        svc = CatalogService(cache_file=None, check_torrserver=AsyncMock(return_value=False))
        with patch("backend.catalog.service.validate_public_http_url_async", new=AsyncMock(side_effect=lambda u: u)):
            with self.assertRaises(ValueError):
                await svc.resolve_item(
                    title="Test",
                    source="cilixiong",
                    detail_url="https://other.example.com/movie/1.html",
                )
            with self.assertRaises(ValueError):
                await svc.resolve_item(
                    title="",
                    source="",
                    detail_url="https://other.example.com/movie/1.html",
                )

    async def test_resolve_item_source_only_skips_cross_site_lookup(self) -> None:
        svc = CatalogService(cache_file=None, progress_file=None, check_torrserver=AsyncMock(return_value=True))
        with (
            patch("backend.catalog.service.validate_public_http_url_async", new=AsyncMock(side_effect=lambda u: u)),
            patch("backend.catalog.service.fetch_4kvm_detail", new=AsyncMock(return_value=("4k简介", [], []))) as m_4k,
            patch("backend.catalog.service.search_cilixiong", new=AsyncMock()) as m_cili_search,
            patch("backend.catalog.service.fetch_cilixiong_detail", new=AsyncMock(return_value=([], type("M", (), {"synopsis": "", "release_date": "", "aliases": "", "cast": [], "tags": []})()))) as m_cili_detail,
            patch("backend.catalog.service.search_4kvm", new=AsyncMock()) as m_4k_search,
        ):
            r_4k = await svc.resolve_item(
                title="复仇者联盟", source="4kvm", detail_url="https://www.4kvm.net/play/ch3afggsy", mode="source_only"
            )
            m_4k.assert_awaited_once()
            m_cili_search.assert_not_awaited()
            self.assertEqual(r_4k.magnet_links, [])
            self.assertEqual(len(r_4k.online_items), 1)

            r_cili = await svc.resolve_item(
                title="复仇者联盟", source="cilixiong", detail_url="https://www.cilixiong.org/movie/1108.html", mode="source_only"
            )
            m_cili_detail.assert_awaited_once()
            m_4k_search.assert_not_awaited()
            self.assertEqual(r_cili.online_items, [])

    async def test_poster_http_blocks_svg_and_private_redirects(self) -> None:
        direct = RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="test")

        class _FakeStreamResp:
            def __init__(self, status_code: int, headers: dict[str, str], url: str, body: bytes = b"") -> None:
                self.status_code = status_code
                self.headers = headers
                self.url = url
                self._body = body

            async def __aenter__(self) -> _FakeStreamResp:
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

            def raise_for_status(self) -> None:
                return None

            async def aiter_bytes(self, chunk_size: int = 65536):
                if self._body:
                    yield self._body

        class _FakeClient:
            def __init__(self, resp: _FakeStreamResp) -> None:
                self._resp = resp

            async def __aenter__(self) -> _FakeClient:
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

            def stream(self, *_args: object, **_kwargs: object) -> _FakeStreamResp:
                return self._resp

        svg_resp = _FakeStreamResp(200, {"content-type": "image/svg+xml"}, "https://img.example.com/x.svg", b"<svg/>")
        with (
            patch("backend.catalog.providers.http.validate_public_http_url_async", new=AsyncMock(side_effect=lambda u: u)),
            patch("backend.catalog.providers.http.select_http_route", new=AsyncMock(return_value=direct)),
            patch("backend.catalog.providers.http.httpx.AsyncClient", return_value=_FakeClient(svg_resp)),
        ):
            with self.assertRaises(ValueError):
                await fetch_image_bytes("https://img.example.com/x.svg")

        redir_resp = _FakeStreamResp(302, {"location": "http://127.0.0.1:8090/torrents"}, "https://img.example.com/r")
        async def _check_url(u: str) -> str:
            if "127.0.0.1" in u:
                raise SsrfBlockedError("blocked")
            return u

        with (
            patch("backend.catalog.providers.http.validate_public_http_url_async", new=AsyncMock(side_effect=_check_url)),
            patch("backend.catalog.providers.http.select_http_route", new=AsyncMock(return_value=direct)),
            patch("backend.catalog.providers.http.httpx.AsyncClient", return_value=_FakeClient(redir_resp)),
        ):
            with self.assertRaises(SsrfBlockedError):
                await fetch_image_bytes("https://img.example.com/r")

    async def test_fetch_html_post_302_to_get_and_blocks_private_redirect(self) -> None:
        direct = RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="test")
        seen_calls: list[tuple[str, str, object]] = []

        class _FakeHtmlResp:
            def __init__(self, status_code: int, headers: dict[str, str], url: str, body: bytes = b"") -> None:
                self.status_code = status_code
                self.headers = headers
                self.url = url
                self.charset_encoding = "utf-8"
                self._body = body

            async def __aenter__(self) -> _FakeHtmlResp:
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

            def raise_for_status(self) -> None:
                return None

            async def aiter_bytes(self, chunk_size: int = 65536):
                if self._body:
                    yield self._body

        responses = [
            _FakeHtmlResp(302, {"location": "/e/search/result/?searchid=7"}, "https://www.cilixiong.org/e/search/index.php"),
            _FakeHtmlResp(200, {}, "https://www.cilixiong.org/e/search/result/?searchid=7", b"<html>ok</html>"),
        ]

        class _SeqClient:
            async def __aenter__(self) -> _SeqClient:
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

            def stream(self, method: str, url: str, **kwargs: object) -> _FakeHtmlResp:
                seen_calls.append((method, url, kwargs.get("data")))
                return responses.pop(0)

        async def _check_url(u: str) -> str:
            if "127.0.0.1" in u:
                raise SsrfBlockedError("blocked")
            return u

        with (
            patch("backend.catalog.providers.http.validate_public_http_url_async", new=AsyncMock(side_effect=_check_url)),
            patch("backend.catalog.providers.http.select_http_route", new=AsyncMock(return_value=direct)),
            patch("backend.catalog.providers.http.httpx.AsyncClient", return_value=_SeqClient()),
        ):
            html_out = await fetch_html(
                "https://www.cilixiong.org/e/search/index.php",
                method="POST",
                data={"keyboard": "流浪地球"},
            )
            self.assertEqual(html_out, "<html>ok</html>")
            self.assertEqual(seen_calls[0][0], "POST")
            self.assertEqual(seen_calls[1], ("GET", "https://www.cilixiong.org/e/search/result/?searchid=7", None))

        responses.append(_FakeHtmlResp(302, {"location": "http://127.0.0.1:8090/settings"}, "https://evil.example.com/a"))
        with (
            patch("backend.catalog.providers.http.validate_public_http_url_async", new=AsyncMock(side_effect=_check_url)),
            patch("backend.catalog.providers.http.select_http_route", new=AsyncMock(return_value=direct)),
            patch("backend.catalog.providers.http.httpx.AsyncClient", return_value=_SeqClient()),
        ):
            with self.assertRaises(SsrfBlockedError):
                await fetch_html("https://evil.example.com/a")

    async def test_probe_site_reachability_skips_redundant_retry_without_proxy(self) -> None:
        no_proxy = RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="no_system_proxy")
        import httpx

        class _FailClient:
            def __init__(self, **_kwargs: object) -> None:
                pass

            async def __aenter__(self) -> _FailClient:
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

            def stream(self, *_args: object, **_kwargs: object) -> None:
                raise httpx.ConnectTimeout("timed out")

        with (
            patch("backend.catalog.providers.http.validate_public_http_url_async", new=AsyncMock(side_effect=lambda u: u)),
            patch("backend.catalog.providers.http.select_http_route", new=AsyncMock(return_value=no_proxy)),
            patch("backend.catalog.providers.http.httpx.AsyncClient", _FailClient),
            patch("backend.catalog.providers.http.invalidate_http_route", return_value=1) as mock_inv,
        ):
            res = await probe_site_reachability("https://www.4kvm.net", timeout_sec=1.0)
            self.assertFalse(res["ok"])
            self.assertEqual(res["error"], "连接超时")
            mock_inv.assert_not_called()


class CatalogRoutesTests(unittest.TestCase):
    def test_routes_validation_config_and_poster_proxy(self) -> None:
        with TestClient(app) as client:
            r_empty = client.get("/api/catalog/search", params={"q": "   "})
            self.assertEqual(r_empty.status_code, 400)

            r_bad_src = client.get("/api/catalog/resolve", params={"title": "Test", "source": "unknown"})
            self.assertEqual(r_bad_src.status_code, 400)

            r_bad_cfg = client.post("/api/config", json={"catalog_4kvm_url": "http://127.0.0.1:8000"})
            self.assertEqual(r_bad_cfg.status_code, 400)

            r_bad_cfg2 = client.post("/api/config", json={"catalog_cilixiong_url": "https://user:pass@example.com"})
            self.assertEqual(r_bad_cfg2.status_code, 400)

            with patch(
                "backend.catalog.routes.catalog_service.get_poster",
                new=AsyncMock(side_effect=SsrfBlockedError("blocked")),
            ):
                r_ssrf = client.get("/api/catalog/poster", params={"url": "http://127.0.0.1/secret.png"})
                self.assertEqual(r_ssrf.status_code, 400)

            with patch(
                "backend.catalog.routes.catalog_service.get_poster",
                new=AsyncMock(return_value=(b"\x89PNG\r\n\x1a\n", "image/png")),
            ):
                r_img = client.get("/api/catalog/poster", params={"url": "https://img.example.com/p.png"})
                self.assertEqual(r_img.status_code, 200)
                self.assertEqual(r_img.headers["content-type"], "image/png")
                self.assertIn("max-age=86400", r_img.headers["cache-control"])
                self.assertEqual(r_img.headers["x-content-type-options"], "nosniff")
                self.assertIn("sandbox", r_img.headers["content-security-policy"])

            with patch(
                "backend.catalog.routes.probe_site_reachability",
                new=AsyncMock(
                    side_effect=[
                        {"ok": False, "status_code": None, "latency_ms": None, "route": "direct", "error": "连接超时"},
                        {"ok": True, "status_code": 200, "latency_ms": 120.5, "route": "direct", "error": None},
                        {"ok": False, "status_code": 403, "latency_ms": 80.0, "route": "proxy", "error": "访问被拒绝 (HTTP 403)"},
                    ]
                ),
            ):
                r_conn = client.get("/api/catalog/connectivity")
                self.assertEqual(r_conn.status_code, 200)
                payload = r_conn.json()
                self.assertFalse(payload["all_ok"])
                self.assertEqual([s["id"] for s in payload["sources"]], ["4kvm", "cilixiong", "youtube"])
                self.assertEqual(payload["sources"][0]["error"], "连接超时")
                self.assertTrue(payload["sources"][1]["ok"])
                self.assertEqual(payload["sources"][2]["status_code"], 403)


if __name__ == "__main__":
    unittest.main()
