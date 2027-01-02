#!/usr/bin/env python3
"""Controleer gevonden gasarchief-PDF's zonder gevalideerde formules te wijzigen.

Leest gas_gevonden_tariefkaarten.json en gas_gevalideerde_formules.json.
Schrijft gas_archief_validatie.json en afzonderlijke maandprijsindicaties. Vereist requests en pymupdf.
"""
from lees_tariefkaart import lees_actuele_maandprijs, schrijf_maandprijzen
from datetime import date
from io import BytesIO
import pdfplumber
import hashlib
import json
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests
import fitz

INVOER = Path('gas_gevonden_tariefkaarten.json')
FORMULES = Path('gas_gevalideerde_formules.json')
UITVOER = Path('gas_archief_validatie.json')


def lees_json(pad):
    return json.loads(pad.read_text(encoding='utf-8'))


def controleer_pdf(url, maand, sessie, naam=None):
    resultaat = {'pdf_url': url, 'tariefmaand_archief': maand, 'status': 'niet_gevalideerd'}
    parsed = urlparse(url)
    if parsed.scheme != 'https' or parsed.hostname != 'energieplatform-vlaanderen.be':
        resultaat['reden'] = 'onverwacht_domein'
        return resultaat
    expected_hash = parse_qs(parsed.query).get('pdf', [''])[0].lower()
    if not re.fullmatch(r'[a-f0-9]{64}', expected_hash):
        resultaat['reden'] = 'ongeldige_archiefidentificatie'
        return resultaat
    if not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])', str(maand)):
        resultaat['reden'] = 'ongeldige_archiefmaand'
        return resultaat
    try:
        response = sessie.get(url, timeout=40)
        response.raise_for_status()
        data = response.content
        if not data.startswith((b'%PDF-', b'\xef\xbb\xbf%PDF-')):
            raise ValueError('download is geen PDF')
        if len(data) > 15_000_000:
            raise ValueError('PDF te groot')
        sha = hashlib.sha256(data).hexdigest()
        resultaat['sha256'] = sha
        resultaat['pdf_bytes'] = len(data)
        resultaat['hash_komt_overeen'] = sha == expected_hash
        with fitz.open(stream=data, filetype='pdf') as doc:
            tekst = '\n'.join(doc[i].get_text() for i in range(min(len(doc), 12)))
        jaar, maandnummer = maand.split('-')
        maandnamen = ['januari', 'februari', 'maart', 'april', 'mei', 'juni',
                      'juli', 'augustus', 'september', 'oktober', 'november', 'december']
        maandnaam = maandnamen[int(maandnummer) - 1]
        resultaat['maand_vermeld_in_pdf'] = bool(re.search(
            rf'\b{maandnaam}\s+{jaar}\b|\b{maandnummer}[/-]{jaar}\b',
            tekst, re.IGNORECASE))
        # Afzonderlijke maandprijs mag historisch zijn, mits hash en maand kloppen.
        # De jaarprijsvalidatie in de andere scripts blijft strikt op huidige maand.
        if (naam and sha == expected_hash and (maand >= '2027-01' or resultaat['maand_vermeld_in_pdf'])
                and maand <= datetime.now(ZoneInfo("Europe/Brussels")).strftime('%Y-%m')):
            kaartmaand = date.fromisoformat(maand + "-01")
            if kaartmaand.year >= 2027:
                from tariefkaart_2027 import lees, uitgelezen_indicaties
                ids = {"ENGIE Flow Gas": "10670", "Luminus BasicFlex Online Gas": "17136",
                       "OCTA+ Boost Flex Gas": "18423", "Ecofix Flexy Online": "15047",
                       "TotalEnergies myEssential Variabel Gas": "15635"}
                concept = uitgelezen_indicaties(data, ids[naam], kaartmaand)
                resultaat["indicatie_status"] = concept["bronstatus"]
                resultaat["maand_vermeld_in_pdf"] = True
                if kaartmaand.strftime("%Y-%m") == "2027-01" and ids[naam] in ("10670", "17136", "18423"):
                    from vnr_jaarparameter_bewijs import controle_gas_jaarscenario
                    try:
                        resultaat["jaarindicatie_broncontrole"] = controle_gas_jaarscenario(
                            lees(data, ids[naam], kaartmaand), ids[naam], kaartmaand)
                    except (ValueError, KeyError) as exc:
                        resultaat["jaarindicatie_broncontrole"] = {
                            "status": "niet_bevestigd", "reden": str(exc),
                            "persoonlijke_contractvrijgave": False}
                prijs = None
                if concept["maandindicatie"] is not None:
                    prijs = {"tariefmaand": maand, "status": "tariefkaart_maandprijs",
                             "gas_ct": float(concept["maandindicatie"]["gas_ct"])}
            else:
                with pdfplumber.open(BytesIO(data)) as pdf:
                    if naam == "OCTA+ Boost Flex Gas":
                        # The 2026 card's single printed gas price is the V-test
                        # estimate for the next 12 months, not the monthly rate.
                        # The leading page contains no separate monthly price.
                        prijs = None
                        resultaat["indicatie_status"] = "geen_afzonderlijke_maandprijs_bevestigd"
                    else:
                        prijs = lees_actuele_maandprijs(pdf.pages[0].extract_text() or '', naam,
                                                      kaartmaand, gas=True)
            if prijs is not None:
                resultaat['maandprijs'] = prijs
        resultaat['status'] = ('pdf_technisch_gecontroleerd'  if resultaat['hash_komt_overeen']
                               else 'hash_afwijking')
        resultaat['reden'] = ('PDF bereikbaar; maandvermelding is slechts indicatief, '
                              'prijsformule en contractidentiteit niet gevalideerd')
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        resultaat['status'] = 'controle_mislukt'
        resultaat['reden'] = str(exc)[:250]
    return resultaat


