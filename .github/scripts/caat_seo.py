#!/usr/bin/env python3
"""CaaT Academy SEO: offline, deterministic, incremental, reversible. Python 3.10+."""
from __future__ import annotations
import argparse, collections, datetime, hashlib, html, json, os, posixpath, re, subprocess, sys, tempfile, traceback
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit, urljoin
import xml.etree.ElementTree as ET

BASE = 'https://mohammadijoo.github.io/CaaT_Academy/'
AUTHOR = 'Abolfazl Mohammadijoo'
SITE = 'CaaT Academy'
DEFAULT = 'Adaptive_Control_Course'
CONFIG = '.github/caat-seo.json'
SCRIPT = '.github/scripts/caat_seo.py'
WORKFLOW = '.github/workflows/caat-seo.yml'
BEGIN = '<!-- CAAT-SEO:BEGIN -->'
END = '<!-- CAAT-SEO:END -->'
NAV_BEGIN = '<!-- CAAT-SEO-NAV:BEGIN -->'
NAV_END = '<!-- CAAT-SEO-NAV:END -->'
NS = 'http://www.sitemaps.org/schemas/sitemap/0.9'
LESSON = re.compile(r'^Lesson\s*0*(\d+)\.html?$', re.I)
CHAPTER = re.compile(r'^Chapter\s*0*(\d+)$', re.I)
SKIP_ROOT = {'404.html','404.htm','offline.html','redirect.html'}
META = {'description','author','keywords','robots','googlebot','bingbot','twitter:card','twitter:title','twitter:description','twitter:image','twitter:image:alt','og:title','og:description','og:url','og:type','og:site_name','og:locale','og:image','og:image:alt','og:image:width','og:image:height','og:image:type','og:image:secure_url'}
RESTRICT = re.compile(r'\b(noindex|nofollow|none|nosnippet|noarchive|noai|noimageindex|notranslate|unavailable_after|max-snippet|max-video-preview)\b', re.I)

def require(ok, msg):
    if not ok: raise RuntimeError(msg)

def sha(data): return hashlib.sha256(data).hexdigest()
def clean(s): return re.sub(r'\s+', ' ', s).strip()
def esc(s): return html.escape(str(s), quote=True)
def jbytes(obj): return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)+'\n').encode('utf-8')
def url(rel):
    p = PurePosixPath(rel)
    if p.name.lower() in ('index.html','index.htm'):
        rel = '' if str(p.parent)=='.' else str(p.parent)+'/'
    return BASE + quote(rel, safe='/')

def git(root,*args):
    p=subprocess.run(['git','-C',str(root),*args],capture_output=True)
    require(p.returncode==0, 'Git failed: '+p.stderr.decode('utf-8','replace'))
    return p.stdout

def file_at(root, rel):
    p=root / rel
    require(p.resolve().is_relative_to(root), f'Path escapes repository: {rel}')
    require(not any(x.is_symlink() for x in [p,*p.parents] if x!=root and x.is_relative_to(root)),f'Symlink not supported: {rel}')
    return p

def decode(data):
    bom=data.startswith(b'\xef\xbb\xbf')
    return data.decode('utf-8-sig'), bom

def encode(s,bom): return (b'\xef\xbb\xbf' if bom else b'')+s.encode('utf-8')

def attrs_dict(a): return {k.lower():v or '' for k,v in a}

