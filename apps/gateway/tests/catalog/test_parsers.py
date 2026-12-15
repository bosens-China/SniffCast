"""Unit tests for 4kvm and Cilixiong HTML parsers and title matching helpers."""

from __future__ import annotations

import unittest

from backend.catalog.models import (
    DEFAULT_4KVM_URL,
    normalize_site_url,
    proxy_poster_url,
    title_match_score,
)
from backend.catalog.providers.cilixiong import (
    parse_cilixiong_cards_html,
    parse_cilixiong_detail_magnets_html,
)
from backend.catalog.providers.fourkvm import parse_4kvm_hot_html, parse_4kvm_search_html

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
        hot = parse_4kvm_hot_html(SAMPLE_4KVM_HOME, "https://www.4kvm.net")
        self.assertEqual(len(hot), 2)
        self.assertEqual(hot[0].id, "4kvm:ch18b7xgb")
        self.assertEqual(hot[0].title, "吞噬星空")
        self.assertEqual(hot[0].badge, "更新至254集")
        self.assertEqual(hot[0].media_kind, "drama")
        self.assertIn("poster1.jpg", hot[0].poster_url)
        self.assertEqual(hot[1].title, "流浪地球2")
        self.assertEqual(hot[1].year, "2023")
        self.assertEqual(hot[1].detail_url, "https://www.4kvm.net/play/ch0nvstnc")

        searched = parse_4kvm_search_html(SAMPLE_4KVM_HOME, "https://www.4kvm.net")
        self.assertEqual(len(searched), 3)
        self.assertEqual(searched[2].badge, "VIP")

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


if __name__ == "__main__":
    unittest.main()
