"""Uitwijkbron voor een onbeschikbare V-test PDF. Geen prijsgoedkeuring.
Alleen een unieke detailpagina voor exact product-ID en maand, daarna hashcontrole.
"""
import hashlib
import re
from functools import lru_cache
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse, parse_qs
from urllib.request import Request, urlopen

HOST = "energieplatform-vlaanderen.be"
ARCHIEF = "https://" + HOST + "/tariefkaartarchief?energie=Elektriciteit&segment=Woning"

def vertrouwd(url):
    p = urlparse(url)
    return p.scheme == "https" and p.netloc == HOST and not p.fragment

def ophalen(url, maximum):
    if not vertrouwd(url): raise ValueError("Onverwachte archief-URL")
    with urlopen(Request(url, headers={"User-Agent":"Mozilla/5.0"}), timeout=30) as r:
        if not vertrouwd(r.geturl()): raise ValueError("Onverwachte archiefredirect")
        data = r.read(maximum + 1)
    if len(data) > maximum: raise ValueError("Archiefantwoord te groot")
    return data

class Links(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.links=[]; self.canon=set(); self.pdf=set()
        self.feed(html)
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=="a" and a.get("href"): self.links.append(a["href"])
        if tag=="link" and a.get("rel")=="canonical": self.canon.add(a.get("href"))
        if tag=="object" and a.get("type")=="application/pdf": self.pdf.add(a.get("data",""))

def unieke_detail(html, pid, maand):
    candidates=set()
    for href in Links(html).links:
        url=urljoin(ARCHIEF,href); p=urlparse(url)
        if (vertrouwd(url) and not p.query and
                re.fullmatch(rf"/tariefkaart/{re.escape(pid)}-[a-z0-9-]+-{re.escape(maand)}",p.path)):
            candidates.add(url)
    if len(candidates)!=1: raise ValueError(f"Geen unieke archiefkaart {pid} {maand}")
    return candidates.pop()

def pdf_link(url, href):
    full=urljoin(url,href); p=urlparse(full); q=parse_qs(p.query)
    if (vertrouwd(full) and p.path=="/tariefkaartarchief" and set(q)<= {"pdf","ruw"}
            and len(q.get("pdf",[]))==1 and re.fullmatch("[a-f0-9]{64}",q["pdf"][0])
            and ("ruw" not in q or q["ruw"]==["1"])):
        return q["pdf"][0]
    return None

def unieke_pdf(html, url):
    links=Links(html)
    if links.canon!={url}: raise ValueError("Canonieke archiefdetailpagina wijkt af")
    objects={pdf_link(url,h) for h in links.pdf}
    direct={pdf_link(url,h) for h in links.links}-{None}
    if len(objects)!=1 or None in objects or not objects.issubset(direct):
        raise ValueError("Geen unieke overeenstemmende archief-PDF")
    return objects.pop()

def controle_hash(data, sha):
    if not data.startswith((b"%PDF-", b"\xef\xbb\xbf%PDF-")) or hashlib.sha256(data).hexdigest()!=sha:
        raise ValueError("Archief-PDF of SHA256 ongeldig")
    return data

@lru_cache(maxsize=2)
def archief_html(energie="Elektriciteit"):
    if energie not in ("Elektriciteit", "Gas"):
        raise ValueError("Onbekend archieftype")
    return ophalen(ARCHIEF.replace("energie=Elektriciteit", "energie="+energie),5_000_000).decode("utf-8")

def download_archief(pid, maand):
    energie = "Gas" if pid in {"10670", "17136", "18423", "15047", "15635"} else "Elektriciteit"
    detail=unieke_detail(archief_html(energie),pid,maand)
    sha=unieke_pdf(ophalen(detail,2_000_000).decode("utf-8"),detail)
    return controle_hash(ophalen("https://"+HOST+"/tariefkaartarchief?pdf="+sha+"&ruw=1",15_000_000),sha)
