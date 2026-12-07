# -*- coding: utf-8 -*-
"""Zapis klas obiektów POG do geobazy, symbolizacja MRiT oraz podpinanie warstw WMS."""

import os

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.core.gdb import refresh_feature_class_indexes, refresh_map_layer
from src.utils import add_fields_bulk
from src.planowanie.pog_geo import KOLORY_STREF_POG

WMS_SERVICES = {
    "Uchwalone Plany Ogólne Gmin (WMS)": "https://mapy.geoportal.gov.pl/wss/ext/PlanyOgolneGmin",
    "Projektowane Plany Ogólne Gmin (WMS)": "https://mapy.geoportal.gov.pl/wss/ext/ProjektowanePlanyOgolneGmin",
    "Krajowa Integracja MPZP (WMS)": "https://mapy.geoportal.gov.pl/wss/ext/KrajowaIntegracjaMiejscowychPlanowZagospodarowaniaPrzestrzennego",
    "Krajowa Integracja Studiów SUiKZP (WMS)": "https://mapy.geoportal.gov.pl/wss/ext/KrajowaIntegracjaStudiowUwarunkowanIKierunkowZagospodarowaniaPrzestrzennegoGmin",
}


class POGArcGisMixin(object):
    """Integracja danych POG z ArcGIS Pro (GDB, TOC, symbolizacja, WMS)."""

    @classmethod
    def write_to_geodatabase(cls, parsed_data, out_ws, clean_gmi_tag, overwrite, messages):
        """Tworzy klasy obiektów (Feature Classes) w geobazie i zapisuje wektory z nazwą gminy."""
        if not arcpy:
            return []

        epsg = parsed_data.get("epsg", 2177)
        try:
            sr = arcpy.SpatialReference(epsg)
        except Exception:
            sr = arcpy.SpatialReference(2177)

        created_fcs = []

        for group_name, items in parsed_data.items():
            if group_name == "epsg" or not items:
                continue

            safe_tag = clean_gmi_tag
            raw_fc_name = f"POG_{safe_tag}_{group_name}" if not safe_tag.startswith("POG_") else f"{safe_tag}_{group_name}"
            fc_name = arcpy.ValidateTableName(raw_fc_name, out_ws)
            fc_path = os.path.join(out_ws, fc_name)

            is_shp = not out_ws.lower().endswith(".gdb")
            if group_name == "Strefy_Planistyczne":
                f_prof_pod = "prof_pod" if is_shp else "profilPodstawowy"
                f_prof_dod = "prof_dod" if is_shp else "profilDodatkowy"
                f_wys = "wysokosc" if is_shp else "maksWysokosc"
                f_int = "intensywn" if is_shp else "maksIntensywnosc"
                f_biol = "pow_biol" if is_shp else "minUdzialBiologiczny"
                field_specs = [
                    ("symbol", "TEXT", "Symbol strefy", 15),
                    ("nazwa", "TEXT", "Nazwa strefy", 250),
                    (f_prof_pod, "TEXT", "Profil podstawowy", 250),
                    (f_prof_dod, "TEXT", "Profil dodatkowy", 250),
                    (f_wys, "DOUBLE", "Maks. wysokość [m]", None),
                    (f_int, "DOUBLE", "Maks. intensywność", None),
                    (f_biol, "DOUBLE", "Min. udział biol. [%]", None),
                    ("gml_id", "TEXT", "Identyfikator GML", 100),
                ]
            elif group_name == "Granica_Aktu_Planowania":
                f_org = "organ" if is_shp else "organWydajacy"
                f_data = "data_uchw" if is_shp else "dataUchwalenia"
                field_specs = [
                    ("tytul", "TEXT", "Tytuł aktu", 250),
                    ("status", "TEXT", "Status aktu", 100),
                    (f_org, "TEXT", "Organ wydający", 250),
                    (f_data, "TEXT", "Data uchwalenia", 50),
                    ("teryt", "TEXT", "TERYT", 15),
                    ("gml_id", "TEXT", "Identyfikator GML", 100),
                ]
            else:
                field_specs = [
                    ("oznaczenie", "TEXT", "Oznaczenie", 50),
                    ("nazwa", "TEXT", "Nazwa", 250),
                    ("gml_id", "TEXT", "Identyfikator GML", 100),
                ]

            req_field_names = {fs[0].upper() for fs in field_specs}

            try:
                recreate_fc = True
                if arcpy.Exists(fc_path):
                    if overwrite:
                        if not is_shp:
                            try:
                                existing_sr = getattr(arcpy.Describe(fc_path).spatialReference, "factoryCode", None)
                                existing_fields = {f.name.upper() for f in arcpy.ListFields(fc_path)}
                                if existing_sr == epsg and req_field_names.issubset(existing_fields):
                                    arcpy.management.TruncateTable(fc_path)
                                    recreate_fc = False
                                    messages.addMessage(f"Wyczyszczono istniejącą warstwę: {fc_name}")
                            except Exception:
                                recreate_fc = True
                        if recreate_fc:
                            arcpy.management.Delete(fc_path)
                    else:
                        messages.addMessage(f"Warstwa {fc_name} już istnieje – pomijam nadpisywanie.")
                        created_fcs.append((fc_path, group_name))
                        continue

                if recreate_fc:
                    arcpy.management.CreateFeatureclass(
                        out_path=out_ws,
                        out_name=fc_name,
                        geometry_type="POLYGON",
                        spatial_reference=sr
                    )
                    add_fields_bulk(fc_path, field_specs)

                inserted_count = 0

                if group_name == "Strefy_Planistyczne":
                    fields = ["SHAPE@", "symbol", "nazwa", f_prof_pod, f_prof_dod, f_wys, f_int, f_biol, "gml_id"]
                    with arcpy.da.InsertCursor(fc_path, fields) as cur:
                        for item in items:
                            poly = cls._build_polygon(item.get("polys") or item.get("rings"), sr)
                            if poly:
                                p = item["props"]
                                cur.insertRow([
                                    poly,
                                    (p.get("symbol") or "")[:15],
                                    (p.get("nazwa") or "")[:250],
                                    (p.get("profilPodstawowy") or "")[:250],
                                    (p.get("profilDodatkowy") or "")[:250],
                                    p.get("maksWysokosc"),
                                    p.get("maksIntensywnosc"),
                                    p.get("minUdzialBiologiczny"),
                                    (p.get("gml_id") or "")[:100]
                                ])
                                inserted_count += 1

                elif group_name == "Granica_Aktu_Planowania":
                    fields = ["SHAPE@", "tytul", "status", f_org, f_data, "teryt", "gml_id"]
                    with arcpy.da.InsertCursor(fc_path, fields) as cur:
                        for item in items:
                            poly = cls._build_polygon(item.get("polys") or item.get("rings"), sr)
                            if poly:
                                p = item["props"]
                                cur.insertRow([
                                    poly,
                                    (p.get("tytul") or "")[:250],
                                    (p.get("status") or "")[:100],
                                    (p.get("organWydajacy") or "")[:250],
                                    (p.get("dataUchwalenia") or "")[:50],
                                    (p.get("teryt") or "")[:15],
                                    (p.get("gml_id") or "")[:100]
                                ])
                                inserted_count += 1

                else:
                    fields = ["SHAPE@", "oznaczenie", "nazwa", "gml_id"]
                    with arcpy.da.InsertCursor(fc_path, fields) as cur:
                        for item in items:
                            poly = cls._build_polygon(item.get("polys") or item.get("rings"), sr)
                            if poly:
                                p = item["props"]
                                cur.insertRow([
                                    poly,
                                    (p.get("oznaczenie") or "")[:50],
                                    (p.get("nazwa") or "")[:250],
                                    (p.get("gml_id") or "")[:100]
                                ])
                                inserted_count += 1

                created_fcs.append((fc_path, group_name))
                messages.addMessage(f"Utworzono klasę obiektów: {fc_name} ({inserted_count} obiektów)")
            except Exception as fc_err:
                messages.addWarningMessage(f"Błąd zapisu klasy obiektów {fc_name}: {fc_err}")

        return created_fcs

    @classmethod
    def _build_polygon(cls, geom_data, sr):
        if not arcpy or not geom_data:
            return None
        try:
            poly_arr = arcpy.Array()
            if isinstance(geom_data[0], dict):
                for poly in geom_data:
                    ext = cls._orient_ring(poly["exterior"], clockwise=True)
                    if len(ext) < 4:
                        continue
                    ext_arr = arcpy.Array([arcpy.Point(pt[0], pt[1]) for pt in ext])
                    poly_arr.add(ext_arr)
                    for hole in poly.get("interiors", []):
                        h_pts = cls._orient_ring(hole, clockwise=False)
                        if len(h_pts) >= 4:
                            poly_arr.add(arcpy.Array([arcpy.Point(pt[0], pt[1]) for pt in h_pts]))
            else:
                for ring in geom_data:
                    pts = cls._orient_ring(ring, clockwise=True)
                    if len(pts) >= 4:
                        poly_arr.add(arcpy.Array([arcpy.Point(pt[0], pt[1]) for pt in pts]))
            if len(poly_arr) > 0:
                return arcpy.Polygon(poly_arr, sr)
        except Exception:
            pass
        return None

    @classmethod
    def add_layers_to_active_map(cls, created_fcs, nazwa_gminy, messages):
        """Dodaje nowo utworzone klasy obiektów z zachowaniem hierarchii TOC i symbolizacji MRiT."""
        if not arcpy:
            return
        try:
            aprx = arcpy.mp.ArcGISProject("CURRENT")
            m = aprx.activeMap
            if not m:
                messages.addMessage("Brak aktywnego okna mapy – pomijam dodawanie warstw.")
                return

            labels_map = {
                "Strefy_Planistyczne": f"{nazwa_gminy} - Strefy Planistyczne",
                "Obszary_Uzupelnienia_Zabudowy_OUZ": f"{nazwa_gminy} - Obszary Uzupełnienia Zabudowy (OUZ)",
                "Obszary_Zabudowy_Srodmiejskiej_OZS": f"{nazwa_gminy} - Obszary Zabudowy Śródmiejskiej (OZS)",
                "Obszary_Standardow_Dostepnosci_OSD": f"{nazwa_gminy} - Obszary Standardów Dostępności (OSD)",
                "Granica_Aktu_Planowania": f"{nazwa_gminy} - Granica Aktu Planowania"
            }

            draw_order = {
                "Strefy_Planistyczne": 1,
                "Obszary_Standardow_Dostepnosci_OSD": 2,
                "Obszary_Zabudowy_Srodmiejskiej_OZS": 3,
                "Obszary_Uzupelnienia_Zabudowy_OUZ": 4,
                "Granica_Aktu_Planowania": 5
            }
            ordered_fcs = sorted(created_fcs, key=lambda x: draw_order.get(x[1], 10))

            for fc_path, group_name in ordered_fcs:
                disp_name = labels_map.get(group_name, f"{nazwa_gminy} - {group_name}")
                refresh_feature_class_indexes(fc_path)
                layer = m.addDataFromPath(fc_path)
                if layer:
                    try:
                        layer.name = disp_name
                    except Exception:
                        pass
                    cls.apply_layer_symbology(layer, group_name, messages)
                    refresh_map_layer(layer)
                    messages.addMessage(f"Dodano warstwę do mapy: {disp_name}")

        except Exception as e:
            messages.addWarningMessage(f"Nie udało się automatycznie dodać warstw do mapy: {e}")

    @staticmethod
    def _make_cim_obj(cls_name, cim_ver):
        """Tworzy obiekt CIM zgodny z bieżącą wersją ArcGIS Pro."""
        if arcpy is None or not hasattr(arcpy, "cim"):
            return None
        create_fn = getattr(arcpy.cim, "CreateCIMObjectFromClassName", None)
        if callable(create_fn):
            try:
                return create_fn(cls_name, cim_ver)
            except Exception:
                pass
        direct_cls = getattr(arcpy.cim, cls_name, None)
        if callable(direct_cls):
            return direct_cls()
        return None

    @classmethod
    def _set_cim_color(cls, target, rgba, cim_ver):
        """Przypisuje kolor CIMRGBColor do elementu symbolu."""
        color_obj = cls._make_cim_obj("CIMRGBColor", cim_ver)
        if color_obj is not None:
            color_obj.values = list(rgba)
            target.color = color_obj
        elif getattr(target, "color", None) is not None:
            target.color.values = list(rgba)

    @classmethod
    def _apply_cim_hatch_symbology(
        cls,
        layer,
        rotation,
        separation,
        line_rgb,
        line_width,
        outline_rgb,
        outline_width,
        dash_template=None,
    ):
        """Ustawia przezroczyste wypełnienie z obrysem oraz opcjonalne szrafowanie CIM."""
        sym = layer.symbology
        sym.updateRenderer("SimpleRenderer")
        try:
            sym.renderer.symbol.color = {"RGB": [0, 0, 0, 0]}
            sym.renderer.symbol.outlineColor = {"RGB": list(outline_rgb)}
            sym.renderer.symbol.outlineWidth = float(outline_width)
        except Exception:
            pass
        layer.symbology = sym

        if arcpy is None or not hasattr(arcpy, "cim"):
            return False
        if not (hasattr(layer, "getDefinition") and hasattr(layer, "setDefinition")):
            return False

        cim_def = None
        cim_ver = "V3"
        for ver in ("V3", "V2"):
            try:
                cim_def = layer.getDefinition(ver)
                if cim_def is not None:
                    cim_ver = ver
                    break
            except Exception:
                continue
        if cim_def is None:
            return False

        try:
            renderer = getattr(cim_def, "renderer", None)
            sym_ref = getattr(renderer, "symbol", None)
            poly_sym = getattr(sym_ref, "symbol", None)
            if poly_sym is None or not hasattr(poly_sym, "symbolLayers"):
                return False

            outline_stroke = cls._make_cim_obj("CIMSolidStroke", cim_ver)
            hatch_stroke = cls._make_cim_obj("CIMSolidStroke", cim_ver)
            hatch_line = cls._make_cim_obj("CIMLineSymbol", cim_ver)
            hatch_fill = cls._make_cim_obj("CIMHatchFill", cim_ver)
            if not all((outline_stroke, hatch_stroke, hatch_line, hatch_fill)):
                return False

            outline_stroke.enable = True
            outline_stroke.width = float(outline_width)
            cls._set_cim_color(outline_stroke, outline_rgb, cim_ver)
            if dash_template:
                dash = cls._make_cim_obj("CIMGeometricEffectDashes", cim_ver)
                if dash is not None:
                    dash.dashTemplate = list(dash_template)
                    outline_stroke.effects = [dash]

            hatch_stroke.enable = True
            hatch_stroke.width = float(line_width)
            cls._set_cim_color(hatch_stroke, line_rgb, cim_ver)

            hatch_line.symbolLayers = [hatch_stroke]

            hatch_fill.enable = True
            hatch_fill.rotation = float(rotation)
            hatch_fill.separation = float(separation)
            hatch_fill.lineSymbol = hatch_line

            poly_sym.symbolLayers = [outline_stroke, hatch_fill]
            layer.setDefinition(cim_def)
            return True
        except Exception:
            return False

    @classmethod
    def apply_layer_symbology(cls, layer, group_name, messages):
        """Nadaje oficjalną symbolizację wg Rozporządzenia MRiT."""
        if not hasattr(layer, "symbology"):
            return
        try:
            sym = layer.symbology
            if not hasattr(sym, "updateRenderer"):
                return

            if group_name == "Strefy_Planistyczne":
                sym.updateRenderer("UniqueValueRenderer")
                sym.renderer.fields = ["symbol"]
                item_rgb_map = []
                for grp in sym.renderer.groups:
                    for itm in grp.items:
                        if not itm.values:
                            continue
                        v = itm.values[0][0] if isinstance(itm.values[0], (list, tuple)) else str(itm.values[0])
                        v = str(v).strip().upper()
                        info = KOLORY_STREF_POG.get(v, KOLORY_STREF_POG["INNA"])
                        rgb = info["rgb"]
                        item_rgb_map.append((itm, rgb))
                        try:
                            itm.symbol.color = {"RGB": [rgb[0], rgb[1], rgb[2], 100]}
                            itm.symbol.outlineColor = {"RGB": [83, 83, 83, 100]}
                            itm.symbol.outlineWidth = 0.65
                        except Exception:
                            pass
                        itm.label = f"{v or 'INNA'} - {info['nazwa']}"
                layer.symbology = sym
                try:
                    layer.transparency = 40
                except Exception:
                    for itm, rgb in item_rgb_map:
                        try:
                            itm.symbol.color = {"RGB": [rgb[0], rgb[1], rgb[2], 60]}
                        except Exception:
                            pass
                    layer.symbology = sym
                messages.addMessage(" - Nadano symbolizację stref planistycznych (MRiT, przezroczystość 40%)")

            elif group_name == "Granica_Aktu_Planowania":
                sym.updateRenderer("SimpleRenderer")
                try:
                    sym.renderer.symbol.color = {"RGB": [0, 0, 0, 0]}
                    sym.renderer.symbol.outlineColor = {"RGB": [20, 20, 20, 100]}
                    sym.renderer.symbol.outlineWidth = 2.0
                except Exception:
                    pass
                layer.symbology = sym
                messages.addMessage(" - Nadano symbolizację granicy planu (obrys 2pt)")

            elif group_name == "Obszary_Uzupelnienia_Zabudowy_OUZ":
                hatched = cls._apply_cim_hatch_symbology(
                    layer,
                    rotation=90.0,
                    separation=5.5,
                    line_rgb=[83, 83, 83, 90],
                    line_width=0.6,
                    outline_rgb=[83, 83, 83, 100],
                    outline_width=0.9,
                    dash_template=[5.0, 2.5],
                )
                suffix = "szrafowanie pionowe MRiT" if hatched else "obrys MRiT"
                messages.addMessage(f" - Nadano symbolizację OUZ ({suffix})")

            elif group_name == "Obszary_Zabudowy_Srodmiejskiej_OZS":
                hatched = cls._apply_cim_hatch_symbology(
                    layer,
                    rotation=0.0,
                    separation=5.5,
                    line_rgb=[83, 83, 83, 95],
                    line_width=0.7,
                    outline_rgb=[60, 60, 60, 100],
                    outline_width=1.0,
                    dash_template=[5.0, 2.5],
                )
                suffix = "szrafowanie poziome MRiT" if hatched else "obrys MRiT"
                messages.addMessage(f" - Nadano symbolizację OZS ({suffix})")

            elif group_name == "Obszary_Standardow_Dostepnosci_OSD":
                hatched = cls._apply_cim_hatch_symbology(
                    layer,
                    rotation=45.0,
                    separation=7.0,
                    line_rgb=[0, 92, 168, 85],
                    line_width=0.6,
                    outline_rgb=[0, 77, 168, 100],
                    outline_width=1.0,
                    dash_template=[5.0, 2.5],
                )
                suffix = "szrafowanie ukośne" if hatched else "obrys"
                messages.addMessage(f" - Nadano symbolizację OSD ({suffix})")

        except Exception as e:
            messages.addMessage(f" - Informacja o stylizacji: {e}")

    @classmethod
    def add_wms_to_map(cls, wms_url, wms_name, messages):
        """Podpina usługę WMS bezpośrednio do aktywnej mapy w ArcGIS Pro."""
        if not arcpy:
            return False
        try:
            aprx = arcpy.mp.ArcGISProject("CURRENT")
            m = aprx.activeMap
            if not m:
                messages.addWarningMessage("Brak aktywnego okna mapy w projekcie – otwórz widok mapy i uruchom narzędzie ponownie.")
                return False

            clean_url = wms_url if "?" in wms_url else f"{wms_url}?service=wms&request=getcapabilities"
            candidates = [
                (clean_url, "WMS"),
                (wms_url, "WMS"),
                (clean_url, None),
                (wms_url, None)
            ]
            added = False
            last_err = None
            for path_cand, ws_type in candidates:
                try:
                    if ws_type:
                        new_lyr = m.addDataFromPath(path_cand, ws_type)
                    else:
                        new_lyr = m.addDataFromPath(path_cand)
                    if new_lyr:
                        try:
                            new_lyr.name = wms_name
                        except Exception:
                            pass
                        messages.addMessage(f"Pomyślnie dodano usługę WMS '{wms_name}' do aktywnego projektu!")
                        added = True
                        break
                except Exception as e:
                    last_err = e
                    continue

            if not added:
                raise last_err or Exception("Nie udało się nawiązać połączenia z serwerem WMS.")
            return True

        except Exception as e:
            messages.addWarningMessage(
                f"Nie udało się bezpośrednio podpiąć usługi WMS: {e}\n"
                f"Możesz dodać ją w panelu Catalog -> 'New WMS Server': {wms_url}"
            )
            return False
