"""Verifieer bestaande kosten-/voorwaardenprofielen bij een volgende 2027-editie.

Alleen reeds beoordeelde ENGIE, Luminus en OCTA+ elektriciteitskaarten.
Normaliseer uitsluitend afzonderlijk door de prijsparser gecontroleerde velden
en herkenbare maandvermeldingen. Onbekende teksten, toeslagen, netkosten,
voorwaarden, pagina's en afbeeldingen veranderen het profiel.
"""
import calendar
import hashlib
import io
import json
import re
import pdfplumber
from engie_prijsfiche_2027 import MONTHS

ENGIE={"15818","15824","10667","12710"}
LUMINUS={"17100","13419"}
OCTA={"18399","10940"}
SUPPORTED=ENGIE|LUMINUS|OCTA
M=r"(?:januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december) 20\d{2}"
N=r"\d+,\d+"

def normaliseer(pages,pid,month):
    if pid not in SUPPORTED or month.year != 2027:
        raise ValueError("Geen gecontroleerd 2027-kostenprofiel")
    if len(pages)!=(2 if pid in OCTA else 4 if pid=="13419" else 3) or any(not p.strip() for p in pages):
        raise ValueError("Onverwachte pagina-indeling kostenprofiel")
    expected=MONTHS[month.month-1]+" "+str(month.year)
    output=[]
    for page_number,page in enumerate(pages):
        lines=[" ".join(l.casefold().split()) for l in page.splitlines() if l.strip()]
        out=[]
        for i,line in enumerate(lines):
            if pid in ENGIE:
                # The amount of the fixed annual fee is on its own line.
                if (page_number==0 and 0<i<len(lines)-1 and re.fullmatch(N,line)
                        and lines[i-1].startswith("vaste vergoeding(1) ")
                        and lines[i+1].startswith("€/jaar ")):
                    line="<vast>"
                if re.fullmatch(r"(?:maandelijkse prijzen|geschatte jaarprijzen) (?:"
                                +N+r" ){3}"+N,line):
                    line=re.sub(N,"<prijs>",line)
                if re.match(M+r" regio : ",line):
                    if not line.startswith(expected+" regio : "):
                        raise ValueError("Kopmaand kostenprofiel wijkt af")
                    line=re.sub("^"+M,"<maand>",line)
                for prefix,suffix in [
                    ("worden in "," en die ten laatste ingaan "),
                    ("de formules exclusief btw van toepassing voor "," zijn:"),
                ]:
                    if line.startswith(prefix) and re.match(re.escape(prefix)+M+re.escape(suffix),line):
                        if not line.startswith(prefix+expected+suffix):
                            raise ValueError("Formulemaand kostenprofiel wijkt af")
                        line=re.sub("^"+re.escape(prefix)+M,prefix+"<maand>",line)
                line=re.sub(r"^(de laatst gekende waarde van epexdam \()"+M+r"(\s*:\s*)"+N,
                            r"\1<referentiemaand>\2<index>",line)
                line=re.sub(r"^(endex101 = )"+N+r"( c€/kwh van toepassing voor )"+M+r"(\.)",
                            r"\1<index>\2<referentiemaand>\3",line)
                line=re.sub(r"^(de geschatte jaarlijkse parameter (?:epexdam|endex101) bedraagt )"+N+r"( c€/kwh\b)",
                            r"\1<jaarparameter>\2",line)
                line=re.sub(r"^(- (?:enkelvoudig|tweevoudig piekuren|tweevoudig daluren|uitsluitend nacht) = )"
                            +N+r"( \+ \()"+N+r"( x (?:epexdam|endex101)\))",r"\1<formule>\2<formule>\3",line)
                # The dated marketing illustration is not a tariff or a fee.
                line=re.sub(r"(\(7\) de berekening is gemaakt in )"+M+r"( voor een easy variabel\b)",
                            r"\1<illustratiemaand>\2",line)
            elif pid in LUMINUS:
                header=(r"^(?:productfiche • voor contracten afgesloten in |tariefkaart: verbruik \(afname\) • |"
                        r"tariefkaart injectie behorend bij (?:basicflex online|maxxflex) elektriciteit • )")
                if re.match(header+M,line):
                    if not re.match(header+re.escape(expected),line):
                        raise ValueError("Kopmaand kostenprofiel wijkt af")
                    line=re.sub("("+header+")"+M,r"\1<maand>",line)
                if re.fullmatch(r"uw kortingen • "+M,line):
                    if line!="uw kortingen • "+expected:
                        raise ValueError("Promotiemaand kostenprofiel wijkt af")
                    line="uw kortingen • <maand>"
                if re.fullmatch(r"contract in "+M+r", toegekend 12 maanden na startdatum via een cashback, op voorwaarde dat",line):
                    if not line.startswith("contract in "+expected+","):
                        raise ValueError("Promotiemaand kostenprofiel wijkt af")
                    line=re.sub(M,"<maand>",line)
                if re.fullmatch(r"(?:energieprijs \(c€/kwh\)\d+|jaarschatting energieprijs \(c€/kwh\)\d+,\d+) (?:"
                                +N+r" ){3}"+N,line):
                    # Only the price values, not the numbered footnotes.
                    line=re.sub(r"("+N+r" ){3}"+N+r"$","<prijzen>",line)
                if re.fullmatch(r"vaste vergoeding \(€/jaar\) "+N,line):
                    line=re.sub(N,"<vast>",line)
                if re.fullmatch(r"(?:jaarschatting )?tarief geïnjecteerde energie \(c€/kwh\)\d+ (?:"
                                +N+r" ){3}-",line):
                    line=re.sub(r"("+N+r" ){3}-$","<injectieprijzen> -",line)
                line=re.sub(r"^(index \(excl\. btw\): belpex = )"+N+r"( €/mwh \(indexwaarde van )"+M+r"(\))",
                            r"\1<index>\2<referentiemaand>\3",line)
                line=re.sub(r"^((?:enkelvoudige meter|piekuren \(tweevoudige meter\)|en daluren|exclusief nacht) = )"
                            +N+r"( x belpex [+-] )"+N+r"(?=$|[; ])",r"\1<formule>\2<formule>",line)
            else:
                if re.fullmatch(r"(?:vaste vergoeding \(€/jaar\)|enkelvoudige meter|tweevoudige meter - piekuren|tweevoudige meter - daluren|uitsluitend nachtmeter) "+N,line):
                    line=re.sub(N,"<prijs>",line)
                period=month.replace(day=1).strftime("%d/%m/%Y")+" en "+month.replace(day=calendar.monthrange(month.year,month.month)[1]).strftime("%d/%m/%Y")
                if "getekend contract tussen " in line:
                    if "getekend contract tussen "+period+"." not in line:
                        raise ValueError("Periode kostenprofiel wijkt af")
                    line=line.replace("getekend contract tussen "+period+".","getekend contract tussen <periode>.")
                line=re.sub(r"((?:enkelvoudig|tweevoudig piek|tweevoudig dal|exclusief nacht): epex m \* )"
                            +N+r"( \+ )"+N+r"(?=[;.]|$)",r"\1<formule>\2<formule>",line)
                if pid=="10940" and page_number==1 and i>0:
                    if re.search(r"tweevoudig piek: epex m ",lines[i-1]):
                        line=re.sub(r"^(\* )"+N+r"( \+ )"+N+r"(; tweevoudig dal:)",r"\1<formule>\2<formule>\3",line)
                    line=re.sub(r"(exclusief nacht: epex m \* )"+N+r"( \+ )(?=www\.octaplus\.be)",r"\1<formule>\2",line)
                    if re.search(r"exclusief nacht: epex m \* "+N+r" \+ www\.octaplus\.be",lines[i-1]):
                        line=re.sub(r"^"+N+r"(\. definitie epex m =)",r"<formule>\1",line)

            out.append(line)
        output.append(out)
    return output

