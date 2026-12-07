# -*- coding: utf-8 -*-
"""
Moduł narzędzia do pobierania danych o czasowym zakazie przebywania
(strefa buforowa przy granicy polsko-białoruskiej) z usługi WFS
Komendy Głównej Straży Granicznej (KGSG):
https://mapy.geoportal.gov.pl/wss/ext/KGSG/CzasowyZakazPrzebywania?Request=GetCapabilities&service=WFS

Narzędzie umożliwia:
- Pobranie całego aktualnego obszaru strefy buforowej (wszystkie obiekty),
- Pobranie poligonów przecinających obszar wrysowany na mapie (ołówek) lub warstwę,
- Kaskadowy wybór jednostki ze słownika TERYT (Województwo -> Powiat) z obrysem z ULDK,
- Opcjonalne precyzyjne docięcie geometrii do granic wskazanego obszaru (narzędziem Clip/Intersection),
- Bezpieczny zapis do geobazy (TruncateTable przy nadpisywaniu, zachowanie stylizacji w projekcie),
- Automatyczne dodanie pobranej warstwy do aktywnego widoku mapy w ArcGIS Pro.
"""

import datetime
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.utils import HttpClient, ToolCancelled, add_fields_bulk, load_teryt_db, check_for_updates, union_geometries
from src.core.gdb import add_layer_to_map, default_gdb, truncate_existing_fc
from src.core.teryt_ui import extract_teryt_code as _clean_code


