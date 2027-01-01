#!/usr/bin/env python3
"""Vind kandidaten in oude PDF-links en nieuwe contractmaandpagina's.
Alleen kandidaatdetectie; PDF-hash, formule, index en kosten blijven aparte controles.
"""
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse
import requests
from controle_gas_tariefkaarten import GAS_CONTRACTEN

HOST = "energieplatform-vlaanderen.be"
URL = "https://" + HOST + "/tariefkaartarchief?energie=Gas&segment=Woning"
OUTPUT = Path("gas_gevonden_tariefkaarten.json")
TARGETS = {naam: tuple(gegevens["archief_identificatie"])
           for naam, gegevens in GAS_CONTRACTEN.items() if "archief_identificatie" in gegevens}
# Gecontroleerde gasproduct-ID's uit de aangeleverde gasarchief-HTML.
PRODUCT_IDS = {"Ecofix Flexy Online": "15047", "TotalEnergies myEssential Variabel Gas": "15635",
               "Luminus BasicFlex Online Gas": "17136", "ENGIE Flow Gas": "10670",
               "OCTA+ Boost Flex Gas": "18423"}
MONTHS = dict(zip("jan feb mrt apr mei jun jul aug sep okt nov dec".split(), range(1,13)))
MONTHS.update(dict(zip("januari februari maart april mei juni juli augustus september oktober november december".split(), range(1,13))))
MONTH_PATTERN = re.compile(r"\bkaart\s+(" + "|".join(sorted(MONTHS,key=len,reverse=True)) + r")\s+(20\d{2})\b", re.I)
MONTH_TEXT = dict(zip(range(1,13),"januari februari maart april mei juni juli augustus september oktober november december".split()))

class Node:
    def __init__(self, tag, attrs=()):
        self.tag, self.attrs, self.parts = tag, dict(attrs), []
    def walk(self, tag=None):
        for part in self.parts:
            if isinstance(part, Node):
                if tag is None or part.tag == tag:
                    yield part
                yield from part.walk(tag)
    def text(self):
        return " ".join(" ".join(p.text() if isinstance(p,Node) else p for p in self.parts).split())

class Tree(HTMLParser):
    VOID = set("area base br col embed hr img input link meta param source track wbr".split())
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]
        self.feed(source)
    def handle_starttag(self, tag, attrs):
        node = Node(tag,attrs)
        self.stack[-1].parts.append(node)
        if tag not in self.VOID:
            self.stack.append(node)
    def handle_startendtag(self, tag, attrs):
        self.stack[-1].parts.append(Node(tag,attrs))
    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1,0,-1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return
    def handle_data(self, data):
        self.stack[-1].parts.append(data)

def norm(value):
    return re.sub(r"[^a-z0-9]+", "", value.casefold().replace("ï","i").replace("ë","e"))

def trusted(url):
    try:
        p = urlparse(url)
        return (p.scheme == "https" and p.hostname == HOST and p.port in (None,443)
                and p.username is None and p.password is None and not p.fragment)
    except ValueError:
        return False

def raw_pdf(url):
    """Alleen oorspronkelijke, gehashte archief-PDF; geen externe PDF of schatting."""
    if not trusted(url):
        return None
    p = urlparse(url)
    q = parse_qs(p.query, keep_blank_values=True)
    if p.path.rstrip("/") != "/tariefkaartarchief" or set(q) - {"pdf","ruw"}:
        return None
    if len(q.get("pdf",[])) != 1 or not re.fullmatch(r"[a-fA-F0-9]{64}",q["pdf"][0]):
        return None
    if "ruw" in q and q["ruw"] != ["1"]:
        return None
    return f"https://{HOST}/tariefkaartarchief?pdf={q['pdf'][0].lower()}&ruw=1"

def detail_link(url, name, month):
    if not trusted(url):
        return False
    p = urlparse(url)
    pid = PRODUCT_IDS.get(name)
    return bool(pid and not p.query and re.fullmatch(
        rf"/tariefkaart/{pid}-[a-z0-9-]+-{re.escape(month)}",p.path))