class Page(HTMLParser):
    """Parse metadata and visible prose without serializing the HTML."""
    def __init__(self,s):
        super().__init__(convert_charrefs=True)
        self.s=s; self.lines=[0]+[m.end() for m in re.finditer('\n',s)]
        self.head=None; self.head_end=None; self.body=None; self.body_end=None; self.html_tag=None
        self.title=''; self.title_start=None; self.spans=[]; self.metas=collections.defaultdict(list); self.canon=[]
        self.h=[]; self.paras=[]; self.links=[]; self.images=[]; self.capture=None; self.ignored=[]; self.in_head=False; self.in_body=False; self.refresh=False; self.schema=0; self.comments=[]; self.viewport=False; self.charset=False; self.charset_end=None
        self.feed(s); self.close()
    def pos(self):
        l,c=self.getpos(); return self.lines[l-1]+c
    def handle_startendtag(self,t,a):
        self.handle_starttag(t,a)
        if t not in ('meta','link','img','br','hr','input','source','area','base','col','embed','param','track','wbr'): self.handle_endtag(t)
    def handle_comment(self,data): self.comments.append((self.pos(),data.strip()))
    def handle_starttag(self,t,a):
        a=attrs_dict(a); start=self.pos(); end=start+len(self.get_starttag_text())
        if t=='html': self.html_tag=(start,end,a)
        if t=='head': self.head=(start,end); self.in_head=True
        if t=='body': self.body=start; self.in_body=True
        if t=='meta':
            k=(a.get('name') or a.get('property') or '').lower(); v=a.get('content','')
            if k: self.metas[k].append(v)
            if a.get('http-equiv','').lower()=='refresh': self.refresh=True
            if self.in_head:
                if k in META: self.spans.append((start,end))
                if k=='viewport': self.viewport=True
                if 'charset' in a or a.get('http-equiv','').lower()=='content-type': self.charset=True; self.charset_end=end
        if t=='link' and 'canonical' in a.get('rel','').lower().split():
            self.canon.append(a.get('href',''))
            if self.in_head: self.spans.append((start,end))
        if self.in_head and t=='title': self.title_start=start; self.capture=('title',[],start)
        if self.in_head and t=='script' and a.get('type','').lower()=='application/ld+json': self.schema+=1
        if self.in_body:
            if t in ('script','style','pre','code','nav','footer','aside','template','noscript','svg','math'): self.ignored.append(t)
            if t=='a' and a.get('href'): self.links.append(a['href'])
            if t=='img' and a.get('src'): self.images.append((a['src'],a.get('alt','')))
            if not self.ignored and t in ('h1','h2','h3','h4','h5','h6','p'):
                self.capture=(t,[],start)
    def handle_data(self,d):
        if self.capture and not self.ignored: self.capture[1].append(d)
    def handle_endtag(self,t):
        start=self.pos(); end=self.s.find('>',start)+1
        if self.capture and self.capture[0]==t:
            tag,parts,p=self.capture; v=clean(''.join(parts)); self.capture=None
            if t=='title': self.title=v; self.spans.append((p,end))
            elif t=='p' and v: self.paras.append((p,v))
            elif v: self.h.append((p,t,v))
        if t=='head': self.head_end=start; self.in_head=False
        if t=='body': self.body_end=start; self.in_body=False
        if t in self.ignored:
            i=len(self.ignored)-1-self.ignored[::-1].index(t); self.ignored=self.ignored[:i]
    def valid(self):
        return self.head is not None and self.head_end is not None and self.body is not None and self.head[1]<=self.head_end<self.body
    def restricted(self):
        return any(RESTRICT.search(v) or re.search(r'\bmax-image-preview\s*:\s*(?:none|standard)\b',v,re.I) for k in ('robots','googlebot','bingbot') for v in self.metas.get(k,[]))
    def noindex(self):
        return any(re.search(r'\b(noindex|none)\b',v,re.I) for k in ('robots','googlebot','bingbot') for v in self.metas.get(k,[]))

def strip_managed(s):
    p=Page(s); b=[x for x,c in p.comments if c=='CAAT-SEO:BEGIN']; e=[x for x,c in p.comments if c=='CAAT-SEO:END']
    if not b and not e: return s
    require(len(b)==len(e)==1 and p.head and p.head_end and p.head[1]<=b[0]<e[0]<p.head_end,'Malformed SEO managed block')
    # Block is inserted with its own trailing newline and no leading indentation.
    end=e[0]+len(END)
    if s[end:end+2]=='\r\n': end+=2
    elif s[end:end+1]=='\n': end+=1
    return s[:b[0]]+s[end:]

def strip_nav(s):
    p=Page(s); b=[x for x,c in p.comments if c=='CAAT-SEO-NAV:BEGIN']; e=[x for x,c in p.comments if c=='CAAT-SEO-NAV:END']
    if not b and not e: return s
    require(len(b)==len(e)==1 and p.body is not None and p.body_end is not None and p.body<b[0]<e[0]<p.body_end,'Malformed supplemental navigation block')
    end=e[0]+len(NAV_END)
    if s[end:end+2]=='\r\n': end+=2
    elif s[end:end+1]=='\n': end+=1
    return s[:b[0]]+s[end:]


def remove_spans(s,spans):
    for a,b in sorted(set(spans),reverse=True): s=s[:a]+s[b:]
    return s

def short(s,n):
    s=clean(s)
    if len(s)<=n: return s
    return s[:n-1].rsplit(' ',1)[0].rstrip(' ,;:-')+'…'

def lesson_key(rel):
    p=PurePosixPath(rel); m=LESSON.match(p.name); c=CHAPTER.match(p.parent.name)
    return (int(c.group(1)),int(m.group(1))) if m and c else None

def course_label(c): return c.removesuffix('_Course').replace('_',' ')

