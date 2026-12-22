"""Unit tests for 4kvm and Cilixiong HTML parsers and title matching helpers."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from backend.catalog.models import (
    DEFAULT_4KVM_URL,
    normalize_site_url,
    proxy_poster_url,
    title_match_score,
)
from backend.catalog.providers.cilixiong import (
    DEFAULT_TOP250_PAGE_SIZE,
    fetch_cilixiong_imdb_top250,
    fetch_cilixiong_top250,
    parse_cilixiong_cards_html,
    parse_cilixiong_detail_magnets_html,
    parse_cilixiong_monthly_hot_html,
)
from backend.catalog.providers.fourkvm import (
    parse_4kvm_hot_html,
    parse_4kvm_search_html,
    parse_4kvm_section_html,
)

SAMPLE_4KVM_HOME = """
<section>
  <h2>今天热播</h2>
  <div class="movie-card">
    <a href="/play/ch18b7xgb">
      <img data-src="https://img.example.com/poster1.jpg?a=1&amp;b=2" src="/static/images/placeholder-dark.svg" alt="吞噬星空" />
      <span>更新至254集</span>
      <h3>吞噬星空</h3>
    </a>
    <a href="/play/ch18b7xgb">
      <img src="/static/images/placeholder-dark.svg" alt="吞噬星空" />
      <h3>吞噬星空</h3>
    </a>
  </div>
  <div class="movie-card">
    <a href="/play/ch0nvstnc">
      <img data-src="/uploads/earth2.jpg" alt="流浪地球2" />
      <div>2023</div>
      <h3>流浪地球2</h3>
    </a>
  </div>
  <h2>vip影片</h2>
  <div class="movie-card">
    <a href="/play/viponly1">
      <img data-src="https://img.example.com/vip.jpg" alt="VIP独享" />
      <span>VIP</span>
      <h3>VIP独享</h3>
    </a>
  </div>
</section>
"""

SAMPLE_CILIXIONG_TOP = """
<div class="row">
  <div class="col">
    <a href="/movie/1.html">
      <div class="card-img" style="background-image: url('https://i.example.com/1.webp');"></div>
      <div class="card-body">
        <h2>肖申克的救赎</h2>
        <ul>
          <li><span class="rank bg-success p-1">9.7</span></li>
          <li class="small">1994</li>
        </ul>
      </div>
    </a>
  </div>
  <div class="col">
    <a href="/drama/42.html">
      <div class="card-img" style="background-image: url('/images/42.jpg');"></div>
      <div class="card-body">
        <h2>漫长的季节</h2>
        <ul>
          <li><span class="rank bg-success p-1">9.4</span></li>
          <li class="small">2023</li>
        </ul>
      </div>
    </a>
  </div>
</div>
<ul class="pagination">
  <li><a class="page-link" href="/top250/index_2.html">2</a></li>
  <li><a class="page-link" href="/top250/index_16.html">尾页</a></li>
</ul>
"""

SAMPLE_CILIXIONG_DETAIL = """
<div class="mv_down">
  <div>
    <a href="magnet:?xt=urn:btih:5953ad5284d10d48edb2a3f0b2e665b082d16959">The.Wandering.Earth.II.2023.1080p[3.48G]</a>
    <a href="/magnet.php?url=magnet:?xt=urn:btih:5953ad5284d10d48edb2a3f0b2e665b082d16959">详情</a>
  </div>
  <div>
    <a href="magnet:?xt=urn:btih:5953AD5284D10D48EDB2A3F0B2E665B082D16959">Duplicate Hash Should Be Ignored</a>
  </div>
  <div>
    <a href="magnet:?xt=urn:btih:b40ccf8a5f65dd9363ae24bd716fe01a567bc444">The.Wandering.Earth.II.2023.2160p.4K 12.6GB</a>
  </div>
