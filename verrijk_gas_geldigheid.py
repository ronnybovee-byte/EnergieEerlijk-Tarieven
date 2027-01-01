#!/usr/bin/env python3
"""Verrijk gevalideerde gasformules met aantoonbare tariefkaartmaanden.

Een gevonden datum is niet automatisch een geldigheidsmaand. Bij twijfel
wordt geen maand toegekend. Dit script wijzigt geen prijsformules.
"""
from __future__ import annotations

import json
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

from controle_gas_tariefkaarten import GAS_CONTRACTEN, lees_pdf

BESTAND = Path("gas_gevalideerde_formules.json")
ARCHIEF = Path("gas_archiefformules_vergelijking.json")
MAANDEN = {
    "januari": 1, "februari": 2, "maart": 3, "april": 4,
    "mei": 5, "juni": 6, "juli": 7, "augustus": 8,
    "september": 9, "oktober": 10, "november": 11, "december": 12,
}
MAAND_NAMEN = "|".join(MAANDEN)

# Alleen contexten die expliciet op contracten of tariefkaartprijzen slaan.
CONTRACT_PERIODE = re.compile(
    rf"(?:prijzen\s+(?:aardgas\s+)?voor\s+contracten\s+afgesloten\s+in\s+|"
    rf"onbepaalde\s+duur\*{{0,2}}\s+die\s+zijn\s+afgesloten\s+in\s+|"
    rf"BasicFlex\s+Online\s+Gas\s+Regio:\s+Vlaanderen\s+Verbruikers:\s+residentieel\s+\()"
    rf"(?P<maand>{MAAND_NAMEN})\s+(?P<jaar>20\d{{2}})"
    rf"(?:\)\s+Tarief:\s+variabel|\b)",
    re.IGNORECASE,
)
CONTRACT_DATUMBEREIK = re.compile(
    r"geldig\s+voor\s+elk\s+getekend\s+contract\s+tussen\s+"
    r"(?P<dag1>\d{1,2})/(?P<maand1>\d{1,2})/(?P<jaar1>20\d{2})\s+en\s+"
    r"(?P<dag2>\d{1,2})/(?P<maand2>\d{1,2})/(?P<jaar2>20\d{2})",
    re.IGNORECASE,
)


def vind_tariefmaand(tekst: str) -> tuple[str | None, str]:
    # PDF-extractie kan regels midden in een zin afbreken.
    vlak = re.sub(r"\s+", " ", tekst).strip()
    kandidaten = set()
    for match in CONTRACT_PERIODE.finditer(vlak):
        maand = MAANDEN[match.group("maand").lower()]
        kandidaten.add(f"{int(match.group('jaar')):04d}-{maand:02d}")

    for match in CONTRACT_DATUMBEREIK.finditer(vlak):
        m1, m2 = int(match.group("maand1")), int(match.group("maand2"))
        j1, j2 = int(match.group("jaar1")), int(match.group("jaar2"))
        d1, d2 = int(match.group("dag1")), int(match.group("dag2"))
        if j1 == j2 and m1 == m2 and 1 <= m1 <= 12 and d1 == 1 and 28 <= d2 <= 31:
            kandidaten.add(f"{j1:04d}-{m1:02d}")

    if len(kandidaten) == 1:
        return next(iter(kandidaten)), "expliciete_contractperiode_in_pdf"
    if len(kandidaten) > 1:
        return None, "tegenstrijdige_contractperiodes"
    return None, "geen_eenduidige_contractperiode"


def lees_bron(naam: str, url: str, verwachte_sha256: str) -> str:
    antwoord = requests.get(
        url, timeout=45, headers={"User-Agent": "EerlijkeEnergie/1.0"}
    )
    antwoord.raise_for_status()
    if not antwoord.content.startswith(b"%PDF-"):
        raise ValueError(f"Geen PDF voor {naam}")
    if len(antwoord.content) > 15_000_000:
        raise ValueError(f"PDF te groot voor {naam}")
    werkelijke_sha256 = hashlib.sha256(antwoord.content).hexdigest()

    if not verwachte_sha256 or werkelijke_sha256 != verwachte_sha256:
        raise ValueError(f"Tariefkaartcontrole SHA256 mislukt voor {naam}")
    tekst, _ = lees_pdf(antwoord.content)
    if not tekst.strip():
        raise ValueError(f"Geen PDF-tekst voor {naam}")
    return tekst


