
from lees_tariefkaart import lees_actuele_maandprijs, schrijf_maandprijzen
import hashlib
import csv
import io
import os
import tempfile
from decimal import Decimal

from controle_alle_prijzen import (
    CSV_PAD,
    PRODUCTEN,
    VELDEN,
    TARIEFMAAND,
    download_pdf,
    pdf_tekst,
    controleer_contract,
    lees_prijzen,
    bedrag,
)


# Beoordeelde tariefkaarten: uitsluitend standaardafname zonder PV/energiedelen.
# Bedragen omvatten geen reeds apart verwerkte vaste vergoeding of groen/WKK.
GOEDGEKEURDE_PDFS = {
    ("2026-11", "15818"): "2291fbcd3dbed79b159bfc70302bff3680e501e776f7aae5e27e2cb7b4a222b5",
    ("2026-11", "15824"): "854b5c2615b7eb19018352363e0aeaff19e90f8fa31123442ac46992abb2e509",
    ("2026-11", "10667"): "05baf31e5e714d2a44b314313bd11e162bc67776b11a2132e77ea329e39f8688",
    ("2026-11", "12710"): "80a63153926a39f1e5114dbb528604beb87867b3d955a3f4edaf925af4d52858",
    ("2026-11", "17280"): "7e2810ac0f05715cbc52605c65d2ae71819a820649a0ddce2527f208e69630a7",
    ("2026-11", "18399"): "9d315b7ed7d666f45cd60aca723b946e8bf09cb44ea41e243ec26d83d951d2fe",
    ("2026-11", "10940"): "4b8095fad2633bc47bb55065e86c66806eaab72cdbb033c30128662cca8a231f",
    ("2026-11", "16065"): "7f604dc751787ee3bf0f70439bfa9cca338243ff924924ac37eef63a73a1493e",
    ("2026-11", "16083"): "92da547b008edf9ee1a6935bed94bac271af566d15cc4bdd723f239ea4ac7ae8",
    ("2026-11", "17100"): "3089a2a2d544dec9b8a48622cdcd4882b25760e8467343cbfcd21efe78a7b6c3",
    ("2026-11", "13419"): "d182c75cefa9abd0eaddedc0794117ce4f903749393d6180e6c779db2c0f78d7",
    ("2026-11", "18582"): "7b41dd538d299abf3be9808913fe1874c77ba3448a26152443844bf6d9287359",
    ("2026-11", "18405"): "09c4a392b75af832c9aea5774fd61868b35903795ecc707acf4523531ed75b7f",
    ("2026-11", "17211"): "3cfcaacfa5b66541c66f2948bb5c1d6176be46125d475c3acf6360e2128c4862",
}


# Vergelijk volledige uitgelezen tekst, behalve strikt herkenbare prijsregels
# en maandkoppen. Onbekende wijzigingen blijven geblokkeerd.
import re
MAAND = r'(?:januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december) 20\d{2}'
GETAL = r'\d+[,.]\d+'

