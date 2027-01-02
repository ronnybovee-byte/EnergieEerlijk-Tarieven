"""Energy Knights afname 2027, verify explicit VNR reference and components."""
import calendar,io,re
from decimal import Decimal as D
import pdfplumber
from engie_prijsfiche_2027 import NUM,one,dec,half_ulp
PRODUCTEN={'17211':'Essentia Online','17280':'Essentia Online Green'}

def parse_pages(pages,product_id,month):
    if month.year<2027 or len(pages)!=3: raise ValueError('Onbekend formaat')
    p,_,notes=pages; name=PRODUCTEN[product_id]
    one(r'^Tariefkaart '+month.strftime('%Y-%m')+r'\s*$',p)
    one(r'^Deze tariefkaart is geldig voor particulieren in Vlaanderen\s*$',p)
    one(r'^Alle prijzen en tarieven zijn inclusief 6% btw\s*$',p)
    end=month.replace(day=calendar.monthrange(month.year,month.month)[1])
    one(r'^De tariefkaart is geldig van '+month.replace(day=1).strftime('%d/%m/%Y')+' tot en met '+end.strftime('%d/%m/%Y')+r'\s*$',p)
    one(r'^Met '+name+r' van Energy Knights kies je voor:\s*$',p)
    one(r'^een variabele prijs die maandelijks wordt geïndexeerd\s*$',p)
    one(r'^Energieprijs Belpex\s*\n\(c€/kWh, incl\. 6% btw\)\s*$',p)
    one(r'^Abonnement, nettarieven en belastingen zijn niet inbegrepen in de energieprijs\.\s*$',p)
    one(r'^Alle bovenstaande componenten zijn inbegrepen in de vermelde energieprijs\.\s*$',p)
    one(r'Door de VNR ingeschat rekenkundig maandgemiddelde\.',p)
    ref=dec(one(r'('+NUM+r') c€/kWh incl\. 6% btw \('+month.strftime('%Y-%m')+r'\)\.',p)[1])
    fixed=dec(one(r'^Abonnement \(€/jaar\) ('+NUM+r')\s*$',p)[1])
    formulas=[]; prices=[]
    for label in ('enkelvoudig','dag','nacht','exclusief nacht'):
        f=one(r'^Verbruik '+label+r' Belpex × ('+NUM+r') \+ ('+NUM+r') ('+NUM+r')\b',p)
        formulas.append((dec(f[2]),dec(f[1])));prices.append(dec(f[3]))
    nums=' '.join(['('+NUM+r')']*4)
    market=list(map(dec,one(r'^Marktgebonden energieprijs '+r' '.join([r'Belpex × ('+NUM+r')']*4)+r'\s*$',p).groups()))
    def amounts(label,plus=True):
        pattern=' '.join([(r'\+ ' if plus else '')+'('+NUM+r')']*4)
        return list(map(dec,one(r'^'+re.escape(label)+' '+pattern+r'\s*$',p).groups()))
    base=amounts('Vaste energiecomponent');g=amounts('Bijdrage groene stroom');w=amounts('Bijdrage WKK');total=amounts('Totaal vaste component',False)
    if product_id=='17280':
        one(r'^100% Belgische groene stroom\s*$',p)
        extra=amounts('Groene stroom (100% Belgisch)')
        one(r'De toeslag voor 100% Belgische groene stroom, de bijdrage groene stroom en de bijdrage WKK zijn inbegrepen in de energieprijs\.',notes)
    else:
        one(r'^grijze stroom\s*$',p)
        if re.search(r'^Groene stroom \(100% Belgisch\)',p,re.M):raise ValueError('Onverwachte groenoptie')
        extra=[D(0)]*4
        one(r'De bijdragen voor groene stroom en WKK zijn inbegrepen in de energieprijs\.',notes)
    for n,((a,b),price) in enumerate(zip(formulas,prices,strict=True)):
        if b!=market[n] or a!=total[n] or base[n]+g[n]+w[n]+extra[n]!=a: raise ValueError('Prijscomponent of formule strijdig')
        # Decimal exact arithmetic; both display price and reference rounded.
        pe,ie=half_ulp(price),half_ulp(ref)
        if b<=0 or price<=0 or a+b*(ref-ie)>price+pe or a+b*(ref+ie)<price-pe:raise ValueError('Referentieprijs en tabel strijdig')
    return {'tariefmaand':month.strftime('%Y-%m'),'maandindicaties_ct':None,'jaarindicaties_ct':None,'vnr_referentieindicaties_ct':prices,'vnr_referentie_ct_incl_btw':ref,'vast_eur':fixed,'groen_wkk_behandeling':'INBEGREPEN','groen_wkk_informatief_ct':[a+b for a,b in zip(g,w)],'groenoptie_informatief_ct':extra,'status':'vnr_referentie_gecontroleerd_horizon_niet_afzonderlijk_bewezen'}

def read_pdf(data,product_id,month):
    if not data.startswith((b'%PDF-',b'\xef\xbb\xbf%PDF-')) or len(data)>15_000_000: raise ValueError('Ongeldige PDF')
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return parse_pages([p.extract_text() or '' for p in pdf.pages],product_id,month)