def parse_archive(source):
    root = Tree(source).root
    result = {name: [] for name in TARGETS}
    for group in root.walk():
        if "data-archief-groep" not in group.attrs:
            continue
        heading = next(group.walk("h2"),None)
        if heading is None:
            continue
        supplier = heading.text()
        for det in group.walk("details"):
            if "data-zoek" not in det.attrs or det.attrs.get("data-type","").casefold() != "variabel":
                continue
            summary = next(det.walk("summary"),None)
            title = next(summary.walk("strong"),None) if summary else None
            if title is None:
                continue
            product = title.text()
            for name,(company,contract) in TARGETS.items():
                if norm(company) not in norm(supplier):
                    continue
                if norm(product) not in (norm(contract),norm(company+" "+contract),norm(contract+" Gas"),norm(company+" "+contract+" Gas")):
                    continue
                allowed = set(det.attrs.get("data-maanden","").split())
                for li in det.walk("li"):
                    for link in li.walk("a"):
                        match = MONTH_PATTERN.search(link.text())
                        if not match or "href" not in link.attrs:
                            continue
                        month = f"{match.group(2)}-{MONTHS[match.group(1).lower()]:02d}"
                        if allowed and month not in allowed:
                            continue
                        url = urljoin(URL,link.attrs["href"])
                        pdf = raw_pdf(url)
                        if pdf:
                            result[name].append({"tariefmaand_archief":month,"pdf_url":pdf})
                        elif detail_link(url,name,month):
                            result[name].append({"tariefmaand_archief":month,"detail_url":url})
    return result

def resolve_detail(source, name, month, url):
    if not detail_link(url,name,month):
        raise ValueError("Detail-URL komt niet overeen met gascontract en maand")
    root = Tree(source).root
    canon = {n.attrs.get("href") for n in root.walk("link") if n.attrs.get("rel") == "canonical"}
    if canon != {url}:
        raise ValueError("Canonieke contractmaand wijkt af")
    headings = [n.text() for n in root.walk("h1")]
    company,product = TARGETS[name]
    if len(headings) != 1 or norm(company) not in norm(headings[0]) or norm(product) not in norm(headings[0]):
        raise ValueError("Contractidentiteit detailpagina niet bevestigd")
    y,m = month.split("-")
    if not re.search(rf"\b{MONTH_TEXT[int(m)]}\s+{y}\b",headings[0],re.I):
        raise ValueError("Tariefmaand detailpagina niet bevestigd")
    objects = {raw_pdf(urljoin(url,n.attrs.get("data",""))) for n in root.walk("object")
               if n.attrs.get("type") == "application/pdf"}
    buttons = {raw_pdf(urljoin(url,n.attrs.get("href",""))) for n in root.walk("a")
               if n.text() == "Enkel de PDF"}
    if len(objects) != 1 or None in objects or objects != buttons:
        raise ValueError("Geen unieke overeenstemmende ingebedde en directe PDF")
    return {"tariefmaand_archief":month,"pdf_url":next(iter(objects))}

def resolve_candidates(candidates, fetch):
    result = {}
    for name, items in candidates.items():
        ordered = sorted(items,key=lambda i:i["tariefmaand_archief"],reverse=True)
        seen = set(); resolved = []
        # Bestaande keten gebruikt alleen de nieuwste kaart. Maximaal drie details
        # per contract, net als het oorspronkelijke publicatieformaat.
        for item in ordered:
            link = item.get("detail_url") or item.get("pdf_url")
            if link in seen:
                continue
            seen.add(link)
            if len(seen) > 3:
                break
            try:
                row = (resolve_detail(fetch(link),name,item["tariefmaand_archief"],link)
                       if "detail_url" in item else item)
                if row["pdf_url"] not in {r["pdf_url"] for r in resolved}:
                    resolved.append(row)
            except (ValueError,requests.RequestException) as exc:
                print(f"{name} {item['tariefmaand_archief']}: detail niet bevestigd ({exc})")
        result[name] = resolved
    return result

def fetch(url):
    if not trusted(url):
        raise ValueError("Onverwachte bron")
    response = requests.get(url,timeout=40,allow_redirects=False,headers={
        "User-Agent":"Mozilla/5.0 (compatible; EerlijkeEnergie-GasBronzoeker/2.0)"})
    response.raise_for_status()
    if response.status_code != 200 or not trusted(response.url) or len(response.content) > 5_000_000:
        raise ValueError("Onverwacht bronantwoord")
    if "html" not in response.headers.get("Content-Type","").lower():
        raise ValueError("Bron is geen HTML")
    return response.text

def main():
    archive = parse_archive(fetch(URL))
    result = resolve_candidates(archive,fetch)
    report = {"schema_version":1,"status":"kandidaten_niet_gevalideerd","archief_url":URL,
              "gecontroleerd_op_utc":datetime.now(timezone.utc).isoformat(),
              "waarschuwing":"Archiefmaand en PDF-link zijn kandidaten, geen bevestiging van prijsformule, indexwaarde, contractgeldigheid of jaarprijs.",
              "contracten":{}}
    for name, rows in result.items():
        report["contracten"][name] = {"gevonden":bool(rows),"aantal":len(rows),"kandidaten":rows}
        print(f"{name}: {len(archive[name])} archieflinks, {len(rows)} PDF-kandidaten; nieuwste: {rows[0]['tariefmaand_archief'] if rows else 'geen'}")
    tmp = OUTPUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    tmp.replace(OUTPUT)
    print(f"Rapport geschreven: {OUTPUT}")

if __name__ == "__main__":
    main()