def kostenprofiel(paginas, product_id):
    if not paginas or any(not p.strip() for p in paginas):
        return None
    regels = []
    for pagina in paginas:
        for regel in pagina.splitlines():
            regel = ' '.join(regel.casefold().split())
            if not regel:
                continue
            if re.fullmatch(r'tarieffiche '+MAAND, regel) or re.fullmatch(r'\('+MAAND+r'\) tarief: variabel', regel) or re.fullmatch(r'variabele prijzen elektriciteit voor contracten afgesloten in '+MAAND+r' \(looptijd van \d+ jaar\)', regel) or re.fullmatch(r'variabel .+ versie '+MAAND+r' particulier prijzen inclusief 6% btw', regel):
                regel = re.sub(MAAND, '<maand>', regel)
            elif re.fullmatch(r'tariefkaart 20\d{2}-\d{2}', regel):
                regel = 'tariefkaart <maand>'
            elif re.fullmatch(r'de tariefkaart is geldig van \d{2}/\d{2}/20\d{2} tot en met \d{2}/\d{2}/20\d{2}', regel):
                regel = 'de tariefkaart is geldig van <datum> tot en met <datum>'
            elif re.fullmatch(r'(?:vaste vergoeding(?: \(€/jaar\)(?:\(1\))?|\(1\))|abonnement \(€/jaar\)|enkelvoudige meter|tweevoudige meter - (?:piekuren|daluren)|uitsluitend nachtmeter|afname(?:\(2\))?|injectie(?:\(2\)|\(3\))?|bijdrage groene stroom \(c€/kwh\)|bijdrage warmtekrachtkoppeling \(c€/kwh\)) (?:'+GETAL+r'|-)(?: (?:'+GETAL+r'|-))*', regel):
                regel = re.sub(GETAL,'<prijs>',regel)
            elif re.fullmatch(GETAL+r' €/jaar type gebruik enkelvoudig \(c€/kwh\)',regel):
                regel = re.sub(GETAL,'<prijs>',regel)
            elif re.fullmatch(r'(?:maandelijkse )?afname\(2\) (?:'+GETAL+r' ){4}'+GETAL,regel):
                regel = re.sub(GETAL,'<prijs>',regel)
            elif re.fullmatch(r'prijzen injectie\(3\) (?:'+GETAL+r' ){2}'+GETAL,regel):
                regel = re.sub(GETAL,'<prijs>',regel)
            else:
                # Alleen de specifieke injectiecoefficient van OCTA+.
                regel = re.sub(r'(epex spp m \* )'+GETAL+r'( – 1,61\.)',r'\1<prijs>\2',regel) if product_id in ('18399','18582','10940','18405') else regel
            regels.append(regel)
        regels.append('<pagina>')
    return hashlib.sha256('\n'.join(regels).encode('utf-8')).hexdigest()

GOEDGEKEURDE_KOSTENPROFIELEN = {'15818': ['6d168fa2c3e0914a997ec8d970b282774e0e3cee7f48e1f82ffd322a4d896593'], '15824': ['a310afd3edfae0195d5e59d4feea2f357b2809160b211a9aa8825d417ae72eb7'], '10667': ['a920e1a1a1fde8b7eadafea2f91e973dd25e002d8de38dc21545970583da4ae6'], '12710': ['9553e546ac059f5700c3dadf3eaf808e2f30cfdaa697f4b501538bf8209ee892'], '17280': ['4e07239339486521fef49a2bda143fe2cf0513f33e3073054fdbb797c43863cc'], '18399': ['26b53d8cd63750a6b7d77f652230ea9d264eb480a13fdbc00bd1d63105b08d6a'], '10940': ['a49e7ed7d3956846df2a77d9f3bac1b8b33c2214277a1825de034406da1724fe'], '16065': ['98debac398a1943b8ad815e7cfea949bada85b88bcaf030af993d6dccdbed228'], '16083': ['44c6d3a0ffb6b7e9a44dc054704b08819b9f4ebb32472fe81cc02c9b6c39ed52'], '17100': ['42a35a4bbcb640a3e15bb1fd68be25404f0aa215c7bad70483f651ff2613966b'], '13419': ['7ed6a6ae2b313aff4dea5fff61512094f1f3748a7fdc0243462fb419c6b42aa9'], '18582': ['d16e5be619e779ab3e9473c49c8bcb786b558fa6896e50033218c55bc83e1eab'], '18405': ['d1d6eed6330cd997c6c58100be0a62e4f0005119ca0ac00a0cb298f3f50c11fc'], '17211': ['cf6d9f4dc8c2dffcce4d1d44544cb7cc2c73becbcd3748b46766340faf7cff32']}

