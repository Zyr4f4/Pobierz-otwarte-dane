# -*- coding: utf-8 -*-
"""
Moduł narzędzia do pobierania danych z Państwowego Rejestru Nazw Geograficznych (PRNG) WFS:
https://mapy.geoportal.gov.pl/wss/service/PZGiK/PRNG/WFS/GeographicalNames

Udostępnia 5 warstw punktowych:
- M1_UrzedoweNazwyMiejscowosci (Urzędowe nazwy miejscowości)
- M2_PozostaleNazwyMiejscowosci (Pozostałe nazwy miejscowości)
- O1_UrzedoweNazwyObiektowFizjograficznych (Urzędowe nazwy obiektów fizjograficznych)
- O2_ZestandaryzowaneNazwyObiektowFizjograficznych (Zestandaryzowane nazwy obiektów fizjograficznych)
- O3_PozostaleNazwyObiektowFizjograficznych (Pozostałe nazwy obiektów fizjograficznych)

Obsługuje pobieranie dla:
- Kaskadowego wyboru ze słownika TERYT (Województwo -> Powiat) z obrysem z ULDK,
- Całego kraju (stronicowanie po 2000 obiektów, wielowątkowe pobieranie warstw),
- Wskazanego obszaru na mapie (ołówek / warstwa poligonowa).
Obiekty są każdorazowo filtrowane dokładnie do granic wskazanego obszaru.
"""

import os
import re

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.utils import HttpClient, ToolCancelled, add_fields_bulk, load_teryt_db, check_for_updates
from src.granice.base_prg import BasePRGTool, _clean_code


