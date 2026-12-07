# -*- coding: utf-8 -*-
import math
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.core.gdb import add_layer_to_map
from src.core.teryt_ui import (
    build_teryt_lookups,
    extract_teryt_code as extract_id,
    resolve_uldk_boundary,
)
from src.core.wfs import is_wfs_truncated
from src.utils import HttpClient, ToolCancelled, check_for_updates, load_teryt_db, union_geometries


class BaseKINATool(object):
    """Wspólna klasa bazowa dla narzędzi WFS Krajowej Integracji Numeracji Adresowej (KINA)."""

    WFS_URL = "https://mapy.geoportal.gov.pl/wss/ext/wfs/KrajowaIntegracjaNumeracjiAdresowej"
    DEFAULT_TILE_SIZE = 1500
    DEFAULT_OUT_NAME = "Pobrane_KINA"
    GEOM_TYPE = "POINT"
    FALLBACK_TYPENAME = ""
    FIELDS_DEFINITION = []
    FIELD_MAX_LEN = {}
    ATTR_MAPPING = {
        "WOJEWODZTWO": ["wojewodztwo", "woj", "nazwa_wojewodztwa"],
        "POWIAT": ["powiat", "pow", "nazwa_powiatu"],
        "NAZWA_GMINY": ["nazwa_gminy", "gmina", "gmi"],
        "ID_GMINY": ["id_gminy", "kod_gminy", "teryt", "simc_gmi"],
        "NAZWA_MIEJSCOWOSCI": ["nazwa_miejscowosci", "miejscowosc", "czmiejscowosci", "nazwamiejscowosci"],
        "ID_MIEJSCOWOSCI": ["id_miejscowosci", "id_miejsc", "sym_miejsc", "sym"],
        "NAZWA_ULICY": ["nazwa_ulicy", "ulica", "nazwaulicy"],
        "ID_ULICY": ["id_ulicy", "sym_ul", "symul", "identyfikator", "kod_ulicy"],
        "NUMER_PORZADKOWY": ["numer_porzadkowy", "numerporzadkowy", "numer", "nr"],
        "KOD_POCZTOWY": ["kod_pocztowy", "kodpocztowy", "kod"],
        "ID_IIP": ["id_iip", "gml_id", "lokalnyid", "iip_identyfikator"],
    }
    UNIT_LABEL = "pkt"
    ADDED_LABEL = "Dodano nowych obiektów"
    SAVE_ERROR_LABEL = "Zapis obiektu"

    def getParameterInfo(self):
        param_method = arcpy.Parameter(
            displayName="Metoda określenia obszaru",
            name="area_method",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_method.filter.list = [
            "Wskaż obszar na mapie lub wybierz warstwę",
            "Kaskadowy wybór z listy TERYT (Woj -> Pow -> Gmi)",
        ]
        param_method.value = "Wskaż obszar na mapie lub wybierz warstwę"

        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Optional",
            direction="Input",
        )
        try:
            param_geom.filter.list = ["Polygon"]
        except Exception:
            pass

        param_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_woj.filter.list = ["(Ładowanie słownika...)"]

        param_pow = arcpy.Parameter(
            displayName="Powiat",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_pow.filter.list = ["(Ładowanie słownika...)"]

        param_gmi = arcpy.Parameter(
            displayName="Gmina",
            name="gmina",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_gmi.filter.list = ["(Ładowanie słownika...)"]

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Required",
            direction="Input",
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        try:
            aprx = arcpy.mp.ArcGISProject("CURRENT")
            if aprx.defaultGeodatabase:
                param_out_ws.value = aprx.defaultGeodatabase
        except Exception:
            if arcpy.env.workspace:
                param_out_ws.value = arcpy.env.workspace

        param_out_name = arcpy.Parameter(
            displayName="Nazwa warstwy docelowej",
            name="out_name",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_out_name.value = self.DEFAULT_OUT_NAME

        param_derived = arcpy.Parameter(
            displayName="Wynikowa warstwa (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output",
        )

        return [
            param_method,
            param_geom,
            param_woj,
            param_pow,
            param_gmi,
            param_out_ws,
            param_out_name,
            param_derived,
        ]

    def updateParameters(self, p):
        if not p or not p[0].value:
            return

        method = p[0].valueAsText
        is_geom = (method == "Wskaż obszar na mapie lub wybierz warstwę")
        is_teryt = (method == "Kaskadowy wybór z listy TERYT (Woj -> Pow -> Gmi)")

        p[1].enabled = is_geom
        p[2].enabled = is_teryt
        p[3].enabled = is_teryt
        p[4].enabled = is_teryt

        if not p[5].value:
            try:
                aprx = arcpy.mp.ArcGISProject("CURRENT")
                if aprx.defaultGeodatabase:
                    p[5].value = aprx.defaultGeodatabase
            except Exception:
                if arcpy.env.workspace:
                    p[5].value = arcpy.env.workspace

        if is_teryt:
            db = load_teryt_db()
            if not db:
                return

            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])
            if p[2].filter.list != woj_list:
                p[2].filter.list = woj_list

            woj_id = extract_id(p[2].valueAsText)

            pow_list = []
            if woj_id and woj_id in db.get("powiaty", {}):
                pow_list = sorted([f"{v} ({k})" for k, v in db["powiaty"][woj_id].items()])

            if p[3].filter.list != pow_list:
                p[3].filter.list = pow_list
                if p[3].valueAsText and p[3].valueAsText not in pow_list:
                    p[3].value = None

            pow_id = extract_id(p[3].valueAsText)

            gmi_list = []
            if pow_id and pow_id in db.get("gminy", {}):
                gmi_list = sorted([f"{v} ({k})" for k, v in db["gminy"][pow_id].items()])

            if p[4].filter.list != gmi_list:
                p[4].filter.list = gmi_list
                if p[4].valueAsText and p[4].valueAsText not in gmi_list:
                    p[4].value = None

    def updateMessages(self, p):
        if not p or not p[0].value:
            return
        method = p[0].valueAsText
        if method == "Kaskadowy wybór z listy TERYT (Woj -> Pow -> Gmi)":
            db = load_teryt_db()
            if not db:
                p[2].setErrorMessage("Błąd: Plik 'slownik_teryt.json' nie został odnaleziony!")
            else:
                p[2].clearMessage()

    def _resolve_target_geometry(self, method, in_features, woj_id, pow_id, gmi_id, sr_2180, errors):
        if method == "Wskaż obszar na mapie lub wybierz warstwę":
            if not in_features:
                errors.append("Brak geometrii lub warstwy wejściowej.")
                return None
            geoms = []
            with arcpy.da.SearchCursor(in_features, ["SHAPE@"]) as cur:
                for row in cur:
                    g = row[0]
                    if not g:
                        continue
                    sr_g = getattr(g, "spatialReference", None)
                    if (
                        sr_g
                        and getattr(sr_g, "name", "Unknown") != "Unknown"
                        and getattr(sr_g, "factoryCode", 0) != 2180
                    ):
                        try:
                            g = g.projectAs(sr_2180)
                        except Exception as proj_err:
                            errors.append(f"Nie udało się przeliczyć geometrii do EPSG:2180: {proj_err}")
                            return None
                    geoms.append(g)
            if not geoms:
                errors.append("Brak obiektów o prawidłowej geometrii.")
                return None
            return union_geometries(geoms)

        target_id = gmi_id or pow_id or woj_id
        if not target_id:
            errors.append("Nie wybrano żadnej jednostki ze słownika TERYT.")
            return None

        target_type = "Commune" if gmi_id else ("County" if pow_id else "Voivodeship")
        return resolve_uldk_boundary(target_id, target_type, sr_2180, errors, timeout=30)

    def _generate_tiles(self, geom, tile_size):
        ext = geom.extent
        xmin, ymin, xmax, ymax = ext.XMin, ext.YMin, ext.XMax, ext.YMax
        if xmin == xmax:
            xmin -= 2.0
            xmax += 2.0
        if ymin == ymax:
            ymin -= 2.0
            ymax += 2.0

        cols = int(math.ceil((xmax - xmin) / float(tile_size))) or 1
        rows = int(math.ceil((ymax - ymin) / float(tile_size))) or 1

        tiles = []
        sr = geom.spatialReference

        for i in range(cols):
            x1 = xmin + i * tile_size
            x2 = min(x1 + tile_size, xmax)
            for j in range(rows):
                y1 = ymin + j * tile_size
                y2 = min(y1 + tile_size, ymax)

                tile_ext = arcpy.Extent(x1, y1, x2, y2)
                tile_poly = arcpy.Polygon(tile_ext.polygon.getPart(), sr)

                if not tile_poly.disjoint(geom):
                    tiles.append((x1, y1, x2, y2))
        return tiles

    def _extract_attr_value(self, attrs, f_name, context_woj=None, context_pow=None, context_gmi=None, lookups=None):
        woj_lookup, pow_lookup, gmi_lookup = lookups if lookups else ({}, {}, {})

        val = None
        for candidate in self.ATTR_MAPPING.get(f_name, []):
            if candidate in attrs and attrs[candidate]:
                val = attrs[candidate].strip()
                break

        teryt_code = attrs.get("id_gminy") or attrs.get("kod_gminy") or attrs.get("teryt") or ""
        clean_teryt = str(teryt_code).strip()

        if f_name == "WOJEWODZTWO" and not val:
            if context_woj:
                val = context_woj
            elif len(clean_teryt) >= 2:
                val = woj_lookup.get(clean_teryt[:2])

        elif f_name == "POWIAT" and not val:
            if context_pow:
                val = context_pow
            elif len(clean_teryt) >= 4:
                val = pow_lookup.get(clean_teryt[:4])

        elif f_name == "NAZWA_GMINY" and not val:
            if context_gmi:
                val = context_gmi
            elif clean_teryt:
                val = gmi_lookup.get(clean_teryt)

        elif f_name == "ID_GMINY" and not val and clean_teryt:
            val = clean_teryt

        max_len = self.FIELD_MAX_LEN.get(f_name, 150)
        return val[:max_len] if val else None

    @staticmethod
    def _is_wfs_response_truncated(xml_bytes, returned_count):
        return is_wfs_truncated(xml_bytes, returned_count, cap_threshold=1000)

    def _parse_features(self, xml_bytes, errors):
        raise NotImplementedError

    def _resolve_typename(self, tiles):
        raise NotImplementedError

    def _fetch_tile_items(self, bbox, actual_typename, errors, depth=0):
        x1, y1, x2, y2 = bbox
        bbox_str = f"{y1},{x1},{y2},{x2},urn:ogc:def:crs:EPSG::2180"
        params = {
            "SERVICE": "WFS",
            "REQUEST": "GetFeature",
            "VERSION": "1.1.0",
            "TYPENAME": actual_typename,
            "SRSNAME": "urn:ogc:def:crs:EPSG::2180",
            "BBOX": bbox_str,
        }
        url = f"{self.WFS_URL}?{urllib.parse.urlencode(params)}"
        xml_data = HttpClient.fetch_bytes(url, timeout=40)
        items = self._parse_features(xml_data, errors)

        if self._is_wfs_response_truncated(xml_data, len(items)):
            if depth < 3 and (x2 - x1) > 200.0 and (y2 - y1) > 200.0:
                xm = (x1 + x2) / 2.0
                ym = (y1 + y2) / 2.0
                sub_items = []
                for sub_bbox in ((x1, y1, xm, ym), (xm, y1, x2, ym), (x1, ym, xm, y2), (xm, ym, x2, y2)):
                    if HttpClient.is_cancelled():
                        raise ToolCancelled()
                    sub_items.extend(self._fetch_tile_items(sub_bbox, actual_typename, errors, depth=depth + 1))
                return sub_items
            errors.append(
                f"Kafel ({x1:.0f},{y1:.0f})-({x2:.0f},{y2:.0f}) osiągnął prawdopodobny limit serwera WFS "
                f"({len(items)} {self.UNIT_LABEL}) nawet po podziale."
            )
        return items

    def execute(self, p, messages):
        check_for_updates(messages)
        method = p[0].valueAsText
        in_features = p[1].value
        raw_woj = p[2].valueAsText
        raw_pow = p[3].valueAsText
        raw_gmi = p[4].valueAsText

        is_teryt = (method == "Kaskadowy wybór z listy TERYT (Woj -> Pow -> Gmi)")
        woj_id = extract_id(raw_woj) if is_teryt else None
        pow_id = extract_id(raw_pow) if is_teryt else None
        gmi_id = extract_id(raw_gmi) if is_teryt else None

        ctx_woj = (raw_woj.split("(")[0].strip() if raw_woj and "(" in raw_woj else raw_woj) if is_teryt else None
        ctx_pow = (raw_pow.split("(")[0].strip() if raw_pow and "(" in raw_pow else raw_pow) if is_teryt else None
        ctx_gmi = (raw_gmi.split("(")[0].strip() if raw_gmi and "(" in raw_gmi else raw_gmi) if is_teryt else None

        out_ws = p[5].valueAsText
        raw_out_name = p[6].valueAsText

        safe_name = re.sub(r"[^\w]", "_", raw_out_name)
        if safe_name and safe_name[0].isdigit():
            safe_name = "L_" + safe_name

        out_name = arcpy.ValidateTableName(safe_name, out_ws)
        out_fc = os.path.join(out_ws, out_name)
        sr_2180 = arcpy.SpatialReference(2180)

        db = load_teryt_db()
        lookups = build_teryt_lookups(db)
        errors = []
        cancelled = False

        arcpy.SetProgressor("step", "Faza 1/3: Ustalanie geometrii obszaru pobierania...", 0, 1, 1)
        try:
            arcpy.AddMessage("Faza 1/3: Ustalanie geometrii obszaru pobierania...")
            try:
                geom = self._resolve_target_geometry(method, in_features, woj_id, pow_id, gmi_id, sr_2180, errors)
            except ToolCancelled:
                arcpy.AddWarning("Przerwano przez użytkownika.")
                return
            if not geom:
                if errors:
                    for err in errors:
                        arcpy.AddError(err)
                return

            tiles = self._generate_tiles(geom, self.DEFAULT_TILE_SIZE)
            total_tiles = len(tiles)
            arcpy.AddMessage(f"Podzielono obszar na siatkę {total_tiles} kafelków.")

            processed_ids = set()
            fc_created_now = not arcpy.Exists(out_fc)
            if fc_created_now:
                arcpy.CreateFeatureclass_management(out_ws, out_name, self.GEOM_TYPE, spatial_reference=sr_2180)
                arcpy.management.AddFields(out_fc, self.FIELDS_DEFINITION)
            else:
                try:
                    check_field = "ID_IIP" if "ID_IIP" in [f.name for f in arcpy.ListFields(out_fc)] else "LOKALNYID"
                    with arcpy.da.SearchCursor(out_fc, [check_field]) as cur:
                        for row in cur:
                            if row[0]:
                                processed_ids.add(str(row[0]).strip())
                    arcpy.AddMessage(f"Wczytano {len(processed_ids)} istniejących obiektów z warstwy.")
                except Exception as e:
                    errors.append(f"Odczyt istniejących obiektów: {e}")

            initial_count = len(processed_ids)
            field_names = [f[0] for f in self.FIELDS_DEFINITION]
            insert_fields = ["SHAPE@"] + field_names

            try:
                actual_typename = self._resolve_typename(tiles)
            except ToolCancelled:
                arcpy.AddWarning("Przerwano przez użytkownika.")
                return

            total_steps = 1 + total_tiles + 1
            current_step = 1
            arcpy.SetProgressor("step", f"Faza 2/3: Odpytywanie WFS KINA (0/{total_tiles})...", 0, total_steps, 1)
            arcpy.SetProgressorPosition(current_step)

            with arcpy.da.InsertCursor(out_fc, insert_fields) as cursor:
                for idx, (x1, y1, x2, y2) in enumerate(tiles, start=1):
                    if HttpClient.is_cancelled():
                        cancelled = True
                        arcpy.AddWarning("Przerwano przez użytkownika.")
                        break

                    arcpy.SetProgressorLabel(f"Odpytywanie WFS KINA [{idx}/{total_tiles}]...")

                    try:
                        items = self._fetch_tile_items((x1, y1, x2, y2), actual_typename, errors)

                        for wkt_str, attrs in items:
                            unique_id = (
                                attrs.get("id_iip")
                                or attrs.get("gml_id")
                                or attrs.get("lokalnyid")
                                or attrs.get("id")
                                or f"{wkt_str}"
                            )
                            if unique_id in processed_ids:
                                continue

                            feat_geom = arcpy.FromWKT(wkt_str, sr_2180)
                            if not feat_geom or feat_geom.disjoint(geom):
                                continue

                            row_vals = [feat_geom]
                            for f_name in field_names:
                                val = self._extract_attr_value(
                                    attrs,
                                    f_name,
                                    context_woj=ctx_woj,
                                    context_pow=ctx_pow,
                                    context_gmi=ctx_gmi,
                                    lookups=lookups,
                                )
                                row_vals.append(val)

                            try:
                                cursor.insertRow(row_vals)
                                processed_ids.add(unique_id)
                            except Exception as ins_err:
                                errors.append(f"{self.SAVE_ERROR_LABEL} {unique_id}: {ins_err}")

                    except ToolCancelled:
                        cancelled = True
                        arcpy.AddWarning("Przerwano przez użytkownika.")
                        break
                    except Exception as e:
                        errors.append(f"Kafel [{idx}/{total_tiles}] pominięty: {e}")

                    current_step += 1
                    arcpy.SetProgressorPosition(current_step)

            added_count = len(processed_ids) - initial_count
            arcpy.AddMessage(f"Faza 3/3: {self.ADDED_LABEL}: {added_count}")

            if added_count > 0 or initial_count > 0:
                arcpy.SetProgressorLabel("Dodawanie i odświeżanie warstwy na aktywnej mapie...")
                add_layer_to_map(out_fc)

                if len(p) > 7:
                    p[7].value = out_fc
            else:
                if fc_created_now:
                    try:
                        arcpy.management.Delete(out_fc)
                    except Exception:
                        pass
                if not cancelled:
                    arcpy.AddWarning("Nie znaleziono żadnych obiektów w wybranym obszarze.")

            arcpy.SetProgressorPosition(total_steps)
        finally:
            arcpy.ResetProgressor()

        if errors:
            arcpy.AddWarning(f"--- Raport ostrzeżeń i błędów ({len(errors)}) ---")
            for err in errors:
                arcpy.AddWarning(f"  • {err}")

        if not cancelled:
            arcpy.AddMessage("Zakończono pomyślnie!")
