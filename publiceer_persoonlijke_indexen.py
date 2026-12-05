import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
from haal_engie_gasindex_op import Tables, parse_month, URL as GAS_URL

ELEC_URL = GAS_URL.replace('parameters-gas', 'parameters-elektriciteit')

def parse(html, index, today):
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
    last=(today.replace(day=1)-dt.timedelta(days=1)).strftime('%Y-%m')
    if last not in result: raise ValueError('Vorige maand ontbreekt')
    cursor=dt.date(2026,7,1)
    while cursor < today.replace(day=1):
        if cursor.strftime('%Y-%m') not in result: raise ValueError('Historische maand ontbreekt: '+str(cursor))
        cursor=(cursor.replace(day=28)+dt.timedelta(days=4)).replace(day=1)
    return dict(sorted(result.items()))

def fetch(url):
    r=requests.get(url,timeout=40); r.raise_for_status(); return r.text

def main():
    today=dt.datetime.now(ZoneInfo('Europe/Brussels')).date()
    e=parse(fetch(ELEC_URL),'epexdam',today)
    g=parse(fetch(GAS_URL),'ztpdam',today)
    out={'schema':1,'eenheid':'EUR/MWh','status':'definitieve_volledige_maanden','EPEXDAM':{'bron':ELEC_URL,'maanden':e},'ZTPDAM_HEREN':{'bron':GAS_URL,'maanden':g}}
    path=Path('persoonlijke_indexen.json')
    if path.exists():
        old=json.loads(path.read_text())
        for key in ('EPEXDAM','ZTPDAM_HEREN'):
            for month,value in old[key]['maanden'].items():
                if month not in out[key]['maanden']: out[key]['maanden'][month]=value
            out[key]['maanden']=dict(sorted(out[key]['maanden'].items()))
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(out,indent=2)+'\n'); tmp.replace(path)

if __name__=='__main__': main()
