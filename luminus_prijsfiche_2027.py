"""Read January-2027 style Luminus supplier cards; no publication side effects."""
from decimal import Decimal as D
import io,re
import pdfplumber
from engie_prijsfiche_2027 import MONTHS,NUM,one,dec,half_ulp,VAT

PRODUCTEN={'17100':('BasicFlex Online','Elektriciteit'),'13419':('MaxxFlex','Elektriciteit'),'17136':('BasicFlex Online','Gas')}

def parse_pages(pages,product_id,month):
    if month.year<2027: raise ValueError('Nieuw formaat niet voor 2027')
    name,fuel=PRODUCTEN[product_id]
    title=re.escape(name+' '+fuel)
    date=re.escape(MONTHS[month.month-1]+' '+str(month.year))
    first=pages[0]
    one(r'^'+title+r'\s*$',first)
    one(r'^Productfiche • Voor contracten afgesloten in '+date+r'\s*$',first)
    one(r'^Regio: Vlaanderen\b',first)
    one(r'^Tarief: variabel\b',first)
    one(r'^Verbruikers: residentieel\s*$',first)
    pat=r'^Tariefkaart: verbruik \(afname\) • '+date+r' • Tarief: variabel\s*$'
    candidates=[p for p in pages[1:] if re.search(pat,p,re.I|re.M)]
    if len(candidates)!=1: raise ValueError('Afnametabel ontbreekt of dubbel')
    p=candidates[0]
    one(r'^'+title+r'\s*$',p)
    one(r'^Luminus energieprijzen \(incl\. BTW\)\d*\s*$',p)
    one(r'De vermelde prijzen en eventuele promoties zijn incl\. 6% btw\.',p)
    fixed=dec(one(r'^Vaste vergoeding \(€/jaar\) ('+NUM+r')\s*$',p)[1])
    gas=fuel=='Gas'
    if gas:
        m=[dec(one(r'^Energie \(c€/kWh\) ('+NUM+r')\s*$',p)[1])]
        y=[dec(one(r'^Jaarschatting geleverde\s*\n('+NUM+r')\s*\nenergie \(c€/kWh\)\d*\s*$',p)[1])]
        index='TTF DAH M'
        f=one(r'^Tariefformule energiekost \(excl\. BTW\): ('+NUM+r') x TTF DAH M \+ ('+NUM+r')\b',p)
        formulas=[(dec(f[2]),dec(f[1]))]
    else:
        nums=r'('+NUM+r') '+r'('+NUM+r') '+r'('+NUM+r') '+r'('+NUM+r')'
        suffix=r'\s*\nGeleverde energie, groene stroom \+ WKK\s*$'
        m=list(map(dec,one(r'^Energieprijs \(c€/kWh\)\d+ '+nums+suffix,p).groups()))
        y=list(map(dec,one(r'^Jaarschatting energieprijs \(c€/kWh\)\d+,\d+ '+nums+suffix,p).groups()))
        one(r'De vermelde prijs voor geleverde energie omvat de energiekost, de kosten voor groenestroomcertificaten \(GSC\) en de kosten voor warmtekrachtkoppelingcertificaten \(WKK\)',p)
        index='Belpex';formulas=[]
        for label in ('Enkelvoudige meter','Piekuren (tweevoudige meter)','En daluren','Exclusief nacht'):
            f=one(r'^'+re.escape(label)+r' = ('+NUM+r') x Belpex \+ ('+NUM+r')\b',p)
            formulas.append((dec(f[2]),dec(f[1])))
    i=one(r'^Index \(excl\. BTW\): '+index+r' = ('+NUM+r') €/MWh \(indexwaarde van ('+'|'.join(MONTHS)+r') (20\d{2})\)',p)
    im=f'{i[3]}-{MONTHS.index(i[2].lower())+1:02d}'
    if im>=month.strftime('%Y-%m'): raise ValueError('Indexmaand niet afgesloten')
    ref=dec(i[1])
    # Supplier explicitly says printed amounts are rounded. Bound every
    # printed coefficient and index by half its last displayed digit.
    def common_index(prices,lo,hi):
        for (a,b),price in zip(formulas,prices,strict=True):
            eps=half_ulp(price); ea=half_ulp(a); eb=half_ulp(b)
            if b-eb<=0 or price<=0: raise ValueError('Ongeldige prijs/formule')
            lo=max(lo,((price-eps)/VAT-(a+ea))/(b+eb))
            hi=min(hi,((price+eps)/VAT-(a-ea))/(b-eb))
        if lo>hi: raise ValueError('Prijzen en afgeronde formule strijdig')
        return lo,hi
    common_index(m,ref-half_ulp(ref),ref+half_ulp(ref))
    # The annual estimate is a printed price, not independently validated forward data.
    # All printed annual rates must be compatible with one common positive index.
    common_index(y,D(0),D(1000))
    return {'tariefmaand':month.strftime('%Y-%m'),'indexmaand_referentie':im,'referentie_eur_mwh':ref,'indexnaam':index,'formules_excl_btw':formulas,'maandindicaties_ct':m,'jaarindicaties_ct':y,'vast_eur':fixed,'groen_wkk_behandeling':'NVT' if gas else 'INBEGREPEN','status':'tariefkaartindicatie_gecontroleerd_geen_contractvrijgave'}

def read_pdf(data,product_id,month):
    if not data.startswith((b'%PDF-',b'\xef\xbb\xbf%PDF-')) or len(data)>15_000_000: raise ValueError('Ongeldige PDF')
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return parse_pages([p.extract_text() or '' for p in pdf.pages],product_id,month)