def details(rel,p,course,entry,tracked):
    k=lesson_key(rel); label=course_label(course) if course else ''
    chapter=''; topic=''; intro=''; pos=-1
    if k:
        for off,t,v in p.h:
            if re.match(r'^Chapter\s*\d+\s*[:.\-–—]',v,re.I) and not chapter: chapter=re.sub(r'^Chapter\s*\d+\s*[:.\-–—]\s*','',v,flags=re.I)
            if re.match(r'^Lesson\s*0*'+str(k[1])+r'\s*[:.\-–—]',v,re.I):
                topic=re.sub(r'^Lesson\s*\d+\s*[:.\-–—]\s*','',v,flags=re.I); pos=off; break
        if not topic:
            m=re.search(r'Lesson\s*0*'+str(k[1])+r'\s*[:.\-–—]\s*(.+?)(?:\s*\|\s*.+)?$',p.title,re.I)
            if m: topic=m.group(1)
        require(topic and len(topic)>4,f'Cannot identify lesson title: {rel}')
        for off,v in p.paras:
            if off>pos and len(v)>=55 and not re.search(r'^(support|copyright|created and maintained|send only|copy address)',v,re.I): intro=v; break
        require(intro,f'Cannot identify introductory lesson prose: {rel}')
        title=f'{topic} | {label} | {SITE}' if label.lower() not in topic.lower() else f'{topic} | {SITE}'
        desc=short(intro,170)
        section=[re.sub(r'^\d+[.)]\s*','',v) for off,t,v in p.h if off>pos and t in ('h2','h3') and not re.search(r'^(?:\d+[.)]\s*)?(?:software|python implementation|c\+\+ implementation|java implementation|matlab implementation|summary|references|exercises|next|previous|support|implementation)$',v,re.I)]
        keys=[topic,chapter,label]+[v for v in section if 7<=len(v)<=85][:4]
        typ='LearningResource'; name=topic
    elif rel=='index.html':
        title='Control Engineering & Robotics Courses | CaaT Academy'; name='CaaT Academy – Control & Robotics Lab'
        desc='Explore CaaT Academy courses in control engineering, robotics, system dynamics, automation, mathematical modeling and engineering simulation.'
        keys=['control engineering','robotics courses','adaptive control','system dynamics','robot control','engineering simulation']; typ='WebSite'
    else:
        name=next((v for _,t,v in p.h if t=='h1'),p.title.split('|')[0].strip())
        require(name,f'No page title or H1: {rel}')
        title=name if SITE.lower() in name.lower() else f'{name} | {SITE}'
        intro=next((v for _,v in p.paras if len(v)>=55), '') or next(iter(p.metas.get('description',[])),'')
        require(intro,f'No descriptive prose: {rel}')
        desc=short(intro,170); keys=[name,label]+[v for _,t,v in p.h if t=='h2' and len(v)<=85][:4]; typ='CollectionPage' if course else 'WebPage'
    keys=list(dict.fromkeys(v.strip() for v in keys if v.strip()))
    language=p.html_tag[2].get('lang','') if p.html_tag else ''
    language=language or 'en'
    can=url(rel)
    # Only existing, tracked raster images are eligible for social previews; do not invent image URLs.
    image=None
    for src,alt in p.images:
        u=urljoin(BASE+quote(rel,safe='/'),src); q=urlsplit(u)
        if u.startswith(BASE) and not q.query and not q.fragment:
            target=unquote(u[len(BASE):]); ext=PurePosixPath(target).suffix.lower()
            if target in tracked and ext in ('.png','.jpg','.jpeg','.webp','.gif'):
                image=(u,alt); break
    return dict(path=rel, title=title, name=name, description=desc, keywords=keys, canonical=can, language=language, type=typ, chapter=chapter, lesson=list(k) if k else None, course=label, course_url=url(entry) if entry else None, image=image, heading_count=len(p.h), h1_count=sum(t=='h1' for _,t,_ in p.h), original_schema=p.schema)

