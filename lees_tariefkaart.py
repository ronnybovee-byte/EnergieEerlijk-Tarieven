
import csv
import re
from datetime import date
import sys
from decimal import Decimal

import pdfplumber

MAANDNAMEN = (
    "januari", "februari", "maart", "april",
    "mei", "juni", "juli", "augustus",
    "september", "oktober", "november", "december",
)

def verwachte_tariefmaand(tariefmaand=None):
    """Geef de verwachte maandnaam en het jaartal terug."""
    if tariefmaand is None:
        tariefmaand = date.today().replace(day=1)

    return MAANDNAMEN[tariefmaand.month - 1], tariefmaand.year


def bedrag(tekst):
    return Decimal(tekst.replace(",", "."))


def zoek_prijs(tekst, patroon, omschrijving):
    resultaat = re.search(
        patroon, tekst, flags=re.IGNORECASE
    )
    if not resultaat:
        raise ValueError(
            f"Niet gevonden in PDF: {omschrijving}"
        )
    return bedrag(resultaat.group(1))


def lees_tariefkaart(pdf_pad, tariefmaand=None):
    with pdfplumber.open(pdf_pad) as pdf:
        if len(pdf.pages) < 2:
            raise ValueError("Tariefkaart heeft te weinig pagina's")

        pagina1 = pdf.pages[0].extract_text() or ""
        pagina2 = pdf.pages[1].extract_text() or ""

    maandnaam, jaar = verwachte_tariefmaand(tariefmaand)

    if not re.search(
        rf"TARIEFFICHE\s+{maandnaam}\s+{jaar}",
        pagina1, re.IGNORECASE
    ):
        raise ValueError(
            f"Dit is niet de tariefkaart van {maandnaam} {jaar}"
        )


    dag = zoek_prijs(
        pagina1,
        r"Tweevoudige meter\s*-\s*Piekuren\s+([\d,.]+)",
        "dagtarief"
    )
    nacht = zoek_prijs(
        pagina1,
        r"Tweevoudige meter\s*-\s*Daluren\s+([\d,.]+)",
        "nachttarief"
    )
    vast = zoek_prijs(
        pagina1,
        r"Vaste vergoeding\s*\(€/jaar\)\s+([\d,.]+)",
        "vaste vergoeding"
    )

    groen = zoek_prijs(
        pagina2,
        r"Kosten groene stroom\s+([\d,.]+)",
        "groene stroom"
    )
    wkk = zoek_prijs(
        pagina2,
        r"Kosten WKK\s+([\d,.]+)",
        "WKK"
    )

    return {
        "dag_ct": dag,
        "nacht_ct": nacht,
        "vast_eur": vast,
        "groen_wkk_ct": groen + wkk,
    }


def controleer(pdf_pad, csv_pad):
    metingen = lees_tariefkaart(pdf_pad)

    with open(csv_pad, encoding="utf-8-sig", newline="") as bestand:
        producten = list(csv.DictReader(bestand))

    product = next(
        (rij for rij in producten if rij["id"].strip() == "18582"),
        None
    )
    if product is None:
        raise ValueError("Product 18582 ontbreekt in CSV")

    fouten = []

    for veld, waarde in metingen.items():
        verwacht = bedrag(product[veld].strip())
        status = "OK" if waarde == verwacht else "VERSCHIL"
        print(f"{veld}: PDF={waarde} CSV={verwacht} {status}")

        if waarde != verwacht:
            fouten.append(veld)

    if fouten:
        raise ValueError(
            "Prijsverschillen gevonden: " + ", ".join(fouten)
        )

    print("GESLAAGD: alle vier de prijzen komen overeen")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(
            "Gebruik: python lees_tariefkaart.py "
            "<tariefkaart.pdf> <selectie.csv>"
        )

    controleer(sys.argv[1], sys.argv[2])

