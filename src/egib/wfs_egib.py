# -*- coding: utf-8 -*-
import arcpy
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from src.core.gdb import add_layer_to_map
from src.utils import HttpClient, ToolCancelled, add_fields_bulk, check_for_updates


class PobierzSkorowidzEGIBImpl(object):
    """
    Pobiera geometrie działek i/lub budynków ze Zbiorczej Usługi WFS EGiB GUGiK
    dla wskazanego obszaru. Rozbija atrybuty WFS na dedykowane kolumny tabeli.
    """

    WFS_URL = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/EGIB/WFS/UslugaZbiorcza"

    IGNORED_TAGS = {
        "boundedby", "envelope", "lowercorner", "uppercorner",
        "poslist", "polygon", "multipolygon", "surface", "multisurface",
        "exterior", "interior", "linearring", "patch", "patches",
        "polygonpatch", "geometry", "geom", "the_geom", "shape"
    }

    def getParameterInfo(self):
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Required",
            direction="Input"
        )
        try:
            param_geom.filter.list = ["Polygon", "Polyline"]
        except Exception:
            pass

        param_typ = arcpy.Parameter(
            displayName="Typ obiektów do pobrania",
            name="typ_obiektu",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_typ.filter.list = ["Działki", "Budynki"]
        param_typ.value = "Działki"

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Required",
            direction="Input"
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        try:
            if arcpy.env.workspace:
                param_out_ws.value = arcpy.env.workspace
        except Exception:
            pass

        param_out_name = arcpy.Parameter(
            displayName="Nazwa warstwy (istniejącej lub nowej)",
            name="out_name",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_out_name.value = "Pobrane_obiekty_WFS"

        param_derived = arcpy.Parameter(
            displayName="Wynikowa warstwa (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output"
        )

        return [
            param_geom, param_typ, param_out_ws,
            param_out_name, param_derived
        ]

    def updateParameters(self, p):
        pass

    def updateMessages(self, p):
        pass

    def _split_bbox(self, ext, tile_size=500.0):
        xmin, xmax = ext.XMin, ext.XMax
        ymin, ymax = ext.YMin, ext.YMax

        if xmin == xmax:
            xmin -= 2.0
            xmax += 2.0
        if ymin == ymax:
            ymin -= 2.0
            ymax += 2.0

        bboxes = []
        x = xmin
        while x < xmax:
            next_x = min(x + tile_size, xmax)
            y = ymin
            while y < ymax:
                next_y = min(y + tile_size, ymax)
                bboxes.append((x, y, next_x, next_y))
                y = next_y
            x = next_x
        return bboxes

    def _get_wfs_features(self, bbox_2180, type_name, errors, depth=0):
        xmin, ymin, xmax, ymax = bbox_2180
        bbox_param = f"{ymin},{xmin},{ymax},{xmax},urn:ogc:def:crs:EPSG::2180"

        params = {
            "service": "WFS",
            "version": "2.0.0",
            "request": "GetFeature",
            "typeNames": type_name,
            "bbox": bbox_param,
        }
        url = f"{self.WFS_URL}?{urllib.parse.urlencode(params)}"

        try:
            data = HttpClient.fetch_bytes(url, timeout=45)
        except ToolCancelled:
            raise
        except Exception as e:
            errors.append(f"Zapytanie WFS (BBOX: {bbox_param}): {e}")
            return []

        if not data:
            return []

        try:
            root = ET.fromstring(data)
        except Exception as e:
            errors.append(f"Błąd parsowania XML z WFS: {e}")
            return []

        root_tag = root.tag.split("}")[-1]
        if root_tag in ("ExceptionReport", "ServiceExceptionReport"):
            msg = " ".join(t.strip() for t in root.itertext() if t.strip())
            errors.append(f"Błąd usługi WFS EGiB: {msg[:300]}")
            return []

        raw_matched = root.attrib.get("numberMatched")
        raw_returned = root.attrib.get("numberReturned")
        matched = int(raw_matched) if raw_matched and str(raw_matched).isdigit() else None
        returned = int(raw_returned) if raw_returned and str(raw_returned).isdigit() else None

        def _ring_pts(ring_container):
            pl = ring_container.find(".//{*}posList")
            if pl is None or not pl.text:
                return []
            dim = 2
            raw_dim = pl.attrib.get("srsDimension")
            if raw_dim:
                try:
                    dim = max(2, int(raw_dim))
                except ValueError:
                    dim = 2
            coords = pl.text.strip().split()
            pts = []
            for i in range(0, len(coords) - dim + 1, dim):
                try:
                    northing, easting = float(coords[i]), float(coords[i + 1])
                    pts.append(f"{easting} {northing}")
                except ValueError:
                    continue
            return pts if len(pts) >= 3 else []

        features_data = []
        for feat in root.iter():
            local = feat.tag.split("}")[-1]
            if local in ("member", "featureMember"):
                children = list(feat)
                if not children:
                    continue
                child_elem = children[0]

                attrs = {}
                gml_id = child_elem.attrib.get("{http://www.opengis.net/gml/3.2}id") or child_elem.attrib.get("id")
                if gml_id:
                    attrs["GML_ID"] = gml_id.strip()

                wkt_geom = None
                polygons = []
                poly_nodes = child_elem.findall(".//{*}Polygon") + child_elem.findall(".//{*}PolygonPatch")
                for poly_el in poly_nodes:
                    rings = []
                    ext_el = poly_el.find("./{*}exterior") or poly_el.find("./{*}outerBoundaryIs")
                    if ext_el is not None:
                        ext_pts = _ring_pts(ext_el)
                        if ext_pts:
                            rings.append(f"({', '.join(ext_pts)})")
                    for int_el in poly_el.findall("./{*}interior") + poly_el.findall("./{*}innerBoundaryIs"):
                        int_pts = _ring_pts(int_el)
                        if int_pts:
                            rings.append(f"({', '.join(int_pts)})")
                    if rings:
                        polygons.append(f"({', '.join(rings)})")

                if len(polygons) == 1:
                    wkt_geom = f"POLYGON {polygons[0]}"
                elif len(polygons) > 1:
                    wkt_geom = f"MULTIPOLYGON ({', '.join(polygons)})"
                else:
                    pos_lists = child_elem.findall(".//{*}posList")
                    if pos_lists:
                        rings = []
                        for pl in pos_lists:
                            if not pl.text:
                                continue
                            coords = pl.text.strip().split()
                            pts = []
                            for i in range(0, len(coords) - 1, 2):
                                try:
                                    northing, easting = float(coords[i]), float(coords[i + 1])
                                    pts.append(f"{easting} {northing}")
                                except ValueError:
                                    continue
                            if len(pts) >= 3:
                                rings.append(f"(({', '.join(pts)}))")
                        if rings:
                            wkt_geom = f"POLYGON{rings[0]}" if len(rings) == 1 else f"MULTIPOLYGON({', '.join(rings)})"

                for child in child_elem.iter():
                    tag = child.tag.split("}")[-1]
                    if tag.lower() in self.IGNORED_TAGS:
                        continue
                    if not list(child) and child.text and child.text.strip():
                        attrs[tag.upper()] = child.text.strip()

                if wkt_geom:
                    features_data.append((wkt_geom, attrs))

        is_truncated = (
            (matched > returned) if (matched is not None and returned is not None)
            else (len(features_data) >= 1000 and len(features_data) % 500 == 0)
        )
        if is_truncated:
            if depth < 3 and (xmax - xmin) > 60.0 and (ymax - ymin) > 60.0:
                xm = (xmin + xmax) / 2.0
                ym = (ymin + ymax) / 2.0
                sub_features = []
                for sub_bbox in ((xmin, ymin, xm, ym), (xm, ymin, xmax, ym), (xmin, ym, xm, ymax), (xm, ym, xmax, ymax)):
                    if HttpClient.is_cancelled():
                        raise ToolCancelled()
                    sub_features.extend(self._get_wfs_features(sub_bbox, type_name, errors, depth=depth + 1))
                return sub_features
            errors.append(
                f"Kafel EGiB ({xmin:.0f},{ymin:.0f})-({xmax:.0f},{ymax:.0f}) może być ucięty po stronie serwera ({len(features_data)} ob.)."
            )

        return features_data

    RESERVED_FIELDS = {"OBJECTID", "FID", "SHAPE", "SHAPE_AREA", "SHAPE_LENGTH", "GLOBALID", "ID_OBIEKTU"}

    def _ensure_fields(self, out_fc, out_ws, field_names):
        existing_fields = {f.name.upper(): f.name for f in arcpy.ListFields(out_fc)}
        pending_specs = []
        target_names = {}
        seen_target_upper = set()

        for attr_name in field_names:
            cand = attr_name
            if cand.upper() in self.RESERVED_FIELDS:
                cand = f"WFS_{cand}"
            valid_name = arcpy.ValidateFieldName(cand, out_ws)
            val_upper = valid_name.upper()
            target_names[attr_name] = val_upper
            if val_upper not in existing_fields and val_upper not in seen_target_upper:
                seen_target_upper.add(val_upper)
                pending_specs.append([valid_name, "TEXT", valid_name, 500])
                existing_fields[val_upper] = valid_name

        if pending_specs:
            try:
                add_fields_bulk(out_fc, pending_specs)
            except Exception:
                existing_fields = {f.name.upper(): f.name for f in arcpy.ListFields(out_fc)}

        field_map = {}
        used_db_cols = set()
        for attr_name in field_names:
            val_upper = target_names[attr_name]
            db_col = existing_fields.get(val_upper)
            if db_col and db_col.upper() not in used_db_cols:
                used_db_cols.add(db_col.upper())
                field_map[attr_name] = db_col

        return field_map

    def execute(self, p, messages):
        check_for_updates(messages)
        in_features = p[0].value
        typ_obj = p[1].valueAsText
        type_name = "ms:dzialki" if "Działki" in typ_obj else "ms:budynki"

        out_ws = p[2].valueAsText
        raw_out_name = p[3].valueAsText

        safe_name = re.sub(r'[^\w]', '_', raw_out_name)
        if safe_name and safe_name[0].isdigit():
            safe_name = "L_" + safe_name

        out_name = arcpy.ValidateTableName(safe_name, out_ws)
        out_fc = os.path.join(out_ws, out_name)
        sr_2180 = arcpy.SpatialReference(2180)

        processed_ids = set()
        errors = []
        fc_created_now = not arcpy.Exists(out_fc)

        if fc_created_now:
            arcpy.CreateFeatureclass_management(out_ws, out_name, "POLYGON", spatial_reference=sr_2180)
            arcpy.management.AddField(out_fc, "ID_OBIEKTU", "TEXT", field_length=100)
            arcpy.AddMessage(f"Utworzono nową warstwę: {out_name}")
        else:
            try:
                with arcpy.da.SearchCursor(out_fc, ["ID_OBIEKTU"]) as sc:
                    for r in sc:
                        if r[0]:
                            processed_ids.add(r[0])
                arcpy.AddMessage(f"Warstwa '{out_name}' istnieje. Wczytano {len(processed_ids)} istniejących obiektów.")
            except Exception as e:
                arcpy.AddError(f"Błąd odczytu istniejącej warstwy: {e}")
                return

        src_sr = arcpy.Describe(in_features).spatialReference
        initial_count = len(processed_ids)

        arcpy.AddMessage(f"Pobieranie obiektów z WFS EGiB ({type_name})...")

        all_work_tiles = []
        with arcpy.da.SearchCursor(in_features, ["SHAPE@"]) as search_cur:
            for row in search_cur:
                input_geom = row[0]
                if not input_geom:
                    continue

                if src_sr and getattr(src_sr, "name", "Unknown") != "Unknown" and getattr(src_sr, "factoryCode", 0) != 2180:
                    try:
                        input_geom = input_geom.projectAs(sr_2180)
                    except Exception as proj_err:
                        arcpy.AddError(f"Nie można przeliczyć układu współrzędnych do EPSG:2180: {proj_err}")
                        return

                ext = input_geom.extent
                sub_bboxes = self._split_bbox(ext, tile_size=500.0)

                for bbox in sub_bboxes:
                    tile_poly = arcpy.Polygon(arcpy.Array([
                        arcpy.Point(bbox[0], bbox[1]),
                        arcpy.Point(bbox[0], bbox[3]),
                        arcpy.Point(bbox[2], bbox[3]),
                        arcpy.Point(bbox[2], bbox[1])
                    ]), sr_2180)

                    if not input_geom.disjoint(tile_poly):
                        all_work_tiles.append((bbox, input_geom))

        total_tiles = len(all_work_tiles)
        if total_tiles == 0:
            return arcpy.AddWarning("Brak kafelków do przetworzenia.")

        total_steps = total_tiles + 2
        current_step = 0
        arcpy.SetProgressor("step", f"Odpytywanie WFS EGiB (0/{total_tiles})...", 0, total_steps, 1)

        batch_rows = []
        batch_attr_keys = set()
        seen_in_run = set()
        known_field_map = {}
        field_lengths_cache = {}
        cancelled = False
        inserted_count = 0
        BATCH_FLUSH = 500

        def _flush_batch():
            nonlocal inserted_count, known_field_map, field_lengths_cache
            if not batch_rows:
                return
            if not batch_attr_keys.issubset(known_field_map.keys()):
                known_field_map = self._ensure_fields(out_fc, out_ws, sorted(set(known_field_map.keys()) | batch_attr_keys))
                field_lengths_cache = {f.name: f.length for f in arcpy.ListFields(out_fc) if f.type == "String"}

            attr_cols = sorted(known_field_map.keys())
            db_cols = [known_field_map[col] for col in attr_cols]
            insert_fields = ["SHAPE@", "ID_OBIEKTU"] + db_cols
            with arcpy.da.InsertCursor(out_fc, insert_fields) as cursor:
                for poly_geom, obj_id, attrs in batch_rows:
                    try:
                        row_vals = [poly_geom, str(obj_id)[:100]]
                        for k, col in zip(attr_cols, db_cols):
                            val = attrs.get(k)
                            if isinstance(val, str):
                                max_l = field_lengths_cache.get(col)
                                if max_l and len(val) > max_l:
                                    val = val[:max_l]
                            row_vals.append(val)
                        cursor.insertRow(row_vals)
                        inserted_count += 1
                    except Exception as ins_err:
                        errors.append(f"Błąd zapisu obiektu {obj_id}: {ins_err}")
            batch_rows.clear()
            batch_attr_keys.clear()

        try:
            try:
                for idx, (bbox, input_geom) in enumerate(all_work_tiles, start=1):
                    if HttpClient.is_cancelled():
                        cancelled = True
                        arcpy.AddWarning("Przerwano przez użytkownika.")
                        break

                    arcpy.SetProgressorLabel(f"Odpytywanie WFS EGiB [{idx}/{total_tiles}] (zapisano: {inserted_count})...")
                    try:
                        features = self._get_wfs_features(bbox, type_name, errors)
                    except ToolCancelled:
                        raise
                    except Exception as tile_err:
                        errors.append(f"Kafel [{idx}/{total_tiles}]: {tile_err}")
                        current_step += 1
                        arcpy.SetProgressorPosition(current_step)
                        continue

                    for wkt, attrs in features:
                        try:
                            poly_geom = arcpy.FromWKT(wkt, sr_2180)
                            if poly_geom and not poly_geom.disjoint(input_geom):
                                obj_id = (
                                    attrs.get("ID_DZIALKI") or
                                    attrs.get("IDDZIALKI") or
                                    attrs.get("ID_BUDYNKU") or
                                    attrs.get("IDBUDYNKU") or
                                    attrs.get("GML_ID") or
                                    "Nieznany"
                                )
                                dedup_key = obj_id if obj_id != "Nieznany" else wkt
                                if dedup_key in processed_ids or dedup_key in seen_in_run:
                                    continue

                                seen_in_run.add(dedup_key)
                                batch_attr_keys.update(attrs.keys())
                                batch_rows.append((poly_geom, obj_id, attrs))
                                if len(batch_rows) >= BATCH_FLUSH:
                                    _flush_batch()
                        except Exception as ge:
                            errors.append(f"Geometria WKT obiektu: {ge}")

                    current_step += 1
                    arcpy.SetProgressorPosition(current_step)
            except ToolCancelled:
                cancelled = True
                arcpy.AddWarning("Przerwano przez użytkownika.")

            current_step += 1
            arcpy.SetProgressorLabel("Zapisywanie pozostałych obiektów do geobazy...")
            arcpy.SetProgressorPosition(current_step)
            _flush_batch()

            arcpy.AddMessage(f"Zakończono! Łącznie pobrano i dopisano obiektów: {inserted_count}")

            if inserted_count == 0 and not cancelled:
                arcpy.AddWarning("Brak pobranych obiektów. Sprawdź stan usługi dla wybranego powiatu na stronie EZiUDP.")

            current_step += 1
            arcpy.SetProgressorLabel("Aktualizacja widoku mapy...")
            arcpy.SetProgressorPosition(current_step)

            if inserted_count > 0 or initial_count > 0:
                if add_layer_to_map(out_fc):
                    arcpy.AddMessage("Dodano/odświeżono warstwę na aktywnej mapie.")

                if len(p) > 4:
                    p[4].value = out_fc
            elif fc_created_now:
                try:
                    arcpy.management.Delete(out_fc)
                except Exception:
                    pass

            arcpy.SetProgressorPosition(total_steps)
        finally:
            arcpy.ResetProgressor()

        if errors:
            arcpy.AddWarning(f"--- Raport ostrzeżeń i błędów ({len(errors)}) ---")
            for err in errors:
                arcpy.AddWarning(f"  • {err}")

        if not cancelled:
            arcpy.AddMessage("Zakończono pomyślnie!")