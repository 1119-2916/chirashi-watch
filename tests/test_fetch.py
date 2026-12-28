import unittest
from pathlib import Path

from chirashi_watch.fetch import (
    FetchError,
    encode_url,
    fetch_store,
    parse_leaflet_periods,
    parse_period_text,
    parse_shop_page,
)

FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class ParseShopPageTest(unittest.TestCase):
    def setUp(self):
        self.flyers = parse_shop_page(read_fixture("shop_page.html"))

    def test_groups_pages_by_title_and_updated_label(self):
        self.assertEqual([f.title for f in self.flyers],
                         ["年末の大市", "お買得商品", "年末年始営業時間のご案内"])
        self.assertEqual([p.leaflet_id for p in self.flyers[0].pages],
                         ["9001", "9002"])

    def test_dedupes_carousel_clones(self):
        # leaflet 9001 はフィクスチャ内に2回現れるが1ページとして数える
        self.assertEqual(len(self.flyers[0].pages), 2)

    def test_image_url_is_high_resolution(self):
        self.assertEqual(
            self.flyers[0].pages[0].image_url,
            "https://image.tokubai.co.jp/images/bargain_office_leaflets/w=2400/7001.jpg",
        )

    def test_free_text_description_is_kept_as_label(self):
        self.assertEqual(self.flyers[2].updated_label,
                         "年末年始も平常通り営業いたします。")

    def test_empty_page_returns_no_flyers(self):
        self.assertEqual(parse_shop_page("<html></html>"), [])


class ParsePeriodTest(unittest.TestCase):
    def test_same_month(self):
        self.assertEqual(parse_period_text("2026年12月27日〜31日までのチラシ"),
                         ("2026-12-27", "2026-12-31"))

    def test_cross_month(self):
        self.assertEqual(parse_period_text("2026年11月30日〜12月31日までのチラシ"),
                         ("2026-11-30", "2026-12-31"))

    def test_cross_year_explicit(self):
        self.assertEqual(parse_period_text("2026年12月16日〜2027年1月11日までのチラシ"),
                         ("2026-12-16", "2027-01-11"))

    def test_cross_year_omitted(self):
        self.assertEqual(parse_period_text("2026年12月30日〜1月3日までのチラシ"),
                         ("2026-12-30", "2027-01-03"))

    def test_no_period(self):
        self.assertIsNone(parse_period_text("お買得商品"))


class ParseLeafletPeriodsTest(unittest.TestCase):
    def test_extracts_periods_by_leaflet_id(self):
        periods = parse_leaflet_periods(read_fixture("leaflet_page.html"))
        self.assertEqual(periods["9001"], ("2026-12-27", "2026-12-31"))
        self.assertEqual(periods["9003"], ("2026-12-16", "2027-01-11"))


class FetchStoreTest(unittest.TestCase):
    def test_fetch_enriches_periods(self):
        pages = {
            "https://example.com/shop": read_fixture("shop_page.html"),
            "https://example.com/shop/leaflets/9001": read_fixture("leaflet_page.html"),
        }
        flyers = fetch_store("https://example.com/shop", get=pages.__getitem__)
        self.assertEqual(flyers[0].period_from, "2026-12-27")
        self.assertEqual(flyers[0].period_to, "2026-12-31")
        self.assertEqual(flyers[1].period_to, "2027-01-11")
        # 詳細JSONに無いチラシは期間なしのまま
        self.assertIsNone(flyers[2].period_from)

    def test_detail_failure_is_not_fatal(self):
        def get(url):
            if url.endswith("/leaflets/9001"):
                raise FetchError("boom")
            return read_fixture("shop_page.html")

        flyers = fetch_store("https://example.com/shop", get=get)
        self.assertEqual(len(flyers), 3)
        self.assertIsNone(flyers[0].period_from)

    def test_no_flyers_raises(self):
        with self.assertRaises(FetchError):
            fetch_store("https://example.com/shop", get=lambda url: "<html></html>")


class EncodeUrlTest(unittest.TestCase):
    def test_japanese_path_is_percent_encoded(self):
        encoded = encode_url("https://tokubai.co.jp/チェーン名/11111")
        encoded.encode("ascii")  # 例外が出ないこと
        self.assertTrue(encoded.endswith("/11111"))

    def test_ascii_url_unchanged(self):
        url = "https://example.com/shop/leaflets/9001"
        self.assertEqual(encode_url(url), url)


if __name__ == "__main__":
    unittest.main()
