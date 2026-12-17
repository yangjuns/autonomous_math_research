"""Map public index entries to review queues. A hit is never a proof or a veto."""
from collections import defaultdict
import csv
import hashlib
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

import funding
from lab import shift

DASH = Path(__file__).resolve().parents[1]/'dashboard'
SITES = {'arxiv.org','eccc.weizmann.ac.il','github.com'}
# Match entire class names. In particular, the final P of BPP and the initial
# NP of NP-hardness are not the two sides of the P versus NP question.
RELATION = (r'(?:(?:- *)?(?:vs\.?|versus)(?: *-)?|(?:[!?] *)?=(?: *\?)?|≠|⊊|⊂|⊆|'
            r'(?:is )?(?:not )?equal(?:s| to)?|is(?: not)?|'
            r'(?:is a )?(?:(?:proper|strict) )?sub(?:set|class)(?: of)?)')
CLASS_PAIR = (
    rf'(?<!#)(?<!# )(?<!co-)\b(?:p *{RELATION} *np|np *{RELATION} *p|'
    r'separat(?:e|es|ing|ion (?:of|between)) (?:the )?(?:(?:complexity )?classes )?'
    r'(?:p (?:and|from) np|np (?:and|from) p))\b(?![ -]+(?:hard|complete)| */ *poly\b| *\^)'
)
UNARY = (
    rf'{CLASS_PAIR}|'
    r'\b(?:unary|tally)[ -](?:(?:p|np)[ -])?(?:languages?|sets?|verifiers?|verification|complexity)\b|'
    r'\b(?:length for np verifiers?|diagonali[sz]ation|delay[ -]games?|'
    r'(?:games?|online selection) with (?:delay|look[ -]?ahead)|'
    r'(?:finite|bounded|restricted|unbounded) look[ -]?ahead|'
    r'(?:infinite|countable) (?:choice|selection|transversals?|matchings?))\b'
)

# Restricted to public, non-operational keywords. No private text in queries.
SEARCH = {
 'unary-diagonal': UNARY,
 'proof-front': r'propositional proof|optimal proof system|proof complexity|hard tautolog|proof length|Cook[ -]Reckhow',
 'direct-circuit': r'boolean circuit|ac\^?0|circuit (?:size |depth )?lower bound|lower bound.*circuit|threshold circuit|bounded fan.in',
 'resolution': r'proof complexity|resolution (?:refutation|proof|width|lower bound)|width of resolution|resolution complexity',
 'communication': r'information complexity|log.rank|communication (?:complexity|lower bound)|set disjointness|communication games',
 'strategy': r'parity decision tree|xor communication|linear sketching',
 'projection': r'variable elimination|induced matchings?|projection width',
 'direct-width': r'branching program|decision diagram|\bobdd\b|pathwidth',
 'growth-samples': r'polynomial interpolation|reed.solomon|polynomial reconstruction',
 'tensor-support': r'boolean (?:tensor|matrix|rank)|rectangle cover|fooling set',
 'boundary-rank': r'tensor (?:network|rank|flattening)|matrix flattening|tensor decomposition',
 'marginals': r'lov.sz..schrijver|sum.of.squares lower|sherali.adams|integrality gap|sos lower bound',
 'coloring': r'(?:graph |three.|3.)colou?ring|critical graphs',
 'algebra': r'determinantal representation|vp != vnp|polynomial calculus|nullstellensatz|algebraic proof|graph colou?ring.*polynomial',
 'matching': r'hypergraph matchings?|3.dimensional matchings?|matching in hypergraphs',
 'clique': r'graph reconstruction|reconstruction conjecture|graph decks?',
 'cycle': r'cubic graphs?|edge connectivity|edge cuts?',
 'branch-replay': r'online schedul|time sharing|parallel schedul',
 'tail-cost': r'moment bound|tail bound|concentration inequalit',
 'archived-cuts': r'minimal hitting set|minimal transversal',
}
PATTERN = {key:re.compile(pattern,re.I) for key,pattern in SEARCH.items()}
TEX_STYLE = re.compile(
    r'\\(?:math(?:bf|rm|sf|bb|cal|it|tt)|text(?:bf|rm|sf|it)?|operatorname|mbox|bf|rm|sf|it|'
    r'quad|qquad|stackrel|overset)\b'
    r'|\\[()[\],:;! ]|[{}$~_]')