import re,hashlib
M=r'(?:januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december) 20\d{2}'
N=r'\d+[,.]\d+'
def normaliseer_kosten(pages,pid):
 out=[]
 for page in pages:
  lines=[]
  for l in page.casefold().splitlines():
   l=' '.join(l.split())
   if not l: continue
   l=re.sub(M,'<maand>',l)
   l=re.sub(r'(?<=contract tussen )\d{2}/\d{2}/20\d{2} en \d{2}/\d{2}/20\d{2}','<periode>',l)
   l=re.sub(r'^(tariefkaart )20\d{2}-\d{2}$',r'\1<maand>',l)
   l=re.sub(r'^(de tariefkaart is geldig van )\d{2}/\d{2}/20\d{2} tot en met \d{2}/\d{2}/20\d{2}$',r'\1<periode>',l)
   if re.fullmatch(r'(?:vaste vergoeding(?: \(€/jaar\)(?:\s*\(\d+\))?|\(1\))|abonnement \(€/jaar\)|enkelvoudige meter|tweevoudige meter - (?:piekuren|daluren)|uitsluitend nachtmeter|(?:maandelijkse )?afname(?:\(2\))?|(?:prijzen )?injectie(?:\(2\)|\(3\))?|bijdrage groene stroom \(c€/kwh\)|bijdrage warmtekrachtkoppeling \(c€/kwh\)) (?:'+N+r'|-)(?: (?:'+N+r'|-))*',l): l=re.sub(N,'<prijs>',l)
   l=re.sub(r'^(verbruik (?:enkelvoudig|dag|nacht|exclusief nacht) \(c€/kwh\) |optie "solar" \(c€/kwh\) \(1\) )'+N,r'\1<prijs>',l)
   l=re.sub(r'(\(20\d{2}-\d{2} = )'+N,r'(<maand> = <index>',l)
   l=re.sub(r'(verbruik tussen [\d.]+ en [\d.]+ kwh )'+N,r'\1<accijns>',l)
   l=l.replace('https://www.energyknights.be/par/priceparameters','https://www.energyknights.be/priceparameters')
   l=re.sub(r'(cashback \(2\) na 1 jaar )'+N+r' €',r'\1<korting> €',l)
   l=re.sub(r'(eenmalige cashback van €)'+N,r'\1<korting>',l)
   l=re.sub(r'(epex (?:rlp|spp) m \* )'+N+r'\s*[+–-]\s*'+N,r'\1<formule>',l)
   l=re.sub(r'^(jaarschatting energieprijs \(c€/kwh\)2? )((?:'+N+r' ){3}'+N+r')$',r'\1<prijzen>',l)
   l=re.sub(r'^(geleverd .*?\+ wkk )((?:'+N+r' ){3}'+N+r') ',r'\1<prijzen> ',l)
   l=re.sub(r'^(tarief geïnjecteerde )((?:'+N+r' ){2}'+N+r') - ',r'\1<prijzen> - ',l)
   if re.fullmatch(r'(?:'+N+r' ){3}-',l): l='<injectieprijzen> -'
   lines.append(l)
  s=' '.join(lines)
  s=re.sub(r'(epex (?:rlp|spp) m \* )'+N+r'\s*[+–-]\s*'+N,r'\1<formule>',s)
  s=re.sub(r'((?:epexd am|epexdam|endex101|belpex)\s*=\s*)'+N+r' €/mwh',r'\1<index> €/mwh',s)
  s=re.sub(r'(parameter (?:epexdam|endex101) bedraagt )'+N,r'\1<index>',s)
  s=re.sub(r'(waarde van epexdam \(<maand>\s*:\s*)'+N,r'\1<index>',s)
  s=re.sub(r'((?:tweevoudig (?:piekuren|daluren)|enkelvoudig|uitsluitend nacht) = )-?'+N+r' \+ \('+N+r' x (epexdam|endex101)\)',r'\1<formule> \2',s)
  s=re.sub(r'(deze bedroeg |de geschatte jaarprijs bedraagt |voor afname en |afname en )'+N+r' c€/kwh',r'\1<index> c€/kwh',s)
  out.append(s)
 return '\n<PAGINA>\n'.join(out)


