import json
import xml.etree.ElementTree as ET

from rss_pipeline.adapters.rss import render_feed


def _make_row(idx: int, summary_len: int = 2000) -> dict:
    ts = 1766000000 - idx * 3600
    return {
        "id": f"{idx:064x}",
        "channel": "anime",
        "title": f"Original Title {idx}",
        "language": "ja",
        "url": f"https://example.org/news/{idx}",
        "source": "ExampleNews",
        "source_type": "media",
        "input_scope": "article",
        "published_at": ts,
        "processed_at": ts + 10,
        "images": "[]",
        "result": json.dumps(
            {
                "title_zh": f"第 {idx} 条动漫资讯",
                "summary": "A" * summary_len,
                "background": "B" * 200,
                "analysis": "C" * 200,
                "references": [],
            },
            ensure_ascii=False,
        ),
    }


def test_render_feed_caps_total_bytes_keeping_newest_items():
    rows = [_make_row(i, summary_len=2500) for i in range(12)]
    raw = render_feed(rows, "anime", "https://feeds.example.org", 15, max_bytes=20_000, max_items=0)
    assert len(raw) <= 20_000

    root = ET.fromstring(raw)
    titles = [item.findtext("title") for item in root.findall("./channel/item")]
    assert 1 <= len(titles) < 12
    assert titles[0] == "第 0 条动漫资讯"
    assert titles == [f"第 {i} 条动漫资讯" for i in range(len(titles))]


def test_render_feed_caps_item_count():
    rows = [_make_row(i, summary_len=200) for i in range(10)]
    raw = render_feed(rows, "anime", "https://feeds.example.org", 15, max_bytes=0, max_items=3)
    root = ET.fromstring(raw)
    titles = [item.findtext("title") for item in root.findall("./channel/item")]
    assert titles == ["第 0 条动漫资讯", "第 1 条动漫资讯", "第 2 条动漫资讯"]


def test_render_feed_always_keeps_newest_item_even_if_single_item_exceeds_budget():
    rows = [_make_row(0, summary_len=8000), _make_row(1, summary_len=200)]
    raw = render_feed(rows, "anime", "https://feeds.example.org", 15, max_bytes=2000, max_items=0)
    root = ET.fromstring(raw)
    titles = [item.findtext("title") for item in root.findall("./channel/item")]
    assert titles == ["第 0 条动漫资讯"]
