# -*- coding: utf-8 -*-
try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None
import os
import urllib.parse
import xml.etree.ElementTree as ET
from src.utils import HttpClient, ToolCancelled, add_fields_bulk, check_for_updates, union_geometries
from src.core.gdb import add_layer_to_map, default_gdb, truncate_existing_fc
from src.core.wfs import check_wfs_exception, feature_signature, should_stop_wfs_pagination


class PobierzStrefyTurbinImpl(object):
    """
    Pobiera turbiny wiatrowe (punkty) oraz strefy wyłączone wokół turbin
    wiatrowych (poligony) z usługi WFS BDOT10k GUGiK (MasztyStrefyWylaczone)
    dla obszaru wskazanego warstwą poligonową lub narysowanego ołówkiem.

    Najpierw pobierana jest warstwa poligonowa (strefy wyłączone), która jest
    docinana do wskazanego obszaru (strefy zachodzące na obszar pobierane są w całości).
    Następnie pobierana jest warstwa punktowa (turbiny wiatrowe) wyłącznie dla rekordów
    o identyfikatorze (Lokalny ID) odpowiadającym pobranym strefom.
    """

    WFS_URL = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/BDOT10k/WFS/MasztyStrefyWylaczone"
    BATCH_SIZE = 1000

    FIELD_ID = "LOKALNY_ID"
    FIELD_ID_ALIAS = "Lokalny ID"
    FIELD_H = "WYSOKOSC_MASZTU"
    FIELD_H_ALIAS = "Wysokość masztu turbiny"

    LAYER_STREFY = "Strefy wyłączone wokół turbin wiatrowych"
    LAYER_TURBINY = "Turbiny wiatrowe"

    LAYER_CONFIG = {
        LAYER_STREFY: {
            "typename": "ms:Strefy_wylaczone",
            "geom_type": "POLYGON",
            "fc_name": "Strefy_wylaczone_turbin",
            "height_tag": "Wysokosc_masztu_turbiny",
            "server_bbox": False
        },
        LAYER_TURBINY: {
            "typename": "ms:Turbiny_wiatrowe",
            "geom_type": "POINT",
            "fc_name": "Turbiny_wiatrowe",
            "height_tag": "WYSOKOSC",
            # Pobieranie całej warstwy i filtrowanie lokalnie (zapytania BBOX
            # serwera są zawodne), strefy zapisywane w całości, bez przycinania.
            "server_bbox": False
        }
    }

    # ------------------------------------------------------------------
    # Parametry
    # ------------------------------------------------------------------
    def getParameterInfo(self):
        # 0. Obszar
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę poligonową",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Required",
            direction="Input"
        )
        try:
            param_geom.filter.list = ["Polygon"]
        except Exception:
            pass

        # 1. Warstwy do pobrania
        param_layers = arcpy.Parameter(
            displayName="Warstwy do pobrania",
            name="warstwy",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            multiValue=True
        )
        param_layers.filter.list = [self.LAYER_STREFY, self.LAYER_TURBINY]
        param_layers.value = [self.LAYER_STREFY, self.LAYER_TURBINY]

        # 2. Geobaza docelowa
        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa (domyślnie: geobaza projektu)",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input"
        )
        param_out_ws.filter.list = ["Local Database"]
        default_ws = self._default_gdb()
        if default_ws:
            param_out_ws.value = default_ws

        # 3. Nadpisz istniejące
        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejące warstwy w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = False

        # 4. Wynik (ukryty)
        param_derived = arcpy.Parameter(
            displayName="Wynikowa warstwa (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output"
        )

        return [param_geom, param_layers, param_out_ws, param_overwrite, param_derived]

    def updateParameters(self, p):
        # Jeśli pole geobazy jest puste - podstaw geobazę projektu
        if p and len(p) > 2 and not p[2].valueAsText:
            default_gdb = self._default_gdb()
            if default_gdb:
                p[2].value = default_gdb

    def updateMessages(self, p):
        return

    # ------------------------------------------------------------------
    # Pomocnicze
    # ------------------------------------------------------------------
    @staticmethod
    def _pts_from_poslist(text):
        """posList w EPSG:2180 (urn) ma kolejność Northing Easting -> zwraca 'X Y'."""
        coords = text.strip().split()
        pts = []
        for i in range(0, len(coords) - 1, 2):
            try:
                northing, easting = float(coords[i]), float(coords[i + 1])
                pts.append(f"{easting} {northing}")
            except ValueError:
                continue
        return pts

    def _parse_geometry(self, elem):
        """Parsuje geometrię GML (Point / Polygon / MultiSurface) do WKT."""
        point_elem = elem.find(".//{*}Point")
        if point_elem is not None:
            pos_elem = point_elem.find(".//{*}pos")
            if pos_elem is not None and pos_elem.text:
                parts = pos_elem.text.strip().split()
                if len(parts) >= 2:
                    try:
                        northing, easting = float(parts[0]), float(parts[1])
                        return f"POINT ({easting} {northing})"
                    except ValueError:
                        return None

        polygons = []
        for poly_el in elem.findall(".//{*}Polygon"):
            rings = []
            ext_el = poly_el.find(".//{*}exterior")
            if ext_el is not None:
                pl = ext_el.find(".//{*}posList")
                if pl is not None and pl.text:
                    pts = self._pts_from_poslist(pl.text)
                    if pts:
                        rings.append(f"({', '.join(pts)})")
            for int_el in poly_el.findall(".//{*}interior"):
                pl = int_el.find(".//{*}posList")
                if pl is not None and pl.text:
                    pts = self._pts_from_poslist(pl.text)
                    if pts:
                        rings.append(f"({', '.join(pts)})")
            if rings:
                polygons.append(f"({', '.join(rings)})")

        if len(polygons) == 1:
            return f"POLYGON {polygons[0]}"
        if len(polygons) > 1:
            return f"MULTIPOLYGON ({', '.join(polygons)})"
        return None

    @staticmethod
    def _parse_height(val):
        if val is None:
            return None
        s = str(val).strip().replace(",", ".")
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None

    def _create_fc(self, out_ws, fc_name, geom_type, sr):
        arcpy.management.CreateFeatureclass(out_ws, fc_name, geom_type, spatial_reference=sr)
        out_fc = os.path.join(out_ws, fc_name)
        add_fields_bulk(out_fc, [
            (self.FIELD_ID, "TEXT", self.FIELD_ID_ALIAS, 100),
            (self.FIELD_H, "DOUBLE", self.FIELD_H_ALIAS, None),
        ])
        return out_fc

    @staticmethod
    def _default_gdb():
        return default_gdb()

    @staticmethod
    def _envelope_intersects(feat, bbox):
        """Szybki test obwiedni obiektu (gml:boundedBy, kolejność N E) z BBOX obszaru."""
        env = feat.find("{*}boundedBy/{*}Envelope")
        if env is None:
            return True
        try:
            lo = env.find("{*}lowerCorner").text.split()
            up = env.find("{*}upperCorner").text.split()
            n1, e1, n2, e2 = float(lo[0]), float(lo[1]), float(up[0]), float(up[1])
        except Exception:
            return True
        xmin, ymin, xmax, ymax = bbox
        return not (e2 < xmin or e1 > xmax or n2 < ymin or n1 > ymax)

    def _fetch_page(self, type_name, bbox, start_index):
        url_params = {
            "SERVICE": "WFS",
            "REQUEST": "GetFeature",
            "VERSION": "2.0.0",
            "TYPENAMES": type_name,
            "COUNT": str(self.BATCH_SIZE),
            "STARTINDEX": str(start_index)
            # Uwaga: serwer (MapServer/Oracle) zwraca błąd przy SORTBY oraz przy filtrach FES
        }
        if bbox:
            xmin, ymin, xmax, ymax = bbox
            # Kolejność osi dla urn EPSG:2180: Northing, Easting
            url_params["BBOX"] = f"{ymin},{xmin},{ymax},{xmax},urn:ogc:def:crs:EPSG::2180"
        req_url = f"{self.WFS_URL}?{urllib.parse.urlencode(url_params)}"
        return HttpClient.fetch_bytes(req_url, timeout=90)

    # ------------------------------------------------------------------
    # Wykonanie
    # ------------------------------------------------------------------
    def execute(self, p, messages):
        check_for_updates(messages)
        in_features = p[0].value

        raw_layers = []
        if hasattr(p[1], "values") and p[1].values:
            raw_layers = [str(v).strip().strip("'\"") for v in p[1].values]
        elif p[1].valueAsText:
            raw_layers = [v.strip().strip("'\"") for v in p[1].valueAsText.split(";") if v.strip()]
        selected_layers = [l for l in self.LAYER_CONFIG if l in raw_layers]
        if not selected_layers:
            arcpy.AddError("Nie wybrano żadnej prawidłowej warstwy do pobrania.")
            return

        out_ws = p[2].valueAsText or self._default_gdb()
        if not out_ws:
            arcpy.AddError("Nie wskazano geobazy docelowej, a projekt nie ma domyślnej geobazy.")
            return
        arcpy.AddMessage(f"Geobaza docelowa: {out_ws}")
        overwrite = bool(p[3].value)
        sr_2180 = arcpy.SpatialReference(2180)

        # --- Geometria obszaru ---
        if not in_features:
            arcpy.AddError("Wskaż obszar na mapie lub wybierz warstwę poligonową.")
            return

        try:
            desc = arcpy.Describe(in_features)
            shape_type = getattr(desc, "shapeType", "Polygon")
            src_sr = desc.spatialReference
        except Exception:
            shape_type, src_sr = "Polygon", None

        if shape_type and shape_type.lower() != "polygon":
            arcpy.AddError(f"Warstwa obszaru musi być poligonowa (wskazano: {shape_type}).")
            return

        user_geoms = []
        with arcpy.da.SearchCursor(in_features, ["SHAPE@"]) as sc:
            for row in sc:
                g = row[0]
                if g is None or g.area <= 0:
                    continue
                if src_sr and getattr(src_sr, "name", "Unknown") != "Unknown" and getattr(src_sr, "factoryCode", 0) != 2180:
                    try:
                        g = g.projectAs(sr_2180)
                    except Exception as proj_err:
                        arcpy.AddError(f"Nie można przeliczyć układu współrzędnych do EPSG:2180: {proj_err}")
                        return
                user_geoms.append(g)

        input_geom = union_geometries(user_geoms)

        if input_geom is None:
            arcpy.AddError("Wskazana warstwa obszaru nie zawiera prawidłowej geometrii poligonowej.")
            return

        ext = input_geom.extent
        bbox = (ext.XMin, ext.YMin, ext.XMax, ext.YMax)
        arcpy.AddMessage(
            f"Obszar pobierania: BBOX ({bbox[0]:.1f}, {bbox[1]:.1f}) - ({bbox[2]:.1f}, {bbox[3]:.1f}), "
            f"powierzchnia: {input_geom.area / 1e6:.2f} km²"
        )

        total_layers = len(selected_layers)
        arcpy.SetProgressor("step", "Pobieranie danych o turbinach wiatrowych...", 0, total_layers * 2, 1)

        created_fcs = []
        errors = []
        step = 0

        # Przechowywanie danych o zakwalifikowanych strefach (do docięcia warstwy punktowej)
        matched_zone_ids = set()
        matched_zone_geoms = []

        try:
            for layer_idx, layer_name in enumerate(selected_layers, start=1):
                if HttpClient.is_cancelled():
                    arcpy.AddWarning("Przerwano przez użytkownika.")
                    break

                cfg = self.LAYER_CONFIG[layer_name]
                type_name = cfg["typename"]
                fc_safe_name = arcpy.ValidateTableName(cfg["fc_name"], out_ws)
                out_fc = os.path.join(out_ws, fc_safe_name)

                arcpy.AddMessage(f"\n--- Przetwarzanie warstwy: {layer_name} ---")
                arcpy.SetProgressorLabel(f"[{layer_idx}/{total_layers}] Pobieranie: {layer_name}...")

                # Jeśli pobieramy turbiny, a strefy nie były pobierane w tej sesji,
                # sprawdźmy czy strefy są już zapisane w geobazie i pokrywają obszar
                if layer_name == self.LAYER_TURBINY and not matched_zone_ids:
                    strefy_fc = os.path.join(
                        out_ws,
                        arcpy.ValidateTableName(self.LAYER_CONFIG[self.LAYER_STREFY]["fc_name"], out_ws)
                    )
                    if arcpy.Exists(strefy_fc):
                        try:
                            with arcpy.da.SearchCursor(strefy_fc, ["SHAPE@", self.FIELD_ID]) as sc:
                                for r_geom, r_id in sc:
                                    if r_geom and not r_geom.disjoint(input_geom):
                                        if r_id:
                                            matched_zone_ids.add(str(r_id).strip())
                                        matched_zone_geoms.append(r_geom)
                        except Exception:
                            pass

                # Wyznaczenie BBOX poszukiwań:
                # Dla turbin powiększamy BBOX o zasięg wszystkich zakwalifikowanych stref,
                # aby maszty stojące poza input_geom nie zostały odrzucone przez filtr obwiedni.
                if layer_name == self.LAYER_TURBINY and matched_zone_geoms:
                    min_x, min_y, max_x, max_y = bbox
                    for zg in matched_zone_geoms:
                        zext = zg.extent
                        min_x = min(min_x, zext.XMin)
                        min_y = min(min_y, zext.YMin)
                        max_x = max(max_x, zext.XMax)
                        max_y = max(max_y, zext.YMax)
                    current_bbox = (min_x, min_y, max_x, max_y)
                else:
                    current_bbox = bbox

                # --- Odczyt istniejących ID przy dopisywaniu (bez przedwczesnego nadpisywania) ---
                processed_ids = set()
                if arcpy.Exists(out_fc) and not overwrite:
                    existing = {f.name.upper() for f in arcpy.ListFields(out_fc)}
                    if self.FIELD_ID not in existing or self.FIELD_H not in existing:
                        arcpy.AddError(
                            f"Warstwa '{fc_safe_name}' istnieje, ale ma niezgodną strukturę "
                            f"(brak pól {self.FIELD_ID}/{self.FIELD_H}). Zaznacz opcję nadpisania."
                        )
                        step += 2
                        continue
                    with arcpy.da.SearchCursor(out_fc, [self.FIELD_ID]) as sc:
                        for r in sc:
                            if r[0]:
                                processed_ids.add(str(r[0]).strip())
                    arcpy.AddMessage(
                        f"Warstwa '{fc_safe_name}' istnieje. Pomijanie {len(processed_ids)} już zapisanych obiektów."
                    )

                # --- Pobieranie stronicowane ---
                features_to_save = []
                start_index = 0
                page_num = 1
                total_fetched = 0
                skip_dup = skip_outside = skip_geom = 0
                last_first_sig = None
                max_pages = 500
                fetch_failed = False

                while page_num <= max_pages:
                    if HttpClient.is_cancelled():
                        raise ToolCancelled("Operacja anulowana przez użytkownika.")

                    try:
                        data = self._fetch_page(
                            type_name, current_bbox if cfg["server_bbox"] else None, start_index
                        )
                    except ToolCancelled:
                        raise
                    except Exception as net_err:
                        fetch_failed = True
                        errors.append(f"{layer_name}, paczka {page_num}: {net_err}")
                        arcpy.AddWarning(f"Błąd sieci podczas pobierania paczki {page_num}: {net_err}")
                        break

                    try:
                        root = ET.fromstring(data)
                    except Exception as parse_err:
                        fetch_failed = True
                        errors.append(f"{layer_name}, paczka {page_num}: błąd XML: {parse_err}")
                        break

                    wfs_err = check_wfs_exception(root)
                    if wfs_err:
                        fetch_failed = True
                        errors.append(f"{layer_name}, paczka {page_num}: błąd serwera WFS: {wfs_err}")
                        break

                    member_elems = []
                    for el in root.iter():
                        if el.tag.split("}")[-1] in ("member", "featureMember"):
                            member_elems.extend(list(el))

                    if not member_elems:
                        break

                    first_sig = feature_signature(member_elems[0])
                    if start_index > 0 and first_sig and first_sig == last_first_sig:
                        break
                    last_first_sig = first_sig

                    total_fetched += len(member_elems)

                    for feat in member_elems:
                        if not self._envelope_intersects(feat, current_bbox):
                            skip_outside += 1
                            continue

                        lok_id = None
                        height_raw = None
                        expected_h_tag = cfg["height_tag"].upper()
                        for child in feat:
                            tag = child.tag.split("}")[-1].upper()
                            if tag in ("LOKALNYID", "LOKALNY_ID"):
                                lok_id = (child.text or "").strip() or None
                            elif tag == expected_h_tag:
                                height_raw = child.text

                        wkt = self._parse_geometry(feat)
                        if not wkt:
                            skip_geom += 1
                            continue
                        try:
                            geom = arcpy.FromWKT(wkt, sr_2180)
                        except Exception:
                            geom = None
                        if geom is None:
                            skip_geom += 1
                            continue

                        # Kwalifikacja przestrzenna i atrybutowa (rejestrujemy pasujące strefy zanim pominiemy duplikaty)
                        if layer_name == self.LAYER_STREFY:
                            if geom.disjoint(input_geom):
                                skip_outside += 1
                                continue
                            if lok_id:
                                matched_zone_ids.add(lok_id)
                            matched_zone_geoms.append(geom)
                        else:
                            in_matched_zones = bool(lok_id and lok_id in matched_zone_ids)
                            if not in_matched_zones and geom.disjoint(input_geom):
                                skip_outside += 1
                                continue

                        if lok_id and lok_id in processed_ids:
                            skip_dup += 1
                            continue

                        if lok_id:
                            processed_ids.add(lok_id)
                        features_to_save.append((geom, lok_id, self._parse_height(height_raw)))

                    arcpy.SetProgressorLabel(
                        f"[{layer_idx}/{total_layers}] Pobieranie: {layer_name} (strona {page_num}, pobrano {total_fetched})..."
                    )

                    start_index += len(member_elems)
                    if should_stop_wfs_pagination(root, len(member_elems), start_index, self.BATCH_SIZE):
                        break
                    page_num += 1

                arcpy.AddMessage(f"  Znaleziono obiektów w obszarze: {len(features_to_save)}")
                if skip_dup:
                    arcpy.AddMessage(f"  Pominięto już zapisane: {skip_dup}")
                if skip_geom:
                    arcpy.AddWarning(f"  Pominięto z powodu błędów geometrii: {skip_geom}")

                step += 1
                arcpy.SetProgressorPosition(step)

                # --- Zapis (przygotowanie FC dopiero po udanym pobraniu) ---
                if features_to_save:
                    if arcpy.Exists(out_fc):
                        if overwrite:
                            truncated = False
                            existing = {f.name.upper() for f in arcpy.ListFields(out_fc)}
                            if self.FIELD_ID in existing and self.FIELD_H in existing:
                                try:
                                    arcpy.management.TruncateTable(out_fc)
                                    truncated = True
                                except Exception:
                                    truncated = False
                            if not truncated:
                                arcpy.management.Delete(out_fc)
                                out_fc = self._create_fc(out_ws, fc_safe_name, cfg["geom_type"], sr_2180)
                            arcpy.AddMessage(f"Nadpisano istniejącą warstwę: {fc_safe_name}")
                    else:
                        out_fc = self._create_fc(out_ws, fc_safe_name, cfg["geom_type"], sr_2180)
                        arcpy.AddMessage(f"Utworzono nową warstwę: {fc_safe_name}")

                    arcpy.SetProgressorLabel(
                        f"[{layer_idx}/{total_layers}] Zapisywanie {len(features_to_save)} obiektów: {layer_name}..."
                    )
                    saved_cnt = 0
                    with arcpy.da.InsertCursor(out_fc, ["SHAPE@", self.FIELD_ID, self.FIELD_H]) as cursor:
                        for geom, lok_id, height in features_to_save:
                            try:
                                cursor.insertRow([geom, lok_id[:100] if lok_id else None, height])
                                saved_cnt += 1
                            except Exception as ins_err:
                                errors.append(f"Zapis {lok_id} do {fc_safe_name}: {ins_err}")
                    arcpy.AddMessage(f"Zapisano warstwę: {fc_safe_name} ({saved_cnt} nowych obiektów).")
                    if saved_cnt > 0:
                        created_fcs.append(out_fc)
                else:
                    arcpy.AddMessage(f"Brak nowych obiektów do zapisania dla warstwy: {layer_name}.")
                    if overwrite and not fetch_failed and arcpy.Exists(out_fc):
                        if truncate_existing_fc(out_fc):
                            arcpy.AddMessage(f"Wyczyszczono istniejącą warstwę (brak obiektów w obszarze): {fc_safe_name}")
                    elif arcpy.Exists(out_fc):
                        created_fcs.append(out_fc)

                step += 1
                arcpy.SetProgressorPosition(step)

        except ToolCancelled:
            arcpy.AddWarning("Przerwano przez użytkownika.")
        finally:
            try:
                arcpy.ResetProgressor()
            except Exception:
                pass

        # --- Dodanie warstw do mapy ---
        if created_fcs:
            arcpy.SetProgressorLabel("Dodawanie i odświeżanie warstw w widoku aktywnej mapy...")
            for fc in created_fcs:
                fc_name = os.path.basename(fc)
                if add_layer_to_map(fc):
                    arcpy.AddMessage(f"Dodano/odświeżono warstwę '{fc_name}' na aktywnej mapie.")

        if len(p) > 4 and created_fcs:
            p[4].value = created_fcs[0]

        arcpy.ResetProgressor()

        if errors:
            arcpy.AddWarning(f"Wystąpiły ostrzeżenia ({len(errors)}):")
            for err in errors[:10]:
                arcpy.AddWarning(f"  • {err}")
            if len(errors) > 10:
                arcpy.AddWarning(f"  • ... i {len(errors) - 10} dalszych.")

        arcpy.AddMessage("\nZakończono pobieranie turbin wiatrowych i stref wyłączonych!")
