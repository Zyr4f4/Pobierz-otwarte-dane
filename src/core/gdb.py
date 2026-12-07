# -*- coding: utf-8 -*-
"""Wspólne operacje na geobazie i warstwach ArcPy."""

import json
import os
import re
import tempfile

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.utils import add_fields_bulk, union_geometries


def _is_geodatabase_workspace(ws_path):
    if not ws_path:
        return False
    low = str(ws_path).strip().lower()
    if low.endswith((".gdb", ".sde")) or low == "memory":
        return True
    if arcpy is not None:
        try:
            desc = arcpy.Describe(ws_path)
            ws_type = getattr(desc, "workspaceType", None)
            if ws_type in ("LocalDatabase", "RemoteDatabase"):
                return True
            if ws_type == "FileSystem":
                return False
        except Exception:
            pass
    return False


def default_gdb():
    """Zwraca ścieżkę do domyślnej geobazy bieżącego projektu lub workspace (z pominięciem zwykłych folderów)."""
    if arcpy is None:
        return None
    try:
        aprx = arcpy.mp.ArcGISProject("CURRENT")
        if aprx.defaultGeodatabase:
            return aprx.defaultGeodatabase
    except Exception:
        pass
    ws = getattr(getattr(arcpy, "env", None), "workspace", None) or None
    return ws if _is_geodatabase_workspace(ws) else None


def truncate_existing_fc(out_fc):
    """Bezpiecznie czyści istniejącą klasę obiektów (TruncateTable lub fallback UpdateCursor.deleteRow)."""
    if arcpy is None or not out_fc or not arcpy.Exists(out_fc):
        return False
    try:
        arcpy.management.TruncateTable(out_fc)
        return True
    except Exception:
        pass
    try:
        with arcpy.da.UpdateCursor(out_fc, ["OID@"]) as ucur:
            for _ in ucur:
                ucur.deleteRow()
        return True
    except Exception:
        return False


def ensure_feature_class(out_ws, fc_base_name, geom_type, overwrite, sr_2180):
    """Tworzy lub bezpiecznie czyści klasę obiektów (preferuje TruncateTable nad Delete)."""
    fc_name = arcpy.ValidateTableName(fc_base_name, out_ws)
    out_fc = os.path.join(out_ws, fc_name)

    if arcpy.Exists(out_fc):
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
                arcpy.management.Delete(out_fc)
                arcpy.management.CreateFeatureclass(out_ws, fc_name, geom_type, spatial_reference=sr_2180)
        return out_fc

    arcpy.management.CreateFeatureclass(out_ws, fc_name, geom_type, spatial_reference=sr_2180)
    return out_fc


def refresh_feature_class_indexes(fc_path):
    """Przelicza zasięg klasy obiektów i odbudowuje indeks przestrzenny po masowym zapisie InsertCursor."""
    if arcpy is None or not fc_path or not arcpy.Exists(fc_path):
        return (False, False)
    extent_ok = False
    index_ok = False
    try:
        arcpy.management.RecalculateFeatureClassExtent(fc_path)
        extent_ok = True
    except Exception:
        pass
    try:
        arcpy.management.AddSpatialIndex(fc_path)
        index_ok = True
    except Exception:
        pass
    return (extent_ok, index_ok)


def refresh_map_layer(lyr):
    """Wymusza odświeżenie warstwy i wyczyszczenie jej pamięci podręcznej wyświetlania w widoku mapy."""
    if arcpy is None or lyr is None:
        return False
    refresh_fn = getattr(arcpy, "RefreshLayer", None)
    if callable(refresh_fn):
        try:
            refresh_fn(lyr)
            return True
        except Exception:
            lyr_name = getattr(lyr, "name", None)
            if lyr_name:
                try:
                    refresh_fn(lyr_name)
                    return True
                except Exception:
                    pass
    cp = getattr(lyr, "connectionProperties", None)
    update_fn = getattr(lyr, "updateConnectionProperties", None)
    if cp and callable(update_fn):
        try:
            update_fn(cp, cp, validate=False)
            return True
        except Exception:
            pass
    return False


def _layer_matches_target(lyr, target_names, norm_fc_path):
    if getattr(lyr, "name", None) in target_names:
        return True
    try:
        ds = getattr(lyr, "dataSource", None)
        if ds and os.path.normcase(os.path.abspath(ds)) == norm_fc_path:
            return True
    except Exception:
        pass
    return False


