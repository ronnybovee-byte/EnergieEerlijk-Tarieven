#!/usr/bin/env python3
"""Voeg ENGIE ZTP DAM toe aan bestaand leveranciersrapport; behoud OCTA+.

Fail-closed: enkel ondubbelzinnige HTML-tabellen met expliciete kolomkop.
Geen jaarprijs of prognosevalidatie.
"""
import datetime as dt
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import requests

URL = 'https://www.engie.be/nl/energie/elektriciteit-gas/prijzen-voorwaarden/indexatieparameters/indexatieparameters-gas'
PATH = Path('gas_indexen_leveranciers.json')
MONTHS = {'januari': 1, 'februari': 2, 'maart': 3, 'april': 4, 'mei': 5,
          'juni': 6, 'juli': 7, 'augustus': 8, 'september': 9,
          'oktober': 10, 'november': 11, 'december': 12}


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == 'table' and self.table is None:
            self.table = []
        elif self.table is not None and tag == 'tr':
            self.row = []
        elif self.row is not None and tag in ('th', 'td'):
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ('th', 'td') and self.cell is not None and self.row is not None:
            self.row.append(re.sub(r'\s+', ' ', ' '.join(self.cell)).strip())
            self.cell = None
        elif tag == 'tr' and self.row is not None and self.table is not None:
            if self.row:
                self.table.append(self.row)
            self.row = None
        elif tag == 'table' and self.table is not None:
            self.tables.append(self.table)
            self.table = None


def parse_month(s):
    m = re.search(r'\b(' + '|'.join(MONTHS) + r')\s+(20\d{2})\b', s.lower())
    return f'{int(m.group(2)):04d}-{MONTHS[m.group(1)]:02d}' if m else None


def parse_index_tables(html, index, today, *, alle_tabellen_controleren=False, wacht_op_vorige_maand=False):
    p = Tables(); p.feed(html)
    tables = []
    for table in p.tables:
        for i, row in enumerate(table):
            cols = [j for j,c in enumerate(row) if re.sub(r'[^a-z0-9]', '', c.lower()) in (index, 'waarde'+index)]
            if len(cols)!=1: continue
            col=cols[0]; values={}
            # Some headers omit the leading month cell.
            sample=next((r for r in table[i+1:] if r and parse_month(r[0])),None)
            if sample and len(sample)==len(row)+1: col+=1
            for r in table[i+1:]:
                if len(r)<=col: continue
                month=parse_month(r[0]); raw=r[col].strip().replace(',', '.')
                if not month or month>=today.strftime('%Y-%m') or not re.fullmatch(r'-?\d+(?:\.\d+)?',raw): continue
                v=float(raw)
                if not -1000<=v<=2000: raise ValueError('Index buiten bereik')
                if month in values and values[month]!=v: raise ValueError('Dubbele afwijkende maand')
                values[month]=v
            if values: tables.append(values)
            break
    # Require two independently displayed scales; no guessing from absolute prices.
    candidates=[]
    for a in tables:
        for b in tables:
            if a.keys()==b.keys() and len(a)>=5 and any(abs(v)>1 for v in a.values()) and all(abs(a[k]-10*b[k])<=0.006 for k in a):
                candidates.append(a)
    if not candidates or any(c!=candidates[0] for c in candidates): raise ValueError('Eenheden niet ondubbelzinnig bevestigd')
    result=candidates[0]
    if alle_tabellen_controleren:
        # Gas behield al de eis dat alle relevante tabellen overeenstemmen.
        # Controleer dit nu na schaalnormalisatie, ook voor responsieve subsets.
        for table in tables:
            if not set(table).issubset(result):
                raise ValueError("ENGIE-tabel bevat niet onafhankelijk bevestigde maanden")
            if not (all(abs(result[k] - v) <= 0.00001 for k, v in table.items())
                    or all(abs(result[k] - 10*v) <= 0.006 for k, v in table.items())):
                raise ValueError("Tegenstrijdige ENGIE-tabel na eenheidscontrole")
    last=(today.replace(day=1)-dt.timedelta(days=1)).strftime('%Y-%m')
    if last not in result and not wacht_op_vorige_maand: raise ValueError('Vorige maand ontbreekt')
    cursor=dt.date(2026,7,1)
    while cursor < today.replace(day=1) and (not wacht_op_vorige_maand or cursor.strftime('%Y-%m') <= max(result)):
        if cursor.strftime('%Y-%m') not in result: raise ValueError('Historische maand ontbreekt: '+str(cursor))
        cursor=(cursor.replace(day=28)+dt.timedelta(days=4)).replace(day=1)
    return dict(sorted(result.items()))

