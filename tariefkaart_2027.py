"""Staging integration only: strict routing and explicitly separate price meanings.
Nothing writes a file or changes the existing monthly workflow.
"""
from decimal import Decimal as D
from engie_prijsfiche_2027 import read_pdf as engie
from luminus_prijsfiche_2027 import read_pdf as luminus
from octa_prijsfiche_2027 import read_pdf as octa
from energy_knights_prijsfiche_2027 import read_pdf as knights
ENGIE={'10667':('Flow',False),'10670':('Flow',True),'15818':('Basic Online',False),'15824':('Direct Online',False),'12710':('Easy',False)}
LUMINUS={'17100','13419','17136'}
OCTA={'18399','10940','18423'}
KNIGHTS={'17211','17280'}
GAS={'10670','17136','18423'}

def lees(data,pid,month):
    if pid in ENGIE:
        name,gas=ENGIE[pid];x=engie(data,month,gas,contract=name)
    elif pid in LUMINUS:x=luminus(data,pid,month)
    elif pid in OCTA:x=octa(data,pid,month)
    elif pid in KNIGHTS:
        x=knights(data,pid,month)
        # Exact agreement with the published VNR annual spot parameter is
        # required before this reference can also be used as annual estimate.
        if month.strftime("%Y-%m")=="2027-01":
            from vnr_jaarparameter_bewijs import bevestig_ek
            bevestig_ek(x,month)
            x["jaarindicaties_ct"]=x["vnr_referentieindicaties_ct"]
            x["status"]="vnr_jaarreferentie_naast_tariefkaart_gevalideerd_geen_contractvrijgave"
    else: raise ValueError('Nog geen gevalideerde 2027-uitlezer voor '+pid)
    if x['tariefmaand']!=month.strftime('%Y-%m'):raise ValueError('Tariefmaand strijdig')
    if pid not in GAS and x['groen_wkk_behandeling']!='INBEGREPEN':raise ValueError('Groen/WKK-methode strijdig')
    return x

def uitgelezen_indicaties(data,pid,month):
    """Draft fields, NOT approval to replace old CSV or existing contracts."""
    x=lees(data,pid,month)
    def prices(values):
        if values is None:return None
        if pid in GAS:return {'gas_ct':values[0]}
        return {'dag_ct':values[1],'nacht_ct':values[2]}
    year=prices(x['jaarindicaties_ct']);m=prices(x['maandindicaties_ct']);ref=prices(x.get('vnr_referentieindicaties_ct'))
    if year is not None:
        year.update({'vast_eur':x['vast_eur']})
        if pid not in GAS:year.update({'groen_wkk_ct':D(0),'groen_wkk_behandeling':'INBEGREPEN'})
    return {'tariefmaand':x['tariefmaand'],'maandindicatie':m,'jaarscenario_concept':year,'vnr_referentieindicatie':ref,'vrijgave':False,'bronstatus':x['status']}
