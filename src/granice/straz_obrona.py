# -*- coding: utf-8 -*-
"""
Moduł pobierania granic właściwości terytorialnej jednostek Straży Pożarnej oraz Obrony Cywilnej:
- Komendy wojewódzkie Państwowej Straży Pożarnej (K06)
- Komendy powiatowe i miejskie Państwowej Straży Pożarnej (K07)
- Obszary działania szefa obrony cywilnej województwa (K11)
- Obszary działania szefa obrony cywilnej powiatu (K12)
- Obszary działania szefa obrony cywilnej gminy (K13)
z usługi WFS Państwowego Rejestru Granic (PRG).
"""

from src.granice.base_prg import BasePRGTool


class JednostkiStrazyIObronyCywilnejImpl(BasePRGTool):
    TOOL_LABEL = "Jednostki Straży Pożarnej i Obrony Cywilnej"
    TOOL_DESCRIPTION = "Pobiera granice właściwości terytorialnej jednostek Państwowej Straży Pożarnej (K06-K07) oraz Obrony Cywilnej (K11-K13) z usługi WFS Państwowego Rejestru Granic (PRG)."

    LAYERS_CONFIG = [
        {
            "id": "K06",
            "title": "Komendy wojewódzkie Państwowej Straży Pożarnej",
            "typename": "ms:K06_Komenda_wojewodzka_strazy_pozarnej",
            "code": "K06",
            "fc_name": "Komendy_wojewodzkie_PSP",
            "geom_type": "POLYGON"
        },
        {
            "id": "K07",
            "title": "Komendy powiatowe i miejskie Państwowej Straży Pożarnej",
            "typename": "ms:K07_Komenda_powiatowa_strazy_pozarnej",
            "code": "K07",
            "fc_name": "Komendy_powiatowe_PSP",
            "geom_type": "POLYGON"
        },
        {
            "id": "K11",
            "title": "Obszary działania szefa obrony cywilnej województwa",
            "typename": "ms:K11_Obszar_dzialania_szefa_obrony_cywilnej_wojewodztwa",
            "code": "K11",
            "fc_name": "Obrona_cywilna_wojewodztwo",
            "geom_type": "POLYGON"
        },
        {
            "id": "K12",
            "title": "Obszary działania szefa obrony cywilnej powiatu",
            "typename": "ms:K12_Obszar_dzialania_szefa_obrony_cywilnej_powiatu",
            "code": "K12",
            "fc_name": "Obrona_cywilna_powiat",
            "geom_type": "POLYGON"
        },
        {
            "id": "K13",
            "title": "Obszary działania szefa obrony cywilnej gminy",
            "typename": "ms:K13_Obszar_dzialania_szefa_obrony_cywilnej_gminy",
            "code": "K13",
            "fc_name": "Obrona_cywilna_gmina",
            "geom_type": "POLYGON"
        }
    ]

    def _check_large_volume_warning(self, parameters):
        method = parameters[0].valueAsText or "Cały kraj"
        if method == "Cały kraj":
            sel = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
            if sel and "Obszary działania szefa obrony cywilnej gminy" in sel:
                parameters[0].setWarningMessage(
                    "Pobieranie obszarów obrony cywilnej gminy dla całego kraju obejmuje 2477 jednostek. "
                    "Zalecane jest zawężenie obszaru za pomocą słownika TERYT."
                )
