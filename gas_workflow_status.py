"""Bewaar uitsluitend reeds vrijgegeven, onderling passende gasbronparen.
De actuele rapporten blijven actueel (ook wanneer geblokkeerd). De bronhistoriek
is een auditbestand, nooit een automatische prijs of nieuwe Android-API.
"""
import json
import math
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import re
import sys

CACHE=Path("gas_laatst_gevalideerde_bronnen.json")
ARCHIEF=Path(__file__).with_name("gas_bronhistoriek_december_2026.json")
PUB=Path("gas_app_publicatie_status.json")
IDX=Path("gas_indexen_gecombineerd.json")
MONTH= re.compile(r"20\d{2}-(0[1-9]|1[0-2])")

def snapshot(pub,idx,now,old):
    month=pub.get("referentiemaand","")
    if not isinstance(month,str) or not MONTH.fullmatch(month) or month>now or month!=idx.get("huidige_kalendermaand_utc"):
        return old
    if pub.get("schema_version")!=1 or idx.get("schema_version")!=1: return old
    result=dict(old)
    from datetime import date,timedelta
    previous=(date.fromisoformat(month+"-01")-timedelta(days=1)).strftime("%Y-%m")
    for name,p in pub.get("contracten",{}).items():
        i=idx.get("contracten",{}).get(name,{})
        v=i.get("geschatte_jaarparameter_eur_per_mwh")
        if (name=="ENGIE Flow Gas" and p.get("persoonlijke_index_vrijgegeven") is True
                and i.get("jaarprognose_gevalideerd") is True and i.get("actueel_voor_huidige_maand") is True
                and i.get("status")=="HISTORISCHE_EN_FORWARD_BRONWAARDEN_GECONTROLEERD"
                and i.get("historische_indexmaand")==previous and i.get("index")=="ZTPDAM (Heren)"
                and type(v) in (int,float) and math.isfinite(v) and 0<v<=1000):
            if month>=result.get(name,{}).get("referentiemaand",""):
                result[name]={"referentiemaand":month,"publicatie":p,"indexbron":i}
    return result

def herstel_archief(now,old):
    """Use only the original approved December 2026 records from our backup.
    Never overwrite an equally recent or newer previously saved publication.
    The immutable evidence is separate from the live cache and reports.
    """
    name="ENGIE Flow Gas"
    if old.get(name,{}).get("referentiemaand","") >= "2026-12":
        return old
    if not ARCHIEF.exists():
        return old
    a=json.loads(ARCHIEF.read_text(encoding="utf-8"))
    if a.get("schema_version")!=1:
        raise ValueError("Ongeldig bronarchief")
    pub,idx,proof=a["publicatie"],a["indexbron"],a["indexbewijs"]
    row=idx["contracten"][name]
    evidence=proof["contracten"][name]
    source=pub["contracten"][name]
    value=row.get("geschatte_jaarparameter_eur_per_mwh")
    pdf_hash=evidence.get("pdf_sha256","")
    if (pub.get("referentiemaand")!="2026-12"
            or proof.get("schema_version")!=1
            or evidence.get("tariefmaand")!="2026-12"
            or source.get("historische_indexbron_gecontroleerd") is not True
            or source.get("jaarprognose_gevalideerd") is not True
            or row.get("jaarparameter_bronbewijs")!={"bron":"gas_indexwaarden_bewijs.json",
                    "tariefmaand":"2026-12","bronbewijs_consistent":True}
            or not isinstance(pdf_hash,str) or not re.fullmatch(r"[a-f0-9]{64}",pdf_hash)
            or row.get("bron_url")!="https://energieplatform-vlaanderen.be/tariefkaartarchief?pdf="+pdf_hash
            or evidence.get("geschatte_jaarparameter_eur_per_mwh")!=value):
        raise ValueError("December-bronbewijs niet consistent; archief niet vrijgegeven")
    # Cross-check the printed numerical value in the originally recorded PDF lines.
    if not any(re.search(r"(?<![\d,])"+re.escape(str(value).replace(".",","))+r"\s*€/MWh",r.get("tekst",""))
               for r in evidence.get("waarde_bronregels",[])):
        raise ValueError("Jaarparameter ontbreekt in originele PDF-bronregels")
    return snapshot(pub,idx,now,old)


def main():
    now=datetime.now(ZoneInfo("Europe/Brussels")).strftime("%Y-%m")
    pub=json.loads(PUB.read_text(encoding="utf-8"))
    idx=json.loads(IDX.read_text(encoding="utf-8"))
    old={}
    if CACHE.exists():
        data=json.loads(CACHE.read_text(encoding="utf-8"))
        if data.get("schema_version")!=1 or not isinstance(data.get("contracten"),dict):
            raise ValueError("Ongeldige gevalideerde bronhistoriek")
        old=data["contracten"]
    basis=herstel_archief(now,old)
    new=snapshot(pub,idx,now,basis)
    if new!=old:
        tmp=CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"schema_version":1,"contracten":new},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        tmp.replace(CACHE)
    if "--controle" in sys.argv:
        rows=pub.get("contracten",{})
        complete=snapshot(pub,idx,now,{}).get("ENGIE Flow Gas",{}).get("referentiemaand")==now
        print("Persoonlijke ENGIE gasjaarparameter (actuele bronset):", "VRIJGEGEVEN" if complete else "NIET VRIJGEGEVEN")
        print("Laatst vrijgegeven historische gasbron:", new.get("ENGIE Flow Gas",{}).get("referentiemaand","geen"))
        for name,p in rows.items():
            print(name, "jaarprijs vrijgegeven" if p.get("geschikt_voor_automatische_jaarprijs") is True else "jaarprijs geblokkeerd", "; ".join(p.get("blokkades",[])))
        ms=json.loads(Path("actuele_gasmaandtarieven.json").read_text(encoding="utf-8"))["contracten"]
        print("Gas maandprijzen:", {k:v.get("tariefmaand") for k,v in ms.items()})
        # Audit workflow should not claim current personal forecast is ready.
        return 0 if complete and len(rows)==5 and all(p.get("geschikt_voor_automatische_jaarprijs") is True for p in rows.values()) and len(ms)==5 and all(v.get("tariefmaand")==now for v in ms.values()) else 2
    return 0

if __name__=="__main__": raise SystemExit(main())