class PobierzCzasowyZakazPrzebywaniaImpl(object):
    """
    Implementacja narzędzia pobierania danych o czasowym zakazie przebywania
    (strefie buforowej przy granicy RP) z usługi WFS KGSG do geobazy.
    """

    WFS_URL = "https://mapy.geoportal.gov.pl/wss/ext/KGSG/CzasowyZakazPrzebywania"
    TYPENAME = "ms:Strefa_buforowa_przy_granicy_polsko-bialoruskiej"
    DEFAULT_FC_NAME = "Czasowy_zakaz_przebywania"
    LAYER_DISPLAY_NAME = "Czasowy zakaz przebywania (strefa buforowa KGSG)"
    DATA_SOURCE_NAME = "Komenda Główna Straży Granicznej (KGSG) WFS"

    METHOD_ALL = "Wszystkie obiekty (cała strefa buforowa)"
    METHOD_GEOM = "Wskaż obszar na mapie (ołówek) lub wybierz warstwę"
    METHOD_TERYT = "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)"

    # Konfiguracja pól tabeli atrybutów:
    # (nazwa_pola, typ_arcpy, alias, dlugosc_tekstu, tag_xml, czy_numeryczne)
    FIELDS_CONFIG = [
        ("STREFA", "TEXT", "Numer / Oznaczenie strefy", 50, "Strefa", False),
        ("AREA_GEO", "DOUBLE", "Powierzchnia GEO [m²]", None, "AREA_GEO", True),
        ("PERIM_GEO", "DOUBLE", "Obwód GEO [m]", None, "PERIM_GEO", True),
        ("SHAPE_LENG", "DOUBLE", "Obwód źródłowy [m]", None, "Shape_Leng", True),
        ("SHAPE_LE_1", "DOUBLE", "Długość obwodu [m]", None, "Shape_Le_1", True),
        ("SHAPE_AREA_WFS", "DOUBLE", "Powierzchnia źródłowa [m²]", None, "Shape_Area", True),
        ("POW_HA", "DOUBLE", "Powierzchnia obliczona [ha]", None, None, True),
        ("OBWOD_KM", "DOUBLE", "Obwód obliczony [km]", None, None, True),
        ("DATA_POBRANIA", "TEXT", "Data pobrania danych", 30, None, False),
        ("ZRODLO", "TEXT", "Źródło danych", 100, None, False),
    ]

    # ------------------------------------------------------------------
    # Pomocnicze: Domyślna geobaza projektu
    # ------------------------------------------------------------------
    @staticmethod
    def _default_gdb():
        return default_gdb()

    # ------------------------------------------------------------------
    # Parametry narzędzia (ArcGIS Pro GP Interface)
    # ------------------------------------------------------------------
    def getParameterInfo(self):
        if arcpy is None:
            return []

        # 0. Zasięg danych / Metoda określenia obszaru
        param_method = arcpy.Parameter(
            displayName="Zasięg danych / Metoda określenia obszaru",
            name="area_method",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_method.filter.list = [
            self.METHOD_ALL,
            self.METHOD_GEOM,
            self.METHOD_TERYT
        ]
        param_method.value = self.METHOD_ALL

        # 1. Wskaż obszar (ołówek) lub wybierz warstwę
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

        # Inicjalizacja słownika TERYT
        db = load_teryt_db()
        woj_list = []
        if db and isinstance(db, dict) and "wojewodztwa" in db:
            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])

        # 2. Województwo (TERYT)
        param_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_woj.filter.list = woj_list if woj_list else ["(Ładowanie słownika...)"]
        # Podpowiadamy województwo podlaskie (kod 20), w którym leży główny obszar zakazu
        for w in woj_list:
            if "(20)" in w or "podlaskie" in w.lower():
                param_woj.value = w
                break
        param_woj.enabled = False

        # 3. Powiat (TERYT)
        param_pow = arcpy.Parameter(
            displayName="Powiat (opcjonalnie - puste oznacza całe województwo)",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_pow.filter.list = []
        param_pow.enabled = False

        # 4. Docinanie geometrii do granic obszaru
        param_clip = arcpy.Parameter(
            displayName="Docinaj geometrie obiektów do granic wybranego obszaru",
            name="clip_geoms",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_clip.value = False
        param_clip.enabled = False

        # 5. Geobaza docelowa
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

        # 6. Nadpisz istniejącą warstwę
        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejącą warstwę w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = True

        # 7. Wynik (warstwa wyjściowa)
        param_out_layer = arcpy.Parameter(
            displayName="Pobrana warstwa strefy buforowej",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output"
        )

        return [
            param_method,     # 0
            param_geom,       # 1
            param_woj,        # 2
            param_pow,        # 3
            param_clip,       # 4
            param_out_ws,     # 5
            param_overwrite,  # 6
            param_out_layer   # 7
        ]

    # ------------------------------------------------------------------
    # Dynamiczna walidacja i aktualizacja parametrów
    # ------------------------------------------------------------------
    def updateParameters(self, p):
        if arcpy is None or not p:
            return

        method = p[0].valueAsText or self.METHOD_ALL

        if method == self.METHOD_ALL:
            p[1].enabled = False
            p[2].enabled = False
            p[3].enabled = False
            p[4].enabled = False
        elif method == self.METHOD_GEOM:
            p[1].enabled = True
            p[2].enabled = False
            p[3].enabled = False
            p[4].enabled = True
        elif method == self.METHOD_TERYT:
            p[1].enabled = False
            p[2].enabled = True
            p[3].enabled = True
            p[4].enabled = True

            db = load_teryt_db()
            if db and isinstance(db, dict):
                woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])
                if p[2].filter.list != woj_list:
                    p[2].filter.list = woj_list

                raw_woj = p[2].valueAsText
                woj_code = _clean_code(raw_woj)
                if woj_code:
                    pow_dict = db.get("powiaty", {}).get(woj_code, {})
                    pow_list = sorted([f"{v} ({k})" for k, v in pow_dict.items()])
                    if p[3].filter.list != pow_list:
                        p[3].filter.list = pow_list
                        if p[3].valueAsText and p[3].valueAsText not in pow_list:
                            p[3].value = None
                else:
                    p[3].filter.list = []
                    p[3].value = None

        # Uzupełnienie geobazy projektu
        if len(p) > 5 and not p[5].valueAsText:
            def_gdb = self._default_gdb()
            if def_gdb:
                p[5].value = def_gdb

    def updateMessages(self, p):
        if arcpy is None or not p:
            return

        method = p[0].valueAsText or self.METHOD_ALL
        if method == self.METHOD_GEOM:
            if not p[1].value and not p[1].valueAsText:
                p[1].setWarningMessage("Wskaż obszar (narysuj poligon ołówkiem) lub wybierz istniejącą warstwę poligonową.")
            else:
                p[1].clearMessage()
        elif method == self.METHOD_TERYT:
            if not p[2].valueAsText:
                p[2].setWarningMessage("Wybierz województwo ze słownika TERYT.")
            else:
                p[2].clearMessage()

    # ------------------------------------------------------------------
    # Pomocnicze: Parsowanie geometrii i atrybutów
    # ------------------------------------------------------------------
    @staticmethod
    def _pts_from_poslist(text):
        """
        GML posList w urn:ogc:def:crs:EPSG::2180 ma kolejność Northing Easting (Y X).
        Zwraca listę punktów sformatowaną pod WKT jako 'Easting Northing' (X Y).
        """
        coords = text.strip().split()
        pts = []
        for i in range(0, len(coords) - 1, 2):
            try:
                northing = float(coords[i])
                easting = float(coords[i + 1])
                pts.append(f"{easting} {northing}")
            except (ValueError, IndexError):
                continue
        return pts

    @staticmethod
    def _pts_from_coordinates(text):
        """Parsuje znacznik gml:coordinates (rozdzielany przecinkami i spacjami)."""
        pts = []
        for pair in text.strip().split():
            parts = pair.split(",")
            if len(parts) >= 2:
                try:
                    northing = float(parts[0])
                    easting = float(parts[1])
                    pts.append(f"{easting} {northing}")
                except ValueError:
                    continue
        return pts

    def _parse_geometry_wkt(self, elem):
        """Parsuje geometrię GML (Polygon / MultiSurface / MultiPolygon) do formatu WKT."""
        polygons = []
        for poly_el in elem.findall(".//{*}Polygon"):
            rings = []
            ext_elems = poly_el.findall(".//{*}exterior") + poly_el.findall(".//{*}outerBoundaryIs")
            for ext_el in ext_elems:
                pl = ext_el.find(".//{*}posList")
                if pl is not None and pl.text:
                    pts = self._pts_from_poslist(pl.text)
                else:
                    coords_el = ext_el.find(".//{*}coordinates")
                    pts = self._pts_from_coordinates(coords_el.text) if coords_el is not None and coords_el.text else []
                if pts:
                    rings.append(f"({', '.join(pts)})")

            int_elems = poly_el.findall(".//{*}interior") + poly_el.findall(".//{*}innerBoundaryIs")
            for int_el in int_elems:
                pl = int_el.find(".//{*}posList")
                if pl is not None and pl.text:
                    pts = self._pts_from_poslist(pl.text)
                else:
                    coords_el = int_el.find(".//{*}coordinates")
                    pts = self._pts_from_coordinates(coords_el.text) if coords_el is not None and coords_el.text else []
                if pts:
                    rings.append(f"({', '.join(pts)})")

            if rings:
                polygons.append(f"({', '.join(rings)})")

        if len(polygons) == 1:
            return f"POLYGON {polygons[0]}"
        elif len(polygons) > 1:
            return f"MULTIPOLYGON ({', '.join(polygons)})"
        return None

    @staticmethod
    def _parse_float(val):
        """Bezpiecznie parsuje liczbę zmiennoprzecinkową (w tym zapis wykładniczy np. 3.25e+03)."""
        if val is None:
            return None
        s = str(val).strip().replace(",", ".")
        if not s:
            return None
        try:
            return float(s)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _envelope_intersects(feat, bbox):
        """Szybka weryfikacja obwiedni obiektu (gml:boundedBy) z BBOX obszaru zapytania."""
        if not bbox:
            return True
        env = feat.find("{*}boundedBy/{*}Envelope")
        if env is None:
            return True
        try:
            lo = env.find("{*}lowerCorner").text.split()
            up = env.find("{*}upperCorner").text.split()
            # W urn:ogc:def:crs:EPSG::2180 kolejność to Northing, Easting
            n1, e1 = float(lo[0]), float(lo[1])
            n2, e2 = float(up[0]), float(up[1])
        except Exception:
            return True
        xmin, ymin, xmax, ymax = bbox
        return not (e2 < xmin or e1 > xmax or n2 < ymin or n1 > ymax)

    # ------------------------------------------------------------------
    # Pobieranie obrysu obszaru (Warstwa / ULDK TERYT)
    # ------------------------------------------------------------------
    def _resolve_target_geometry(self, method, in_features, woj_id, pow_id, sr_2180, errors):
        """Zwraca zunifikowaną geometrię poligonową maski obszaru w układzie EPSG:2180."""
        if method == self.METHOD_ALL:
            return None

        if method == self.METHOD_GEOM:
            if not in_features:
                errors.append("Nie wskazano geometrii ani warstwy wejściowej.")
                return None
            geoms = []
            try:
                with arcpy.da.SearchCursor(in_features, ["SHAPE@"]) as cur:
                    for row in cur:
                        g = row[0]
                        if not g or g.area <= 0:
                            continue
                        sr_g = getattr(g, "spatialReference", None)
                        if sr_g and getattr(sr_g, "name", "Unknown") != "Unknown" and getattr(sr_g, "factoryCode", 0) != 2180:
                            g = g.projectAs(sr_2180)
                        geoms.append(g)
            except Exception as e:
                errors.append(f"Błąd odczytu warstwy wejściowej: {e}")
                return None

            if not geoms:
                errors.append("Wskazany obszar nie zawiera prawidłowej geometrii poligonowej.")
                return None

            return union_geometries(geoms)

        # Obsługa słownika TERYT przez ULDK
        target_id = pow_id or woj_id
        if not target_id:
            errors.append("Nie wybrano żadnej jednostki ze słownika TERYT.")
            return None

        target_type = "County" if pow_id else "Voivodeship"
        url = f"https://uldk.gugik.gov.pl/?request=Get{target_type}ById&id={urllib.parse.quote(str(target_id))}&result=geom_wkt"

        try:
            resp = HttpClient.fetch_text(url, timeout=30)
            lines = [ln.strip() for ln in resp.split("\n") if ln.strip()]
            if lines and lines[0] == "0" and len(lines) >= 2:
                wkt = lines[1].split(";")[-1].strip()
                geom = arcpy.FromWKT(wkt, sr_2180)
                if geom and geom.area > 0:
                    return geom
        except ToolCancelled:
            raise
        except Exception as e:
            errors.append(f"Błąd pobierania obrysu jednostki TERYT {target_id} z ULDK: {e}")
            return None

        errors.append(f"Nie udało się uzyskać geometrii z ULDK dla jednostki TERYT {target_id}.")
        return None

    # ------------------------------------------------------------------
    # Zarządzanie klasą obiektów w geobazie (TruncateTable / Create)
    # ------------------------------------------------------------------
    def _create_or_prepare_fc(self, out_ws, fc_base_name, overwrite, sr_2180):
        """Tworzy lub czyści klasę obiektów w geobazie."""
        fc_safe_name = arcpy.ValidateTableName(fc_base_name, out_ws)
        out_fc = os.path.join(out_ws, fc_safe_name)

        required_fields = [f[0] for f in self.FIELDS_CONFIG]

        if arcpy.Exists(out_fc):
            if overwrite:
                truncated = False
                existing_fields = {f.name.upper() for f in arcpy.ListFields(out_fc)}
                if all(rf in existing_fields for rf in required_fields):
                    try:
                        arcpy.management.TruncateTable(out_fc)
                        truncated = True
                    except Exception:
                        truncated = False

                if not truncated:
                    try:
                        arcpy.management.Delete(out_fc)
                    except Exception:
                        pass
                    out_fc = self._create_new_fc(out_ws, fc_safe_name, sr_2180)
                arcpy.AddMessage(f"Nadpisano istniejącą klasę obiektów: {fc_safe_name}")
            else:
                existing_fields = {f.name.upper() for f in arcpy.ListFields(out_fc)}
                missing_specs = [
                    (fname, ftype, falias, flen)
                    for fname, ftype, falias, flen, _, _ in self.FIELDS_CONFIG
                    if fname.upper() not in existing_fields
                ]
                if missing_specs:
                    arcpy.AddWarning(
                        f"Klasa obiektów '{fc_safe_name}' nie posiada wszystkich wymaganych pól – uzupełniam brakujące kolumny."
                    )
                    add_fields_bulk(out_fc, missing_specs)
        else:
            out_fc = self._create_new_fc(out_ws, fc_safe_name, sr_2180)
            arcpy.AddMessage(f"Utworzono nową klasę obiektów: {fc_safe_name}")

        return out_fc, fc_safe_name

    def _create_new_fc(self, out_ws, fc_safe_name, sr_2180):
        """Tworzy nową poligonową klasę obiektów i dodaje skonfigurowane pola."""
        arcpy.management.CreateFeatureclass(out_ws, fc_safe_name, "POLYGON", spatial_reference=sr_2180)
        out_fc = os.path.join(out_ws, fc_safe_name)
        specs = [(fname, ftype, falias, flen) for fname, ftype, falias, flen, _, _ in self.FIELDS_CONFIG]
        add_fields_bulk(out_fc, specs)
        return out_fc

    # ------------------------------------------------------------------
    # Główna metoda wykonawcza narzędzia
    # ------------------------------------------------------------------
    def execute(self, p, messages):
        check_for_updates(messages)

        method = p[0].valueAsText or self.METHOD_ALL
        in_features = p[1].value
        raw_woj = p[2].valueAsText
        raw_pow = p[3].valueAsText
        clip_geoms = bool(p[4].value)
        out_ws = p[5].valueAsText or self._default_gdb()
        overwrite = bool(p[6].value)

        if not out_ws:
            arcpy.AddError("Nie wskazano geobazy docelowej, a bieżący projekt nie posiada domyślnej geobazy.")
            return

        if not arcpy.Exists(out_ws):
            arcpy.AddError(f"Wskazana geobaza docelowa nie istnieje: {out_ws}")
            return

        sr_2180 = arcpy.SpatialReference(2180)
        errors = []

        # 1. Określenie geometrii obszaru i BBOX zapytania
        woj_id = _clean_code(raw_woj)
        pow_id = _clean_code(raw_pow)
        input_geom = self._resolve_target_geometry(method, in_features, woj_id, pow_id, sr_2180, errors)

        if errors:
            for err in errors:
                arcpy.AddError(err)
            return

        bbox = None
        if input_geom is not None:
            ext = input_geom.extent
            bbox = (ext.XMin, ext.YMin, ext.XMax, ext.YMax)
            arcpy.AddMessage(
                f"Obszar filtrowania: BBOX ({bbox[0]:.1f}, {bbox[1]:.1f}) - ({bbox[2]:.1f}, {bbox[3]:.1f}), "
                f"powierzchnia: {input_geom.area / 1e6:.2f} km²"
            )
        else:
            arcpy.AddMessage("Pobieranie pełnego zasięgu strefy buforowej (wszystkie obiekty w usłudze KGSG).")

        # 3. Zbudowanie zapytania WFS GetFeature
        url_params = {
            "SERVICE": "WFS",
            "REQUEST": "GetFeature",
            "VERSION": "2.0.0",
            "TYPENAMES": self.TYPENAME
        }
        if bbox is not None:
            # W usłudze MapServer KGSG dla urn:ogc:def:crs:EPSG::2180 kolejność to Northing, Easting
            xmin, ymin, xmax, ymax = bbox
            url_params["BBOX"] = f"{ymin:.2f},{xmin:.2f},{ymax:.2f},{xmax:.2f},urn:ogc:def:crs:EPSG::2180"

        req_url = f"{self.WFS_URL}?{urllib.parse.urlencode(url_params)}"
        arcpy.AddMessage(f"Łączenie z usługą WFS KGSG...")

        arcpy.SetProgressor("step", "Pobieranie danych o czasowym zakazie przebywania...", 0, 4, 1)
        inserted_count = 0

        try:
            try:
                data = HttpClient.fetch_bytes(req_url, timeout=90)
            except ToolCancelled:
                arcpy.AddWarning("Przerwano przez użytkownika.")
                return
            except Exception as net_err:
                arcpy.AddError(f"Nie udało się pobrać danych z usługi WFS: {net_err}")
                return

            arcpy.SetProgressorPosition(1)
            arcpy.SetProgressorLabel("Przetwarzanie odpowiedzi XML usługi WFS...")

            try:
                root = ET.fromstring(data)
            except Exception as parse_err:
                arcpy.AddError(f"Błąd parsowania odpowiedzi XML serwera WFS: {parse_err}")
                return

            if root.tag.split("}")[-1] == "ExceptionReport":
                msg = " ".join(t.strip() for t in root.itertext() if t.strip())
                arcpy.AddError(f"Serwer WFS zwrócił błąd: {msg[:300]}")
                return

            # Wyszukanie obiektów warstwy
            member_elems = []
            for el in root.iter():
                if el.tag.split("}")[-1] in ("member", "featureMember"):
                    member_elems.extend(list(el))

            if not member_elems:
                if overwrite:
                    fc_safe = arcpy.ValidateTableName(self.DEFAULT_FC_NAME, out_ws)
                    existing_fc = os.path.join(out_ws, fc_safe)
                    if truncate_existing_fc(existing_fc):
                        arcpy.AddMessage(f"Wyczyszczono istniejącą warstwę (brak obiektów w obszarze): {fc_safe}")
                arcpy.AddWarning("Usługa WFS nie zwróciła żadnych obiektów dla podanych kryteriów zapytania.")
                return

            arcpy.SetProgressorPosition(2)
            arcpy.SetProgressorLabel(f"Parsowanie {len(member_elems)} obiektów strefy buforowej...")

            download_timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            features_to_save = []
            skip_outside = 0
            skip_geom = 0

            for feat in member_elems:
                if HttpClient.is_cancelled():
                    arcpy.AddWarning("Przerwano przez użytkownika.")
                    return

                if bbox is not None and not self._envelope_intersects(feat, bbox):
                    skip_outside += 1
                    continue

                wkt = self._parse_geometry_wkt(feat)
                if not wkt:
                    skip_geom += 1
                    continue

                try:
                    geom = arcpy.FromWKT(wkt, sr_2180)
                except Exception:
                    geom = None

                if geom is None or geom.area <= 0:
                    skip_geom += 1
                    continue

                # Filtrowanie przestrzenne z zadanym obszarem
                if input_geom is not None:
                    if geom.disjoint(input_geom):
                        skip_outside += 1
                        continue

                    if clip_geoms:
                        clipped = None
                        try:
                            clipped = geom.intersect(input_geom, 4)
                        except Exception:
                            try:
                                clipped = geom.buffer(0).intersect(input_geom, 4)
                            except Exception as clip_err:
                                clipped = geom
                                arcpy.AddWarning(f"Nie udało się dociąć poligonu strefy ({clip_err}) – zapisuję pełny obrys.")
                        geom = clipped
                        if geom is None or geom.area <= 0:
                            skip_outside += 1
                            continue

                # Odczyt atrybutów ze znaczników XML
                attr_dict = {}
                for child in feat:
                    tag = child.tag.split("}")[-1]
                    attr_dict[tag] = child.text

                # Przygotowanie wiersza danych zgodnie z konfiguracją pól
                row_data = [geom]
                for fname, ftype, _, flen, xml_tag, is_numeric in self.FIELDS_CONFIG:
                    if xml_tag:
                        val_raw = attr_dict.get(xml_tag)
                        if is_numeric:
                            row_data.append(self._parse_float(val_raw))
                        else:
                            sval = (val_raw or "").strip() or None
                            if sval and flen:
                                sval = sval[:flen]
                            row_data.append(sval)
                    elif fname == "POW_HA":
                        row_data.append(round(geom.area / 10000.0, 4))
                    elif fname == "OBWOD_KM":
                        row_data.append(round(geom.length / 1000.0, 4))
                    elif fname == "DATA_POBRANIA":
                        row_data.append(download_timestamp[:flen] if flen else download_timestamp)
                    elif fname == "ZRODLO":
                        row_data.append(self.DATA_SOURCE_NAME[:flen] if flen else self.DATA_SOURCE_NAME)

                features_to_save.append(row_data)

            arcpy.SetProgressorPosition(3)
            arcpy.SetProgressorLabel(f"Zapisywanie {len(features_to_save)} poligonów do geobazy...")

            if not features_to_save:
                if overwrite:
                    fc_safe = arcpy.ValidateTableName(self.DEFAULT_FC_NAME, out_ws)
                    existing_fc = os.path.join(out_ws, fc_safe)
                    if truncate_existing_fc(existing_fc):
                        arcpy.AddMessage(f"Wyczyszczono istniejącą warstwę (brak obiektów w obszarze): {fc_safe}")
                arcpy.AddWarning("Żaden obiekt nie spełnił kryteriów przestrzennych wybranego obszaru.")
                return

            # 2. Przygotowanie docelowej klasy obiektów dopiero po udanym pobraniu
            out_fc, fc_safe_name = self._create_or_prepare_fc(out_ws, self.DEFAULT_FC_NAME, overwrite, sr_2180)
            field_names = ["SHAPE@"] + [f[0] for f in self.FIELDS_CONFIG]
            try:
                with arcpy.da.InsertCursor(out_fc, field_names) as cursor:
                    for row in features_to_save:
                        try:
                            cursor.insertRow(row)
                            inserted_count += 1
                        except Exception as row_err:
                            arcpy.AddWarning(f"Pominięto rekord strefy: {row_err}")
                arcpy.AddMessage(f"Pomyślnie zapisano {inserted_count} poligonów do warstwy: {fc_safe_name}")
            except Exception as ins_err:
                arcpy.AddError(f"Błąd podczas zapisu obiektów do geobazy: {ins_err}")
                return

            # 4. Dodanie pobranej warstwy do aktywnego widoku mapy w ArcGIS Pro
            arcpy.SetProgressorPosition(4)
            arcpy.SetProgressorLabel("Dodawanie i odświeżanie warstwy na aktywnej mapie...")

            if add_layer_to_map(out_fc, display_name=self.LAYER_DISPLAY_NAME):
                arcpy.AddMessage(f"Dodano/odświeżono warstwę '{self.LAYER_DISPLAY_NAME}' w widoku mapy.")

            if len(p) > 7:
                p[7].value = out_fc
        finally:
            arcpy.ResetProgressor()

        arcpy.AddMessage(f"\n========================================================")
        arcpy.AddMessage(f" Podsumowanie pobierania:")
        arcpy.AddMessage(f" • Zapisano obiektów: {inserted_count}")
        if skip_outside > 0:
            arcpy.AddMessage(f" • Pominięto obiektów poza obszarem: {skip_outside}")
        if skip_geom > 0:
            arcpy.AddWarning(f" • Pominięto obiektów z błędami geometrii: {skip_geom}")
        arcpy.AddMessage(f" • Ścieżka docelowa: {out_fc}")
        arcpy.AddMessage(f"========================================================\n")