def markup(d,p,nl):
    def meta(k,v,prop=False): return f'<meta {"property" if prop else "name"}="{esc(k)}" content="{esc(v)}">'
    lines=[BEGIN]
    if not p.charset: lines.append('<meta charset="utf-8">')
    if not p.viewport: lines.append(meta('viewport','width=device-width, initial-scale=1'))
    lines.extend([f'<title>{esc(d["title"])}</title>',meta('description',d['description']),meta('author',AUTHOR),meta('keywords',', '.join(d['keywords'])),meta('robots','index, follow, max-image-preview:large'),f'<link rel="canonical" href="{esc(d["canonical"])}">'])
    for k,v in [('og:title',d['title']),('og:description',d['description']),('og:type','article' if d['lesson'] else 'website'),('og:url',d['canonical']),('og:site_name',SITE)]: lines.append(meta(k,v,True))
    lines.extend([meta('twitter:card','summary'),meta('twitter:title',d['title']),meta('twitter:description',d['description'])])
    if d['image']:
        u,a=d['image']; lines.extend([meta('og:image',u,True),meta('twitter:image',u)])
        if a: lines.extend([meta('og:image:alt',a,True),meta('twitter:image:alt',a)])
    publisher={'@type':'Organization','name':SITE,'url':BASE}
    schema={'@context':'https://schema.org','@type':d['type'],'@id':d['canonical']+'#resource','url':d['canonical'],'name':d['name'],'description':d['description'],'inLanguage':d['language'],'author':{'@type':'Person','name':AUTHOR},'publisher':publisher,'keywords':d['keywords']}
    if d['lesson']:
        schema.update(learningResourceType='Lesson',isPartOf={'@type':'Course','name':d['course'],'url':d['course_url'],'provider':publisher},about={'@type':'Thing','name':d['name']},position=d['lesson'][1])
    elif d['type']!='WebSite': schema['isPartOf']={'@type':'WebSite','name':SITE,'url':BASE}
    lines.extend(['<script type="application/ld+json" id="caat-seo-jsonld">',json.dumps(schema,ensure_ascii=False,indent=2).replace('\n',nl).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026'),'</script>',END])
    return nl.join(lines).replace('\r\r\n','\r\n')+nl

def optimize(raw,d):
    s,bom=decode(raw); s=strip_nav(strip_managed(s)); p=Page(s)
    require(p.valid(),f'Missing explicit HTML head/body: {d["path"]}')
    require(not p.refresh and not p.restricted(),f'Restrictive crawler directive or redirect needs manual review: {d["path"]}')
    before=s[p.body:]
    # Preserve third-party JSON-LD and all unrelated head markup. Fail on conflicting body SEO tags.
    count=sum(len(p.metas.get(k,[])) for k in META)+len(p.canon)+(1 if p.title else 0)
    require(count==len(p.spans),f'SEO tags outside head or duplicate/unclosed title: {d["path"]}')
    s=remove_spans(s,p.spans); p=Page(s)
    nl='\r\n' if '\r\n' in s else '\n'
    if p.html_tag and not p.html_tag[2].get('lang'):
        a,b,_=p.html_tag; tag=s[a:b]
        if re.search(r'\blang\s*=',tag,re.I): raise RuntimeError('Empty HTML lang attribute: '+d['path'])
        s=s[:b-1]+' lang="'+esc(d['language'])+'"'+s[b-1:]; p=Page(s)
    # Insert after existing charset, or directly after head if absent; stable on reruns.
    at=p.charset_end if p.charset_end is not None else p.head[1]; s=s[:at]+markup(d,p,nl)+s[at:]
    if d.get('nav_links'):
        parsed=Page(s); require(parsed.body_end is not None,'Missing closing body for supplemental links: '+d['path'])
        links=' | '.join(f'<a href="{esc(quote(posixpath.relpath(target, posixpath.dirname(d["path"])),safe="/"))}">{esc(label)}</a>' for target,label in d['nav_links'])
        block=NAV_BEGIN+nl+'<nav aria-label="Supplemental course navigation"><p>'+links+'</p></nav>'+nl+NAV_END+nl
        s=s[:parsed.body_end]+block+s[parsed.body_end:]
    clean_body=strip_nav(s); clean_page=Page(clean_body)
    out=Page(s); require(out.valid() and clean_body[clean_page.body:]==before,f'Original body content changed: {d["path"]}')
    require(out.title==d['title'] and out.canon==[d['canonical']],f'Title/canonical verification failed: {d["path"]}')
    for k,v in [('description',d['description']),('author',AUTHOR),('keywords',', '.join(d['keywords']))]: require(out.metas.get(k)==[v],f'{k} verification failed: {d["path"]}')
    require(len(out.metas.get('robots',[]))==1 and not out.noindex(),f'Robots verification failed: {d["path"]}')
    require(all(target in set(filter(None,(local_link(d['path'],h) for h in out.links))) for target,_ in d.get('nav_links',[])),f'Supplemental link verification failed: {d["path"]}')
    # Validate generated JSON-LD; other JSON-LD remains untouched.
    m=re.search(r'<script type="application/ld\+json" id="caat-seo-jsonld">\s*(.*?)\s*</script>',s,re.S)
    require(m and json.loads(m.group(1))['url']==d['canonical'],f'JSON-LD verification failed: {d["path"]}')
    return encode(s,bom),sha(encode(before,False))

def atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.caat-seo-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def read_existing(p): return p.read_bytes() if p.is_file() else None

def local_link(rel,href):
    if not href or href.startswith(('#','mailto:','javascript:','tel:','data:')): return None
    u=urlsplit(urljoin(BASE+quote(rel,safe='/'),href))
    base=urlsplit(BASE)
    if (u.scheme,u.netloc)!=(base.scheme,base.netloc) or not u.path.startswith(base.path): return None
    path=unquote(u.path[len(base.path):]); return path+'index.html' if not path or path.endswith('/') else path

def workflow():
    return b'''name: CaaT Academy SEO validation
on:
  push:
    paths:
      - '**.html'
      - '**.htm'
      - 'sitemap.xml'
      - 'robots.txt'
      - 'llms.txt'
      - '.github/caat-seo.json'
      - '.github/scripts/caat_seo.py'
      - '.github/workflows/caat-seo.yml'
  pull_request:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.13'
      - name: Verify metadata and sitemap without writing files
        run: python .github/scripts/caat_seo.py --repo . --mode check --configured
'''

def build(root,requested,configured):
    tracked=set(x.decode('utf-8') for x in git(root,'ls-files','-z','--cached').split(b'\0') if x)
    untracked=set(x.decode('utf-8') for x in git(root,'ls-files','-z','--others','--exclude-standard').split(b'\0') if x)
    def html_candidate(x):
        p=PurePosixPath(x)
        if p.suffix.lower() not in ('.html','.htm') or p.name.lower() in SKIP_ROOT: return False
        return len(p.parts)==1 or (p.parts[0]=='Lectures' and len(p.parts)>=3 and (lesson_key(x) or p.name.lower() in ('index.html','index.htm')))
    cfg=file_at(root,CONFIG)
    old_cfg=json.loads(cfg.read_text(encoding='utf-8')) if cfg.is_file() else {'version':1,'courses':[]}
    require(old_cfg.get('version')==1 and isinstance(old_cfg.get('courses'),list),'Unsupported SEO config')
    courses=sorted(set(old_cfg['courses'] if configured else old_cfg['courses']+requested))
    selected=courses if configured else requested
    require(bool(selected),'No selected courses')
    for c in courses: require(re.fullmatch(r'[A-Za-z0-9_\-]+',c),f'Invalid course folder: {c}')
    # Treat untracked lesson HTML as a preflight failure instead of advertising unpublished pages.
    pending=sorted(x for x in untracked if html_candidate(x))
    require(not pending,'Untracked candidate HTML: stage/commit or remove before audit: '+', '.join(pending[:12]))
    require('index.html' in tracked,'Tracked root index.html is required')
    paths=sorted(x for x in tracked if html_candidate(x))
    pages={}; skipped={}; warnings=[]; source={}
    for rel in paths:
        p=file_at(root,rel); require(p.is_file(),f'Tracked page missing: {rel}'); raw=p.read_bytes(); source[rel]=raw
        try: s,_=decode(raw); stripped=strip_nav(strip_managed(s)); doc=Page(stripped)
        except Exception as e: raise RuntimeError(f'Cannot parse {rel}: {e}') from e
        if not doc.valid(): skipped[rel]='No explicit complete HTML head/body'; continue
        if doc.refresh or doc.noindex(): skipped[rel]='Redirect or noindex'; continue
        # Do not turn an explicit non-self canonical on an untouched course into a sitemap entry.
        is_target=len(PurePosixPath(rel).parts)==1 or any(rel.startswith('Lectures/'+c+'/') for c in selected)
        if not is_target and doc.canon and any(urljoin(BASE+quote(rel,safe='/'),v)!=url(rel) for v in doc.canon): skipped[rel]='Non-self canonical'; continue
        pages[rel]=doc
    entries={}; lesson_order={}
    for c in courses:
        prefix='Lectures/'+c+'/'
        lessons=sorted((x for x in pages if x.startswith(prefix) and lesson_key(x)),key=lesson_key)
        require(lessons,f'No eligible tracked lessons found: {c}')
        expected=[x for x in paths if x.startswith(prefix) and lesson_key(x)]
        require(len(expected)==len(lessons),f'Some lesson pages are ineligible in {c}: '+str({x:skipped.get(x) for x in expected if x not in lessons}))
        require(len({lesson_key(x) for x in lessons})==len(lessons),f'Duplicate chapter/lesson coordinates: {c}')
        entries[c]=next((x for x in pages if x in (prefix+'index.html',prefix+'index.htm')),lessons[0]); lesson_order[c]=lessons
    targets=sorted(x for x in pages if len(PurePosixPath(x).parts)==1 or any(x.startswith('Lectures/'+c+'/') for c in selected))
    require('index.html' in targets,'Homepage is not indexable')
    plan={}; rows=[]; details_by_course={}; target_urls=set(); title_seen=set(); desc_seen=set(); keyword_seen=set()
    def put(rel,data):
        p=file_at(root,rel); old=read_existing(p)
        if old!=data: plan[rel]=(old,data)
    for rel in targets:
        doc=pages[rel]; parts=PurePosixPath(rel).parts; c=parts[1] if len(parts)>1 else None
        d=details(rel,doc,c,entries.get(c),tracked)
        require(not doc.restricted(),f'Existing restrictive robots directives need explicit review: {rel}')
        if doc.canon and any(urljoin(BASE+quote(rel,safe='/'),v)!=d['canonical'] for v in doc.canon):
            raise RuntimeError(f'Existing canonical differs from intended URL; review manually: {rel}: {doc.canon}')
        # Rare shared titles/intros: add the real chapter/lesson context, not arbitrary identifiers.
        if d['title'].casefold() in title_seen:
            require(d['lesson'],f'Duplicate title: {rel}'); d['title']=f'{d["name"]} – Chapter {d["lesson"][0]}, Lesson {d["lesson"][1]} | {d["course"]} | {SITE}'
        if d['description'].casefold() in desc_seen:
            require(d['lesson'],f'Duplicate description: {rel}'); d['description']=short(d['name']+': '+d['description'],170)
            if d['description'].casefold() in desc_seen: d['description']=short(f'Chapter {d["lesson"][0]}, lesson {d["lesson"][1]}: '+d['description'],170)
        key=', '.join(d['keywords']).casefold()
        if key in keyword_seen and d['lesson']: d['keywords'].append(f'{d["course"]} chapter {d["lesson"][0]} lesson {d["lesson"][1]}'); key=', '.join(d['keywords']).casefold()
        require(d['title'].casefold() not in title_seen and d['description'].casefold() not in desc_seen and key not in keyword_seen and d['canonical'] not in target_urls,f'Duplicate metadata: {rel}')
        title_seen.add(d['title'].casefold()); desc_seen.add(d['description'].casefold()); keyword_seen.add(key); target_urls.add(d['canonical'])
        local=set(filter(None,(local_link(rel,h) for h in doc.links)))
        d['nav_links']=[]
        if d['lesson']:
            order=lesson_order[c]; i=order.index(rel)
            wanted=[('index.html','CaaT Academy course catalog')]
            if i: wanted.append((order[i-1],'Previous lesson'))
            if i+1<len(order): wanted.append((order[i+1],'Next lesson'))
            if entries[c]!=rel and entries[c] not in [x for x,_ in wanted]: wanted.append((entries[c],d['course']+' course start'))
            d['nav_links']=[(target,label) for target,label in wanted if target not in local]
        raw=source[rel]; out,bodysha=optimize(raw,d)
        again,_=optimize(out,d); require(again==out,f'Idempotence failed: {rel}')
        old=Page(decode(raw)[0]); put(rel,out)
        local=set(filter(None,(local_link(rel,h) for h in doc.links)))
        broken=sorted(x for x in local if x not in tracked and x.rstrip('/') not in tracked)
        if broken: warnings.append(f'{rel}: {len(broken)} unresolved local link target(s)')
        if not d['h1_count']: warnings.append(f'{rel}: no visible H1 found')
        if doc.schema: warnings.append(f'{rel}: {doc.schema} pre-existing JSON-LD blocks preserved; review semantic overlap')
        if not d['image']: warnings.append(f'{rel}: no tracked local raster social image found; image metadata omitted')
        d.update(body_sha256=bodysha,old_sha256=sha(raw),new_sha256=sha(out),changed=raw!=out,local_links=len(local),broken_local_links=broken,before={k:bool(old.metas.get(k)) for k in ('description','author','keywords','robots','og:title','twitter:card')},before_title=old.title,before_canonical=old.canon,before_schema=old.schema)
        rows.append(d)
        if c: details_by_course.setdefault(c,[]).append(d)
    # Check course navigation already present; avoid changing the teaching body or duplicate menus.
    navigation={}
    for c,ds in details_by_course.items():
        lessons=sorted((d for d in ds if d['lesson']),key=lambda d:d['lesson']); missing=[]
        for i,d in enumerate(lessons):
            rel=d['path']; local=set(filter(None,(local_link(rel,h) for h in pages[rel].links)))
            wanted={'index.html'}
            if i: wanted.add(lessons[i-1]['path'])
            if i+1<len(lessons): wanted.add(lessons[i+1]['path'])
            for x in sorted(wanted-local): missing.append({'page':rel,'missing_link_to':x})
        navigation[c]={'lesson_count':len(lessons),'missing_navigation_before':missing,'supplemental_links_added':sum(len(d['nav_links']) for d in lessons)}
    # Full-site sitemap, even though other course HTML is not edited. No invented lastmod dates.
    locations=sorted({url(x) for x in pages})
    require(len(locations)==len(pages),'Duplicate canonical sitemap URLs (index.html/index.htm conflict)')
    require(len(locations)<=50000,'Sitemap requires sharding above 50,000 URLs')
    xml='<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="'+NS+'">\n'+''.join('  <url><loc>'+esc(u)+'</loc></url>\n' for u in locations)+'</urlset>\n'
    require([e.text for e in ET.fromstring(xml).findall('{'+NS+'}url/{'+NS+'}loc')]==locations,'Sitemap XML validation failed')
    require(len(xml.encode())<=50*1024*1024,'Sitemap exceeds 50 MB')
    existing_sitemap=read_existing(file_at(root,'sitemap.xml'))
    if existing_sitemap:
        tree=ET.fromstring(existing_sitemap)
        require(tree.tag=='{'+NS+'}urlset','Existing sitemap is not a standard urlset; review before replacing')
        removed=sorted(set(e.text for e in tree.findall('{'+NS+'}url/{'+NS+'}loc') if e.text)-set(locations))
        if removed: warnings.append(f'Sitemap regeneration removes {len(removed)} previous URL(s); see sitemap_removed_urls in report')
    else: removed=[]
    put('sitemap.xml',xml.encode())
    # Project robots is informational on github.io subpath; actual authority belongs to host root.
    robots=file_at(root,'robots.txt'); existing=robots.read_bytes() if robots.exists() else b''
    if existing:
        s=existing.decode('utf-8-sig'); add='Sitemap: '+BASE+'sitemap.xml'
        if not any(line.strip().casefold()==add.casefold() for line in s.splitlines()):
            put('robots.txt',existing+(b'' if existing.endswith(b'\n') else b'\n')+add.encode()+b'\n')
        warnings.append('Existing project robots.txt directives preserved; review effective host-root rules separately.')
    else:
        put('robots.txt',('# Project-level copy only on github.io; effective file is /robots.txt at host root.\nUser-agent: *\nDisallow:\n\nSitemap: '+BASE+'sitemap.xml\n').encode())
    # Optional, experimental human/AI-readable catalog; no search ranking promises.
    llms='# CaaT Academy\n\n> Free educational resources in control engineering, robotics and system dynamics.\n\nAuthor: '+AUTHOR+'\n\n- [Academy course catalog]('+BASE+')\n- [XML sitemap]('+BASE+'sitemap.xml)\n\n## Course entry points\n\n'
    all_courses=sorted({PurePosixPath(x).parts[1] for x in pages if x.startswith('Lectures/') and lesson_key(x)})
    for c in all_courses:
        prefix='Lectures/'+c+'/'; first=min((x for x in pages if x.startswith(prefix) and lesson_key(x)),key=lesson_key)
        llms+=f'- [{course_label(c)}]({url(first)})\n'
    existing_llms=read_existing(file_at(root,'llms.txt'))
    marker=b'<!-- CAAT-SEO generated catalog -->\n'
    require(not existing_llms or existing_llms.startswith(marker),'Existing unmanaged llms.txt: review before replacement')
    put('llms.txt',marker+llms.encode())
    put(CONFIG,jbytes({'version':1,'courses':courses}))
    # Install reusable validator and CI; protect pre-existing unrelated files.
    script_bytes=Path(__file__).read_bytes()
    for rel,content in [(SCRIPT,script_bytes),(WORKFLOW,workflow())]:
        old=read_existing(file_at(root,rel)); require(old is None or old==content,f'Existing different managed tool/workflow: {rel}; review upgrade manually'); put(rel,content)
    other_html=sorted(x for x in tracked if PurePosixPath(x).suffix.lower() in ('.html','.htm') and any(x.startswith('Lectures/'+c+'/') for c in selected) and x not in paths)
    if other_html: warnings.append('Non-lesson/non-index HTML in selected course left unchanged; see report.')
    report={'version':1,'base_url':BASE,'author':AUTHOR,'selected_courses':selected,'configured_courses':courses,'html_target_count':len(targets),'lesson_count':sum(bool(d['lesson']) for d in rows),'site_sitemap_urls':len(locations),'sitemap_locations':locations,'sitemap_removed_urls':removed,'skipped_pages':skipped,'other_course_html_not_modified':other_html,'changes':list(plan),'navigation':navigation,'warnings':warnings,'pages':rows,'coverage_before':{k:sum(d['before'][k] for d in rows) for k in rows[0]['before']},'coverage_after':{'title':len(rows),'description':len(rows),'author':len(rows),'keywords':len(rows),'canonical':len(rows),'robots':len(rows),'og_title':len(rows),'twitter_card':len(rows),'managed_json_ld':len(rows)},'body_preservation':'Verified byte-identical original body suffix for every target after excluding optional supplemental navigation blocks. No original educational content modified.','git_status_before':git(root,'status','--short').decode('utf-8','replace')}
    return plan,report

def backup_plan(root,plan,evidence):
    files=[]
    for rel,(old,new) in plan.items():
        files.append({'path':rel,'before_sha256':sha(old) if old is not None else None,'after_sha256':sha(new)})
        if old is not None: atomic(evidence/'backup'/rel,old)
        atomic(evidence/'candidate'/rel,new)
    atomic(evidence/'manifest.json',jbytes({'root':str(root),'files':files}))

def restore(root,evidence):
    manifest=json.loads((evidence/'manifest.json').read_text(encoding='utf-8'))
    require(Path(manifest['root']).resolve()==root,'Backup belongs to another checkout')
    # Validate all hashes before any writes; refuse rollback over later user edits.
    for row in manifest['files']:
        rel=row['path']; cur=read_existing(file_at(root,rel)); h=sha(cur) if cur is not None else None
        require(h in (row['before_sha256'],row['after_sha256']),f'Rollback would overwrite later edits: {rel}')
        if row['before_sha256'] is not None: require(sha((evidence/'backup'/rel).read_bytes())==row['before_sha256'],f'Backup corruption: {rel}')
    for row in reversed(manifest['files']):
        p=file_at(root,row['path'])
        if row['before_sha256'] is None: p.unlink(missing_ok=True)
        else: atomic(p,(evidence/'backup'/row['path']).read_bytes())
    print('CAAT_SEO_ROLLBACK=PASS')

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--repo',required=True,type=Path); ap.add_argument('--mode',choices=['preview','apply','check','rollback'],default='preview'); ap.add_argument('--course',action='append'); ap.add_argument('--configured',action='store_true'); ap.add_argument('--evidence',type=Path)
    args=ap.parse_args(); root=args.repo.resolve(); ev=args.evidence.resolve() if args.evidence else None
    require(root.is_dir(),'Repository folder missing'); require(Path(git(root,'rev-parse','--show-toplevel').decode().strip()).resolve()==root,'Not repository root')
    if ev: require(not ev.is_relative_to(root),'Evidence must be outside repository')
    if args.mode=='rollback': require(ev is not None,'Rollback requires evidence directory'); restore(root,ev); return 0
    if args.mode in ('preview','apply'):
        require(ev is not None,'Preview/apply requires --evidence outside repo'); ev.mkdir(parents=True,exist_ok=False)
    plan,report=build(root,args.course or [DEFAULT],args.configured)
    report['mode']=args.mode
    if ev:
        atomic(ev/'seo-report.json',jbytes(report))
        atomic(ev/'host-root-robots-INSTRUCTIONS.txt',('Effective location: https://mohammadijoo.github.io/robots.txt\nMerge into the existing host-root file; do not overwrite unrelated rules.\nEnsure Googlebot, Bingbot and OAI-SearchBot are not blocked for /CaaT_Academy/.\nSitemap: '+BASE+'sitemap.xml\nGPTBot training permissions are a separate choice; this script does not change them.\n').encode())
        backup_plan(root,plan,ev)
    print(f'HTML_TARGETS={report["html_target_count"]}; LESSONS={report["lesson_count"]}; SITEMAP_URLS={report["site_sitemap_urls"]}; CHANGED_FILES={len(plan)}; WARNINGS={len(report["warnings"])}')
    if args.mode=='check':
        for rel in plan: print('SEO_UPDATE_REQUIRED '+rel)
        print('CAAT_SEO_CHECK='+('FAIL' if plan else 'PASS')); return 1 if plan else 0
    if args.mode=='preview': print('CAAT_SEO_PREVIEW=PASS; NO_REPOSITORY_WRITES'); return 0
    for rel,(old,new) in plan.items(): require(read_existing(file_at(root,rel))==old,f'File changed after preflight: {rel}')
    try:
        for rel,(old,new) in plan.items(): atomic(file_at(root,rel),new)
        for rel,(old,new) in plan.items(): require(read_existing(file_at(root,rel))==new,f'Write verification failed: {rel}')
        # Recompute plan against the new working tree; no generated file should need another write.
        second,_=build(root,args.course or [DEFAULT],args.configured); require(not second,'Post-apply validation requires extra changes: '+str(list(second)))
    except BaseException:
        restore(root,ev); raise
    atomic(ev/'receipt.json',jbytes({'status':'PASS','changed_files':len(plan),'report_sha256':sha((ev/'seo-report.json').read_bytes()),'manifest_sha256':sha((ev/'manifest.json').read_bytes()),'git_status_after':git(root,'status','--short').decode('utf-8','replace')}))
    print('CAAT_SEO_APPLY_VERIFY=PASS; NO_GIT_STAGE_COMMIT_OR_PUSH'); return 0

if __name__=='__main__':
    try: sys.exit(main())
    except Exception as exc:
        print('CAAT_SEO=FAIL: '+str(exc),file=sys.stderr); traceback.print_exc(); sys.exit(2)