def profiel(gegevens,pid,maand):
    # Image streams kept in the fingerprint too: an extra scanned fee/condition
    # must not be hidden just because the PDF text layer is unchanged.
    with pdfplumber.open(io.BytesIO(gegevens)) as pdf:
        pages=[p.extract_text() or "" for p in pdf.pages]
        images=[[(im["width"],im["height"],hashlib.sha256(im["stream"].get_data()).hexdigest())
                 for im in p.images] for p in pdf.pages]
    normalized=normaliseer(pages,pid,maand)
    return hashlib.sha256(json.dumps([normalized,images],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

# Hashes derived from the genuine January 2027 cards, not suggested future prices.
PROFIELEN={'10667': '1dd0b4070e9facae7cc3302ef7ce73f2c7df21cf1443d0a93b104d72bc8b3170', '10940': 'df80da5b7eed83ec773f767253c7e6932b9ae488ef67ab391da9a1496d88564b', '12710': '5b928b62b703ee4de9839bb5e5fe3e78b07acbd85c7f41ab0bae43bd1eb572a2', '13419': '5e5260d6b7419d13f883aac33e5367a60d1b319e077904bd03f288448ceaacae', '15818': 'd272db9656c26dc6fe7a5957784177944a5bfda3a35ee75887ecc935f9dbf384', '15824': 'f0da7bf0044e607ad648f398cf269a9ece8dca83de3bb055a54d38c6bb90fee2', '17100': '145e3b42c6fa57e0db0c66cf480cc40d147e73489096745ca616458c20d0cc77', '18399': '8a15d14b550bb1f3130596c1b8f04f5ef4d0c63eadd360d01d648d01c51a8917'}
