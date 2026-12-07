# -*- coding: utf-8 -*-
"""
Moduł pobierania granic właściwości terytorialnej jednostek Lasów Państwowych:
- Regionalne dyrekcje Lasów Państwowych (U07)
- Nadleśnictwa (U06)
z usługi WFS Państwowego Rejestru Granic (PRG).
"""

from src.granice.base_prg import BasePRGTool


class JednostkiLasowImpl(BasePRGTool):
    TOOL_LABEL = "Jednostki Lasów Państwowych"
    TOOL_DESCRIPTION = "Pobiera granice właściwości terytorialnej regionalnych dyrekcji Lasów Państwowych oraz nadleśnictw z usługi WFS Państwowego Rejestru Granic (PRG)."

    LAYERS_CONFIG = [
        {
            "id": "U07",
            "title": "Regionalne dyrekcje Lasów Państwowych",
            "typename": "ms:U07_Regionalna_dyrekcja_lasow_panstwowych",
            "code": "U07",
            "fc_name": "Regionalne_dyrekcje_lasow_panstwowych",
            "geom_type": "POLYGON"
        },
        {
            "id": "U06",
            "title": "Nadleśnictwa",
            "typename": "ms:U06_Nadlesnictwo",
            "code": "U06",
            "fc_name": "Nadlesnictwa",
            "geom_type": "POLYGON"
        }
    ]

    def _check_large_volume_warning(self, parameters):
        method = parameters[0].valueAsText or "Cały kraj"
        if method == "Cały kraj":
            sel = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
            if sel and "Nadleśnictwa" in sel:
                parameters[0].setWarningMessage(
                    "Pobieranie wszystkich nadleśnictw w Polsce obejmuje ~430 jednostek o bardzo szczegółowych granicach. "
                    "Zalecane jest zawężenie obszaru za pomocą słownika TERYT."
                )
