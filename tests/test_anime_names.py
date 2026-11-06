import json

import pytest

from rss_pipeline import anime,anime_names


@pytest.mark.parametrize('choices',[None,'invalid',[None,{'translated':'缺少原名'}],[{'original':'作品','translated':None}]])
def test_bad_optional_name_metadata_never_blocks_article(choices):
    names,replacements,warnings=anime_names.resolve(choices,{'names':[],'sources':[]})
    assert warnings and not names and not replacements


def test_natural_translation_does_not_forge_source_evidence():
    names,_,warnings=anime_names.resolve([{'original':'Example Story','translated':'示例故事','source_id':'R999'}],{'names':[],'sources':[]})
    assert names['Example Story']['source_id'] is None
    assert names['Example Story']['verification']=='editorial_translation' and warnings


def test_uncertain_person_or_term_retains_original_in_lead_body_and_caption(monkeypatch):
    monkeypatch.setattr(anime,'request_json',lambda *args:({'title_zh':'虚构译名公布消息','summary':'虚构译名公布消息。',
        'background':'','analysis':'','body_blocks':[{'type':'paragraph','text':'由**虚构译名**参与制作。'}],
        'name_choices':[{'original':'Original Name','translated':'虚构译名','kind':'person','confidence':'low','source_id':None}]},{},'same-model'))
    item={'id':'a'*64,'title':'Original Name announces news','url':'https://example.org/news','source':'上游','channel':'anime','published_at':1,'excerpt':'消息','language':'en'}
    result,_,_=anime.enrich(None,item,'Original Name 的原文资料','article')
    assert '虚构译名' not in json.dumps({k:result[k] for k in (*anime.FIELDS,'body_blocks')},ensure_ascii=False)
    assert '**Original Name**' in result['body_blocks'][0]['text']
    assert result['name_choices'][0]['verification']=='original_retained'


def test_verified_alias_wins_without_changing_citation_to_unverified_source():
    research={'names':[{'original':'作品A','translated':'已知译名','source_id':'N1'}],'sources':[]}
    names,replacements,warnings=anime_names.resolve([{'original':'作品A','translated':'另一种猜译','source_id':'missing'}],research)
    assert names['作品A']['translated']=='已知译名' and replacements==[('另一种猜译','已知译名')]
    assert warnings[0]['code']=='verified_name_preferred'


def test_confident_person_translation_is_allowed_without_forcing_web_lookup():
    names,_,_=anime_names.resolve([{'original':'Known Person','translated':'常见人名','kind':'person','confidence':'high'}],{'names':[],'sources':[]})
    assert names['Known Person']['translated']=='常见人名' and names['Known Person']['source_id'] is None
