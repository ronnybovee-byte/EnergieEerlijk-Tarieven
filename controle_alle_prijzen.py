
import csv
import io
import re
import urllib.parse
import urllib.request
from decimal import Decimal
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import json
import pdfplumber

from lees_tariefkaart import (
    lees_tariefkaart,
    lees_engie_basic_online,
    lees_luminus,
    lees_elegant,
    verwachte_tariefmaand,
)

CSV_PAD = "tariefkaart_scenarios_v120.csv"
TARIEFMAAND = datetime.now(ZoneInfo("Europe/Brussels")).date().replace(day=1)
TARIEFDATUM = f"{TARIEFMAAND.day}/{TARIEFMAAND.month}/{TARIEFMAAND.year} 00:00:00"

PRODUCTEN = {
    "18582": ("OCTA+", "Basic Online"),
    "18399": ("OCTA+", "Boost Flex"),
    "15818": ("ENGIE", "Basic Online"),
    "17100": ("Luminus", "BasicFlex Online"),
    "16065": ("Elegant", "Flex"),
    "16083": ("Elegant", "ComfortFlex"),
    "15824": ("ENGIE", "Direct Online"),
    "10667": ("ENGIE", "Flow"),
    "10940": ("OCTA+", "Smart Variabel"),
    "13419": ("Luminus", "MaxxFlex"),
    "12710": ("ENGIE", "Easy"),
    "18405": ("OCTA+", "Eco Boost Flex"),
    "17211": ("Energy Knights", "Essentia Online"),
    "17280": ("Energy Knights", "Essentia Online Green"),
}

VELDEN = (
    "dag_ct",
    "nacht_ct",
    "vast_eur",
    "groen_wkk_ct",
)


def bedrag(waarde):
    return Decimal(str(waarde).strip().replace(",", "."))


def controleer_download(inhoud, product_id):
    # De nieuwe PDF-koppen verschillen per leverancier. Controleer het volledige
    # document, niet een los maandwoord of de oude contractnaam.
    if TARIEFMAAND.year >= 2027:
        from tariefkaart_2027 import lees
        lees(inhoud, product_id, TARIEFMAAND)
    else:
        controleer_contract(pdf_tekst(inhoud), product_id)


def download_pdf(product_id):
    basis = "https://www.vtest.be/Profile/DownloadTariffCard"

    url = basis + "?" + urllib.parse.urlencode({
        "productId": product_id,
        "signUpDate": TARIEFDATUM,
    })

    verzoek = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0"},
    )

    try:
        with urllib.request.urlopen(verzoek, timeout=45) as antwoord:
            inhoud = antwoord.read(15_000_001)
        if not inhoud.startswith((b"%PDF-", b"\xef\xbb\xbf%PDF-")) or len(inhoud) > 15_000_000:
            raise ValueError("Download is geen geldige PDF")
        controleer_download(inhoud, product_id)
        return inhoud
    except Exception as fout:
        print(f"V-test {product_id}: {type(fout).__name__}: {fout}; probeer archief")
    from tariefkaart_archief import download_archief
    inhoud = download_archief(product_id, TARIEFMAAND.strftime("%Y-%m"))
    controleer_download(inhoud, product_id)
    print(f"Archief {product_id}: contract en tariefmaand bevestigd")
    return inhoud



def pdf_tekst(inhoud):
    with pdfplumber.open(io.BytesIO(inhoud)) as document:
        if not document.pages:
            raise ValueError("PDF heeft geen pagina's")

        teksten = [
            pagina.extract_text() or ""
            for pagina in document.pages
        ]

    return teksten


def normale_tekst(tekst):
    return re.sub(
        r"[^a-z0-9]+",
        " ",
        tekst.casefold(),
    ).strip()

