"""Reviewed January electricity tariff cards, standard household scenario.
January uses exact reviewed documents. For later 2027 editions of eight
reviewed products, require the same validated costs/conditions profile and
the full independent price parser. No reference prices copied forward.
No approval of suitability or personal contract, nor of gas annual prices.
"""
import hashlib
from decimal import Decimal
from tariefkaart_2027 import uitgelezen_indicaties

# Source: original supplier PDFs read in januari-audit.
# ENGIE confirms 2027 renewable/WKK components in the energy price:
# https://www.engie.be/nl/wijzigingen-2027/
# CREG confirms the uniform tariff structure:
# https://www.creg.be/nl/nieuws/wet-koopkracht-energie-volledig-voege-vanaf-1-januari-2027
# Luminus and OCTA+ explicitly state inclusion on the cards.
# Scope: residential low-voltage, ordinary use, no injection, no optional
# services, no promotions and timely payments. Net costs and statutory charges
# are calculated separately by the existing comparison; not supplier costs.
BEWIJS = {
    # Energy Knights: exact published VNR annual benchmark verified separately.
    # No extra mandatory costs in standard profile; no coin discounts.
    ("2027-01","17211"): "dd8fd09c5391fa604a4fd152a5fe192c326d8d38bf696cec8f25a8bdeee89ff0",
    ("2027-01","17280"): "6552a03810ac94fbfff8021dc7ea56788440e0aebbb7f5479c1798774a270a0a",
    ("2027-01","15818"): "7a747e63a2b416a23f8db894c1b15cc9b3a364ee90b8ab52d3385cebf5739772",
    ("2027-01","15824"): "36194704e7a39c7884d4abee96fe3cac9ef329780e7107ff643637cd05ba6efe",
    ("2027-01","12710"): "d1542b55473ebb6943aded7649b577b5b253e3a1fa8fc837f9bf0c3a23dfcbb8",
    ("2027-01","10667"): "8e44ba05935c84c84181c93c5d875c4118ffec219ea662bcf4c273b2823150d9",
    ("2027-01","17100"): "2438f4e214b49a931f8adbc2fd7313b1d07d006a9f04afa4f657149c9b819414",
    ("2027-01","13419"): "8078e8e50054108cd48ea949ffe010722b89f2c4940d6b2d33867920d98fd5fd",
    ("2027-01","18399"): "a6be5dcc810fc99988eaccd1dcd33a48da7ce9e1a6d469bdd1fadbe40d1b7bee",
    ("2027-01","10940"): "1c8a082b7a1b75c02b930c988bae10a4473471289d48fcd3ccc25e77884ecda5",
}

def beoordeel(gegevens,pid,maand):
    sleutel=(maand.strftime("%Y-%m"),pid)
    exact=BEWIJS.get(sleutel) == hashlib.sha256(gegevens).hexdigest()
    if not exact:
        # Keep January exact-document approval and no automatic 2028 extension.
        # New months must satisfy the price parser before checking costs.
        from kostenprofiel_2027 import PROFIELEN, profiel
        if maand.year != 2027 or maand.month == 1 or pid not in PROFIELEN:
            raise ValueError("Kostenbewijs ontbreekt voor exact document en maand")
        indicaties=uitgelezen_indicaties(gegevens,pid,maand)
        if profiel(gegevens,pid,maand) != PROFIELEN[pid]:
            raise ValueError("Kostenvoorwaarden of documentstructuur gewijzigd; beoordeling nodig")
    else:
        indicaties=uitgelezen_indicaties(gegevens,pid,maand)
    if indicaties["tariefmaand"]!=maand.strftime("%Y-%m"):
        raise ValueError("Jaarprijsbron heeft verkeerde tariefmaand")
    prijzen=indicaties["jaarscenario_concept"]
    if prijzen is None or prijzen.get("groen_wkk_behandeling")!="INBEGREPEN" or prijzen.get("groen_wkk_ct")!=Decimal(0):
        raise ValueError("Geen afzonderlijk bewezen jaarlijkse elektriciteitsschatting")
    for sleutel in ("dag_ct","nacht_ct","vast_eur"):
        if not prijzen[sleutel].is_finite() or prijzen[sleutel]<0:
            raise ValueError("Ongeldige jaarlijkse prijs")
    return {**prijzen,"overige_kosten_eur_incl_btw":"0.00","overige_kosten_gevalideerd":"ja"}

def bijzondere_accijns_incl_btw(jaar):
    """Existing comparison assumption for ordinary households, EUR/kWh.
    Law of 25 October 2026 on the energy norm, art. 2 (non-business use).
    https://etaamb.openjustice.be/nl/2026007970.html
    CREG: excise subject to VAT. 2026 legacy comparison from November retained.
    """
    if jaar==2026:
        return Decimal("42.20")/1000*Decimal("1.06")
    if jaar==2027:
        return Decimal("39.20")/1000*Decimal("1.06")
    raise ValueError("Geen gecontroleerde accijns voor dit vergelijkingsjaar")
