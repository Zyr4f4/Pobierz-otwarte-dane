# -*- coding: utf-8 -*-
"""
Moduł pobierania granic właściwości terytorialnej jednostek gospodarki wodnej i żeglugi:
- Regionalne zarządy gospodarki wodnej PGW Wody Polskie (U09)
- Zarządy zlewni PGW Wody Polskie (U08)
- Urzędy morskie (U10)
- Urzędy żeglugi śródlądowej (U11)
z usługi WFS Państwowego Rejestru Granic (PRG).
"""

from src.granice.base_prg import BasePRGTool


class JednostkiWodIZeglugiImpl(BasePRGTool):
    TOOL_LABEL = "Jednostki gospodarki wodnej i żeglugi"
    TOOL_DESCRIPTION = "Pobiera granice właściwości terytorialnej regionalnych zarządów gospodarki wodnej i zarządów zlewni PGW Wody Polskie, urzędów morskich oraz urzędów żeglugi śródlądowej z usługi WFS Państwowego Rejestru Granic (PRG)."

    LAYERS_CONFIG = [
        {
            "id": "U09",
            "title": "Regionalne zarządy gospodarki wodnej (Wody Polskie)",
            "typename": "ms:U09_Regionalny_zarzad_gospodarki_wodnej_PGWWP",
            "code": "U09",
            "fc_name": "RZGW_Wody_Polskie",
            "geom_type": "POLYGON"
        },
        {
            "id": "U08",
            "title": "Zarządy zlewni (Wody Polskie)",
            "typename": "ms:U08_Zarzad_zlewni_PGWWP",
            "code": "U08",
            "fc_name": "Zarzady_zlewni_Wody_Polskie",
            "geom_type": "POLYGON"
        },
        {
            "id": "U10",
            "title": "Urzędy morskie",
            "typename": "ms:U10_Urzad_morski",
            "code": "U10",
            "fc_name": "Urzedy_morskie",
            "geom_type": "POLYGON"
        },
        {
            "id": "U11",
            "title": "Urzędy żeglugi śródlądowej",
            "typename": "ms:U11_Urzad_zeglugi_srodladowej",
            "code": "U11",
            "fc_name": "Urzedy_zeglugi_srodladowej",
            "geom_type": "POLYGON"
        }
    ]
