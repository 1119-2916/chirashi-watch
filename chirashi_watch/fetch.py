"""チラシ掲載一覧の取得。

対象店舗の公式ページが埋め込むチラシ配信サービス（トクバイ）の店舗ページから、
現在掲載中のチラシ（タイトル・更新日・掲載期間・ページ画像URL）を抽出する。

店舗ページの構造（2026-12-28 実測）:
- チラシ1ページごとに scroll_item ブロックがあり、leaflets/<id> へのリンク、
  サムネイル画像（data-src）、タイトル、更新日ラベル（例: 12月27日更新）を持つ。
- 同じチラシの複数ページはタイトルと更新日ラベルが一致する。
- カルーセルの複製により同じ leaflet id が複数回現れることがある。
- チラシ詳細ページには全チラシ分のJSONが埋め込まれ、alt に掲載期間
  （例: 2026年12月27日〜31日までのチラシ）が入っている。
"""

from __future__ import annotations

import html as html_module
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date

USER_AGENT = "Mozilla/5.0 (chirashi-watch)"
IMAGE_URL_TEMPLATE = (
    "https://image.tokubai.co.jp/images/bargain_office_leaflets/w=2400/{image_id}.jpg"
)


class FetchError(Exception):
    """店舗ページの取得・解析に失敗した。"""


@dataclass
class FlyerPage:
    leaflet_id: str
    image_id: str
    image_url: str


@dataclass
class Flyer:
    title: str
    updated_label: str
    pages: list[FlyerPage] = field(default_factory=list)
    period_from: str | None = None  # 掲載期間の開始日 ISO形式
    period_to: str | None = None  # 掲載期間の終了日 ISO形式

    @property
    def key(self) -> str:
        """差分判定に使う安定キー。ページ構成が変われば別チラシとして扱う。"""
        ids = ",".join(p.leaflet_id for p in self.pages)
        return f"{self.title}|{self.updated_label}|{ids}"


_SCROLL_ITEM_RE = re.compile(r"<div class='scroll_item[^']*'>")
_LEAFLET_LINK_RE = re.compile(r"/leaflets/(\d+)")
_IMAGE_ID_RE = re.compile(r"bargain_office_leaflets/[^\"']*?/(\d+)\.jpg")
_TITLE_RE = re.compile(
    r"<div class='text hoverable_link'>\s*([^<]+?)\s*</div>"
    r"\s*<div class='description'>\s*([^<]+?)\s*</div>",
    re.DOTALL,
)
_PERIOD_ALT_RE = re.compile(
    r'"id":(\d+),"high_resolution_image_url":"[^"]+","alt":"([^"]+)"'
)
_PERIOD_TEXT_RE = re.compile(
    r"(\d{4})年(\d{1,2})月(\d{1,2})日〜(?:(\d{4})年)?(?:(\d{1,2})月)?(\d{1,2})日"
)


def parse_shop_page(page_html: str) -> list[Flyer]:
    """店舗ページHTMLから掲載中チラシの一覧を抽出する。"""
    flyers: list[Flyer] = []
    by_group: dict[tuple[str, str], Flyer] = {}
    seen_leaflets: set[str] = set()

    for block in _SCROLL_ITEM_RE.split(page_html)[1:]:
        link = _LEAFLET_LINK_RE.search(block)
        image = _IMAGE_ID_RE.search(block)
        title_match = _TITLE_RE.search(block)
        if not (link and image and title_match):
            continue
        leaflet_id = link.group(1)
        if leaflet_id in seen_leaflets:
            continue
        seen_leaflets.add(leaflet_id)

        title = html_module.unescape(title_match.group(1)).strip()
        updated_label = html_module.unescape(title_match.group(2)).strip()
        image_id = image.group(1)
        page = FlyerPage(
            leaflet_id=leaflet_id,
            image_id=image_id,
            image_url=IMAGE_URL_TEMPLATE.format(image_id=image_id),
        )
        group = (title, updated_label)
        if group not in by_group:
            by_group[group] = Flyer(title=title, updated_label=updated_label)
            flyers.append(by_group[group])
        by_group[group].pages.append(page)

    return flyers