</div>
"""


class CatalogParserTests(unittest.TestCase):
    def test_url_and_title_helpers(self) -> None:
        self.assertEqual(normalize_site_url("4kvm.example.com/", DEFAULT_4KVM_URL), "https://4kvm.example.com")
        self.assertEqual(normalize_site_url("   ", DEFAULT_4KVM_URL), DEFAULT_4KVM_URL)
        self.assertEqual(proxy_poster_url("javascript:alert(1)"), "")
        self.assertTrue(proxy_poster_url("https://img.example.com/a.jpg").startswith("/api/catalog/poster?url="))

        exact = title_match_score("流浪地球2", "流浪地球2", "2023", "2023")
        roman = title_match_score("流浪地球Ⅱ", "流浪地球2", "2023", "2023")
        partial = title_match_score("流浪地球2", "流浪地球2：再次冒险", "2023", "2024")
        self.assertEqual(exact, roman)
        self.assertGreater(exact, partial)
        self.assertEqual(title_match_score("流浪地球", "肖申克的救赎"), 0)

    def test_parse_4kvm_hot_and_search(self) -> None:
        hot_limited = parse_4kvm_hot_html(SAMPLE_4KVM_HOME, "https://www.4kvm.net", limit=2)
        self.assertEqual(len(hot_limited), 2)
        self.assertEqual(hot_limited[0].id, "4kvm:ch18b7xgb")
        self.assertEqual(hot_limited[0].title, "吞噬星空")
        self.assertEqual(hot_limited[0].badge, "更新至254集")
        self.assertEqual(hot_limited[0].media_kind, "drama")
        self.assertIn("poster1.jpg", hot_limited[0].poster_url)
        self.assertEqual(hot_limited[1].title, "流浪地球2")
        self.assertEqual(hot_limited[1].year, "2023")
        self.assertEqual(hot_limited[1].detail_url, "https://www.4kvm.net/play/ch0nvstnc")

        hot_backfilled = parse_4kvm_hot_html(SAMPLE_4KVM_HOME, "https://www.4kvm.net")
        self.assertEqual([c.id for c in hot_backfilled], ["4kvm:ch18b7xgb", "4kvm:ch0nvstnc", "4kvm:viponly1"])

        searched = parse_4kvm_search_html(SAMPLE_4KVM_HOME, "https://www.4kvm.net")
        self.assertEqual(len(searched), 3)
        self.assertEqual(searched[2].badge, "VIP")

        season_html = '<a href="/play/qyn2"><img data-src="https://img.example.com/q.jpg" alt="庆余年 第二季" /><h3>庆余年 第二季</h3></a>'
        season_cards = parse_4kvm_search_html(season_html, "https://www.4kvm.net")
        self.assertEqual(len(season_cards), 1)
        self.assertEqual(season_cards[0].media_kind, "drama")

    def test_parse_4kvm_hot_prioritizes_trending_and_backfills_to_50(self) -> None:
        def _card_html(play_id: str, title: str) -> str:
            return (
                f'<div class="movie-card"><a href="/play/{play_id}">'
                f'<img data-src="https://img.example.com/{play_id}.jpg" alt="{title}" />'
                f"<h3>{title}</h3></a></div>"
            )

        pre_cards = "".join(_card_html(f"pre{i}", f"前置片{i}") for i in range(1, 21))
        dup_cards = "".join(_card_html(f"hot{i}", f"热播片{i}") for i in range(1, 4))
        hot_cards = "".join(_card_html(f"hot{i}", f"热播片{i}") for i in range(1, 21))
        post_cards = "".join(_card_html(f"post{i}", f"推荐片{i}") for i in range(1, 26))
        page_html = f"<section><h2>首页推荐</h2>{pre_cards}{dup_cards}<h2>今天热播</h2>{hot_cards}<h2>vip影片</h2>{post_cards}</section>"

        cards = parse_4kvm_hot_html(page_html, "https://www.4kvm.net")
        self.assertEqual(len(cards), 50)
        self.assertEqual([c.id for c in cards[:20]], [f"4kvm:hot{i}" for i in range(1, 21)])
        self.assertEqual(len({c.id for c in cards}), 50)
        self.assertEqual(cards[20].id, "4kvm:pre1")

    def test_parse_cilixiong_cards_and_magnets(self) -> None:
        cards, max_page = parse_cilixiong_cards_html(SAMPLE_CILIXIONG_TOP, "https://www.cilixiong.org")
        self.assertEqual(max_page, 16)
        self.assertEqual(len(cards), 2)
        self.assertEqual(cards[0].id, "cilixiong:movie:1")
        self.assertEqual(cards[0].title, "肖申克的救赎")
        self.assertEqual(cards[0].rating, "9.7")
        self.assertEqual(cards[0].year, "1994")
        self.assertEqual(cards[0].detail_url, "https://www.cilixiong.org/movie/1.html")
        self.assertEqual(cards[1].media_kind, "drama")
        self.assertIn("cilixiong.org%2Fimages%2F42.jpg", cards[1].poster_url)

        magnets = parse_cilixiong_detail_magnets_html(SAMPLE_CILIXIONG_DETAIL)
        self.assertEqual(len(magnets), 2)
        self.assertEqual(magnets[0].info_hash, "5953ad5284d10d48edb2a3f0b2e665b082d16959")
        self.assertEqual(magnets[0].size_label, "3.48G")
        self.assertEqual(magnets[1].size_label, "12.6GB")


def _make_cilixiong_page(ids: list[int], max_page: int) -> str:
    cards = "".join(
        f'<a href="/movie/{i}.html">'
        f'<div class="card-img" style="background-image: url(\'https://i.example.com/{i}.jpg\');"></div>'
        f"<h2>影片{i}</h2><span class=\"rank\">9.0</span><li>2023</li></a>"
        for i in ids
    )
    return f'<div class="row">{cards}</div><a href="/top250/index_{max_page}.html">尾页</a>'


class CilixiongTop250FetchTests(unittest.IsolatedAsyncioTestCase):
    async def test_merges_two_upstream_pages_to_50_and_halves_total_pages(self) -> None:
        self.assertEqual(DEFAULT_TOP250_PAGE_SIZE, 50)
        page1_html = _make_cilixiong_page(list(range(1, 27)), max_page=16)
        page2_html = _make_cilixiong_page([25, 26, *range(27, 53)], max_page=16)
        fetched_urls: list[str] = []

        async def _fake_fetch(url: str, **_kwargs: object) -> str:
            fetched_urls.append(url)
            if url.endswith("/top250/"):
                return page1_html
            if url.endswith("/top250/index_2.html"):
                return page2_html
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("backend.catalog.providers.cilixiong.fetch_html", new=AsyncMock(side_effect=_fake_fetch)):
            cards, has_more, total_pages, partial = await fetch_cilixiong_top250("https://www.cilixiong.org", page=1)

        self.assertEqual(fetched_urls, ["https://www.cilixiong.org/top250/", "https://www.cilixiong.org/top250/index_2.html"])
        self.assertEqual(len(cards), 50)
        self.assertEqual(len({c.id for c in cards}), 50)
        self.assertEqual(cards[0].id, "cilixiong:movie:1")
        self.assertEqual(cards[-1].id, "cilixiong:movie:50")
        self.assertEqual(total_pages, 8)
        self.assertTrue(has_more)
        self.assertFalse(partial)

    async def test_degrades_gracefully_when_second_upstream_page_fails(self) -> None:
        page1_html = _make_cilixiong_page(list(range(1, 26)), max_page=10)

        async def _fake_fetch(url: str, **_kwargs: object) -> str:
            if url.endswith("/top250/"):
                return page1_html
            raise RuntimeError("upstream timeout")

        with patch("backend.catalog.providers.cilixiong.fetch_html", new=AsyncMock(side_effect=_fake_fetch)):
            cards, has_more, total_pages, partial = await fetch_cilixiong_top250("https://www.cilixiong.org", page=1)

        self.assertEqual(len(cards), 25)
        self.assertEqual(total_pages, 5)
        self.assertTrue(has_more)
        self.assertTrue(partial)

    async def test_out_of_range_logical_page_returns_empty_without_fetching(self) -> None:
        mock_fetch = AsyncMock()
        with patch("backend.catalog.providers.cilixiong.fetch_html", new=mock_fetch):
            cards, has_more, total_pages, partial = await fetch_cilixiong_top250("https://www.cilixiong.org", page=16)

        self.assertEqual(cards, [])
        self.assertFalse(has_more)
        self.assertEqual(total_pages, 15)
        self.assertFalse(partial)
        mock_fetch.assert_not_awaited()

    async def test_imdb_top250_and_monthly_hot_and_4kvm_section_parsers(self) -> None:
        imdb_html = _make_cilixiong_page(list(range(1, 17)), max_page=16).replace("/top250/", "/s/imdbtop250/")
        with patch("backend.catalog.providers.cilixiong.fetch_html", new=AsyncMock(return_value=imdb_html)):
            cards, has_more, total_pages, partial = await fetch_cilixiong_imdb_top250("https://www.cilixiong.org", page=1)
        self.assertEqual(len(cards), 16)
        self.assertEqual(total_pages, 8)
        self.assertTrue(has_more)
        self.assertFalse(partial)

        home_html = (
            '<a href="/drama/4775.html"><div style="background-image: url(\'https://i.example.com/4775.jpg\');"></div>'
            '<h2>幻视任务</h2><span class="rank">8.8</span><li>2026</li></a>'
            '<h3>月度排行榜</h3><a href="/drama/4775.html">幻视任务</a><a href="/movie/9999.html">新片A</a>'
            '<h3>高分榜单</h3><a href="/movie/1.html">忽略我</a>'
        )
        monthly = parse_cilixiong_monthly_hot_html(home_html, "https://www.cilixiong.org")
        self.assertEqual([c.title for c in monthly], ["幻视任务", "新片A"])
        self.assertIn("4775.jpg", monthly[0].poster_url)

        section_html = (
            '<h2>观看历史</h2><a href="/play/hist1"><h3>历史旧片</h3></a>'
            '<h2>最新上架</h2><a href="/play/new1"><h3>新上映电影</h3><span>HD</span></a>'
        )
        sec_cards = parse_4kvm_section_html(section_html, "https://www.4kvm.net", marker="最新上架")
        self.assertEqual([c.title for c in sec_cards], ["新上映电影"])


if __name__ == "__main__":
    unittest.main()