class PobierzPRNGImpl(BasePRGTool):
    """Implementacja narzędzia pobierania danych z PRNG WFS do geobazy."""

    WFS_URL = "https://mapy.geoportal.gov.pl/wss/service/PZGiK/PRNG/WFS/GeographicalNames"
    BATCH_SIZE = 2000

    TOOL_LABEL = "Państwowy Rejestr Nazw Geograficznych (PRNG)"
    TOOL_DESCRIPTION = "Pobiera nazwy miejscowości oraz obiektów fizjograficznych z usługi WFS Państwowego Rejestru Nazw Geograficznych (PRNG) GUGiK do geobazy."
    SUPPORTS_TERYT_ATTR_FILTER = False

    LAYERS_CONFIG = [
        {
            "code": "M1",
            "typename": "ms:M1_UrzedoweNazwyMiejscowosci",
            "raw_name": "M1_UrzedoweNazwyMiejscowosci",
            "title": "Miejscowości - nazwy urzędowe",
            "fc_name": "PRNG_Miejscowosci_Urzedowe",
            "geom_type": "POINT"
        },
        {
            "code": "M2",
            "typename": "ms:M2_PozostaleNazwyMiejscowosci",
            "raw_name": "M2_PozostaleNazwyMiejscowosci",
            "title": "Miejscowości - pozostałe nazwy",
            "fc_name": "PRNG_Miejscowosci_Pozostale",
            "geom_type": "POINT"
        },
        {
            "code": "O1",
            "typename": "ms:O1_UrzedoweNazwyObiektowFizjograficznych",
            "raw_name": "O1_UrzedoweNazwyObiektowFizjograficznych",
            "title": "Obiekty fizjograficzne - nazwy urzędowe",
            "fc_name": "PRNG_Fizjografia_Urzedowe",
            "geom_type": "POINT"
        },
        {
            "code": "O2",
            "typename": "ms:O2_ZestandaryzowaneNazwyObiektowFizjograficznych",
            "raw_name": "O2_ZestandaryzowaneNazwyObiektowFizjograficznych",
            "title": "Obiekty fizjograficzne - nazwy zestandaryzowane",
            "fc_name": "PRNG_Fizjografia_Zestandaryzowane",
            "geom_type": "POINT"
        },
        {
            "code": "O3",
            "typename": "ms:O3_PozostaleNazwyObiektowFizjograficznych",
            "raw_name": "O3_PozostaleNazwyObiektowFizjograficznych",
            "title": "Obiekty fizjograficzne - pozostałe nazwy",
            "fc_name": "PRNG_Fizjografia_Pozostale",
            "geom_type": "POINT"
        }
    ]

    def getParameterInfo(self):
        if arcpy is None:
            return []

        # 0. Metoda określenia obszaru - Domyślnie TERYT
        param_method = arcpy.Parameter(
            displayName="Zasięg danych / Metoda określenia obszaru",
            name="area_method",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_method.filter.list = [
            "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)",
            "Cały kraj",
            "Wskaż obszar na mapie lub wybierz warstwę"
        ]
        param_method.value = "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)"

        # 1. Wskaż obszar (ołówek) lub warstwa
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Optional",
            direction="Input"
        )
        try:
            param_geom.filter.list = ["Polygon"]
        except Exception:
            pass
        param_geom.enabled = False

        # Inicjalizacja listy województw ze słownika TERYT
        db = load_teryt_db()
        woj_list = []
        if db and isinstance(db, dict) and "wojewodztwa" in db:
            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])

        # 2. Województwo (TERYT) - aktywne domyślnie
        param_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_woj.filter.list = woj_list if woj_list else ["(Ładowanie słownika...)"]
        param_woj.enabled = True

        # 3. Powiat (TERYT) - aktywny domyślnie
        param_pow = arcpy.Parameter(
            displayName="Powiat (opcjonalnie - puste oznacza całe województwo)",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_pow.filter.list = []
        param_pow.enabled = True

        # 4. Wybór warstw
        param_layers = arcpy.Parameter(
            displayName="Warstwy do pobrania",
            name="wybrane_warstwy",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            multiValue=True
        )
        all_titles = [cfg["title"] for cfg in self.LAYERS_CONFIG]
        param_layers.filter.list = all_titles
        param_layers.value = all_titles

        # 5. Geobaza docelowa - Domyślnie geobaza projektu
        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa (domyślnie: geobaza projektu)",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input"
        )
        param_out_ws.filter.list = ["Local Database"]
        def_gdb = self._default_gdb()
        if def_gdb:
            param_out_ws.value = def_gdb

        # 6. Nadpisywanie
        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejące warstwy w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = True

        # 7. Warstwy wynikowe (wyjście)
        param_out = arcpy.Parameter(
            displayName="Pobrane warstwy PRNG",
            name="out_layers",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output",
            multiValue=True
        )

        return [
            param_method,     # 0
            param_geom,       # 1
            param_woj,        # 2
            param_pow,        # 3
            param_layers,     # 4
            param_out_ws,     # 5
            param_overwrite,  # 6
            param_out         # 7
        ]

    def updateParameters(self, parameters):
        if arcpy is None or not parameters:
            return

        method = parameters[0].valueAsText or "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)"

        if method == "Cały kraj":
            parameters[1].enabled = False
            parameters[2].enabled = False
            parameters[3].enabled = False
        elif method == "Wskaż obszar na mapie lub wybierz warstwę":
            parameters[1].enabled = True
            parameters[2].enabled = False
            parameters[3].enabled = False
        else:  # Kaskadowy wybór z listy TERYT (Województwo -> Powiat)
            parameters[1].enabled = False
            parameters[2].enabled = True
            parameters[3].enabled = True

            db = load_teryt_db()
            if not db:
                return

            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])
            if parameters[2].filter.list != woj_list:
                parameters[2].filter.list = woj_list

            woj_id = _clean_code(parameters[2].valueAsText)

            pow_list = []
            if woj_id and woj_id in db.get("powiaty", {}):
                pow_list = sorted([f"{v} ({k})" for k, v in db["powiaty"][woj_id].items()])

            if parameters[3].filter.list != pow_list:
                parameters[3].filter.list = pow_list
                if parameters[3].valueAsText and parameters[3].valueAsText not in pow_list:
                    parameters[3].value = None

        # Uzupełnienie geobazy projektu jeśli puste
        if not parameters[5].valueAsText:
            def_gdb = self._default_gdb()
            if def_gdb:
                parameters[5].value = def_gdb

    def updateMessages(self, parameters):
        if arcpy is None or not parameters:
            return

        method = parameters[0].valueAsText or "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)"

        if method == "Wskaż obszar na mapie lub wybierz warstwę":
            if not parameters[1].value:
                parameters[1].setErrorMessage("Wskaż obszar poligonowy rysując go na mapie lub wybierz istniejącą warstwę.")
        elif "Kaskadowy wybór z listy TERYT" in method:
            if not load_teryt_db():
                parameters[2].setErrorMessage("Błąd: Plik 'slownik_teryt.json' nie został odnaleziony!")
            elif not parameters[2].value or (parameters[2].valueAsText or "").startswith("("):
                parameters[2].setErrorMessage("Wybierz co najmniej województwo ze słownika TERYT.")

        val = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
        if not val:
            parameters[4].setErrorMessage("Wybierz co najmniej jedną warstwę do pobrania.")

        if method == "Cały kraj":
            parameters[0].setWarningMessage(
                "Wybrano pobranie danych PRNG dla całego kraju (~256 000 obiektów punktowych). Pobieranie może potrwać kilka minut."
            )

    def _parse_geometry_wkt(self, elem):
        """
        Parsuje geometrię punktu GML usługi PRNG do ciągu WKT POINT (Easting Northing).
        W usłudze PRNG GML 3.1.1 współrzędne w gml:pos podawane są w układzie EPSG:2180
        w kolejności (Northing, Easting) = (Y, X). Standard WKT wymaga kolejności (X, Y).
        """
        point_el = elem.find(".//{*}Point")
        if point_el is not None:
            pos_el = point_el.find(".//{*}pos")
            if pos_el is None:
                pos_el = point_el.find(".//{*}posList")
            if pos_el is not None and pos_el.text:
                coords = pos_el.text.strip().split()
                if len(coords) >= 2:
                    try:
                        northing, easting = float(coords[0]), float(coords[1])
                        return f"POINT ({easting} {northing})"
                    except ValueError:
                        return None

            coords_el = point_el.find(".//{*}coordinates")
            if coords_el is not None and coords_el.text:
                parts = coords_el.text.strip().split(",")
                if len(parts) >= 2:
                    try:
                        return f"POINT ({float(parts[1])} {float(parts[0])})"
                    except ValueError:
                        return None

        return super(PobierzPRNGImpl, self)._parse_geometry_wkt(elem)

    def _extract_feature_attributes(self, feat_el, cfg):
        attrs = {}
        for child in feat_el:
            tag = child.tag.split("}")[-1]
            if tag in ("msGeometry", "boundedBy", "the_geom", "geometry"):
                continue
            clean_name = self._clean_field_name(tag)
            val = (child.text or "").strip()
            attrs[clean_name] = val[:500]
        return attrs

    def execute(self, parameters, messages):
        if arcpy is None:
            messages.addErrorMessage("Biblioteka ArcPy nie jest dostępna.")
            return

        check_for_updates(messages)

        sr_2180 = arcpy.SpatialReference(2180)

        # 1. Odczyt parametrów
        method = parameters[0].valueAsText or "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)"
        in_features = parameters[1].value
        raw_woj = parameters[2].valueAsText
        raw_pow = parameters[3].valueAsText
        sel_layer_titles = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
        out_ws = parameters[5].valueAsText
        overwrite = bool(parameters[6].value)

        # Domyślna geobaza projektu, jeśli nie wskazano
        if not out_ws:
            out_ws = self._default_gdb()

        if not out_ws or not arcpy.Exists(out_ws):
            messages.addErrorMessage("Nie określono poprawnej geobazy docelowej (.gdb). Wskaż geobazę w parametrach narzędzia.")
            return

        if sel_layer_titles is None:
            sel_layer_titles = []
        elif isinstance(sel_layer_titles, str):
            sel_layer_titles = [s.strip("'\" ") for s in sel_layer_titles.split(";")]

        target_configs = [cfg for cfg in self.LAYERS_CONFIG if cfg["title"] in sel_layer_titles]
        if not target_configs:
            messages.addErrorMessage("Nie wybrano żadnej prawidłowej warstwy z listy.")
            return

        woj_id = _clean_code(raw_woj)
        pow_id = _clean_code(raw_pow)

        # 2. Ustalenie obszaru i geometrii filtra
        errors = []
        target_geom = None
        target_teryt_code = None

        if "Kaskadowy wybór z listy TERYT" in method:
            target_teryt_code = pow_id or woj_id
            messages.addMessage(f"Obszar TERYT: Woj={woj_id}, Pow={pow_id} (Kod filtru: {target_teryt_code})")

        need_spatial_geom = (method != "Cały kraj")
        if need_spatial_geom:
            try:
                target_geom = self._resolve_target_geometry(method, in_features, woj_id, pow_id, sr_2180, errors)
            except ToolCancelled:
                messages.addWarningMessage("Przerwano przez użytkownika.")
                return
            if errors:
                for err in errors:
                    messages.addErrorMessage(err)
                return

        bbox_str = None
        if target_geom:
            ext = target_geom.extent
            # W usłudze WFS 1.1.0 PRNG dla EPSG:2180 kolejność osi to Northing (Y), Easting (X)
            bbox_str = f"{ext.YMin:.3f},{ext.XMin:.3f},{ext.YMax:.3f},{ext.XMax:.3f},urn:ogc:def:crs:EPSG::2180"

        messages.addMessage(f"Metoda określenia obszaru: {method}")
        messages.addMessage(f"Liczba warstw do pobrania: {len(target_configs)}")

        # 3. Pobieranie danych z serwera WFS (pojedyncza warstwa lub potok równoległy dla wielu warstw)
        num_layers = len(target_configs)
        created_fcs = []
        try:
            if num_layers == 1:
                out_fc = self._stream_layer_to_fc(
                    target_configs[0], bbox_str, target_teryt_code, target_geom, out_ws, overwrite, sr_2180, messages
                )
                if out_fc:
                    created_fcs.append(out_fc)
            else:
                created_fcs = self._stream_layers_parallel_to_fc(
                    target_configs, bbox_str, target_teryt_code, target_geom, out_ws, overwrite, sr_2180, messages
                )
        except ToolCancelled:
            messages.addWarningMessage("Operacja przerwana przez użytkownika.")
            return
        messages.addMessage("=" * 60)
        messages.addMessage(f"Zakończono pobieranie PRNG. Utworzono / zaktualizowano {len(created_fcs)} warstw w geobazie.")
        parameters[7].value = created_fcs
