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


class PobierzPrzejazdyKolejoweImpl(object):
    """
    Pobiera informacje o przejazdach kolejowo-drogowych z usługi WFS GUGiK
    (https://mapy.geoportal.gov.pl/wss/service/wfs/sdi/Przejazdy)
    dla obszaru wskazanego warstwą poligonową lub narysowanego ołówkiem.

    Usługa udostępnia warstwy podzielone według zarządców / operatorów sieci kolejowej.
    Domyślnie narzędzie pobiera dane dla wszystkich operatorów i zapisuje je do jednej
    wspólnej warstwy punktowej w geobazie (z atrybutem OPERATOR), z możliwością
    filtrowania do wskazanego operatora lub zapisu do osobnych klas obiektów.
    """

    WFS_URL = "https://mapy.geoportal.gov.pl/wss/service/wfs/sdi/Przejazdy"
    BATCH_SIZE = 1000

    OPERATORS = [
        {"typename": "ms:PKP_PLK", "raw_name": "PKP_PLK", "title": "PKP PLK"},
        {"typename": "ms:PKP_LHS_Sp_z_o_o", "raw_name": "PKP_LHS_Sp_z_o_o", "title": "PKP LHS Sp. z o. o."},
        {"typename": "ms:KPK_LK_Sp_z_o_o", "raw_name": "KPK_LK_Sp_z_o_o", "title": "KPK-LK Sp. z o. o."},
        {"typename": "ms:MB_Infrastruktura_sp_z_o_o", "raw_name": "MB_Infrastruktura_sp_z_o_o", "title": "MB Infrastruktura sp. z o. o."},
        {"typename": "ms:DSDiK_Wroclaw", "raw_name": "DSDiK_Wroclaw", "title": "DSDiK Wrocław"},
        {"typename": "ms:PMT_Linie_Kolejowe_Sp_z_o_o", "raw_name": "PMT_Linie_Kolejowe_Sp_z_o_o", "title": "PMT Linie Kolejowe Sp. z o.o."},
        {"typename": "ms:EUROTERMINAL_SLAWKOW_Sp_z_o_o", "raw_name": "EUROTERMINAL_SLAWKOW_Sp_z_o_o", "title": "EUROTERMINAL SŁAWKÓW Sp. z o. o."},
        {"typename": "ms:Infra_SILESIA_S_A", "raw_name": "Infra_SILESIA_S_A", "title": "Infra SILESIA S.A."},
        {"typename": "ms:Jastrzebska_Spolka_Kolejowa_Sp_z_o_o", "raw_name": "Jastrzebska_Spolka_Kolejowa_Sp_z_o_o", "title": "Jastrzębska Spółka Kolejowa Sp. z o.o."},
        {"typename": "ms:Warszawska_Kolej_Dojazdowa_sp_z_o_o", "raw_name": "Warszawska_Kolej_Dojazdowa_sp_z_o_o", "title": "Warszawska Kolej Dojazdowa sp. z o.o."},
        {"typename": "ms:PGNiG_TERMIKA_SA", "raw_name": "PGNiG_TERMIKA_SA", "title": "PGNiG TERMIKA SA"},
        {"typename": "ms:PKP_SKM_w_Trojmiescie_Sp_z_o_o", "raw_name": "PKP_SKM_w_Trojmiescie_Sp_z_o_o", "title": "PKP SKM w Trójmieście Sp. z o.o."},
        {"typename": "ms:CARGOTOR_Sp_z_o_o", "raw_name": "CARGOTOR_Sp_z_o_o", "title": "CARGOTOR Sp. z o.o."},
    ]

    # Konfiguracja pól tabeli atrybutów:
    # (nazwa_pola, typ_arcpy, alias, dlugosc_tekstu, tag_xml)
    FIELDS_CONFIG = [
        ("OPERATOR", "TEXT", "Operator kolejowy", 150, None),
        ("OGR_FID", "LONG", "Identyfikator OGR (FID)", None, "OGR_FID"),
        ("GML_ID", "TEXT", "Identyfikator GML", 100, "GML_ID"),
        ("NAZWA", "TEXT", "Numer / Nazwa przejazdu", 100, "NAZWA"),
        ("KATEGORIA", "TEXT", "Kategoria przejazdu", 50, "KATEGORIA"),
        ("STAC_SZLAK", "TEXT", "Stacja / szlak", 100, "STAC_SZLAK"),
        ("IDDE", "TEXT", "Jednostka organizacyjna (IDDE)", 200, "IDDE"),
        ("SEARCH", "TEXT", "Wyszukiwanie (SEARCH)", 100, "SEARCH"),
    ]

    DEFAULT_FC_NAME = "Przejazdy_kolejowe"

    # ------------------------------------------------------------------
    # Parametry narzędzia
    # ------------------------------------------------------------------
    def getParameterInfo(self):
        if arcpy is None:
            return []
        # 0. Obszar (ołówek lub warstwa poligonowa)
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

        # 1. Checkbox: wybór konkretnego operatora (domyślnie odznaczony -> wszyscy)
        param_filter_operator = arcpy.Parameter(
            displayName="Wybierz konkretnego operatora (domyślnie: wszyscy)",
            name="filter_operator",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_filter_operator.value = False

        # 2. Lista operatorów (aktywna tylko gdy param_filter_operator == True)
        param_operatorzy = arcpy.Parameter(
            displayName="Operator sieci kolejowej",
            name="wybrani_operatorzy",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            multiValue=True
        )
        operator_titles = [op["title"] for op in self.OPERATORS]
        param_operatorzy.filter.list = operator_titles
        param_operatorzy.value = ["PKP PLK"]
        param_operatorzy.enabled = False

        # 3. Zapis do osobnych warstw w geobazie
        param_split = arcpy.Parameter(
            displayName="Zapisz jako osobne warstwy dla każdego operatora",
            name="split_layers",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_split.value = False

        # 4. Geobaza docelowa
        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa (domyślnie: geobaza projektu)",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input"
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        default_gdb = self._default_gdb()
        if default_gdb:
            param_out_ws.value = default_gdb

        # 5. Nadpisz istniejące warstwy
        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejące warstwy w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = False

        # 6. Wynik (ukryty)
        param_derived = arcpy.Parameter(
            displayName="Wynikowa warstwa (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output"
        )

        return [
            param_geom,
            param_filter_operator,
            param_operatorzy,
            param_split,
            param_out_ws,
            param_overwrite,
            param_derived
        ]

    def updateParameters(self, p):
        if not p:
            return

        # Aktywacja / deaktywacja listy operatorów w zależności od checkboxa
        if len(p) > 2:
            is_filter_enabled = bool(p[1].value)
            p[2].enabled = is_filter_enabled
            if is_filter_enabled and not p[2].value:
                p[2].value = ["PKP PLK"]

        # Domyślna geobaza, jeśli pole jest puste
        if len(p) > 4 and not p[4].valueAsText:
            default_gdb = self._default_gdb()
            if default_gdb:
                p[4].value = default_gdb

    def updateMessages(self, p):
        if not p:
            return
        # Jeśli checkbox jest zaznaczony, musi być wybrany co najmniej jeden operator
        if len(p) > 2 and bool(p[1].value):
            val = p[2].values if hasattr(p[2], "values") else p[2].valueAsText
            if not val:
                p[2].setErrorMessage("Wybierz co najmniej jednego operatora sieci kolejowej.")

    # ------------------------------------------------------------------
    # Metody pomocnicze
    # ------------------------------------------------------------------
    @staticmethod
    def _default_gdb():
        return default_gdb()

    @classmethod
    def _resolve_operators(cls, filter_enabled, selected_raw):
        """Zwraca listę słowników operatorów do pobrania."""
        if not filter_enabled:
            return list(cls.OPERATORS)

        if not selected_raw:
            return list(cls.OPERATORS)

        normalized_inputs = set()
        for item in selected_raw:
            s = str(item).strip().strip("'\"")
            if s:
                normalized_inputs.add(s)

        matched = []
        for op in cls.OPERATORS:
            if (
                op["title"] in normalized_inputs
                or op["raw_name"] in normalized_inputs
                or op["typename"] in normalized_inputs
            ):
                matched.append(op)

        return matched if matched else list(cls.OPERATORS)

    @classmethod
    def _parse_geometry(cls, elem):
        """
        Parsuje geometrię GML punktu do krotki (easting, northing).
        W standardzie EPSG:2180 URN oś 1 to Northing (Y), oś 2 to Easting (X).
        """
        point_elem = elem.find(".//{*}Point")
        if point_elem is not None:
            srs_name = (point_elem.attrib.get("srsName") or elem.attrib.get("srsName") or "").lower()
            is_urn = ("urn:ogc" in srs_name or "opengis.net/def/crs" in srs_name or not srs_name)
            pos_elem = point_elem.find(".//{*}pos")
            if pos_elem is not None and pos_elem.text:
                parts = pos_elem.text.strip().split()
                if len(parts) >= 2:
                    try:
                        c1, c2 = float(parts[0]), float(parts[1])
                        return (c2, c1) if is_urn else (c1, c2)
                    except ValueError:
                        pass
            coords_elem = point_elem.find(".//{*}coordinates")
            if coords_elem is not None and coords_elem.text:
                parts = coords_elem.text.strip().replace(" ", ",").split(",")
                parts = [p for p in parts if p]
                if len(parts) >= 2:
                    try:
                        c1, c2 = float(parts[0]), float(parts[1])
                        return (c2, c1) if is_urn else (c1, c2)
                    except ValueError:
                        pass
        return None

    def _fetch_page(self, type_name, bbox, start_index):
        url_params = {
            "SERVICE": "WFS",
            "REQUEST": "GetFeature",
            "VERSION": "2.0.0",
            "TYPENAMES": type_name,
            "COUNT": str(self.BATCH_SIZE),
            "STARTINDEX": str(start_index)
        }
        if bbox:
            xmin, ymin, xmax, ymax = bbox
            # Kolejność osi dla URN EPSG::2180 to Northing (Y), Easting (X)
            url_params["BBOX"] = f"{ymin},{xmin},{ymax},{xmax},urn:ogc:def:crs:EPSG::2180"

        req_url = f"{self.WFS_URL}?{urllib.parse.urlencode(url_params)}"
        return HttpClient.fetch_bytes(req_url, timeout=60)

    def _ensure_fc(self, out_ws, fc_base_name, overwrite, sr_2180):
        """
        Tworzy lub czyści klasę obiektów oraz zapewnia poprawność pól.
        Przy overwrite czyszczone są wiersze tabeli (TruncateTable) zamiast kasowania
        samej klasy obiektów, dzięki czemu warstwy załadowane w oknie mapy nie tracą
        źródła danych i nie wyświetlają czerwonego wykrzyknika.
        """
        fc_name = arcpy.ValidateTableName(fc_base_name, out_ws)
        out_fc = os.path.join(out_ws, fc_name)

        if arcpy.Exists(out_fc):
            # Usunięcie niepotrzebnej kolumny WARSTWA_WFS, jeśli istniała z poprzedniej wersji
            existing_fields = {f.name.upper() for f in arcpy.ListFields(out_fc)}
            if "WARSTWA_WFS" in existing_fields:
                try:
                    arcpy.management.DeleteField(out_fc, "WARSTWA_WFS")
                except Exception:
                    pass

            if overwrite:
                truncated = False
                try:
                    arcpy.management.TruncateTable(out_fc)
                    truncated = True
                except Exception:
                    truncated = False

                if not truncated:
                    try:
                        with arcpy.da.UpdateCursor(out_fc, ["OID@"]) as ucur:
                            for _ in ucur:
                                ucur.deleteRow()
                        truncated = True
                    except Exception:
                        truncated = False

                if not truncated:
                    try:
                        arcpy.management.Delete(out_fc)
                    except Exception:
                        pass
                    arcpy.management.CreateFeatureclass(out_ws, fc_name, "POINT", spatial_reference=sr_2180)

            # Zapewnienie istnienia wszystkich wymaganych pól
            updated_fields = {f.name.upper() for f in arcpy.ListFields(out_fc)}
            missing_specs = [
                (f_name, f_type, f_alias, f_len)
                for f_name, f_type, f_alias, f_len, _tag in self.FIELDS_CONFIG
                if f_name.upper() not in updated_fields
            ]
            if missing_specs:
                add_fields_bulk(out_fc, missing_specs)

        else:
            arcpy.management.CreateFeatureclass(out_ws, fc_name, "POINT", spatial_reference=sr_2180)
            specs = [(f_name, f_type, f_alias, f_len) for f_name, f_type, f_alias, f_len, _tag in self.FIELDS_CONFIG]
            add_fields_bulk(out_fc, specs)

        return out_fc

    # ------------------------------------------------------------------
    # Wykonanie narzędzia
    # ------------------------------------------------------------------
    def execute(self, p, messages):
        check_for_updates(messages)
        in_features = p[0].value
        filter_enabled = bool(p[1].value)

        raw_operators = []
        if hasattr(p[2], "values") and p[2].values:
            raw_operators = [str(v).strip().strip("'\"") for v in p[2].values]
        elif p[2].valueAsText:
            raw_operators = [v.strip().strip("'\"") for v in p[2].valueAsText.split(";") if v.strip()]

        target_operators = self._resolve_operators(filter_enabled, raw_operators)
        if not target_operators:
            arcpy.AddError("Nie wybrano żadnego prawidłowego operatora sieci kolejowej.")
            return

        split_layers = bool(p[3].value)
        out_ws = p[4].valueAsText or self._default_gdb()
        if not out_ws:
            arcpy.AddError("Nie wskazano geobazy docelowej, a projekt nie ma domyślnej geobazy.")
            return

        overwrite = bool(p[5].value)
        sr_2180 = arcpy.SpatialReference(2180)

        # --- Walidacja i przygotowanie geometrii obszaru ---
        if not in_features:
            arcpy.AddError("Wskaż obszar na mapie lub wybierz warstwę poligonową.")
            return

        try:
            desc = arcpy.Describe(in_features)
            shape_type = getattr(desc, "shapeType", "Polygon")
            src_sr = getattr(desc, "spatialReference", None)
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
        arcpy.AddMessage(f"Geobaza docelowa: {out_ws}")
        arcpy.AddMessage(
            f"Obszar pobierania: BBOX ({bbox[0]:.1f}, {bbox[1]:.1f}) - ({bbox[2]:.1f}, {bbox[3]:.1f}), "
            f"powierzchnia: {input_geom.area / 1e6:.2f} km²"
        )
        arcpy.AddMessage(
            f"Liczba operatorów do przeszukania: {len(target_operators)} "
            f"({'pojedyncza warstwa zbiorcza' if not split_layers else 'osobne warstwy'})"
        )

        total_ops = len(target_operators)
        arcpy.SetProgressor("step", "Pobieranie danych o przejazdach kolejowych...", 0, total_ops * 2, 1)

        # Odczyt istniejących ID przy trybie dopisywania (bez przedwczesnego tworzenia/czyszczenia pustych klas)
        target_fc_names = {}
        processed_existing_ids = {}

        if not split_layers:
            fc_name = arcpy.ValidateTableName(self.DEFAULT_FC_NAME, out_ws)
            combined_fc = os.path.join(out_ws, fc_name)
            target_fc_names["_COMBINED_"] = self.DEFAULT_FC_NAME
            existing_set = set()
            if not overwrite and arcpy.Exists(combined_fc):
                try:
                    with arcpy.da.SearchCursor(combined_fc, ["OPERATOR", "OGR_FID"]) as sc:
                        for r in sc:
                            existing_set.add((r[0], r[1]))
                except Exception:
                    pass
            processed_existing_ids["_COMBINED_"] = existing_set
        else:
            for op in target_operators:
                raw_fc_name = f"Przejazdy_{op['raw_name']}"
                fc_name = arcpy.ValidateTableName(raw_fc_name, out_ws)
                fc = os.path.join(out_ws, fc_name)
                target_fc_names[op["typename"]] = raw_fc_name
                existing_set = set()
                if not overwrite and arcpy.Exists(fc):
                    try:
                        with arcpy.da.SearchCursor(fc, ["OGR_FID"]) as sc:
                            for r in sc:
                                existing_set.add(r[0])
                    except Exception:
                        pass
                processed_existing_ids[op["typename"]] = existing_set

        # Kolumny wstawiane za pomocą InsertCursor
        insert_field_names = ["SHAPE@"] + [f[0] for f in self.FIELDS_CONFIG]
        field_max_lens = {f[0]: f[3] for f in self.FIELDS_CONFIG if f[3]}
        ensured_fcs = {}

        created_fcs = set()
        step = 0
        errors = []
        grand_total_saved = 0
        cancelled = False
        any_fetch_failed = False

        try:
            for op_idx, op in enumerate(target_operators, start=1):
                if HttpClient.is_cancelled():
                    raise ToolCancelled("Operacja anulowana przez użytkownika.")

                type_name = op["typename"]
                op_title = op["title"]

                arcpy.SetProgressorLabel(f"[{op_idx}/{total_ops}] Odpytywanie WFS: {op_title}...")

                fc_key = "_COMBINED_" if not split_layers else type_name
                existing_ids = processed_existing_ids[fc_key]
                seen_in_run = set()

                features_to_save = []
                start_index = 0
                page_num = 1
                skip_outside = 0
                skip_dup = 0
                last_first_sig = None
                fetch_failed = False

                for _page in range(1000):
                    if HttpClient.is_cancelled():
                        raise ToolCancelled("Operacja anulowana przez użytkownika.")

                    try:
                        data = self._fetch_page(type_name, bbox, start_index)
                    except ToolCancelled:
                        raise
                    except Exception as net_err:
                        fetch_failed = True
                        errors.append(f"{op_title}, strona {page_num}: błąd sieci: {net_err}")
                        arcpy.AddWarning(f"Błąd sieci podczas pobierania {op_title} (strona {page_num}): {net_err}")
                        break

                    try:
                        root = ET.fromstring(data)
                    except Exception as xml_err:
                        fetch_failed = True
                        errors.append(f"{op_title}, strona {page_num}: błąd parsowania XML: {xml_err}")
                        break

                    # Sprawdzenie raportu błędów WFS
                    wfs_err = check_wfs_exception(root)
                    if wfs_err:
                        fetch_failed = True
                        errors.append(f"{op_title}: błąd serwera WFS: {wfs_err}")
                        arcpy.AddWarning(f"Serwer WFS zwrócił wyjątek dla {op_title}: {wfs_err[:250]}")
                        break

                    # Wyłuskanie obiektów z member / featureMember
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

                    for feat in member_elems:
                        coords = self._parse_geometry(feat)
                        if not coords:
                            continue

                        easting, northing = coords
                        pt = arcpy.Point(easting, northing)
                        pt_geom = arcpy.PointGeometry(pt, sr_2180)

                        # Ścisła filtracja przestrzenna względem wielokąta użytkownika
                        if not input_geom.contains(pt_geom) and not input_geom.touches(pt_geom):
                            skip_outside += 1
                            continue

                        # Parsowanie atrybutów
                        feat_dict = {}
                        for child in feat:
                            c_tag = child.tag.split("}")[-1]
                            feat_dict[c_tag] = (child.text or "").strip()

                        # Parsowanie OGR_FID do liczby całkowitej
                        raw_fid = feat_dict.get("OGR_FID")
                        ogr_fid = None
                        if raw_fid:
                            try:
                                ogr_fid = int(raw_fid)
                            except ValueError:
                                pass

                        # Sprawdzenie unikalności (zapobieganie duplikatom między stronami i w geobazie)
                        id_key = (op_title, ogr_fid) if not split_layers else ogr_fid
                        if ogr_fid is not None and (id_key in existing_ids or id_key in seen_in_run):
                            skip_dup += 1
                            continue
                        if ogr_fid is not None:
                            seen_in_run.add(id_key)

                        gml_id = feat_dict.get("GML_ID") or feat.attrib.get(
                            "{http://www.opengis.net/gml/3.2}id", ""
                        )
                        nazwa = feat_dict.get("NAZWA", "")
                        kategoria = feat_dict.get("KATEGORIA", "")
                        stac_szlak = feat_dict.get("STAC_SZLAK", "")
                        idde = feat_dict.get("IDDE", "")
                        search_val = feat_dict.get("SEARCH", "")

                        row_data = [
                            pt_geom,
                            op_title[:field_max_lens["OPERATOR"]],
                            ogr_fid,
                            gml_id[:field_max_lens["GML_ID"]],
                            nazwa[:field_max_lens["NAZWA"]],
                            kategoria[:field_max_lens["KATEGORIA"]],
                            stac_szlak[:field_max_lens["STAC_SZLAK"]],
                            idde[:field_max_lens["IDDE"]],
                            search_val[:field_max_lens["SEARCH"]],
                        ]
                        features_to_save.append((row_data, id_key))

                    start_index += len(member_elems)
                    if should_stop_wfs_pagination(root, len(member_elems), start_index, self.BATCH_SIZE):
                        break
                    page_num += 1

                step += 1
                arcpy.SetProgressorPosition(step)

                if fetch_failed:
                    any_fetch_failed = True

                # Zapis danych do warstwy
                if features_to_save:
                    if fc_key not in ensured_fcs:
                        ensured_fcs[fc_key] = self._ensure_fc(out_ws, target_fc_names[fc_key], overwrite, sr_2180)
                    out_fc = ensured_fcs[fc_key]
                    arcpy.SetProgressorLabel(f"[{op_idx}/{total_ops}] Zapisywanie {len(features_to_save)} przejazdów: {op_title}...")
                    saved_for_op = 0
                    with arcpy.da.InsertCursor(out_fc, insert_field_names) as cursor:
                        for row_data, id_key in features_to_save:
                            try:
                                cursor.insertRow(row_data)
                                saved_for_op += 1
                                if id_key is not None:
                                    existing_ids.add(id_key)
                            except Exception as ins_err:
                                errors.append(f"Zapis przejazdu {row_data[4]} ({op_title}): {ins_err}")

                    arcpy.AddMessage(f"  • {op_title}: pobrano i zapisano {saved_for_op} przejazdów.")
                    grand_total_saved += saved_for_op
                    if saved_for_op > 0:
                        created_fcs.add(out_fc)
                else:
                    arcpy.AddMessage(f"  • {op_title}: brak przejazdów w wybranym obszarze.")
                    if split_layers and overwrite and not fetch_failed:
                        fc_safe = arcpy.ValidateTableName(target_fc_names[fc_key], out_ws)
                        existing_op_fc = os.path.join(out_ws, fc_safe)
                        if truncate_existing_fc(existing_op_fc):
                            arcpy.AddMessage(f"    Wyczyszczono istniejącą warstwę (brak obiektów w obszarze): {fc_safe}")

                if skip_dup:
                    arcpy.AddMessage(f"    (pominięto {skip_dup} już wcześniej zapisanych obiektów)")

                step += 1
                arcpy.SetProgressorPosition(step)

            if not split_layers and overwrite and not any_fetch_failed and grand_total_saved == 0 and not cancelled:
                fc_safe = arcpy.ValidateTableName(target_fc_names["_COMBINED_"], out_ws)
                combined_fc = os.path.join(out_ws, fc_safe)
                if truncate_existing_fc(combined_fc):
                    arcpy.AddMessage(f"Wyczyszczono istniejącą warstwę (brak przejazdów w obszarze): {fc_safe}")

        except ToolCancelled:
            cancelled = True
            arcpy.AddWarning("Operacja przerwana przez użytkownika.")
        finally:
            try:
                arcpy.ResetProgressor()
            except Exception:
                pass

        # --- Aktualizacja / Dodanie warstw do aktywnej mapy ---
        if created_fcs:
            arcpy.SetProgressorLabel("Aktualizacja warstw w oknie mapy...")
            for fc in sorted(created_fcs):
                fc_name = os.path.basename(fc)
                if add_layer_to_map(fc):
                    arcpy.AddMessage(f"Dodano/odświeżono warstwę '{fc_name}' w aktywnym widoku mapy.")

        # Ustawienie parametru wyjściowego (derived)
        if len(p) > 6 and created_fcs:
            p[6].value = sorted(list(created_fcs))[0]

        if errors:
            arcpy.AddWarning(f"Wystąpiły ostrzeżenia ({len(errors)}):")
            for err in errors[:10]:
                arcpy.AddWarning(f"  • {err}")
            if len(errors) > 10:
                arcpy.AddWarning(f"  • ... i {len(errors) - 10} dalszych.")

        if not cancelled:
            arcpy.AddMessage(f"\nZakończono pobieranie danych o przejazdach kolejowych! Zapisano łącznie: {grand_total_saved} obiektów.")