def main() -> None:
    if not BESTAND.is_file():
        raise SystemExit("FOUT: gas-JSON ontbreekt")
    gegevens = json.loads(BESTAND.read_text(encoding="utf-8"))
    contracten = gegevens.get("contracten")
    if not isinstance(contracten, dict) or not contracten:
        raise SystemExit("FOUT: geen gevalideerde contracten")
    archief = json.loads(ARCHIEF.read_text(encoding="utf-8"))
    archief_contracten = archief.get("contracten", {})
    huidige_maand = datetime.now(timezone.utc).strftime("%Y-%m")
    for naam, formule in contracten.items():
        if naam not in GAS_CONTRACTEN or not isinstance(formule, dict):
            raise SystemExit(f"FOUT: onbekend of ongeldig contract: {naam}")
        bron = archief_contracten.get(naam, {})
        url = bron.get("pdf_url")

        if (
            bron.get("tariefmaand_archief") != huidige_maand
            or bron.get("formule_technisch_gevalideerd") is not True
            or bron.get("referentie_index_behouden") is not True
            or not isinstance(url, str)
            or not url.startswith("https://energieplatform-vlaanderen.be/tariefkaartarchief?pdf=")
        ):
            # Een ontbrekende nieuwe kaart trekt een eerder bewezen bronmaand
            # niet in. De actuele-vrijgave blijft uitgeschakeld.
            formule["geldigheid_status"] = "nog_te_bevestigen"
            formule["geldigheid_bewijs"] = "geen_gevalideerde_actuele_tariefkaart"
            formule["is_huidige_maand"] = False
            continue
        # Een mislukte download mag geen schijnbaar actuele publicatie opleveren.
        actuele_formule = bron.get("formule_gevonden")

        if not isinstance(actuele_formule, dict):
            formule["is_huidige_maand"] = False
            formule["geldigheid_status"] = "nog_te_bevestigen"
            continue

        try:
            tekst = lees_bron(naam, url, bron.get("sha256"))
            maand, reden = vind_tariefmaand(tekst)
            if maand != huidige_maand:
                raise ValueError("Contractperiode niet bevestigd als huidige maand")
        except Exception as fout:
            formule["is_huidige_maand"] = False
            formule["geldigheid_status"] = "nog_te_bevestigen"
            formule["geldigheid_bewijs"] = "actuele_broncontrole_mislukt"
            print(f"{naam}: {fout}; vorige formule en bronmaand behouden")
            continue

        formule["index"] = actuele_formule["index"]
        formule["factor"] = actuele_formule["factor"]
        formule["toeslag"] = actuele_formule["toeslag"]
        formule["index_eenheid"] = bron.get("index_eenheid_verwacht")
        formule["formule_uitkomst_eenheid"] = bron.get("formule_uitkomst_eenheid_verwacht")
        formule["index_omrekenfactor"] = bron.get("index_omrekenfactor")
        formule["formule_eenheden_gevalideerd"] = bron.get("formule_eenheden_gevalideerd") is True
        formule["pdf_sha256"] = bron["sha256"]
        formule["bron_url"] = url
        formule["tariefmaand"] = maand
        formule["geldigheid_status"] = "contractperiode_herkend"
        formule["geldigheid_bewijs"] = reden
        formule["is_huidige_maand"] = True
        print(f"{naam}: maand={maand or 'onbekend'}, status={reden}")

    gegevens["laatst_gecontroleerd_utc"] = datetime.now(timezone.utc).isoformat()
    gegevens["waarschuwing"] = (
        "Geldigheidsmaanden zijn alleen herkend bij expliciete contractperiodes. "
        "Dit bevestigt geen actuele bronbeschikbaarheid, indexdefinitie, "
        "indexwaarde, vaste vergoeding of totale jaarprijs."
    )
    tijdelijk = BESTAND.with_name(BESTAND.name + ".tmp")
    try:
        tijdelijk.write_text(
            json.dumps(gegevens, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tijdelijk.replace(BESTAND)
    finally:
        tijdelijk.unlink(missing_ok=True)
    print(f"Verrijkt: {len(contracten)} gascontracten")


if __name__ == "__main__":
    main()