def lees_engie_basic_online(pdf_pad, tariefmaand=None):
    """Lees de geschatte jaarprijzen uit de ENGIE-tariefkaart."""
    with pdfplumber.open(pdf_pad) as pdf:
        tekst = pdf.pages[0].extract_text() or ""

    
    maandnaam, jaar = verwachte_tariefmaand(tariefmaand)

    if (
        not any(
            naam in tekst
            for naam in ("Basic Online", "Direct Online", "Flow", "Easy")
        )
        or f"{maandnaam} {jaar}".lower() not in tekst.lower()
    ):

        raise ValueError("Onverwachte ENGIE-tariefkaart")

    # ENGIE toont eerst maandprijzen en daarna jaarprijzen.
    # Neem uitsluitend de tweede rij 'Afname'.
    regels = tekst.splitlines()
    afname_regels = [
        regel for regel in regels
        if re.search(r"\bAfname\b", regel, re.IGNORECASE)
    ]

    if len(afname_regels) != 2:
        raise ValueError(
            f"Verwacht 2 afnameregels, gevonden: {len(afname_regels)}"
        )

    jaarregel = afname_regels[1]

    waarden = re.findall(r"\d+,\d+", jaarregel)

    if len(waarden) != 5:
        raise ValueError(
            f"Onverwachte ENGIE-prijsregel: {jaarregel}"
        )

    vast = re.search(
        r"(\d+,\d+)\s*€/jaar", tekst
    )
    if not vast:
        raise ValueError("ENGIE vaste vergoeding niet gevonden")

    return {
        "dag_ct": bedrag(waarden[1]),
        "nacht_ct": bedrag(waarden[2]),
        "vast_eur": bedrag(vast.group(1)),
        "groen_wkk_ct": bedrag(waarden[4]),
    }

def lees_luminus(pdf_pad, tariefmaand=None):
    """Lees de jaarschatting uit een Luminus-tariefkaart."""
    with pdfplumber.open(pdf_pad) as pdf:
        tekst = pdf.pages[0].extract_text() or ""

    kop = "\n".join(tekst.splitlines()[:8])

    if not any(
        naam in kop
        for naam in ("BasicFlex Online", "MaxxFlex")
    ):
        raise ValueError("Onverwacht Luminus-contract")

    
    maandnaam, jaar = verwachte_tariefmaand(tariefmaand)

    if not re.search(
        rf"{maandnaam}\s+{jaar}",
        kop, re.IGNORECASE
    ):
        raise ValueError("Onverwachte Luminus-tariefmaand")


    # Neem de jaarschatting, niet de actuele energieprijs.
    patroon = (
        r"Jaarschatting energieprijs\s*\(c€/kWh\)\s*2?"
        r"\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)"
    )

    gevonden = re.search(patroon, tekst, re.IGNORECASE)

    if not gevonden:
        raise ValueError("Luminus-jaarschatting niet gevonden")

    vast = re.search(
        r"Vaste vergoeding\s*\(€/jaar\)\s+([\d,]+)",
        tekst,
        re.IGNORECASE
    )

    if not vast:
        raise ValueError("Luminus vaste vergoeding niet gevonden")

    return {
        "dag_ct": bedrag(gevonden.group(2)),
        "nacht_ct": bedrag(gevonden.group(3)),
        "vast_eur": bedrag(vast.group(1)),
        "groen_wkk_ct": Decimal("0"),
    }


def lees_elegant(pdf_pad, tariefmaand=None):
    """Lees de geschatte jaarprijzen uit een Elegant-tariefkaart."""
    with pdfplumber.open(pdf_pad) as pdf:
        tekst = pdf.pages[0].extract_text() or ""

    regels = tekst.splitlines()
    kop = "\n".join(regels[:4])

    if not re.search(r"^Flex$|^ComfortFlex$", kop, re.MULTILINE):
        raise ValueError("Onverwacht Elegant-contract")

    
    maandnaam, jaar = verwachte_tariefmaand(tariefmaand)

    if f"versie {maandnaam} {jaar}" not in kop.lower():
        raise ValueError("Onverwachte Elegant-tariefmaand")


    jaarprijs = re.search(
        r"Geschatte jaarprijs.*?"
        r"Afname\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)",
        tekst,
        re.IGNORECASE | re.DOTALL
    )

    if not jaarprijs:
        raise ValueError("Elegant geschatte jaarprijs niet gevonden")

    vast = re.search(
        r"Vaste vergoeding\s*\(€/jaar\)\s*\(\d+\)\s+([\d,]+)",
        tekst,
        re.IGNORECASE
    )

    groen = re.search(
        r"Bijdrage groene stroom\s*\(c€/kWh\)\s+([\d,]+)",
        tekst,
        re.IGNORECASE
    )

    wkk = re.search(
        r"Bijdrage warmtekrachtkoppeling\s*\(c€/kWh\)\s+([\d,]+)",
        tekst,
        re.IGNORECASE
    )

    if not all((vast, groen, wkk)):
        raise ValueError("Elegant vergoeding of bijdragen ontbreken")

    return {
        "dag_ct": bedrag(jaarprijs.group(2)),
        "nacht_ct": bedrag(jaarprijs.group(3)),
        "vast_eur": bedrag(vast.group(1)),
        "groen_wkk_ct": bedrag(groen.group(1)) + bedrag(wkk.group(1)),
    }


