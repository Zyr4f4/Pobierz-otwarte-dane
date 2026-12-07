# -*- coding: utf-8 -*-
"""
Moduł pobierania granic właściwości terytorialnej archiwów państwowych:
- Archiwa państwowe (U01)
z usługi WFS Państwowego Rejestru Granic (PRG).
"""

from src.granice.base_prg import BasePRGTool


class JednostkiArchiwowImpl(BasePRGTool):
    TOOL_LABEL = "Jednostki archiwów państwowych"
    TOOL_DESCRIPTION = "Pobiera granice właściwości terytorialnej archiwów państwowych z usługi WFS Państwowego Rejestru Granic (PRG)."

    LAYERS_CONFIG = [
        {
            "id": "U01",
            "title": "Archiwa państwowe",
            "typename": "ms:U01_Archiwum_panstwowe",
            "code": "U01",
            "fc_name": "Archiwa_panstwowe",
            "geom_type": "POLYGON"
        }
    ]
