# -*- coding: utf-8 -*-
"""
Moduł pobierania rejonów statystycznych i obwodów spisowych Głównego Urzędu Statystycznego (GUS):
- Rejony statystyczne (R01)
- Obwody spisowe (R02)
z usługi WFS Państwowego Rejestru Granic (PRG).

Obsługuje błyskawiczne filtrowanie atrybutowe w serwerze WFS na podstawie kodów TERYT
(Województwo -> Powiat -> Gmina) bez konieczności pobierania i analizowania geometrii całego kraju.
Automatycznie dołącza nazwy jednostek słownikowych (Województwo, Powiat, Gmina) ze słownika TERYT.
"""

import threading
from src.granice.base_prg import BasePRGTool
from src.utils import load_teryt_db


class RejonyStatystyczneIObwodyGUSImpl(BasePRGTool):
    TOOL_LABEL = "Rejony statystyczne i obwody spisowe GUS"
    TOOL_DESCRIPTION = "Pobiera granice rejonów statystycznych oraz obwodów spisowych Głównego Urzędu Statystycznego (GUS) z usługi WFS Państwowego Rejestru Granic (PRG)."

    SUPPORTS_TERYT_ATTR_FILTER = True

    LAYERS_CONFIG = [
        {
            "id": "R01",
            "title": "Rejony statystyczne",
            "typename": "ms:R01_Granice_rejonow_statystycznych",
            "code": "R01",
            "fc_name": "Rejony_statystyczne_GUS",
            "geom_type": "POLYGON"
        },
        {
            "id": "R02",
            "title": "Obwody spisowe",
            "typename": "ms:R02_Granice_obwodow_spisowych",
            "code": "R02",
            "fc_name": "Obwody_spisowe_GUS",
            "geom_type": "POLYGON"
        }
    ]

    def __init__(self):
        super(RejonyStatystyczneIObwodyGUSImpl, self).__init__()
        self._lookup_lock = threading.Lock()
        self._woj_lookup = None
        self._pow_lookup = None
        self._gmi_lookup = None

    def _init_teryt_lookups(self):
        with self._lookup_lock:
            if self._woj_lookup is not None:
                return
            db = load_teryt_db()
            woj_l = {}
            pow_l = {}
            gmi_l = {}
            if db:
                for w_code, w_name in db.get("wojewodztwa", {}).items():
                    woj_l[str(w_code).strip()] = w_name

                for w_code, pows in db.get("powiaty", {}).items():
                    for p_code, p_name in pows.items():
                        pow_l[str(p_code).strip()] = p_name

                for p_code, gmis in db.get("gminy", {}).items():
                    for g_code, g_name in gmis.items():
                        clean_g = str(g_code).strip()
                        gmi_l[clean_g] = g_name
                        if "_" in clean_g:
                            parts = clean_g.split("_")
                            base_g = parts[0]
                            g_type = parts[1]
                            gmi_l[base_g + g_type] = g_name
                            if base_g not in gmi_l:
                                gmi_l[base_g] = g_name

            self._pow_lookup = pow_l
            self._gmi_lookup = gmi_l
            self._woj_lookup = woj_l

    def _extract_feature_attributes(self, feat_el, cfg):
        attrs = super(RejonyStatystyczneIObwodyGUSImpl, self)._extract_feature_attributes(feat_el, cfg)

        if self._woj_lookup is None:
            self._init_teryt_lookups()

        ww = attrs.get("WW", "").strip()
        pp = attrs.get("PP", "").strip()
        gg = attrs.get("GG", "").strip()
        teryt = attrs.get("TERYT", "").strip()
        full_pow = (ww + pp) if ww and pp else ""

        woj_val = self._woj_lookup.get(ww)
        if woj_val:
            attrs["WOJEWODZTWO"] = woj_val
        pow_val = self._pow_lookup.get(full_pow)
        if pow_val:
            attrs["POWIAT"] = pow_val

        g_name = self._gmi_lookup.get(teryt)
        if not g_name and full_pow and gg:
            g_name = self._gmi_lookup.get(full_pow + gg)
        if g_name:
            attrs["GMINA"] = g_name

        return attrs

    def _check_large_volume_warning(self, parameters):
        method = parameters[0].valueAsText or "Cały kraj"
        if method == "Cały kraj":
            sel = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
            if sel:
                if "Obwody spisowe" in sel:
                    parameters[0].setWarningMessage(
                        "Pobieranie obwodów spisowych dla całego kraju obejmuje ponad 180 000 poligonów i może zająć bardzo dużo czasu. "
                        "Zalecane jest zawężenie obszaru do województwa lub powiatu za pomocą słownika TERYT."
                    )
                elif "Rejony statystyczne" in sel:
                    parameters[0].setWarningMessage(
                        "Pobieranie rejonów statystycznych dla całego kraju obejmuje ponad 34 000 poligonów. "
                        "Zalecane jest zawężenie obszaru do województwa lub powiatu za pomocą słownika TERYT."
                    )
