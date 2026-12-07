# -*- coding: utf-8 -*-
"""
Moduł pobierania obszarów morskich, pasa wybrzeża oraz portów morskich:
- W01: Linia podstawowa morza terytorialnego (linia)
- W02: Morze terytorialne RP (poligon)
- W03: Morskie wody wewnętrzne (poligon)
- W04: Wyłączna strefa ekonomiczna (poligon)
- W05: Strefa przyległa (poligon)
- W06: Morskie linie brzegowe (linia)
- W07: Pas nadbrzeżny (linia)
- W08: Pas ochronny (linia)
- W09: Pas techniczny (linia)
- W10: Redy (poligon)
- W11: Porty morskie (poligon)
- W12: Przystanie morskie (poligon)
z usługi WFS Państwowego Rejestru Granic (PRG).
"""

from src.granice.base_prg import BasePRGTool


class ObszaryMorskieIPasWybrzezaImpl(BasePRGTool):
    TOOL_LABEL = "Obszary morskie i pas wybrzeża"
    TOOL_DESCRIPTION = "Pobiera granice obszarów morskich RP (morze terytorialne, wody wewnętrzne, strefa ekonomiczna), pas techniczny, ochronny i nadbrzeżny oraz porty, przystanie i redy z usługi WFS Państwowego Rejestru Granic (PRG)."

    LAYERS_CONFIG = [
        {
            "id": "W01",
            "title": "Linia podstawowa morza terytorialnego",
            "typename": "ms:W01_Linia_podstawowa_morza_terytorialnego",
            "code": "W01",
            "fc_name": "Linia_podstawowa_morza_terytorialnego",
            "geom_type": "POLYLINE"
        },
        {
            "id": "W02",
            "title": "Morze terytorialne RP",
            "typename": "ms:W02_Morze_terytorialne_RP",
            "code": "W02",
            "fc_name": "Morze_terytorialne_RP",
            "geom_type": "POLYGON"
        },
        {
            "id": "W03",
            "title": "Morskie wody wewnętrzne",
            "typename": "ms:W03_Morskie_wody_wewnetrzne",
            "code": "W03",
            "fc_name": "Morskie_wody_wewnetrzne",
            "geom_type": "POLYGON"
        },
        {
            "id": "W04",
            "title": "Wyłączna strefa ekonomiczna",
            "typename": "ms:W04_Wylaczna_strefa_ekonomiczna",
            "code": "W04",
            "fc_name": "Wylaczna_strefa_ekonomiczna",
            "geom_type": "POLYGON"
        },
        {
            "id": "W05",
            "title": "Strefa przyległa",
            "typename": "ms:W05_Strefa_przylegla",
            "code": "W05",
            "fc_name": "Strefa_przylegla",
            "geom_type": "POLYGON"
        },
        {
            "id": "W06",
            "title": "Morskie linie brzegowe",
            "typename": "ms:W06_Morskie_linie_brzegowe",
            "code": "W06",
            "fc_name": "Morskie_linie_brzegowe",
            "geom_type": "POLYLINE"
        },
        {
            "id": "W07",
            "title": "Pas nadbrzeżny",
            "typename": "ms:W07_Pas_nadbrzezny",
            "code": "W07",
            "fc_name": "Pas_nadbrzezny",
            "geom_type": "POLYLINE"
        },
        {
            "id": "W08",
            "title": "Pas ochronny",
            "typename": "ms:W08_Pas_ochronny",
            "code": "W08",
            "fc_name": "Pas_ochronny",
            "geom_type": "POLYLINE"
        },
        {
            "id": "W09",
            "title": "Pas techniczny",
            "typename": "ms:W09_Pas_techniczny",
            "code": "W09",
            "fc_name": "Pas_techniczny",
            "geom_type": "POLYLINE"
        },
        {
            "id": "W10",
            "title": "Redy",
            "typename": "ms:W10_Reda",
            "code": "W10",
            "fc_name": "Redy_morskie",
            "geom_type": "POLYGON"
        },
        {
            "id": "W11",
            "title": "Porty morskie",
            "typename": "ms:W11_Port_morski",
            "code": "W11",
            "fc_name": "Porty_morskie",
            "geom_type": "POLYGON"
        },
        {
            "id": "W12",
            "title": "Przystanie morskie",
            "typename": "ms:W12_Przystan_morska",
            "code": "W12",
            "fc_name": "Przystanie_morskie",
            "geom_type": "POLYGON"
        }
    ]
