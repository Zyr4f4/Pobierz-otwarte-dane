# -*- coding: utf-8 -*-
"""
Moduł pobierania granic właściwości terytorialnej jednostek Krajowej Administracji Skarbowej (KAS):
- Izby administracji skarbowej (U05)
- Urzędy celno-skarbowe (U04)
- Wyspecjalizowane urzędy skarbowe (U03)
- Urzędy skarbowe (U02)
z usługi WFS Państwowego Rejestru Granic (PRG).
"""

from src.granice.base_prg import BasePRGTool


class JednostkiKASImpl(BasePRGTool):
    TOOL_LABEL = "Jednostki Krajowej Administracji Skarbowej"
    TOOL_DESCRIPTION = "Pobiera granice właściwości terytorialnej izb administracji skarbowej, urzędów celno-skarbowych oraz urzędów skarbowych z usługi WFS Państwowego Rejestru Granic (PRG)."

    LAYERS_CONFIG = [
        {
            "id": "U05",
            "title": "Izby administracji skarbowej",
            "typename": "ms:U05_Izba_administracji_skarbowej",
            "code": "U05",
            "fc_name": "Izby_administracji_skarbowej",
            "geom_type": "POLYGON"
        },
        {
            "id": "U04",
            "title": "Urzędy celno-skarbowe",
            "typename": "ms:U04_Urzad_celno-skarbowy",
            "code": "U04",
            "fc_name": "Urzedy_celno_skarbowe",
            "geom_type": "POLYGON"
        },
        {
            "id": "U03",
            "title": "Wyspecjalizowane urzędy skarbowe",
            "typename": "ms:U03_Wyspecjalizowany_urzad_skarbowy",
            "code": "U03",
            "fc_name": "Wyspecjalizowane_urzedy_skarbowe",
            "geom_type": "POLYGON"
        },
        {
            "id": "U02",
            "title": "Urzędy skarbowe",
            "typename": "ms:U02_Urzad_skarbowy",
            "code": "U02",
            "fc_name": "Urzedy_skarbowe",
            "geom_type": "POLYGON"
        }
    ]

    def _check_large_volume_warning(self, parameters):
        method = parameters[0].valueAsText or "Cały kraj"
        if method == "Cały kraj":
            sel = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
            if sel and "Urzędy skarbowe" in sel:
                parameters[0].setWarningMessage(
                    "Pobieranie wszystkich urzędów skarbowych w Polsce obejmuje ~380 jednostek. "
                    "Zalecane jest zawężenie obszaru za pomocą słownika TERYT."
                )