def controleer_contract(pdf_paginas, product_id):
    leverancier, contract = PRODUCTEN[product_id]

    eerste_pagina = normale_tekst(pdf_paginas[0])
    maandnaam, jaar = verwachte_tariefmaand(TARIEFMAAND)
    verwachte_maand = f"{maandnaam} {jaar}"
    
    verwachte_naam = normale_tekst(contract)
    if product_id == "10940":
        verwachte_naam = "smartvariabel"
    if verwachte_naam not in eerste_pagina:
        raise ValueError(
            f"Contractnaam niet gevonden in PDF: {contract}"
        )

    if leverancier == "Energy Knights":
        if "energy knights" not in eerste_pagina:
            raise ValueError("Verkeerde leverancier in PDF")

        
        verwachte_code = f"{TARIEFMAAND.year} {TARIEFMAAND.month:02d}"
        if verwachte_code not in eerste_pagina:
            raise ValueError("Verkeerde Energy Knights-tariefmaand")

    elif leverancier == "OCTA+":
        if verwachte_maand not in eerste_pagina:
            raise ValueError("Verkeerde OCTA+-tariefmaand")

    elif leverancier == "Luminus":
        if verwachte_maand not in eerste_pagina:
            raise ValueError("Verkeerde Luminus-tariefmaand")

    elif leverancier == "Elegant":
        if verwachte_maand not in eerste_pagina:
            raise ValueError("Verkeerde Elegant-tariefmaand")

    elif leverancier == "ENGIE":
        if verwachte_maand not in eerste_pagina:
            raise ValueError("Verkeerde ENGIE-tariefmaand")


def lees_energy_bedrag(tekst, label):
    regels = [
        regel.strip()
        for regel in tekst.splitlines()
        if re.search(
            re.escape(label.lower()) + r"\s+\d+,\d{2}(?!\d)",
            regel.lower(),
        )
    ]

    if len(regels) != 1:
        raise ValueError(
            f"{label}: verwacht één prijsregel, "
            f"gevonden {len(regels)}"
        )

    na_label = regels[0].lower().split(
        label.lower(), 1
    )[1]

    gevonden = re.search(
        r"(?<!\d)\d+,\d{2}(?!\d)",
        na_label,
    )

    if not gevonden:
        raise ValueError(f"Geen bedrag gevonden voor {label}")

    return bedrag(gevonden.group())


def lees_energy_knights(paginas, product_id):
    if len(paginas) < 2:
        raise ValueError("Energy Knights PDF is onvolledig")

    p1, p2 = paginas[:2]

    dag = lees_energy_bedrag(
        p1, "Verbruik dag (c€/kWh)"
    )
    nacht = lees_energy_bedrag(
        p1, "Verbruik nacht (c€/kWh)"
    )
    vast = lees_energy_bedrag(
        p1, "Abonnement (€/jaar)"
    )
    groen = lees_energy_bedrag(
        p2, "Bijdrage groene stroom"
    )
    wkk = lees_energy_bedrag(
        p2, "Bijdrage WKK"
    )

    extra = Decimal("0")

    if product_id == "17280":
        extra = lees_energy_bedrag(
            p1, "Groene stroom (c€/kWh)"
        )

    return {
        "dag_ct": dag,
        "nacht_ct": nacht,
        "vast_eur": vast,
        "groen_wkk_ct": groen + wkk + extra,
    }


def lees_prijzen(inhoud, paginas, product_id):
    if product_id in ("17211", "17280"):
        return lees_energy_knights(paginas, product_id)

    # De bestaande uitlezers verwachten een PDF-bestand.
    # Een tijdelijk bestand wordt uitsluitend voor de
    # prijsuitlezing gebruikt en niet in GitHub opgeslagen.
    import os
    import tempfile

    tijdelijk_pad = None

    try:
        with tempfile.NamedTemporaryFile(
            suffix=".pdf",
            delete=False,
        ) as bestand:
            bestand.write(inhoud)
            tijdelijk_pad = bestand.name

        if product_id in (
            "18582", "18399", "10940", "18405"
        ):
            return lees_tariefkaart(tijdelijk_pad, TARIEFMAAND)

        if product_id in (
            "15818", "15824", "10667", "12710"
        ):
            return lees_engie_basic_online(tijdelijk_pad, TARIEFMAAND)

        if product_id in ("17100", "13419"):
            return lees_luminus(tijdelijk_pad, TARIEFMAAND)

        if product_id in ("16065", "16083"):
            return lees_elegant(tijdelijk_pad, TARIEFMAAND)

        raise ValueError(
            f"Geen uitlezer voor product {product_id}"
        )

    finally:
        if tijdelijk_pad and os.path.exists(tijdelijk_pad):
            os.remove(tijdelijk_pad)


