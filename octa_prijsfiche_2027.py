"""Read confirmed new OCTA+ cards. No publication or contract migration."""
import calendar,io,re
from decimal import Decimal as D
import pdfplumber
from engie_prijsfiche_2027 import NUM,one,dec,half_ulp,VAT
PRODUCTEN={'18399':('BOOST FLEX','ELEKTRICITEIT'),'10940':('SMART VARIABLE','ELEKTRICITEIT'),'18423':('BOOST FLEX','GAS')}

def flat(s): return ' '.join(s.split())
def common_index(prices,formulas):
    lo,hi=D(0),D(100)
    for (a,b),price in zip(formulas,prices,strict=True):
        ea,eb,ep=half_ulp(a),half_ulp(b),half_ulp(price)
        if b-eb<=0 or price<=0: raise ValueError('Ongeldige prijs/formule')
        lo=max(lo,((price-ep)/VAT-a-ea)/(b+eb))
        hi=min(hi,((price+ep)/VAT-a+ea)/(b-eb))
    if lo>hi: raise ValueError('Jaarschattingen strijdig met formule')
    return lo,hi

def parse_pages(first,full,left,right,product_id,month):
    if month.year<2027: raise ValueError('Geen nieuw formaat')
    title,fuel=PRODUCTEN[product_id]
    for page in (first,full):
        one(r'^'+title+r'\s*\n'+fuel+r'\s*$',page)
    one(r'^GELDIG VOOR RESIDENTIËLE KLANTEN - VLAANDEREN - INCL\. BTW\s*$',first)
    one(r'OCTA\+ Energie n\.v\.',first)
    one(r'^AFNAME\s*$',first)
    end=month.replace(day=calendar.monthrange(month.year,month.month)[1])
    period=month.replace(day=1).strftime('%d/%m/%Y')+' en '+end.strftime('%d/%m/%Y')
    l=flat(left); r=flat(right)
    one(r'getekend contract tussen '+re.escape(period)+r'\.',l)
    one(r'louter indicatief',l)
    one(r'verwachte gemiddelde prijzen voor de komende 12 maanden',l)
    fixed=dec(one(r'^Vaste vergoeding \(€/jaar\) ('+NUM+r')\s*$',first)[1])
    if fuel=='GAS':
        y=[dec(one(r'^Gasprijs \(c€/kWh\) ('+NUM+r')\s*$',first)[1])]
        one(r'Variabel aardgastarief',first)
        index='ZTP M'
        f=one(r'prijsformule is als volgt, in cEUR/kWh excl\. btw: ZTP M \* ('+NUM+r') \+ ('+NUM+r')\.',l)
        formulas=[(dec(f[2]),dec(f[1]))];g=None
    else:
        one(r'Variabel elektriciteitstarief',first)
        y=[]
        for label in ('Enkelvoudige meter','Tweevoudige meter - Piekuren','Tweevoudige meter - Daluren','Uitsluitend nachtmeter'):
            y.append(dec(one(r'^'+re.escape(label)+r' ('+NUM+r')\s*$',first)[1]))
        one(r'cEUR/kWh excl\. btw:',l)
        index='Epex M';formulas=[]
        for label in ('enkelvoudig','tweevoudig piek','tweevoudig dal','exclusief nacht'):
            f=one(label+r': Epex M \* ('+NUM+r') \+ ('+NUM+r')\b',l)
            formulas.append((dec(f[2]),dec(f[1])))
        one(r'De elektriciteitsprijzen die op deze tariefkaart worden vermeld, bevatten in hun samenstelling de kosten .*? certificaten van Groene Stroom \(en, voor Vlaanderen, Warmtekrachtkoppeling\)',r)
        g=dec(one(r'^Kosten groene stroom ('+NUM+r')\s*$',right)[1])+dec(one(r'^Kosten WKK ('+NUM+r')\s*$',right)[1])
    common_index(y,formulas)
    return {'tariefmaand':month.strftime('%Y-%m'),'maandindicaties_ct':None,'jaarindicaties_ct':y,'vast_eur':fixed,'indexnaam':index,'formules_excl_btw':formulas,'groen_wkk_behandeling':'NVT' if fuel=='GAS' else 'INBEGREPEN','groen_wkk_informatief_ct':g,'status':'jaarschatting_tariefkaart_gecontroleerd_geen_contractvrijgave'}

def read_pdf(data,product_id,month):
    if not data.startswith((b'%PDF-',b'\xef\xbb\xbf%PDF-')) or len(data)>15_000_000: raise ValueError('Ongeldige PDF')
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages)!=2: raise ValueError('Onverwacht aantal paginas')
        p,q=pdf.pages
        return parse_pages(p.extract_text(),q.extract_text(),q.crop((0,0,q.width/2,q.height)).extract_text(),q.crop((q.width/2,0,q.width,q.height)).extract_text(),product_id,month)