# Aanvullende maandindicaties uit dezelfde reeds uitgelezen PDF-tekst.
# De bestaande vier jaarprijsvelden blijven onaangeroerd.
def lees_actuele_maandprijs(tekst, contract, tariefmaand, gas=False):
    maandnaam, jaar = verwachte_tariefmaand(tariefmaand)
    if not (re.search(rf"\b{maandnaam}\s+{jaar}\b", tekst, re.I) or
            (contract == "Energy Knights" and re.search(rf"(?im)^Tariefkaart {tariefmaand:%Y-%m}\s*$", tekst))):
        return None
    # OCTA+: gepubliceerde tariefkaartprijs, niet definitieve maandindex.
    if contract == "OCTA+" or (gas and contract == "OCTA+ Boost Flex Gas"):
        if "OCTA+" not in tekst:
            return None
        rij = {"tariefmaand": tariefmaand.strftime("%Y-%m"), "status": "tariefkaart_maandprijs"}
        patronen_octa = {"gas_ct": r"^Gasprijs\s*\(c€/kWh\)\s+(\d+,\d+)"} if gas else {
            "dag_ct": r"^Tweevoudige meter\s*-\s*Piekuren\s+(\d+,\d+)",
            "nacht_ct": r"^Tweevoudige meter\s*-\s*Daluren\s+(\d+,\d+)"}
        for veld, patroon in patronen_octa.items():
            treffers = re.findall(patroon, tekst, re.I | re.M)
            if len(treffers) != 1:
                return None
            rij[veld] = float(bedrag(treffers[0]))
        return rij
    if not gas and contract == "Energy Knights":
        if "Energy Knights" not in tekst:
            return None
        rij = {"tariefmaand": tariefmaand.strftime("%Y-%m"), "status": "tariefkaart_maandprijs"}
        for veld, label in (("dag_ct", "dag"), ("nacht_ct", "nacht")):
            treffers = re.findall(rf"^Verbruik {label} \(c€/kWh\)\s+(\d+,\d+)", tekst, re.I | re.M)
            if len(treffers) != 1:
                return None
            rij[veld] = float(bedrag(treffers[0]))
        return rij
    # Afzonderlijke maandprijs, niet de V-test-jaarschatting.
    if gas and contract in ("TotalEnergies myEssential Variabel Gas", "Ecofix Flexy Online"):
        if contract.startswith("TotalEnergies"):
            if "TotalEnergies myEssential Variabel" not in tekst:
                return None
            patroon = r"Ter indicatie, hieronder de maandelijkse prijs[^\n]*\nEnkelvoudige Meter:\s*(\d+,\d+)\s*€ cent/kWh"
        else:
            # De Ecofix-kaart heeft grafische labels; tekstlaag bevat vaste
            # vergoeding en maandprijs op één regel, gevolgd door jaarprijs.
            patroon = rf"(?im)^ {''}"
            patroon = rf"(?im)^{maandnaam}\s+{jaar}\s*\n{maandnaam}\s+{jaar}\s*\n\d+,\d+\s+(\d+,\d+)\s*\n\d+,\d+\s*$"
        treffers = re.findall(patroon, tekst, re.I | re.M)
        if len(treffers) != 1:
            return None
        return {"tariefmaand": tariefmaand.strftime("%Y-%m"), "status": "tariefkaart_maandprijs", "gas_ct": float(bedrag(treffers[0]))}
    patronen = {
        "ENGIE": r"^Maandelijkse Afname\(2\).*?$",
        "Luminus": r"^Geleverd .*?$",
        "Elegant": r"Maandelijkse prijzen[^\n]*\n[^\n]*\n(Afname[^\n]*)",
        "ENGIE Flow Gas": r"^Maandelijkse prijzen\s*\n(\d+,\d+)\s*$",
        "Luminus BasicFlex Online Gas": r"^Energie \(c€/kWh\) (\d+,\d+)\s*$",
    }
    patroon = patronen.get(contract)
    if not patroon:
        return None
    if gas and not all(w.casefold() in tekst.casefold() for w in contract.split()[1:]):
        return None
    regels = re.findall(patroon, tekst, re.I | re.M)
    if len(regels) != 1:
        return None
    waarden = [bedrag(v) for v in re.findall(r"\d+,\d+", regels[0])]
    verwacht = 1 if gas else (5 if contract == "ENGIE" else 4)
    if len(waarden) != verwacht or any(v < 0 for v in waarden):
        return None
    rij = {"tariefmaand": tariefmaand.strftime("%Y-%m"), "status": "tariefkaart_maandprijs"}
    if gas:
        rij["gas_ct"] = float(waarden[0])
    else:
        rij.update(dag_ct=float(waarden[1]), nacht_ct=float(waarden[2]))
    return rij