def add_layer_to_map(fc_path, display_name=None):
    """Bezpiecznie dodaje klasę obiektów do aktywnej mapy (odświeżając indeksy, zasięg i cache wyświetlania)."""
    if arcpy is None or not fc_path or not arcpy.Exists(fc_path):
        return None
    refresh_feature_class_indexes(fc_path)
    try:
        aprx = arcpy.mp.ArcGISProject("CURRENT")
        active_map = aprx.activeMap
        if not active_map:
            return None

        fc_name = os.path.basename(fc_path)
        target_names = {fc_name}
        if display_name:
            target_names.add(display_name)
        norm_fc_path = os.path.normcase(os.path.abspath(fc_path))

        valid_layers = []
        for lyr in active_map.listLayers():
            if getattr(lyr, "isGroupLayer", False):
                continue
            if not _layer_matches_target(lyr, target_names, norm_fc_path):
                continue
            if getattr(lyr, "isBroken", False):
                try:
                    active_map.removeLayer(lyr)
                except Exception:
                    pass
            else:
                valid_layers.append(lyr)

        if valid_layers:
            for lyr in valid_layers:
                refresh_map_layer(lyr)
            return valid_layers[0]

        added = active_map.addDataFromPath(fc_path)
        if not added:
            return None
        added_list = list(added) if isinstance(added, (list, tuple)) else [added]
        for lyr in added_list:
            if display_name:
                try:
                    lyr.name = display_name
                except Exception:
                    pass
            refresh_map_layer(lyr)
        return added_list[0] if added_list else None
    except Exception:
        pass
    return None


_DEFAULT_LAYER_PALETTE = (
    (78, 121, 167),
    (242, 142, 43),
    (225, 87, 89),
    (118, 183, 178),
    (89, 161, 79),
    (237, 201, 72),
    (176, 122, 161),
    (255, 157, 167),
    (156, 117, 95),
    (186, 176, 172),
)


def _infer_geom_type(fc_path, explicit_geom_type=None):
    if explicit_geom_type:
        up = str(explicit_geom_type).strip().upper()
        if up in ("POLYGON", "POLYLINE", "POINT"):
            return up
        if up == "MULTIPOINT":
            return "POINT"

    stem = os.path.splitext(os.path.basename(str(fc_path or "")))[0].upper()
    if stem.endswith("_A"):
        return "POLYGON"
    if stem.endswith("_L"):
        return "POLYLINE"
    if stem.endswith("_P"):
        return "POINT"

    if arcpy is not None and fc_path:
        try:
            stype = str(getattr(arcpy.Describe(fc_path), "shapeType", "") or "").upper()
            if stype in ("POLYGON", "POLYLINE", "POINT"):
                return stype
            if stype == "MULTIPOINT":
                return "POINT"
        except Exception:
            pass
    return "POLYGON"


def _pick_layer_colors(geom_type, fc_name, color_idx):
    upper = str(fc_name or "").upper()
    m = re.search(r"O[TK]_([A-Z0-9]+)_[ALP]$", upper)
    cls_tag = m.group(1) if m else upper

    if geom_type == "POLYGON":
        if cls_tag in ("ADJA", "ADMS"):
            return (70, 70, 70, 100), (255, 255, 255, 0), 1.0
        if cls_tag in ("PTWP", "OIMK", "OISZ"):
            return (110, 170, 215, 100), (165, 210, 245, 75), 0.7
        if cls_tag in ("PTLZ", "PTRK", "PTTR", "PTUT") or cls_tag.startswith("TC"):
            return (110, 155, 95, 100), (175, 215, 155, 65), 0.6
        if cls_tag in ("BUBD", "PTZB") or cls_tag.startswith("KU"):
            return (145, 105, 95, 100), (215, 175, 160, 75), 0.7
        r, g, b = _DEFAULT_LAYER_PALETTE[color_idx % len(_DEFAULT_LAYER_PALETTE)]
        return (max(0, r - 45), max(0, g - 45), max(0, b - 45), 100), (r, g, b, 65), 0.7

    if geom_type == "POLYLINE":
        if cls_tag.startswith("SW"):
            return (40, 125, 200, 100), None, 1.3
        if cls_tag in ("SKDR", "SKJZ"):
            return (210, 95, 45, 100), None, 1.2
        if cls_tag == "SKTR":
            return (75, 75, 75, 100), None, 1.3
        if cls_tag.startswith("SU"):
            return (140, 85, 155, 100), None, 1.0
        r, g, b = _DEFAULT_LAYER_PALETTE[color_idx % len(_DEFAULT_LAYER_PALETTE)]
        return (r, g, b, 100), None, 1.1

    r, g, b = _DEFAULT_LAYER_PALETTE[color_idx % len(_DEFAULT_LAYER_PALETTE)]
    return (45, 45, 45, 100), (r, g, b, 100), 0.7