# Beoordeelde november- en decemberstructuren; onbekende wijzigingen blokkeren.
GOEDGEKEURDE_KOSTENPROFIELEN_V2 = {'18582': ['08b79e5bbc00e9aa84e82f1c354fc0c1e6450f3f9c1eff35a19d45986f8a0f95'], '18399': ['a00bbff7fbf546bac28c0e059cb08b71008c321ff229ff3cbb035f444b801d0a'], '15818': ['26f7514c6c8e28aa5d6b394c8310778a733457274ed02269ea9a5903c0eb5b59', 'a486929d53920c4f8c0e1cde6e805c6c38b33570d8eabadffc4bc7821a4a4b21'], '17100': ['8749b726edd1b826b38c22dc38f865cd96cca9b8c2e3131d3cdbaa00fe92b930', 'c4aacca33d874ab93eaaf0cee3350d56a7a6b33775afaa379abf3572c7f8bfd2'], '16065': ['2f9e817c95f0c85679989b6d90d21928d29d5af731b12edc28918f06bce385b1'], '16083': ['d4c3ba5a2ea29e8089d757a01cf6d752f50ade6aadd4b6b7f2a753bb90769889'], '15824': ['1d2291660754e68fe00cd20620b69d80ba76e5945055697c256e84c85772a2a5', 'b2048681fc00a4b3d6b95e738c516e39cf6a2f942cd6e1704fcef7498bb2a5fd'], '10667': ['86e5cdee3f4dbd270f7d0e8d306fea11e954e4ce186317acc5250a0a28f4d010', 'd66ae2a6a89b3e5cfcb61fc12710bd09cb8793ce7cd59456692e861b72a69fd6'], '10940': ['158ccd9ed459f210f564c08916ca18d10a65959cf009351bc7a4b37dc787c610'], '13419': ['57653baaf921cfa2c1610664c300a69e883d3ddc6aeddafd006c208685381082', 'b470c9678b0147f627a5ffdfa4e060336923fee3ed7330d3b9aaedd39fedf137'], '12710': ['45ff60f0fda3166102194b07b50c505bae368c81d5efc8c12711603423dfdb59'], '18405': ['78ebda3b145244dcb7704074c088872af8167c5c280dfde50a1fc9a92de2e734'], '17211': ['5cab1e6679da60d64891218dd028978aef675c79b224d904d791de89dfe0ea1a'], '17280': ['dadcbeaf79f43fcf2489a18b358c644541f705c21b134f8befc9cf1689f87a13']}

def overige_kosten(product_id, maand, inhoud, paginas=None):
    paginas = paginas if paginas is not None else pdf_tekst(inhoud)
    if not paginas or any(not p.strip() for p in paginas):
        return "", "nee"
    profiel = hashlib.sha256(normaliseer_kosten(paginas, product_id).encode()).hexdigest()
    if profiel in GOEDGEKEURDE_KOSTENPROFIELEN_V2.get(product_id, []):
        return "0.00", "ja"
    print(f"Kostenvoorwaarden of documentstructuur gewijzigd: {product_id}; beoordeling nodig ({profiel})")
    return "", "nee"


