#!/usr/bin/env python3
"""Conservatieve broncollector: OCTA+ ZTP RLP Maand; geen jaarprognoses."""
import datetime as dt
import io
import json
import re
from pathlib import Path

import pdfplumber
import requests

URL = 'https://files.octaplus.be/tariffs/parameters_aardgas_nl.pdf'
OUT = Path('gas_indexen_leveranciers.json')
FORWARD_URL = 'https://files.octaplus.be/tariffs/parameters_forward_nl.pdf'

def collect_octaplus_forward():
    today = dt.datetime.now(dt.timezone.utc)
    current_month = today.strftime('%m/%Y')

    response = requests.get(
        FORWARD_URL,
        timeout=35,
        params={'_': int(today.timestamp())},
        headers={
            'Cache-Control': 'no-cache',
            'Pragma': 'no-cache'
        }
    )
    response.raise_for_status()

    if not response.content.startswith(b'%PDF'):
        raise ValueError('OCTA+ jaarparameterbron is geen PDF')

    found = set()

    with pdfplumber.open(io.BytesIO(response.content)) as pdf:
        for page in pdf.pages:
            lines = (page.extract_text() or '').splitlines()

            if not any('TTF ZTP' in line for line in lines):
                continue

            for line in lines:
                parts = line.split()

                if not parts or parts[0] != current_month:
                    continue

                if len(parts) != 7:
                    continue

                if not all(re.fullmatch(r'\d+(?:[,.]\d+)?', v) for v in parts[1:]):
                    continue

                number = float(parts[-1].replace(',', '.'))

                if 1 <= number <= 1000:
                    found.add(number)
    if len(found) != 1:
        raise ValueError(
            'Geen eenduidige actuele OCTA+ jaarparameter gevonden'
        )

    return {
        'jaarparameter_tariefmaand': today.strftime('%Y-%m'),
        'geschatte_jaarparameter_eur_per_mwh': found.pop(),
        'jaarparameter_bron_url': FORWARD_URL
    }
def collect_octaplus():
    response = requests.get(URL, timeout=35, headers={'User-Agent': 'EerlijkeEnergie/1.0 (tariefcontrole)'})
    response.raise_for_status()
    if not response.content.startswith(b'%PDF'):
        raise ValueError('Bron is geen PDF')
    # Gebruik fysieke kolomposities zodat lege cellen niet opschuiven.
    found = {}
    with pdfplumber.open(io.BytesIO(response.content)) as pdf:
        for page in pdf.pages:
            words = page.extract_words()
            rows = {}
            for word in words:
                y = word['top']
                key = next((k for k in rows if abs(k-y) <= 2), y)
                rows.setdefault(key, []).append(word)
            header = None
            for row in rows.values():
                row.sort(key=lambda w: w['x0'])
                if ' '.join(w['text'] for w in row) == 'Periode TTF101 Mois TTF103 Trimestre TTF RLP Mois ZTP RLP Mois ZTP RLP Trimestre':
                    header = row
                    break
            if header is None:
                continue
            # Grenzen tussen de aangrenzende kolomkoppen.
            left = (header[7]['x1'] + header[8]['x0']) / 2
            right = (header[10]['x1'] + header[11]['x0']) / 2
            for row in rows.values():
                row.sort(key=lambda w: w['x0'])
                match = re.fullmatch(r'(0[1-9]|1[0-2])/(20\d{2})', row[0]['text'])
                if not match:
                    continue
                month, year = match.groups()
                date = f'{year}-{month}'
                values = [w['text'] for w in row if left <= (w['x0']+w['x1'])/2 < right]
                if len(values) != 1 or not re.fullmatch(r'\d+(?:[,.]\d+)?', values[0]):
                    continue
                value = float(values[0].replace(',', '.'))
                if not 1 <= value <= 1000:
                    continue
                if date in found and abs(found[date]-value) > 0.00001:
                    raise ValueError(f'Tegenstrijdige OCTA+-index voor {date}')
                found[date] = value
    if not found:
        raise ValueError('Geen volledige rijen met ZTP RLP Maand gevonden')
    
    last = max(found)
    today = dt.datetime.now(dt.timezone.utc).date()
    last_complete = (today.replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m')
    if last != last_complete:
        raise ValueError('OCTA+-index van de vorige volledige maand ontbreekt')
    return {'status': 'HISTORISCHE_INDEX_GEVONDEN', 'bron_url': URL,
            'index': 'ZTP RLP M', 'index_definitie': 'ZTP RLP Maand',
            'laatste_volledige_maand': last,
            'waarde_eur_per_mwh': found[last],
            'waarde_ct_per_kwh': round(found[last] / 10, 6),
            'aantal_historische_maanden': len(found),
            'jaarprognose_gevalideerd': False,
            'geschikt_voor_automatische_jaarprijs': False}


def main():
    report = {'schema_version': 1,
              'gegenereerd_op_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'voor_android_app': False,
              'status': 'HISTORISCHE_BRONCONTROLE_GEEN_JAARPRIJS',
              'contracten': {
                  'ENGIE Flow Gas': {'status': 'BRONADAPTER_NOG_NIET_GEVALIDEERD'},
                  'Luminus BasicFlex Online Gas': {'status': 'BRONADAPTER_NOG_NIET_GEVALIDEERD'},
                  'OCTA+ Boost Flex Gas': {'status': 'BRON_NIET_BEREIKBAAR_OF_FORMAAT_ONBEKEND'}
              }}
    try:
        entry = collect_octaplus()

        try:
            forward = collect_octaplus_forward()
            entry.update(forward)
            entry['jaarprognose_gevalideerd'] = True
            entry['herkomst_jaarparameter'] = 'OCTA+ officiële PDF'
        except Exception as exc:
            entry['jaarprognose_gevalideerd'] = False
            entry['jaarprognose_reden'] = str(exc)

        report['contracten']['OCTA+ Boost Flex Gas'] = entry

    except Exception as exc:
        report['contracten']['OCTA+ Boost Flex Gas']['fout'] = f'{type(exc).__name__}: {str(exc)[:300]}'
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('Rapport:', OUT)
    for name, value in report['contracten'].items():
        print(name, ':', value['status'])


if __name__ == '__main__':
    main()