def _build_cim_simple_renderer(geom_type, fc_name, color_idx):
    stroke_rgba, fill_rgba, width = _pick_layer_colors(geom_type, fc_name, color_idx)

    if geom_type == "POLYLINE":
        symbol = {
            "type": "CIMLineSymbol",
            "symbolLayers": [
                {
                    "type": "CIMSolidStroke",
                    "enable": True,
                    "capStyle": "Round",
                    "joinStyle": "Round",
                    "lineStyle3D": "Strip",
                    "miterLimit": 10,
                    "width": width,
                    "color": {"type": "CIMRGBColor", "values": list(stroke_rgba)},
                }
            ],
        }
    elif geom_type == "POINT":
        symbol = {
            "type": "CIMPointSymbol",
            "symbolLayers": [
                {
                    "type": "CIMVectorMarker",
                    "enable": True,
                    "anchorPointUnits": "Relative",
                    "dominantSizeAxis3D": "Z",
                    "size": 5,
                    "billboardMode3D": "FaceNearPlane",
                    "frame": {"xmin": -2, "ymin": -2, "xmax": 2, "ymax": 2},
                    "markerGraphics": [
                        {
                            "type": "CIMMarkerGraphic",
                            "geometry": {
                                "curveRings": [
                                    [
                                        [1.2246467991473532e-16, 2],
                                        {"a": [[1.2246467991473532e-16, 2], [0, 0], 0, 1]},
                                    ]
                                ]
                            },
                            "symbol": {
                                "type": "CIMPolygonSymbol",
                                "symbolLayers": [
                                    {
                                        "type": "CIMSolidStroke",
                                        "enable": True,
                                        "capStyle": "Round",
                                        "joinStyle": "Round",
                                        "lineStyle3D": "Strip",
                                        "miterLimit": 10,
                                        "width": width,
                                        "color": {"type": "CIMRGBColor", "values": list(stroke_rgba)},
                                    },
                                    {
                                        "type": "CIMSolidFill",
                                        "enable": True,
                                        "color": {"type": "CIMRGBColor", "values": list(fill_rgba)},
                                    },
                                ],
                            },
                        }
                    ],
                }
            ],
        }
    else:
        symbol = {
            "type": "CIMPolygonSymbol",
            "symbolLayers": [
                {
                    "type": "CIMSolidStroke",
                    "enable": True,
                    "capStyle": "Round",
                    "joinStyle": "Round",
                    "lineStyle3D": "Strip",
                    "miterLimit": 10,
                    "width": width,
                    "color": {"type": "CIMRGBColor", "values": list(stroke_rgba)},
                },
                {
                    "type": "CIMSolidFill",
                    "enable": True,
                    "color": {"type": "CIMRGBColor", "values": list(fill_rgba)},
                },
            ],
        }

    return {
        "type": "CIMSimpleRenderer",
        "patch": "Default",
        "symbol": {
            "type": "CIMSymbolReference",
            "symbol": symbol,
        },
    }


def _build_group_lyrx_doc(group_name, layer_specs):
    """Buduje dokument CIMLayerDocument (.lyrx) dla grupy warstw FileGDB (kolejność w layer_specs: spód -> wierzch)."""
    if not group_name or not layer_specs:
        return None

    normalized = []
    for item in layer_specs:
        fc_path = item[0]
        disp_name = item[1]
        explicit_geom = item[2] if len(item) > 2 else None
        abs_fc = os.path.abspath(str(fc_path))
        gdb_dir = os.path.dirname(abs_fc)
        if not gdb_dir.lower().endswith(".gdb"):
            return None
        fc_name = os.path.basename(abs_fc)
        geom_type = _infer_geom_type(abs_fc, explicit_geom)
        normalized.append((gdb_dir, fc_name, disp_name, geom_type))

    # W CIMGroupLayer.layers indeks 0 znajduje się na górze drzewa warstw w TOC (odwrotnie niż dodawanie "TOP")
    ordered = list(reversed(normalized))
    group_uri = "CIMPATH=Map/gugik_group.json"
    sublayer_uris = []
    feature_defs = []

    for idx, (gdb_dir, fc_name, disp_name, geom_type) in enumerate(ordered):
        layer_uri = f"CIMPATH=Map/gugik_layer_{idx}.json"
        sublayer_uris.append(layer_uri)
        feature_defs.append(
            {
                "type": "CIMFeatureLayer",
                "name": str(disp_name),
                "uRI": layer_uri,
                "useSourceMetadata": True,
                "expanded": True,
                "layerType": "Operational",
                "showLegends": True,
                "visibility": True,
                "displayCacheType": "Permanent",
                "maxDisplayCacheAge": 5,
                "showPopups": True,
                "serviceLayerID": -1,
                "refreshRate": -1,
                "refreshRateUnit": "esriTimeUnitsSeconds",
                "blendingMode": "Alpha",
                "allowDrapingOnIntegratedMesh": True,
                "autoGenerateFeatureTemplates": True,
                "featureTable": {
                    "type": "CIMFeatureTable",
                    "editable": True,
                    "dataConnection": {
                        "type": "CIMStandardDataConnection",
                        "workspaceConnectionString": f"DATABASE={gdb_dir}",
                        "workspaceFactory": "FileGDB",
                        "dataset": fc_name,
                        "datasetType": "esriDTFeatureClass",
                    },
                },
                "renderer": _build_cim_simple_renderer(geom_type, fc_name, idx),
            }
        )

    group_def = {
        "type": "CIMGroupLayer",
        "name": str(group_name),
        "uRI": group_uri,
        "useSourceMetadata": True,
        "expanded": True,
        "layerType": "Operational",
        "showLegends": True,
        "visibility": True,
        "displayCacheType": "Permanent",
        "maxDisplayCacheAge": 5,
        "showPopups": True,
        "serviceLayerID": -1,
        "refreshRate": -1,
        "refreshRateUnit": "esriTimeUnitsSeconds",
        "blendingMode": "Alpha",
        "allowDrapingOnIntegratedMesh": True,
        "sublayerVisibilityMode": "Independent",
        "layers": sublayer_uris,
    }

    return {
        "type": "CIMLayerDocument",
        "version": "2.9.0",
        "build": 32739,
        "layers": [group_uri],
        "layerDefinitions": [group_def] + feature_defs,
    }