def controleer_overige_kosten(product):
    """Accepteer uitsluitend expliciet gevalideerde, eindige bedragen."""
    product_id = product.get("id", "onbekend")
    if product.get("overige_kosten_gevalideerd", "").strip().lower() != "ja":
        raise ValueError(f"Overige kosten niet gevalideerd: {product_id}")
    try:
        waarde = bedrag(product.get("overige_kosten_eur_incl_btw", ""))
    except (ArithmeticError, ValueError, TypeError) as fout:
        raise ValueError(f"Overige kosten ontbreken of zijn ongeldig: {product_id}") from fout
    if not waarde.is_finite() or waarde < 0:
        raise ValueError(f"Ongeldige overige kosten: {product_id}")
    return waarde


def controleer_product(product):
    product_id = product["id"].strip()
    leverancier, contract = PRODUCTEN[product_id]

    print()
    print(f"CONTROLE: {product_id} - {leverancier} - {contract}")

    inhoud = download_pdf(product_id)
    if TARIEFMAAND.year >= 2027:
        from jaarprijs_kostenbewijs_2027 import beoordeel
        prijzen = beoordeel(inhoud, product_id, TARIEFMAAND)
        if product.get("groen_wkk_behandeling") != prijzen["groen_wkk_behandeling"]:
            raise ValueError("CSV groen/WKK-behandeling wijkt af")
        if bedrag(product["overige_kosten_eur_incl_btw"]) != bedrag(prijzen["overige_kosten_eur_incl_btw"]):
            raise ValueError("CSV overige kosten wijken af")
    else:
        paginas = pdf_tekst(inhoud)
        controleer_contract(paginas, product_id)
        prijzen = lees_prijzen(inhoud, paginas, product_id)

    if product.get("tariefmaand", "").strip() != TARIEFMAAND.strftime("%Y-%m"):
        raise ValueError(f"CSV-tariefmaand onjuist: {product_id}")
    overige = controleer_overige_kosten(product)
    print(f"OK overige kosten: EUR {overige:.2f} (gevalideerd)")
    fouten = []

    for veld in VELDEN:
        if veld not in prijzen:
            raise ValueError(f"Ontbrekende PDF-prijs: {veld}")

        pdf_waarde = bedrag(prijzen[veld])
        csv_waarde = bedrag(product[veld])

        if pdf_waarde == csv_waarde:
            print(
                f"OK {veld}: "
                f"PDF={pdf_waarde} CSV={csv_waarde}"
            )
        else:
            print(
                f"VERSCHIL {veld}: "
                f"PDF={pdf_waarde} CSV={csv_waarde}"
            )
            fouten.append(veld)

    if fouten:
        raise AssertionError(
            "Prijsverschillen: " + ", ".join(fouten)
        )

    print(f"GESLAAGD: {product_id} - 4/4 prijzen")


def hoofdprogramma():
    with open(
        CSV_PAD,
        encoding="utf-8-sig",
        newline="",
    ) as bestand:
        producten = list(csv.DictReader(bestand))

    gevonden_ids = [rij["id"].strip() for rij in producten]

    if len(producten) != 14:
        raise RuntimeError(
            f"Verwacht 14 contracten, gevonden {len(producten)}"
        )

    if (
        len(set(gevonden_ids)) != 14
        or set(gevonden_ids) != set(PRODUCTEN)
    ):
        raise RuntimeError(
            "Product-ID's komen niet overeen met de selectie"
        )

    fouten = []
    geslaagd = 0

    for product in producten:
        product_id = product["id"].strip()

        try:
            controleer_product(product)
            geslaagd += 1

        except Exception as fout:
            print()
            print(f"FOUT bij {product_id}: {fout}")
            fouten.append((product_id, str(fout)))

    print()
    print("=" * 50)
    print(f"RESULTAAT: {geslaagd}/14 contracten geslaagd")

    if fouten:
        for product_id, fout in fouten:
            print(f"FOUT {product_id}: {fout}")

        raise RuntimeError(
            f"{len(fouten)} contract(en) niet geslaagd"
        )

    print("GESLAAGD: alle 56 CSV-prijzen gecontroleerd")
    bereken_jaarprijzen(producten)