def schrijf_maandprijzen(pad, contracten, *, huidige_maand=None):
    """Bewaar de laatst geldige maandprijs per contract, uitsluitend voor weergave.

    Een lege bron of ongeldige nieuwe rij is geen intrekking van een historische
    prijs. Behoud de oorspronkelijke tariefmaand; geen jaarprijsvrijgave.
    """
    import json
    import math
    from datetime import datetime
    from pathlib import Path
    from zoneinfo import ZoneInfo
    doel = Path(pad)
    huidige_maand = huidige_maand or datetime.now(ZoneInfo("Europe/Brussels")).strftime("%Y-%m")
    gas = doel.name == "actuele_gasmaandtarieven.json"
    velden = ("gas_ct",) if gas else ("dag_ct", "nacht_ct")
    maandpatroon = r"20\d{2}-(0[1-9]|1[0-2])"

    def geldig(naam, rij):
        if not isinstance(naam, str) or not naam.strip() or not isinstance(rij, dict):
            return False
        maand = rij.get("tariefmaand")
        status = rij.get("status")
        if not isinstance(maand, str) or not re.fullmatch(maandpatroon, maand) or maand > huidige_maand:
            return False
        if status not in ("tariefkaart_maandprijs", "voorlopige_indexprijs"):
            return False
        if status == "voorlopige_indexprijs":
            indexmaand = rij.get("indexmaand")
            if not isinstance(indexmaand, str) or not re.fullmatch(maandpatroon, indexmaand) or indexmaand > maand:
                return False
        return all(type(rij.get(v)) in (int, float) and math.isfinite(rij[v]) and rij[v] >= 0 for v in velden)

    if not isinstance(contracten, dict):
        raise ValueError("Maandprijsbron moet contracten als object bevatten")
    if not re.fullmatch(maandpatroon, huidige_maand):
        raise ValueError("Ongeldige huidige maand")

    oud = {}
    if doel.exists():
        bestaande = json.loads(doel.read_text(encoding="utf-8"))
        if not isinstance(bestaande, dict) or bestaande.get("schema_version") != 1 or not isinstance(bestaande.get("contracten"), dict):
            raise ValueError("Onbekend formaat bestaande maandprijzen; niet overschreven")
        oud = bestaande["contracten"]
        # Bij beschadiging stoppen, niet ongemerkt een deel van een oude cache verliezen.
        if any(not geldig(naam, rij) for naam, rij in oud.items()):
            raise ValueError("Ongeldige bestaande maandprijs; bestand niet overschreven")

    resultaat = dict(oud)
    for naam, rij in contracten.items():
        if not geldig(naam, rij):
            print(f"Maandprijs {naam}: ongeldige nieuwe rij genegeerd")
            continue
        vorige = resultaat.get(naam)
        if vorige:
            if rij["tariefmaand"] < vorige["tariefmaand"]:
                continue
            if (rij["tariefmaand"] == vorige["tariefmaand"]
                    and vorige["status"] == "tariefkaart_maandprijs"
                    and rij["status"] == "voorlopige_indexprijs"):
                continue
        resultaat[naam] = rij

    if resultaat == oud:
        print(f"{doel.name}: geen nieuwe geldige maandprijzen; bestaand bestand ongewijzigd ({len(oud)} contracten)")
        return
    tijdelijk = doel.with_suffix(".json.tmp")
    tijdelijk.write_text(json.dumps({"schema_version": 1, "contracten": resultaat},
                                   ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tijdelijk.replace(doel)
    print(f"{doel.name}: {len(resultaat)} contracten bewaard; tariefmaand blijft per contract zichtbaar")
