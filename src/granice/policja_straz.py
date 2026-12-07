# -*- coding: utf-8 -*-
"""
Moduł pobierania granic właściwości terytorialnej jednostek Policji oraz Straży Granicznej:
- Komendy wojewódzkie Policji (K01)
- Komendy powiatowe i miejskie Policji (K02)
- Komenda Stołeczna Policji (K03)
- Komendy rejonowe Policji (Warszawa) (K04)
- Komisariaty Policji (K05)
- Oddziały Straży Granicznej (K08)
- Placówki Straży Granicznej (K09)
- Dywizjony Straży Granicznej (K10)
z usługi WFS Państwowego Rejestru Granic (PRG).
"""

from src.granice.base_prg import BasePRGTool


class JednostkiPolicjiIStrazyGranicznejImpl(BasePRGTool):
    TOOL_LABEL = "Jednostki Policji i Straży Granicznej"
    TOOL_DESCRIPTION = "Pobiera granice właściwości terytorialnej jednostek Policji (K01-K05) oraz Straży Granicznej (K08-K10) z usługi WFS Państwowego Rejestru Granic (PRG)."

    LAYERS_CONFIG = [
        {
            "id": "K01",
            "title": "Komendy wojewódzkie Policji",
            "typename": "ms:K01_Komenda_wojewodzka_policji",
            "code": "K01",
            "fc_name": "Komendy_wojewodzkie_policji",
            "geom_type": "POLYGON"
        },
        {
            "id": "K02",
            "title": "Komendy powiatowe i miejskie Policji",
            "typename": "ms:K02_Komenda_powiatowa_policji",
            "code": "K02",
            "fc_name": "Komendy_powiatowe_policji",
            "geom_type": "POLYGON"
        },
        {
            "id": "K03",
            "title": "Komenda Stołeczna Policji",
            "typename": "ms:K03_Komenda_stoleczna_policji",
            "code": "K03",
            "fc_name": "Komenda_stoleczna_policji",
            "geom_type": "POLYGON"
        },
        {
            "id": "K04",
            "title": "Komendy rejonowe Policji (Warszawa)",
            "typename": "ms:K04_Komenda_rejonowa_policji",
            "code": "K04",
            "fc_name": "Komendy_rejonowe_policji",
            "geom_type": "POLYGON"
        },
        {
            "id": "K05",
            "title": "Komisariaty Policji",
            "typename": "ms:K05_Komisariat_policji",
            "code": "K05",
            "fc_name": "Komisariaty_policji",
            "geom_type": "POLYGON"
        },
        {
            "id": "K08",
            "title": "Oddziały Straży Granicznej",
            "typename": "ms:K08_Oddzial_strazy_granicznej",
            "code": "K08",
            "fc_name": "Oddzialy_strazy_granicznej",
            "geom_type": "POLYGON"
        },
        {
            "id": "K09",
            "title": "Placówki Straży Granicznej",
            "typename": "ms:K09_Placowka_strazy_granicznej",
            "code": "K09",
            "fc_name": "Placowki_strazy_granicznej",
            "geom_type": "POLYGON"
        },
        {
            "id": "K10",
            "title": "Dywizjony Straży Granicznej",
            "typename": "ms:K10_Dywizjon_strazy_granicznej",
            "code": "K10",
            "fc_name": "Dywizjony_strazy_granicznej",
            "geom_type": "POLYGON"
        }
    ]

    def _check_large_volume_warning(self, parameters):
        method = parameters[0].valueAsText or "Cały kraj"
        if method == "Cały kraj":
            sel = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
            if sel and "Komisariaty Policji" in sel:
                parameters[0].setWarningMessage(
                    "Pobieranie wszystkich komisariatów Policji w Polsce obejmuje kilkaset szczegółowych jednostek. "
                    "Zalecane jest zawężenie obszaru za pomocą słownika TERYT."
                )
