import datetime as dt
import io
from decimal import Decimal
import pdfplumber
from controle_alle_prijzen import download_pdf
from lees_tariefkaart import MAANDNAMEN
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
from haal_engie_gasindex_op import parse_index_tables, URL as GAS_URL

ELEC_URL = GAS_URL.replace('parameters-gas', 'parameters-elektriciteit')

def parse(html, index, today):
    return parse_index_tables(html, index, today, alle_tabellen_controleren=True, wacht_op_vorige_maand=True)

def fetch(url):
    r=requests.get(url,timeout=40); r.raise_for_status(); return r.text

def lees_jaarparameter(inhoud, today):
    if today.year >= 2027:
        from tariefkaart_2027 import lees
        kaart = lees(inhoud, "10667", today)
        if kaart["indexnaam"] != "EPEXDAM":
            raise ValueError("Verkeerde EPEXDAM-index")
        # Bronparameter uit nieuwe Flow-kaart, uitdrukkelijk EUR/MWh.
        # Geen contractprijs, geen mutatie van persoonlijke prijsformules.
        return float(kaart["jaarparameter_eur_mwh"])
    with pdfplumber.open(io.BytesIO(inhoud)) as pdf:
        eerste = pdf.pages[0].extract_text() or ''
        maand = MAANDNAMEN[today.month-1]
        if not re.search(rf'contracten afgesloten in {maand} {today.year}\b', eerste, re.I) or not re.search(r'\bFlow\b', eerste):
            raise ValueError('Verkeerde Flow-tariefkaart of maand')
        links = '\n'.join(p.crop((0,0,p.width/2,p.height)).extract_text() or '' for p in pdf.pages[1:])
    afname = re.search(r'\(2\) De prijsformules.*?(?=\(3\) Het injectietarief)', links, re.S)
    if not afname: raise ValueError('Afnameblok ontbreekt')
    waarden = re.findall(r'geschatte jaarlijkse parameter EPEXDAM bedraagt\s+([\d,]+)\s*€/MWh', afname.group(), re.I)
    if len(waarden)!=1: raise ValueError('Jaarparameter niet uniek')
    d = lambda x: Decimal(x.replace(',', '.'))
    v = d(waarden[0])
    rijen = re.findall(r'Afname\(2\)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)', eerste)
    if len(rijen)!=2: raise ValueError('Afnameprijzen niet uniek')
    for i, naam in enumerate(('Enkelvoudig','Tweevoudig piekuren','Tweevoudig daluren','Uitsluitend nacht')):
        f = re.search(rf'{naam}\s*=\s*([\d,]+)\s*\+\s*\(([\d,]+)\s*x\s*EPEXDAM\)', afname.group(), re.I)
        if not f: raise ValueError('Formule ontbreekt: '+naam)
        berekend = (d(f[1])+d(f[2])*v)*Decimal('1.06')
        if abs(berekend-d(rijen[1][i]))>Decimal('0.001'): raise ValueError('Jaarprijs wijkt af: '+naam)
    print(f'Flow {today:%Y-%m}: afnamejaarparameter {v} EUR/MWh; vier jaarprijzen gevalideerd')
    return float(v)

def lees_gasjaarparameter(inhoud, today):
    from tariefkaart_2027 import lees
    kaart = lees(inhoud, "10670", today)
    if kaart["indexnaam"] != "ZTPDAM (Heren)":
        raise ValueError("Verkeerde ZTPDAM-index")
    # January 2027: independent check of the card against the VNR workbook.
    # Other editions still need a genuine, formula-checked supplier PDF.
    if today.strftime("%Y-%m") == "2027-01":
        from vnr_jaarparameter_bewijs import controle_gas_jaarscenario
        controle_gas_jaarscenario(kaart, "10670", today)
    return float(kaart["jaarparameter_eur_mwh"])

SCHEMA = {"schema":1,"eenheid":"EUR/MWh","status":"definitieve_volledige_maanden"}
BRONNEN = {"EPEXDAM": ELEC_URL, "ZTPDAM_HEREN": GAS_URL,
           "EPEXDAM_AFNAME_JAAR": "ENGIE Flow officiële tariefkaart (10667)",
           "ZTPDAM_HEREN_AFNAME_JAAR": "ENGIE Flow Gas officiële tariefkaart (10670)"}
