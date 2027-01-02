"""Strict proof parser for directly obtained ENGIE 2027 residential cards.
Returns tariff-card indications, never definitive monthly indices or user-contract rates.
No database writes or year-price release here.
"""
from decimal import Decimal as D
import datetime as dt
import io,re
import pdfplumber

MONTHS='januari februari maart april mei juni juli augustus september oktober november december'.split()
NUM=r'\d+,\d+'
VAT=D('1.06')

def one(pat,text):
    found=list(re.finditer(pat,text,re.I|re.M))
    if len(found)!=1: raise ValueError(f'Ontbrekend of dubbel veld: {pat}')
    return found[0]

def dec(s): return D(s.replace(',','.'))
def half_ulp(x): return D(5).scaleb(x.as_tuple().exponent-1)

def verify_prices(index, formulas, prices):
    # The card rounds its published index and prices independently. All price
    # rows must agree on ONE possible index inside the published rounding range.
    lo,hi=index-half_ulp(index),index+half_ulp(index)
    for (a,b),price in zip(formulas,prices,strict=True):
        if b<=0 or price<0: raise ValueError('Ongeldige formule of prijs')
        p=half_ulp(price)
        lo=max(lo,((price-p)/VAT-a)/b)
        hi=min(hi,((price+p)/VAT-a)/b)
    if lo>hi: raise ValueError('Tariefkaartprijzen en afgeronde index strijdig')
    return lo,hi

def parse_text(first,notes,month,gas=False,contract="Flow"):
    if month.year<2027: raise ValueError('Nieuwe tariefkaartvorm niet voor 2027')
    name=MONTHS[month.month-1]+' '+str(month.year)
    if contract not in (('Flow',) if gas else ('Flow','Basic Online','Direct Online','Easy')): raise ValueError('Onbekend contract')
    one(r'^'+re.escape(contract)+r'\s*$',first)
    one(r'^'+re.escape(name)+r'\s+Regio\s*:\s*Vlaanderen\s+Type prijs\s*:\s*Variabel\s*$',first)
    one(r'^Prijs 6% btw inbegrepen\(\d+\)\s+Segment\s*:\s*Residentieel\b',first)
    one(r'^Energie\s*:\s*'+('Gas' if gas else 'Elektriciteit')+r'\b',first)
    if not gas: one(r'Type\s*:\s*Afname\(\d+\)',first)
    one(r'De prijsformules zijn geldig voor alle contracten die afgesloten\s+worden in '+re.escape(name)+r'\b',notes)
    index=r'ZTPDAM \(Heren\)' if gas else ('ENDEX101' if contract=='Easy' else 'EPEXDAM')
    annual=dec(one(r'De geschatte jaarlijkse parameter '+index+r' bedraagt\s+('+NUM+r')\s+c€/kWh\b',notes)[1])
    if contract=='Easy' and not gas:
        ref=one(r'ENDEX101 = ('+NUM+r') c€/kWh van toepassing voor ('+'|'.join(MONTHS)+r') (20\d{2})\.',notes)
        refval=dec(ref[1]);refmonth=dt.date(int(ref[3]),MONTHS.index(ref[2].lower())+1,1)
    else:
        ref=one(r'de laatst\s+gekende waarde van '+index+r'\s*\(('+('|'.join(MONTHS))+r')\s+(20\d{2})\s*:\s*('+NUM+r')\s+c€/kWh\)',notes)
        refval=dec(ref[3]);refmonth=dt.date(int(ref[2]),MONTHS.index(ref[1].lower())+1,1)
    if refmonth>=month.replace(day=1): raise ValueError('Referentie geen afgesloten maand')
    one(r'De formule'+('' if gas else 's')+r' exclusief btw van toepassing voor '+re.escape(name)+(r' is:' if gas else r' zijn:'),notes)
    if gas:
        m=one(r'^Vaste vergoeding \(€/jaar\)\(\d+\)\s+('+NUM+r')\s+('+NUM+r')\s*\nMaandelijkse prijzen\s*$',first)
        fixed=dec(m[1]); monthly=[dec(m[2])]
        yearly=[dec(one(r'^('+NUM+r')\s*\nGeschatte jaarprijzen\s*$',first)[1])]
        f=one(r'^Afname:\s*('+NUM+r')\s*\+\s*\(('+NUM+r')\s*x\s*'+index+r'\)\s*$',notes)
        formulas=[(dec(f[1]),dec(f[2]))]
    else:
        fixed=dec(one(r'^Vaste vergoeding\(\d+\)[^\n]*\n('+NUM+r')\s*\n€/jaar\b',first)[1])
        monthly=[dec(x) for x in one(r'^Maandelijkse prijzen\s+('+NUM+r')\s+('+NUM+r')\s+('+NUM+r')\s+('+NUM+r')\s*$',first).groups()]
        yearly=[dec(x) for x in one(r'^Geschatte jaarprijzen\s+('+NUM+r')\s+('+NUM+r')\s+('+NUM+r')\s+('+NUM+r')\s*$',first).groups()]
        formulas=[]
        for label in ('Enkelvoudig','Tweevoudig piekuren','Tweevoudig daluren','Uitsluitend nacht'):
            f=one(r'^-\s*'+label+r'\s*=\s*('+NUM+r')\s*\+\s*\(('+NUM+r')\s*x\s*'+index+r'\)\s*$',notes)
            formulas.append((dec(f[1]),dec(f[2])))
    if not annual>0 or not refval>0: raise ValueError('Ongeldige index')
    verify_prices(refval,formulas,monthly)
    verify_prices(annual,formulas,yearly)
    return {'tariefmaand':month.strftime('%Y-%m'),'contract':contract,'indexnaam':'ZTPDAM (Heren)' if gas else index,'formules_excl_btw':formulas,'indexmaand_referentie':refmonth.strftime('%Y-%m'),'referentie_eur_mwh':refval*10,'jaarparameter_eur_mwh':annual*10,'maandindicaties_ct':monthly,'jaarindicaties_ct':yearly,'vast_eur':fixed,'groen_wkk_behandeling':'NVT' if gas else 'INBEGREPEN','status':'tariefkaartindicatie_gecontroleerd_geen_contractvrijgave'}

def read_pdf(data,month,gas=False,contract="Flow"):
    if not data.startswith((b'%PDF-',b'\xef\xbb\xbf%PDF-')) or len(data)>15_000_000: raise ValueError('Ongeldige PDF')
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages)<2: raise ValueError('Onvolledige PDF')
        first=pdf.pages[0].extract_text() or ''
        notes='\n'.join(p.crop((0,0,p.width/2,p.height)).extract_text() or '' for p in pdf.pages[1:])
    return parse_text(first,notes,month,gas,contract)