def parse_engie(html, today=None, *, wacht_op_vorige_maand=False):
    today = today or dt.datetime.now(dt.timezone.utc).date()
    # Beide weergaven moeten in verhouding 10:1 overeenkomen (EUR/MWh versus c/kWh).
    # Identieke tabellen op zichzelf bewijzen geen eenheid.
    grouped = parse_index_tables(html, "ztpdam", today, alle_tabellen_controleren=True,
                                 wacht_op_vorige_maand=wacht_op_vorige_maand)
    if any(not 1 <= value <= 1000 for value in grouped.values()):
        raise ValueError("ENGIE gasindex buiten toegelaten bereik")
    if "2026-10" in grouped and abs(grouped["2026-10"] - 85.777) > 0.002:
        raise ValueError("ENGIE oktober 2026 wijkt af van gecontroleerde tariefkaart")
    last = max(grouped)
    last_complete = (today.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    if last != last_complete and not wacht_op_vorige_maand:
        raise ValueError("ENGIE-index van de vorige volledige maand ontbreekt")
    # Keep the actual last confirmed value explicitly dated. The downstream
    # combiner only accepts HISTORISCHE_INDEX_GEVONDEN as current evidence.
    status = ("HISTORISCHE_INDEX_GEVONDEN" if last == last_complete else
              "WACHT_OP_DEFINITIEVE_MAANDINDEX")
    return {"status": status, "bron_url": URL,
            "verwachte_indexmaand": last_complete,
            "definitieve_vorige_maand_beschikbaar": last == last_complete,
            "index": "ZTPDAM (Heren)", "index_definitie": "ZTP DAM",
            "laatste_volledige_maand": last, "waarde_eur_per_mwh": grouped[last],
            "waarde_ct_per_kwh": round(grouped[last] / 10, 6),
            "aantal_historische_maanden": len(grouped),
            "jaarprognose_gevalideerd": False,
            "geschikt_voor_automatische_jaarprijs": False}


def main():
    if not PATH.is_file():
        raise SystemExit('Eerst haal_gasindexen_op.py uitvoeren: rapport ontbreekt')
    report = json.loads(PATH.read_text(encoding='utf-8'))
    if 'OCTA+ Boost Flex Gas' not in report.get('contracten', {}):
        raise SystemExit('OCTA+-record ontbreekt; bestaand rapport niet overschrijven')
    try:
        r = requests.get(URL, timeout=30, headers={'User-Agent': 'EerlijkeEnergie/1.0 (indexcontrole)'})
        r.raise_for_status()
        if 'html' not in r.headers.get('Content-Type', '').lower():
            raise ValueError('ENGIE-bron is geen HTML')
        from zoneinfo import ZoneInfo
        entry = parse_engie(r.text, dt.datetime.now(ZoneInfo("Europe/Brussels")).date(),
                            wacht_op_vorige_maand=True)
    except (requests.RequestException, ValueError) as exc:
        entry = {'status': 'BRONFORMAAT_OF_WAARDE_NOG_NIET_GEVALIDEERD',
                 'bron_url': URL, 'index': 'ZTPDAM (Heren)',
                 'reden': f'{type(exc).__name__}: {str(exc)[:240]}',
                 'jaarprognose_gevalideerd': False,
                 'geschikt_voor_automatische_jaarprijs': False}
    report['contracten']['ENGIE Flow Gas'] = entry
    report['voor_android_app'] = False
    PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('ENGIE:', entry['status'])
    print('OCTA+ ongewijzigd:', report['contracten']['OCTA+ Boost Flex Gas']['status'])


if __name__ == '__main__':
    main()
