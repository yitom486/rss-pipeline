"""Non-blocking editorial name choices: prefer evidence, retain originals if unsure."""
from . import anime_research


def resolve(choices,research):
    available={s['source_id']:s for s in [*research.get('names',[]),*research.get('sources',[])]}
    names={s['original']:{**s,'verification':'verified'} for s in research.get('names',[])}
    warnings=[];replacements=[]
    if not isinstance(choices,list):
        return names,replacements,[{'code':'invalid_name_list_ignored'}]
    for choice in choices[:100]:
        if not isinstance(choice,dict):warnings.append({'code':'invalid_name_item_ignored'});continue
        original=choice.get('original');translated=choice.get('translated');sid=choice.get('source_id')
        if not isinstance(original,str) or not 1<=len(original.strip())<=300:
            warnings.append({'code':'invalid_original_ignored'});continue
        original=original.strip()
        if not isinstance(translated,str) or not 1<=len(translated.strip())<=150:
            warnings.append({'code':'missing_translation_original_retained','original':original});continue
        translated=translated.strip();source=available.get(sid) if isinstance(sid,str) else None
        evidence=' '.join(str(source.get(k) or '') for k in ('text','title','translated')) if source else ''
        verified=bool(source and anime_research.norm(translated) in anime_research.norm(evidence))
        unsure=choice.get('confidence') in ('low','uncertain','unknown')
        sensitive=choice.get('kind') in ('person','term','organization') and choice.get('confidence')!='high'
        previous=names.get(original)
        if previous and previous.get('verification')=='verified' and not verified:
            if translated!=previous['translated']:replacements.append((translated,previous['translated']))
            warnings.append({'code':'verified_name_preferred','original':original});continue
        if unsure or (sensitive and not verified):
            replacements.append((translated,original))
            names[original]={'original':original,'translated':original,'source_id':None,'verification':'original_retained'}
            warnings.append({'code':'uncertain_name_original_retained','original':original})
        else:
            names[original]={'original':original,'translated':translated,'source_id':sid if verified else None,
                             'verification':'verified' if verified else 'editorial_translation'}
            if not verified:warnings.append({'code':'name_translation_without_verified_alias','original':original})
    return names,replacements,warnings
