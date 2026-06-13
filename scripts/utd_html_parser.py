from __future__ import annotations
import json, re, html as ihtml
from dataclasses import dataclass, asdict
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union
from bs4 import BeautifulSoup

try:
    import trafilatura  # optional fallback extractor
except Exception:
    trafilatura = None

@dataclass
class ArticleRecord:
    author: Optional[str] = None
    title: Optional[str] = None
    year: Optional[int] = None
    publication: Optional[str] = None
    volume: Optional[str] = None
    issue: Optional[str] = None
    DOI: Optional[str] = None
    link: Optional[str] = None
    abstract: Optional[str] = None
    keyword: Optional[str] = None
    open_access: Optional[str] = None

_WS = re.compile(r'\s+')
_DOI_RE = re.compile(r'10\.\d{4,9}/[-._;()/:A-Za-z0-9]+')
_YEAR_RE = re.compile(r'(\d{4})')

def _norm(s: Optional[str]) -> Optional[str]:
    if s is None: return None
    s = ihtml.unescape(s).replace('\u00a0', ' ')
    s = _WS.sub(' ', s).strip()
    return s or None

def _listnorm(items: Iterable[str]) -> List[str]:
    out=[]
    for x in items or []:
        x=_norm(x)
        if x and x not in out: out.append(x)
    return out

def _dedupe_case_preserve(items: Iterable[str]) -> List[str]:
    seen=set(); out=[]
    for x in items or []:
        x = _norm(x)
        if not x: continue
        key = x.lower()
        if key not in seen:
            seen.add(key); out.append(x)
    return out

def _first(*vals: Optional[str]) -> Optional[str]:
    for v in vals:
        v=_norm(v)
        if v: return v
    return None

def _pick_year(*candidates: Optional[str]) -> Optional[int]:
    for cand in candidates:
        cand=_norm(cand)
        if not cand: continue
        m=_YEAR_RE.search(cand)
        if m:
            y=int(m.group(1))
            if 1800<=y<=2100: return y
    return None

def _pick_doi(*candidates: Optional[str]) -> Optional[str]:
    for cand in candidates:
        cand=_norm(cand)
        if not cand: continue
        cand=cand.replace('doi:','').replace('DOI:','').strip()
        m=_DOI_RE.search(cand)
        if m: return m.group(0)
    return None

def _canon_doi_url(doi: Optional[str]) -> Optional[str]:
    return f'https://doi.org/{doi}' if doi else None

def _semicolon_join(items: Iterable[str]) -> Optional[str]:
    items=[x for x in _listnorm(items) if x]
    return '; '.join(items) if items else None

def _collect_meta_content(soup: BeautifulSoup) -> List[Tuple[str,str]]:
    metas=[]
    for m in soup.find_all('meta'):
        key=m.get('name') or m.get('property')
        if key and m.get('content') is not None:
            metas.append((key.strip().lower(), m['content']))
    return metas

def _meta_lookup(metas: List[Tuple[str,str]], names: Iterable[str], multi: bool=False):
    names=[n.lower() for n in names]
    hits=[v for (k,v) in metas if k in names]
    return _listnorm(hits) if multi else _first(*hits)

def _canonical_link(soup: BeautifulSoup) -> Optional[str]:
    link=soup.find('link', rel=lambda x: x and 'canonical' in str(x).lower())
    if link and link.has_attr('href'): return _norm(link['href'])
    og=soup.find('meta', property='og:url')
    if og and og.has_attr('content'): return _norm(og['content'])
    return None

def _extract_jsonld(soup: BeautifulSoup) -> List[Dict[str,Any]]:
    out=[]
    for s in soup.find_all('script', type=lambda t: t and 'ld+json' in t):
        try: data=json.loads(s.string or '')
        except Exception: continue
        def _flatten(x):
            if isinstance(x,list):
                for y in x: yield from _flatten(y)
            elif isinstance(x,dict):
                if isinstance(x.get('@graph'),list):
                    for y in x['@graph']: yield y
                else: yield x
        for item in _flatten(data):
            if isinstance(item,dict): out.append(item)
    return out

def _jsonld_pick_article(objs: List[Dict[str,Any]]) -> Optional[Dict[str,Any]]:
    for it in objs:
        t=it.get('@type') or it.get('type')
        if isinstance(t,list):
            t=[str(x).lower() for x in t]
            if any(x in ('scholarlyarticle','article') for x in t): return it
        else:
            if str(t).lower() in ('scholarlyarticle','article'): return it
    return objs[0] if objs else None