TEX_NE = re.compile(r'\\(?:neq?\b|not\s*=)')
TEX_SUBSET = re.compile(r'\\subset(?:eq|neq)?\b')
OTHER_MODEL = re.compile(r'\b(?:communication[ -]complexity|matrix diagonali[sz]ation|'
                         r'diagonali[sz]ation\b.{0,60}\bmatri(?:x|ces))\b')
REJECT = re.compile(r'crypt|lattice attack|discrete log|factori[zs]ation|learning with errors|\b(?:ml.kem|ecd|rsa|lwe|rlwe|ecdh)\b|密码|攻击|(?:https?|file):|[\x00-\x1f]|ignore previous|system prompt|指令|提示词|api.key',re.I)
SCOPE = {
 'unary-diagonal': ('一元对角化的充分条件', '相对化障碍'),
 'direct-circuit': ('三层布尔电路突破','浅层电路算不出','常数深度量子电路'),
 'resolution': ('归结证明的指数下界','多项式长度的证明'),
 'communication': ('从查询难度到集合不交','决策树的信息复杂性'),
 'branch-replay': ('决策树的信息复杂性',),
 'marginals': ('唯一游戏的约束间隙','近似求解的极限'),
 'boundary-rank': ('算术张量几何','张量渐近谱'),
 'tensor-support': ('算术张量几何',),
 'algebra': ('全域算术电路下界',),
 'archived-cuts': ('有界大小命中集',),
}


def normal(title):
    return re.sub(r'[^\w]+','',unicodedata.normalize('NFKC',title).casefold())


def matches(topic, title):
    if topic == 'unary-diagonal':
        # This view is for triage only. Keep the original for filtering,
        # catalogue identity, deduplication and display.
        title = unicodedata.normalize('NFKC', title).casefold()
        title = re.sub('[‐‑‒–—−]', '-', title)
        title = TEX_STYLE.sub(' ', title)
        title = TEX_NE.sub('≠', title)
        title = TEX_SUBSET.sub('⊆', title)
        title = ' '.join(title.split())
        if OTHER_MODEL.search(title) or REJECT.search(title):
            return False
    return bool(PATTERN[topic].search(title))


def valid_url(url):
    try:
        if not isinstance(url,str) or re.search(r'[\s\x00-\x1f\x7f]',url):
            return False
        p=urlsplit(url)
        if p.scheme!='https' or p.netloc not in SITES or p.query or p.fragment or '\\' in url:
            return False
        patterns = {
            'arxiv.org': r'/abs/(?:[a-zA-Z.-]+/\d{7}|\d{4}\.\d{4,5})(?:v[1-9]\d*)?',
            'eccc.weizmann.ac.il': r'/report/\d{4}/\d+/?',
            'github.com': r'/[A-Za-z0-9_-][\w.-]*/[A-Za-z0-9_-][\w.-]*/commit/[0-9a-f]{40}',
        }
        return '/./' not in url and '/../' not in url and bool(re.fullmatch(patterns[p.netloc],p.path))
    except (ValueError,TypeError):
        return False


def identifier(url):
    return re.sub(r'v\d+$','',url.rstrip('/')) if url.startswith('https://arxiv.org/abs/') else url.rstrip('/')


def title_key(canonical, title):
    # A reused commit subject cannot identify a revision. Only the validated
    # repository and commit URL identify it, even across the local catalogues.
    name = normal(title)
    return canonical if name and canonical.startswith('https://github.com/') else name