# Gecontroleerde jaarprijzen voor november 2026.
# Deze referenties gelden uitsluitend voor tariefmaand 2026-11.
REFERENTIE_JAARPRIJZEN = {
    "17211": 1501.87,
    "17280": 1514.34,
    "18582": 1560.69,
    "18399": 1596.60,
    "15818": 1602.85,
    "17100": 1605.88,
    "16083": 1625.67,
    "16065": 1625.67,
    "15824": 1633.77,
    "10667": 1665.88,
    "10940": 1670.08,
    "13419": 1673.82,
    "12710": 1690.63,
    "18405": 1786.40,
}

def bereken_jaarprijzen(producten):
    """Bereken de jaarprijs van alle gecontroleerde contracten."""

    dag_kwh = 2080.0
    nacht_kwh = 1816.0
    totaal_kwh = dag_kwh + nacht_kwh

        # Officiele nettarieven volgens het tariefjaar.
    bron = Path(__file__).resolve().parent / (
        "nettarieven_fluvius_antwerpen.json"
    )

    gegevens = json.loads(
        bron.read_text(encoding="utf-8")
    )

    jaar = str(TARIEFMAAND.year)

    if jaar not in gegevens["tarieven"]:
        raise RuntimeError(
            f"Geen gevalideerde nettarieven voor {jaar}"
        )

    net = gegevens["tarieven"][jaar]["elektriciteit"]

    netkosten = (
        net["vaste_term_eur_jaar"]
        + net["databeheer_eur_jaar"]
        + totaal_kwh * (
            net["netgebruik_eur_kwh"]
            + net["openbare_dienst_eur_kwh"]
            + net["toeslagen_eur_kwh"]
        )
    ) * 1.06

    print(f"Nettarieven Fluvius Antwerpen: {jaar}")
    print(f"Nettarieven incl. btw: EUR {netkosten:.2f}")

    from jaarprijs_kostenbewijs_2027 import bijzondere_accijns_incl_btw
    accijnzen = totaal_kwh * float(bijzondere_accijns_incl_btw(TARIEFMAAND.year))

    print()
    print("JAARPRIJSBEREKENING - 14 CONTRACTEN")
    print("=" * 65)

    resultaten = []

    for product in producten:
        dagprijs = float(product["dag_ct"])
        nachtprijs = float(product["nacht_ct"])
        vaste_kosten = float(product["vast_eur"])
        groen_wkk = float(product["groen_wkk_ct"])

        levering = (
            dag_kwh * dagprijs / 100
            + nacht_kwh * nachtprijs / 100
            + vaste_kosten
        )

        if product["groen_wkk_behandeling"].strip() == "APART":
            groen = totaal_kwh * groen_wkk / 100
        else:
            groen = 0.0

        overige = float(controleer_overige_kosten(product))
        jaarprijs = levering + groen + netkosten + accijnzen + overige

        # Vergelijk uitsluitend met de referentie van november 2026.
        tariefmaand = product["tariefmaand"].strip()
        product_id = product["id"].strip()

        if tariefmaand == "2026-11":
            if product_id not in REFERENTIE_JAARPRIJZEN:
                raise RuntimeError(
                    f"Geen referentieprijs voor {product_id}"
                )

            referentie = REFERENTIE_JAARPRIJZEN[product_id]

            if abs(jaarprijs - referentie) > 0.01001:
                raise RuntimeError(
                    f"Jaarprijs wijkt af voor {product_id}: "
                    f"berekend EUR {jaarprijs:.2f}, "
                    f"verwacht EUR {referentie:.2f}"
                )

        resultaten.append((
            jaarprijs,
            product["leverancier"],
            product["contract"]
        ))

    resultaten.sort()

    for nummer, (prijs, leverancier, contract) in enumerate(
        resultaten, start=1
    ):
        print(
            f"{nummer:2}. {leverancier} - {contract}: "
            f"EUR {prijs:.2f}"
        )

    print("=" * 65)
    print(f"RESULTAAT: {len(resultaten)} jaarprijzen berekend")

if __name__ == "__main__":
    hoofdprogramma()
