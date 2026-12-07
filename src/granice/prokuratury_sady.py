# -*- coding: utf-8 -*-
"""
Moduł pobierania granic właściwości terytorialnej jednostek prokuratur oraz sądów:
- Prokuratury regionalne (P01)
- Prokuratury okręgowe (P02)
- Prokuratury rejonowe (P03)
- Sądy apelacyjne (S01)
- Sądy okręgowe (S02)
- Sądy rejonowe (S03)
- Wojewódzkie sądy administracyjne (S04)
z usługi WFS Państwowego Rejestru Granic (PRG).
"""

from src.granice.base_prg import BasePRGTool


class JednostkiProkuraturISadowImpl(BasePRGTool):
    TOOL_LABEL = "Jednostki prokuratur i sądów"
    TOOL_DESCRIPTION = "Pobiera granice właściwości terytorialnej jednostek prokuratur (P01-P03) oraz sądów powszechnych i administracyjnych (S01-S04) z usługi WFS Państwowego Rejestru Granic (PRG)."

    LAYERS_CONFIG = [
        {
            "id": "P01",
            "title": "Prokuratury regionalne",
            "typename": "ms:P01_Prokuratura_regionalna",
            "code": "P01",
            "fc_name": "Prokuratury_regionalne",
            "geom_type": "POLYGON"
        },
        {
            "id": "P02",
            "title": "Prokuratury okręgowe",
            "typename": "ms:P02_Prokuratura_okregowa",
            "code": "P02",
            "fc_name": "Prokuratury_okregowe",
            "geom_type": "POLYGON"
        },
        {
            "id": "P03",
            "title": "Prokuratury rejonowe",
            "typename": "ms:P03_Prokuratura_rejonowa",
            "code": "P03",
            "fc_name": "Prokuratury_rejonowe",
            "geom_type": "POLYGON"
        },
        {
            "id": "S01",
            "title": "Sądy apelacyjne",
            "typename": "ms:S01_Sad_apelacyjny",
            "code": "S01",
            "fc_name": "Sady_apelacyjne",
            "geom_type": "POLYGON"
        },
        {
            "id": "S02",
            "title": "Sądy okręgowe",
            "typename": "ms:S02_Sad_okregowy",
            "code": "S02",
            "fc_name": "Sady_okregowe",
            "geom_type": "POLYGON"
        },
        {
            "id": "S03",
            "title": "Sądy rejonowe",
            "typename": "ms:S03_Sad_rejonowy",
            "code": "S03",
            "fc_name": "Sady_rejonowe",
            "geom_type": "POLYGON"
        },
        {
            "id": "S04",
            "title": "Wojewódzkie sądy administracyjne",
            "typename": "ms:S04_Wojewodzki_sad_administracyjny",
            "code": "S04",
            "fc_name": "Wojewodzkie_sady_administracyjne",
            "geom_type": "POLYGON"
        }
    ]