def _jsonld_text(x: Any) -> Optional[str]:
    if x is None: return None
    if isinstance(x,str): return _norm(x)
    if isinstance(x,dict):
        for k in ('name','text','headline','title'):
            if isinstance(x.get(k),str): return _norm(x[k])
    return None

def _jsonld_authors(obj: Dict[str,Any]) -> List[str]:
    out=[]; a=obj.get('author') or obj.get('creator')
    if not a: return out
    for item in a if isinstance(a,list) else [a]:
        name=None
        if isinstance(item,str): name=item
        elif isinstance(item,dict): name=item.get('name') or item.get('familyName') or item.get('givenName')
        name=_norm(name)
        if name and name not in out: out.append(name)
    return out

def _jsonld_keywords(obj: Dict[str,Any]) -> List[str]:
    kw=obj.get('keywords')
    if not kw: return []
    if isinstance(kw,list): return _listnorm([str(x) for x in kw])
    return _listnorm([x.strip() for x in str(kw).split(',')])

def _jsonld_is_free(obj: Dict[str,Any]) -> Optional[bool]:
    val=obj.get('isAccessibleForFree')
    if isinstance(val,bool): return val
    if isinstance(val,str):
        v=val.strip().lower()
        if v in ('true','yes','1'): return True
        if v in ('false','no','0'): return False
    return None

