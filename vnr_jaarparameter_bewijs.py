"""Independently reviewed annual spot index from official VNR workbook.
Only January 2027: no extrapolation to later tariff editions.
"""
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP
import json
BRON=Path(__file__).with_name("vnr_spot_jaarbewijs_2027-01.json")
def bewijs(maand,soort):
    if maand.strftime("%Y-%m")!="2027-01":
        raise ValueError("Geen VNR-jaarbewijs voor deze editie")
    data=json.loads(BRON.read_text(encoding="utf-8"))
    if (data["maand"]!="2027-01" or data["horizon"]!="2027-01/2027-12"
        or data["eenheid"]!="EUR/MWh excl. btw"
        or data["type"]!="spot_maandrekenkundig_jaarparameter"
        or data["sha256"]!="e4664c1ec5cff49129fdc650aba57bd4cb00aeef1b0b7e22bc5b0f6fd6cfb859"):
        raise ValueError("Onverwacht VNR-jaarbewijs")
    return Decimal(data["waarden"][soort])
def bevestig_ek(kaart,maand):
    v=bewijs(maand,"elektriciteit_afname")
    ref=kaart["vnr_referentie_ct_incl_btw"]
    verwacht=(v*Decimal("1.06")/10).quantize(ref,rounding=ROUND_HALF_UP)
    if ref!=verwacht:
        raise ValueError("VNR-referentieprijs wijkt af van officiële jaarparameter")
    return v

def controle_gas_jaarscenario(kaart, product_id, maand):
    """Validate the printed new-contract annual estimate against VNR.
    Never authorize a historic index, personal tariff or contract migration.
    For Luminus this is a price cross-check, not proof of index equivalence.
    """
    refs = {
        "10670": ("gas_ztp", "ZTPDAM (Heren)", Decimal(10)),
        "17136": ("gas_ttf", "TTF DAH M", Decimal(1)),
        "18423": ("gas_ztp", "ZTP M", Decimal(10)),
    }
    key, index, deler = refs[product_id]
    if kaart["tariefmaand"] != maand.strftime("%Y-%m") or kaart["indexnaam"] != index:
        raise ValueError("Verkeerde gasindex of tariefmaand")
    v = bewijs(maand, key)
    if product_id == "10670":
        if abs(kaart["jaarparameter_eur_mwh"] - v) > Decimal("0.0005"):
            raise ValueError("ENGIE jaarparameter wijkt af van VNR")
    ((a, b),) = kaart["formules_excl_btw"]
    (prijs,) = kaart["jaarindicaties_ct"]
    berekend = (a + b*v/deler)*Decimal("1.06")
    if berekend.quantize(prijs, rounding=ROUND_HALF_UP) != prijs:
        raise ValueError("Gasjaarschatting wijkt af van VNR")
    return {
        "tariefmaand": kaart["tariefmaand"],
        "indexnaam_tariefkaart": index,
        "vnr_jaarparameter_eur_per_mwh": str(v),
        "vnr_bron": json.loads(BRON.read_text(encoding="utf-8"))["bron_url"],
        "berekend_ct_per_kwh_incl_btw": str(berekend),
        "gedrukt_ct_per_kwh_incl_btw": str(prijs),
        "vast_eur_tariefkaart": str(kaart["vast_eur"]),
        "status": "jaarschatting_stemt_overeen_met_vnr",
        "definitieve_maandindex": False,
        "persoonlijke_contractvrijgave": False,
    }