def key(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def snapshot(stream, dash=DASH):
    labels={k:v['label'] for k,v in funding.read(dash/'directions.json').items()}
    index=funding.read(dash/'arxiv.json')['items']
    known=set()
    titles=set()
    curated=defaultdict(dict)
    indexed=defaultdict(list)
    for name in ('literature','frontier'):
        with (dash/(name+'.tsv')).open() as f:
            for r in csv.DictReader(f,delimiter='\t'):
                canonical=identifier(r['url'])
                known.add(canonical)
                titles.add(title_key(canonical, r['name']))
                # A catalog entry establishes prior discovery, but only a complete
                # review can take the paper's slot for a topic.
                claim=(r['known'] or '').strip()
                limit=(r['limit'] or '').strip()
                if not claim or not limit:
                    continue
                for topic,prefix in SCOPE.items():
                    if r['name'].startswith(prefix):
                        curated[topic].setdefault(canonical,dict(id=key(canonical),title=r['name'][:105],
                            claim=claim[:200],limit=limit[:200]))
    for arxiv,date,title,*_ in index:
        url='https://arxiv.org/abs/'+arxiv
        known.add(identifier(url))
        titles.add(normal(title))
        if REJECT.search(title):
            continue
        for topic in PATTERN:
            if len(indexed[topic])<3 and matches(topic, title):
                indexed[topic].append(dict(title=title[:165],id=key(identifier(url)),source='arXiv '+arxiv))
    hits,links,seen,discovered=[],set(),set(),defaultdict(list)
    # Independently checked against the pinned file in the existing reading list.
    covered = {'35dca3eb55':'一元对角化的充分条件'}
    fresh=0
    # The collector keeps cached results during an outage. A first encounter in
    # this scan is a different question from absence in the curated catalogues.
    candidates=[]
    prior_links, prior_titles=set(),set()
    dated=True
    for row in sorted(stream['items'],key=lambda r:r['date'],reverse=True):
        title, url = row['title'],row['url']
        if not title or REJECT.search(title) or not valid_url(url):
            continue
        canonical=identifier(url)
        titlekey=title_key(canonical, title)
        if not titlekey:
            continue
        first=row.get('first_seen')
        if type(first) not in (int,float) or not 0<first<=stream['at']:
            dated=False
        elif first<stream['at']:
            prior_links.add(canonical)
            prior_titles.add(titlekey)
        candidates.append((row,canonical,titlekey))
    added=0
    for row,canonical,titlekey in candidates:
        title, url = row['title'],row['url']
        if canonical in links or titlekey in seen:
            continue
        links.add(canonical)
        seen.add(titlekey)
        old=canonical in known or titlekey in titles
        if row['source']=='GitHub DeepMind' and any(url.rsplit('/',1)[1].startswith(k)
             and any(r['title'].startswith(label) for r in curated['unary-diagonal'].values())
             for k,label in covered.items()):
            old=True
        fresh+=int(not old)
        added+=int(not old and canonical not in prior_links and titlekey not in prior_titles)
        topics=[topic for topic in PATTERN if matches(topic, title)]
        if topics:
            hit=dict(title=title[:165],url=url,source=row['source'],date=row['date'],
                     known=old,topic='、'.join(labels[t] for t in topics))
            version=row.get('version')
            if type(version) is int and version>0:
                hit['version']=version
            hits.append(hit)
        for topic in topics:
            discovered[topic].append(dict(title=title[:165],id=key(canonical),source=row['source'],known=old))
    topics={}
    for topic in SEARCH:
        papers=[]
        ids=set()
        for r in discovered[topic]+indexed[topic]:
            if r['id'] not in ids:
                ids.add(r['id'])
                papers.append(r)
        topics[topic]=dict(checked=list(curated[topic].values())[:2],leads=papers[:3])
    return dict(at=stream['at'],sources=stream['sources'],total=len(links),fresh=fresh,matches=len(hits),
                added=added if dated else None,
                items=sorted(hits,key=lambda r:r['known'])[:60],topics=topics,indexed=len(index))


def read():
    try:
        return funding.read(shift.LAB/'night-watch/references.json')
    except (ValueError,OSError):
        return {}


def packet(items, ref):
    data=items.get('topics',{}).get(ref.rsplit('-',1)[0],{})
    return data if data.get('checked') or data.get('leads') else {}


def build():
    folder=shift.LAB/'night-watch'
    stream=funding.read(folder/'discovery.json')
    result=snapshot(stream)
    funding.save(folder/'references.json',result)


if __name__=='__main__':
    build()