def hoofdprogramma():
    with open(CSV_PAD, "rb") as bestand:
        originele_inhoud = bestand.read()

    heeft_bom = originele_inhoud.startswith(b"\xef\xbb\xbf")
    codering = "utf-8-sig" if heeft_bom else "utf-8"

    csv_tekst = originele_inhoud.decode(codering)
    lezer = csv.DictReader(io.StringIO(csv_tekst))
    kolommen = lezer.fieldnames
    producten = list(lezer)

    if not kolommen:
        raise RuntimeError("CSV heeft geen kolomnamen")

    vereiste_kolommen = ("id",) + VELDEN
    if not all(veld in kolommen for veld in vereiste_kolommen):
        raise RuntimeError("Verplichte CSV-kolommen ontbreken")

    gevonden_ids = [rij["id"].strip() for rij in producten]

    if (
        len(producten) != 14
        or len(set(gevonden_ids)) != 14
        or set(gevonden_ids) != set(PRODUCTEN)
    ):
        raise RuntimeError(
            "CSV bevat niet exact de 14 verwachte contracten"
        )

    huidige = TARIEFMAAND.strftime("%Y-%m")
    maanden = {product.get("tariefmaand", "") for product in producten}
    if len(maanden)!=1 or any(not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", m) or m>huidige for m in maanden):
        raise ValueError("Bestaande CSV heeft geen eenduidige geldige tariefmaand; niet overschreven")
    if len(kolommen)!=18 or "overige_kosten_gevalideerd" not in kolommen or "overige_kosten_eur_incl_btw" not in kolommen:
        raise ValueError("Onverwachte Android CSV-structuur; niet overschreven")

    nieuwe_prijzen = {}
    nieuwe_kosten = {}
    nieuwe_groen = {}
    maandprijzen = {}
    concepten_2027 = {}

    fouten = {}
    maandfouten = {}
    tariefmaand = TARIEFMAAND.strftime("%Y-%m")
    for product in producten:
        product_id = product["id"].strip()
        print(f"Tariefkaart controleren: {product_id}")
        try:
            inhoud = download_pdf(product_id)
            if TARIEFMAAND.year >= 2027:
                from tariefkaart_2027 import uitgelezen_indicaties
                concept = uitgelezen_indicaties(inhoud, product_id, TARIEFMAAND)
                concepten_2027[product_id] = concept
            else:
                paginas = pdf_tekst(inhoud)
                controleer_contract(paginas, product_id)
        except Exception as fout:
            fouten[product_id] = str(fout)
            maandfouten[product_id] = str(fout)
            print(f"NIET BESCHIKBAAR {product_id}: {fout}")
            continue
        if TARIEFMAAND.year >= 2027:
            maand = concept["maandindicatie"]
            if maand is not None:
                maandprijzen[product_id] = {
                    "tariefmaand": tariefmaand, "status": "tariefkaart_maandprijs",
                    **{k: float(v) for k, v in maand.items()}
                }
            else:
                maandfouten[product_id] = "Geen afzonderlijk bewezen maandindicatie"
            try:
                from jaarprijs_kostenbewijs_2027 import beoordeel
                jaar = beoordeel(inhoud, product_id, TARIEFMAAND)
                nieuwe_prijzen[product_id] = {veld: jaar[veld] for veld in VELDEN}
                nieuwe_kosten[product_id] = (jaar["overige_kosten_eur_incl_btw"], jaar["overige_kosten_gevalideerd"])
                nieuwe_groen[product_id] = jaar["groen_wkk_behandeling"]
            except ValueError as exc:
                fouten[product_id] = str(exc)
            continue
        try:
            maandprijs = lees_actuele_maandprijs(paginas[0], PRODUCTEN[product_id][0], TARIEFMAAND)
            if maandprijs is None:
                raise ValueError("Geen ondubbelzinnige maandprijs")
            if not all(bedrag(maandprijs[v]).is_finite() and bedrag(maandprijs[v]) >= 0
                       for v in ("dag_ct", "nacht_ct")):
                raise ValueError("Ongeldige maandprijs")
            maandprijzen[product_id] = maandprijs
        except Exception as fout:
            maandfouten[product_id] = str(fout)
        try:
            prijzen = lees_prijzen(inhoud, paginas, product_id)
            gecontroleerd = {}
            for veld in VELDEN:
                waarde = bedrag(prijzen[veld])
                if not waarde.is_finite() or waarde < 0:
                    raise ValueError(f"Ongeldige prijs: {veld}")
                gecontroleerd[veld] = waarde
            kosten = overige_kosten(product_id, tariefmaand, inhoud, paginas)
            if kosten[1] != "ja" or not bedrag(kosten[0]).is_finite() or bedrag(kosten[0]) < 0:
                raise ValueError("Overige kosten niet gevalideerd")
            nieuwe_prijzen[product_id] = gecontroleerd
            nieuwe_kosten[product_id] = kosten
        except Exception as fout:
            fouten[product_id] = str(fout)
            print(f"JAARSCENARIO GEBLOKKEERD {product_id}: {fout}")

    # Maandindicaties zijn aparte gegevens. Android eist daarentegen één
    # coherente CSV-maand voor alle 14 jaarvergelijkingsscenario's.
    schrijf_maandprijzen("actuele_maandtarieven.json", maandprijzen, huidige_maand=tariefmaand)
    import json
    from pathlib import Path
    melding = {
        "tariefmaand_gezocht": tariefmaand,
        "maandprijzen_gecontroleerd": sorted(maandprijzen),
        "jaarcontracten_gecontroleerd": sorted(nieuwe_prijzen),
        "maandblokkades": maandfouten, "jaarblokkades": fouten,
        "csv_vernieuwd_mogelijk": not fouten and len(nieuwe_prijzen)==14,
        "concepten_2027": concepten_2027
    }
    Path("elektriciteit_workflow_status.json").write_text(json.dumps(melding, ensure_ascii=False, indent=2, default=str)+"\n", encoding="utf-8")
    print(f"Maandprijzen {len(maandprijzen)}/14; jaarscenario's {len(nieuwe_prijzen)}/14")
    if fouten or len(nieuwe_prijzen)!=14:
        print("CSV volledig behouden met oorspronkelijke tariefmaand; geen gemengde maand.")
        return False

    tariefmaand = TARIEFMAAND.strftime("%Y-%m")
    wijzigingen = 0

    if "tariefmaand" not in kolommen:
        kolommen = list(kolommen) + ["tariefmaand"]

    for product in producten:
        product_id = product["id"].strip()

        for veld in VELDEN:
            oude_tekst = product[veld]
            oude_waarde = bedrag(oude_tekst)
            nieuwe_waarde = nieuwe_prijzen[product_id][veld]

            if oude_waarde != nieuwe_waarde:
                product[veld] = str(nieuwe_waarde)
                wijzigingen += 1
                print(
                    f"WIJZIGING {product_id} {veld}: "
                    f"{oude_tekst} -> {nieuwe_waarde}"
                )

        if product_id in nieuwe_groen and product.get("groen_wkk_behandeling") != nieuwe_groen[product_id]:
            product["groen_wkk_behandeling"] = nieuwe_groen[product_id]
            wijzigingen += 1

        if product.get("tariefmaand") != tariefmaand:
            product["tariefmaand"] = tariefmaand

            wijzigingen += 1

        for veld, waarde in zip(
            ("overige_kosten_eur_incl_btw", "overige_kosten_gevalideerd"),
            nieuwe_kosten[product_id],
        ):
            if veld in kolommen and product.get(veld) != waarde:
                product[veld] = waarde
                wijzigingen += 1
                print(f"WIJZIGING {product_id} {veld}: {waarde}")

        print(f"Overige kosten {product_id}: {nieuwe_kosten[product_id][1]}")

    print(f"Tariefmaand: {tariefmaand}")
    print(f"Aantal wijzigingen: {wijzigingen}")

    if wijzigingen == 0:
        print("Geen wijzigingen. CSV blijft ongewijzigd.")
        return not maandfouten

    uitvoer = io.StringIO(newline="")
    schrijver = csv.DictWriter(
        uitvoer,
        fieldnames=kolommen,
        lineterminator="\n",
    )
    schrijver.writeheader()
    schrijver.writerows(producten)

    nieuwe_inhoud = uitvoer.getvalue().encode(codering)

    mapnaam = os.path.dirname(os.path.abspath(CSV_PAD))
    tijdelijk_pad = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=mapnaam,
            delete=False,
        ) as tijdelijk:
            tijdelijk_pad = tijdelijk.name
            tijdelijk.write(nieuwe_inhoud)

        os.replace(tijdelijk_pad, CSV_PAD)

    finally:
        if tijdelijk_pad and os.path.exists(tijdelijk_pad):
            os.unlink(tijdelijk_pad)

    print("CSV succesvol bijgewerkt.")
    return not maandfouten


if __name__ == "__main__":
    raise SystemExit(0 if hoofdprogramma() else 2)