def add_group_layers_to_map(group_name, layer_specs, messages=None):
    """Szybko dodaje grupę warstw do aktywnej mapy (atomowo przez .lyrx dla FileGDB lub MakeFeatureLayer)."""
    if arcpy is None or not group_name or not layer_specs:
        return None
    try:
        aprx = arcpy.mp.ArcGISProject("CURRENT")
        active_map = aprx.activeMap
    except Exception:
        return None
    if not active_map:
        return None

    # Ścieżka #1: atomowe wczytanie całej grupy przez tymczasowy plik .lyrx (1 odświeżenie TOC/widoku)
    lyrx_doc = _build_group_lyrx_doc(group_name, layer_specs)
    layer_file_cls = getattr(arcpy.mp, "LayerFile", None)
    add_layer_fn = getattr(active_map, "addLayer", None)
    if lyrx_doc is not None and callable(layer_file_cls) and callable(add_layer_fn):
        try:
            with tempfile.TemporaryDirectory(prefix="gugik_lyrx_") as tmpd:
                lyrx_path = os.path.join(tmpd, "group.lyrx")
                with open(lyrx_path, "w", encoding="utf-8") as fh:
                    json.dump(lyrx_doc, fh, ensure_ascii=False)
                lf = layer_file_cls(lyrx_path)
                added = add_layer_fn(lf, "TOP")
            group_layer = added[0] if isinstance(added, (list, tuple)) and added else added
            if group_layer is not None:
                if messages is not None:
                    messages.addMessage(
                        f"Utworzono grupę '{group_name}' i dodano {len(layer_specs)} warstw do mapy."
                    )
                return group_layer
        except Exception:
            pass

    # Ścieżka #2: fallback bez addDataFromPath na root mapy (MakeFeatureLayer -> addLayerToGroup)
    try:
        group_layer = active_map.createGroupLayer(group_name)
        group_layer.visible = False
        make_fl = getattr(getattr(arcpy, "management", None), "MakeFeatureLayer", None)
        for item in layer_specs:
            fc_path, disp_name = item[0], item[1]
            added_to_group = False
            if callable(make_fl):
                try:
                    res = make_fl(fc_path, disp_name)
                    lyr_obj = res.getOutput(0) if hasattr(res, "getOutput") else res
                    if lyr_obj is not None:
                        active_map.addLayerToGroup(group_layer, lyr_obj, "TOP")
                        added_to_group = True
                except Exception:
                    added_to_group = False

            if not added_to_group:
                added_lyr = active_map.addDataFromPath(fc_path)
                if added_lyr is not None:
                    added_lyr.name = disp_name
                    active_map.addLayerToGroup(group_layer, added_lyr, "TOP")
                    active_map.removeLayer(added_lyr)

        group_layer.visible = True
        if messages is not None:
            messages.addMessage(
                f"Utworzono grupę '{group_name}' i włączono widoczność warstw."
            )
        return group_layer
    except Exception as map_err:
        if messages is not None:
            messages.addWarningMessage(f"Nie udało się dodać warstw do mapy: {map_err}")
    return None