def controleer_kandidaten(kandidaten, sessie, naam, oude_maandprijs=None):
    """Keep the latest technical report, independently recover a missing month indication.

    Historical publications are display-only and must retain their original
    month. The existing cache merge still prevents downgrades.
    """
    now = datetime.now(ZoneInfo("Europe/Brussels")).strftime("%Y-%m")
    geldig = [k for k in kandidaten
              if re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", str(k.get("tariefmaand_archief", "")))
              and k["tariefmaand_archief"] <= now]
    if not geldig:
        return {"status": "geen_kandidaten"}
    ordered = sorted(geldig, key=lambda k: k["tariefmaand_archief"], reverse=True)
    nieuwste = ordered[0]
    resultaat = controleer_pdf(nieuwste.get("pdf_url", ""),
                               nieuwste["tariefmaand_archief"], sessie, naam)
    if "maandprijs" in resultaat:
        return resultaat
    oude_maand = (oude_maandprijs or {}).get("tariefmaand", "")
    # Use older, unambiguous archive editions only; an alternative of the
    # same month is not silently selected as a correction.
    for maand in sorted({k["tariefmaand_archief"] for k in ordered[1:]
                        if oude_maand < k["tariefmaand_archief"] < nieuwste["tariefmaand_archief"]},
                       reverse=True):
        opties = {k.get("pdf_url", "") for k in ordered if k["tariefmaand_archief"] == maand}
        if len(opties) != 1:
            continue
        ouder = controleer_pdf(next(iter(opties)), maand, sessie, naam)
        if ouder.get("status") == "pdf_technisch_gecontroleerd" and "maandprijs" in ouder:
            prijs = ouder["maandprijs"]
            if prijs.get("tariefmaand") == maand:
                resultaat["maandprijs_fallback"] = prijs
                resultaat["maandprijs_fallback_bron"] = {
                    "tariefmaand_archief": maand, "pdf_url": ouder.get("pdf_url"),
                    "sha256": ouder.get("sha256")}
                break
    return resultaat


def main():
    bron = lees_json(INVOER)
    gevalideerd = lees_json(FORMULES)
    bekende = gevalideerd.get('contracten', {})
    cachepad = Path("actuele_gasmaandtarieven.json")
    cache = lees_json(cachepad).get("contracten", {}) if cachepad.exists() else {}
    uitvoer = {
        'schema_version': 1,
        'gecontroleerd_op_utc': datetime.now(timezone.utc).isoformat(),
        'status': 'alleen_technische_pdf_controle',
        'waarschuwing': 'Geen prijs-, formule-, index- of contractvalidatie. Niets automatisch publiceren.',
        'contracten': {},
    }
    with requests.Session() as sessie:
        sessie.headers.update({'User-Agent': 'EerlijkeEnergie-GasArchiefControle/1.0'})
        for naam, info in bron.get('contracten', {}).items():
            if naam not in bekende:
                uitvoer['contracten'][naam] = {'status': 'onbekend_contract'}
                print(f'{naam}: onbekend contract, overgeslagen')
                continue
            kandidaten = info.get('kandidaten', [])
            if not kandidaten:
                uitvoer['contracten'][naam] = {'status': 'geen_kandidaten'}
                print(f'{naam}: geen kandidaten')
                continue
            resultaat = controleer_kandidaten(kandidaten, sessie, naam, cache.get(naam))
            uitvoer['contracten'][naam] = resultaat
            print(f"{naam}: {resultaat['status']}; maand={resultaat.get('tariefmaand_archief', 'geen')}; "
                  f"maand_vermeld={resultaat.get('maand_vermeld_in_pdf', 'onbekend')}")
    schrijf_maandprijzen('actuele_gasmaandtarieven.json', {
        naam: rij.get('maandprijs', rij.get('maandprijs_fallback'))
        for naam, rij in uitvoer['contracten'].items()
        if 'maandprijs' in rij or 'maandprijs_fallback' in rij
    })
    tijdelijk = UITVOER.with_suffix('.json.tmp')
    tijdelijk.write_text(json.dumps(uitvoer, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tijdelijk.replace(UITVOER)
    print(f'Rapport geschreven: {UITVOER}')


if __name__ == '__main__':
    main()