def parse_period_text(text: str) -> tuple[str, str] | None:
    """「2026年12月27日〜31日」形式の掲載期間をISO日付の組にする。"""
    m = _PERIOD_TEXT_RE.search(text)
    if not m:
        return None
    y1, mo1, d1 = int(m.group(1)), int(m.group(2)), int(m.group(3))
    y2 = int(m.group(4)) if m.group(4) else y1
    mo2 = int(m.group(5)) if m.group(5) else mo1
    d2 = int(m.group(6))
    # 年の省略で終了が開始より前になる場合は翌年（例: 12月30日〜1月3日）
    if (y2, mo2, d2) < (y1, mo1, d1):
        y2 += 1
    try:
        return date(y1, mo1, d1).isoformat(), date(y2, mo2, d2).isoformat()
    except ValueError:
        return None


def parse_leaflet_periods(detail_html: str) -> dict[str, tuple[str, str]]:
    """チラシ詳細ページ埋め込みJSONから leaflet id -> 掲載期間 を抽出する。"""
    unescaped = html_module.unescape(detail_html)
    periods: dict[str, tuple[str, str]] = {}
    for leaflet_id, alt in _PERIOD_ALT_RE.findall(unescaped):
        period = parse_period_text(alt)
        if period:
            periods[leaflet_id] = period
    return periods


def encode_url(url: str) -> str:
    """パスに日本語を含むURLをパーセントエンコードする。"""
    parts = urllib.parse.urlsplit(url)
    path = urllib.parse.quote(parts.path, safe="/%")
    query = urllib.parse.quote(parts.query, safe="=&%")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, query, ""))


def _get(url: str, timeout: float = 30.0) -> str:
    request = urllib.request.Request(
        encode_url(url), headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            return response.read().decode(charset, errors="replace")
    except (urllib.error.URLError, TimeoutError) as e:
        raise FetchError(f"取得失敗: {url}: {e}") from e


def fetch_store(shop_url: str, get=_get) -> list[Flyer]:
    """店舗ページを取得し、掲載期間付きのチラシ一覧を返す。

    掲載期間はチラシ詳細ページを1回だけ取得して補う。詳細取得に失敗しても
    一覧自体は返す（period は None のまま）。
    """
    flyers = parse_shop_page(get(shop_url))
    if not flyers:
        raise FetchError(f"チラシが1件も抽出できない: {shop_url}")

    first_leaflet = flyers[0].pages[0].leaflet_id
    detail_url = shop_url.rstrip("/") + f"/leaflets/{first_leaflet}"
    try:
        periods = parse_leaflet_periods(get(detail_url))
    except FetchError:
        periods = {}
    for flyer in flyers:
        period = periods.get(flyer.pages[0].leaflet_id)
        if period:
            flyer.period_from, flyer.period_to = period
    return flyers


def flyer_to_dict(flyer: Flyer) -> dict:
    return {
        "key": flyer.key,
        "title": flyer.title,
        "updated_label": flyer.updated_label,
        "period_from": flyer.period_from,
        "period_to": flyer.period_to,
        "pages": [
            {
                "leaflet_id": p.leaflet_id,
                "image_id": p.image_id,
                "image_url": p.image_url,
            }
            for p in flyer.pages
        ],
    }


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    config_path = argv[0] if argv else "config.local.json"
    with open(config_path, encoding="utf-8") as f:
        config = json.load(f)

    result = {"stores": []}
    exit_code = 0
    for store in config["stores"]:
        entry = {"key": store["key"], "name": store["name"]}
        try:
            flyers = fetch_store(store["tokubai_shop_url"])
            entry["flyers"] = [flyer_to_dict(f) for f in flyers]
        except FetchError as e:
            entry["error"] = str(e)
            exit_code = 1
        result["stores"].append(entry)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