JAARBRONNEN = frozenset(("EPEXDAM_AFNAME_JAAR", "ZTPDAM_HEREN_AFNAME_JAAR"))

def controleer_waarden(key, waarden, today):
    import math
    if not isinstance(waarden, dict) or not waarden:
        raise ValueError("Geen indexwaarden")
    for month, value in waarden.items():
        if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", month):
            raise ValueError("Ongeldige indexmaand")
        if month > today.strftime("%Y-%m") or (key not in JAARBRONNEN and month==today.strftime("%Y-%m")):
            raise ValueError("Niet afgesloten indexmaand")
        if type(value) not in (int,float) or not math.isfinite(value) or not -1000<=value<=2000:
            raise ValueError("Ongeldige indexwaarde")
        if key in JAARBRONNEN and not 0<value<=1000:
            raise ValueError("Ongeldige jaarparameter")
        if key=="ZTPDAM_HEREN" and not 0<value<=1000:
            raise ValueError("Ongeldige gasindex")

def merge(today, path):
    out=dict(SCHEMA)
    if path.exists():
        out=json.loads(path.read_text(encoding="utf-8"))
        if any(out.get(k)!=v for k,v in SCHEMA.items()):
            raise ValueError("Ongeldige bestaande indexcache; niet overschreven")
        for key in BRONNEN:
            if key in out:
                if out[key].get("bron")!=BRONNEN[key]: raise ValueError("Onbekende bestaande indexbron")
                controleer_waarden(key,out[key]["maanden"],today)
    prev=(today.replace(day=1)-dt.timedelta(days=1)).strftime("%Y-%m")
    now=today.strftime("%Y-%m")
    ophalen={"EPEXDAM": lambda: parse(fetch(ELEC_URL),"epexdam",today),
             "ZTPDAM_HEREN": lambda: parse(fetch(GAS_URL),"ztpdam",today),
             "EPEXDAM_AFNAME_JAAR": lambda: {now:lees_jaarparameter(download_pdf("10667"),today)}}
    if today.year >= 2027:
        ophalen["ZTPDAM_HEREN_AFNAME_JAAR"] = lambda: {now: lees_gasjaarparameter(download_pdf("10670"), today)}
    status={}
    for key, op in ophalen.items():
        error=None
        try:
            nieuw=op(); controleer_waarden(key,nieuw,today)
            oud=out.get(key,{}).get("maanden",{})
            # Gevalideerde historische data nooit stilzwijgend vervangen bij een afwijking.
            for month in set(oud)&set(nieuw):
                if abs(oud[month]-nieuw[month])>0.00001:
                    raise ValueError(f"Broncorrectie vereist beoordeling: {month}")
            merged=dict(oud); merged.update(nieuw)
            out[key]={"bron":BRONNEN[key],"maanden":dict(sorted(merged.items()))}
        except Exception as exc:
            error=f"{type(exc).__name__}: {str(exc)[:240]}"
        beschikbaar=out.get(key,{}).get("maanden",{})
        verwacht=now if key in JAARBRONNEN else prev
        status[key]={"laatste_gevalideerde_maand":max(beschikbaar,default=None),
                     "verwachte_maand":verwacht,"beschikbaar":verwacht in beschikbaar,"fout":error}
        print(key,status[key])
    # Zonder beide historische bronnen kan Android het bestand niet gebruiken.
    if all(key in out for key in ("EPEXDAM","ZTPDAM_HEREN")):
        if not path.exists() or json.loads(path.read_text(encoding="utf-8"))!=out:
            tmp=path.with_suffix(".tmp")
            tmp.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            tmp.replace(path)
    return status

def main():
    today=dt.datetime.now(ZoneInfo("Europe/Brussels")).date()
    status=merge(today,Path("persoonlijke_indexen.json"))
    Path("persoonlijke_indexen_workflow_status.json").write_text(json.dumps(status,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return all(v["beschikbaar"] and not v["fout"] for v in status.values())

if __name__=="__main__": raise SystemExit(0 if main() else 2)
