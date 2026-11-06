import time

from rss_pipeline import anime, anime_jp_sources


def test_publisher_index_preserves_work_and_date_precision():
    source = dict(name='Aniplex 官方', url='https://www.aniplex.co.jp/news/index.html', source_type='official')
    html = '''<a class="p-news-article --category" href="/news/detail/?id=123">
      <div class="p-news-article__title">第2期制作決定！</div>
      <div class="p-news-article__category">架空の作品</div>
      <div class="p-news-article__date">2026.11.05</div></a>
      <a href="/news/">ニュース</a>'''
    row, = anime_jp_sources.aniplex(html, source, int(time.time()))
    assert row['title'] == '「架空の作品」第2期制作決定！'
    assert row['url'] == 'https://www.aniplex.co.jp/news/detail/?id=123'
    assert row['published_at'] == anime.timestamp('2026-11-04T15:00:00Z')
    assert row['publication_kind'] == 'date_only' and row['source_type'] == 'official'


def test_animehack_date_and_live_action_exclusion():
    source = dict(name='Anime Hack', url='https://anime.eiga.com/news/news/')
    item = '''<li><p class="boxDate"><img alt="ニュース"><span>2026年11月5日（木）20:00</span></p>
      <p class="boxTtl"><a href="/news/123/">架空アニメ続編決定</a></p>
      <p class="boxText">新企画の概要<a href="/news/123/">[続きを読む]</a></p></li>'''
    rows = anime_jp_sources.animehack('<ul class="articleBox">'+item+item.replace('alt="ニュース"','alt="実写"').replace('/123/','/124/')+'</ul>', source, int(time.time()))
    assert len(rows) == 1
    assert rows[0]['published_at'] == anime.timestamp('2026-11-05T11:00:00Z')
    assert '[続きを読む]' not in rows[0]['excerpt']


def test_mantan_section_uses_visible_time_not_date_only_attribute():
    source = dict(name='MANTANWEB 动画', url='https://mantan-web.jp/anime/')
    html = '''<li class="article-list_horizontal__item"><a href="/article/20261105example.html">
      <h3 class="article-list_horizontal__title">架空アニメ第3期決定</h3>
      <p class="article-list_horizontal__text">制作の新情報</p>
      <time datetime="2026-11-06">2026年11月06日 00:00</time></a></li>'''
    row, = anime_jp_sources.mantan(html, source, int(time.time()))
    assert row['published_at'] == anime.timestamp('2026-11-05T15:00:00Z')
    assert row['title'] == '架空アニメ第3期決定'


def test_english_news_feed_is_filtered_to_anime_and_keeps_language():
    source = dict(name='ANN', url='https://example.org/feed', channel='anime',
                  language='en', categories=['Anime','Industry'])
    item = '<item><title>New Season Announced</title><link>https://example.org/{}</link><category>{}</category><pubDate>Thu, 05 Nov 2026 11:00:00 GMT</pubDate></item>'
    rows = anime.parse_feed('<rss><channel>'+item.format('anime','Anime')+item.format('game','Games')+'</channel></rss>', source)
    assert len(rows) == 1 and rows[0]['language'] == 'en'


def test_publisher_and_media_body_extractors():
    assert anime_jp_sources.article_text('<div class="p-news-single__text"><p>公式の新情報</p></div>', 'Aniplex 官方') == '公式の新情報'
    assert anime_jp_sources.article_text('<div class="newsDetailBox"><p>媒体の記事</p></div>', 'Anime Hack') == '媒体の記事'
    assert anime_jp_sources.article_text('<div>他のページ</div>', 'Unknown') == ''


def test_detail_pages_with_site_specific_body_containers():
    for source,cls in [('Anime News Network','KonaBody'),('MANTANWEB 动画','article_text__wrap')]:
        markup=f'<div>导航推荐</div><div class="{cls}"><p class="article__text">制作决定已公布。</p><p class="advert">广告推荐</p><script>广告脚本</script><p class="article__text">公布配音阵容。</p></div><div>其他新闻</div>'
        body=anime_jp_sources.article_text(markup,source)
        assert '制作决定已公布' in body and '公布配音阵容' in body
        assert '导航推荐' not in body and '其他新闻' not in body and '广告脚本' not in body


def test_mantan_body_excludes_embedded_recommendations():
    body=anime_jp_sources.article_text('<div class="article_text__wrap"><p class="article__text">真实报道</p><p class="hebirote__title">广告推荐</p></div>','MANTANWEB 动画')
    assert body=='真实报道'