def parse_article_html(html: str, url: Optional[str]=None):
    soup=BeautifulSoup(html,'lxml')
    metas=_collect_meta_content(soup)
    jsonld_all=_extract_jsonld(soup)
    jsonld=_jsonld_pick_article(jsonld_all) if jsonld_all else None
    evidence={}

    # ----- title -----
    title=_meta_lookup(metas,['citation_title','dc.title','dcterms.title','og:title'])
    if not title and jsonld:
        title=_first(jsonld.get('headline'), jsonld.get('name'), jsonld.get('title'))
        if title: evidence['title']='jsonld'
    if not title and soup.title and soup.title.string:
        title=_norm(soup.title.string); evidence['title']='html<title>'
    if title and 'title' not in evidence: evidence['title']='meta'

    # ----- authors -----
    authors=_listnorm(_meta_lookup(metas,['citation_author'],multi=True))
    if not authors:
        dc=_meta_lookup(metas,['dc.creator','dcterms.creator'],multi=True); authors=_listnorm(dc if isinstance(dc,list) else [])
    if not authors and jsonld:
        authors=_jsonld_authors(jsonld)
        if authors: evidence['author']='jsonld'
    if authors and 'author' not in evidence: evidence['author']='meta'

    # ----- journal -----
    publication=_meta_lookup(metas,['citation_journal_title','prism.publicationname','dc.source','citation_conference_title'])
    if not publication and jsonld:
        pub_obj=jsonld.get('isPartOf') if isinstance(jsonld.get('isPartOf'),dict) else None
        publication=_jsonld_text(pub_obj) or jsonld.get('publication')
        if publication: evidence['publication']='jsonld'
    if publication and 'publication' not in evidence: evidence['publication']='meta'

    # ----- volume / issue -----
    volume=_first(_meta_lookup(metas,['citation_volume','prism.volume']), _jsonld_text(jsonld.get('volumeNumber')) if jsonld else None)
    issue=_first(_meta_lookup(metas,['citation_issue','prism.number','prism.issue']), _jsonld_text(jsonld.get('issueNumber')) if jsonld else None)
    if volume: evidence['volume']='meta/jsonld'
    if issue: evidence['issue']='meta/jsonld'

    # ----- DOI -----
    doi=_pick_doi(_meta_lookup(metas,['citation_doi','dc.identifier','prism.doi','doi']),
                  jsonld.get('doi') if jsonld else None,
                  jsonld.get('identifier') if jsonld else None,
                  jsonld.get('@id') if jsonld else None,
                  soup.get_text(' ', strip=True))
    if doi: evidence['DOI']='meta/jsonld/regex'

    # ----- year -----
    year=_pick_year(_meta_lookup(metas,['citation_publication_date','dc.date','prism.publicationdate','prism.coverdate','citation_date']),
                    jsonld.get('datePublished') if jsonld else None,
                    jsonld.get('dateCreated') if jsonld else None,
                    jsonld.get('dateModified') if jsonld else None)
    if year: evidence['year']='meta/jsonld'

    # ----- abstract -----
    abstract=_first(_meta_lookup(metas,['citation_abstract','dc.description','dcterms.abstract','description']),
                    _jsonld_text(jsonld.get('abstract')) if jsonld else None,
                    _jsonld_text(jsonld.get('description')) if jsonld else None)
    if not abstract and trafilatura:
        try:
            abstract=_norm(trafilatura.extract(html, include_comments=False, include_tables=False))
            if abstract: evidence['abstract']='trafilatura'
        except Exception:
            pass
    if abstract and 'abstract' not in evidence: evidence['abstract']='meta/jsonld'

    # ----- keywords (expanded) -----
    kw_raw: List[str] = []

    # meta-based
    meta_kw = _meta_lookup(
        metas,
        [
            "citation_keywords", "keywords", "dc.subject", "dcterms.subject",
            "prism.keyword", "article:tag", "parsely-tags"
        ],
        multi=True,
    )
    if isinstance(meta_kw, list):
        kw_raw.extend(meta_kw)

    # schema.org itemprop
    for el in soup.select('meta[itemprop="keywords"], [itemprop~="keywords"]'):
        if el.name == "meta" and el.get("content"):
            kw_raw.append(el["content"])
        else:
            kw_raw.append(el.get_text(" ", strip=True))

    # visible lists / common containers
    for sel in (
        "ul.kwd-group li", "ol.kwd-group li", ".kwd", ".keywords li",
        ".article-keywords li", "section.article-keywords li",
        "div.keywords li", "span.keyword", "a[rel='tag']",
        "p.keywords", ".ArticleKeywords li", "div.kw-tags a"
    ):
        for e in soup.select(sel):
            kw_raw.append(e.get_text(" ", strip=True))

    # heuristic: lines following a 'Keywords:' label
    for label in soup.find_all(string=re.compile(r'^\s*key\s*words?\s*:?', re.I)):
        parent = label.parent
        if parent:
            # siblings or same parent container text
            sib_text = parent.get_text(" ", strip=True)
            if sib_text and ":" in sib_text:
                after = sib_text.split(":", 1)[1]
                kw_raw.append(after)

    # split on common separators and de-duplicate (case-insensitive)
    def _split_kw(s: str) -> List[str]:
        if not s: return []
        for sep in ["•", "·", "|", "—", "–", "/", ";", ","]:
            s = s.replace(sep, ";")
        return [x.strip() for x in s.split(";") if x.strip()]

    kw_tokens: List[str] = []
    for s in kw_raw:
        kw_tokens.extend(_split_kw(s))

    keywords = _dedupe_case_preserve(kw_tokens)
    if not keywords and jsonld:
        keywords = _jsonld_keywords(jsonld)

    if keywords:
        evidence["keyword"] = "meta/jsonld/visible"

    # ----- open access hint as in the provided example -----
    open_access=None
    is_free=_jsonld_is_free(jsonld) if jsonld else None
    if is_free is True: open_access='All Open Access'
    else:
        txt=soup.get_text(' ', strip=True).lower()
        if 'open access' in txt or 'open-access' in txt: open_access='All Open Access'

    # ----- link -----
    link=_first(_canonical_link(soup), _canon_doi_url(doi), url)
    if link: evidence['link']='canonical/doilink/orig'

    rec=ArticleRecord(
        author=_semicolon_join(authors),
        title=_norm(title), year=year, publication=_norm(publication),
        volume=_norm(volume), issue=_norm(issue),
        DOI=doi, link=_norm(link), abstract=_norm(abstract),
        keyword=_semicolon_join(keywords),
        open_access=open_access or 'Closed/Unknown'
    )
    return rec, evidence

def parse_article_url(url: str, timeout: float=20.0, headers: Optional[Dict[str,str]]=None):
    import requests
    hdrs={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123 Safari/537.36",
          "Accept":"text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    if headers: hdrs.update(headers)
    resp=requests.get(url, headers=hdrs, timeout=timeout, allow_redirects=True, proxies={})
    resp.raise_for_status()
    return parse_article_html(resp.text, url=resp.url)

def to_dict(record: ArticleRecord) -> Dict[str,Any]:
    return asdict(record)

if __name__ == '__main__':
    import sys, pprint
    if len(sys.argv)!=2:
        print("Usage: python utd_html_parser.py <article_url>"); sys.exit(1)
    rec, ev = parse_article_url(sys.argv[1])
    pprint.pp(to_dict(rec)); print("\nEvidence:", json.dumps(ev, indent=2))
