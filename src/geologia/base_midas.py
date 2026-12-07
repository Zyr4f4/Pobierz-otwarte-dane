# -*- coding: utf-8 -*-
"""Wspólna baza narzędzi geologicznych pobierających dane z usługi MIDAS (PIG-PIB)."""

import concurrent.futures
import json
import os
import re
import urllib.parse

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.core.gdb import add_layer_to_map, ensure_feature_class
from src.core.teryt_ui import BaseAreaTERYTMixin, extract_teryt_code
from src.utils import (
    DownloadError,
    HttpClient,
    ToolCancelled,
    add_fields_bulk,
    check_for_updates,
    load_teryt_db,
)


class BaseMIDASTool(BaseAreaTERYTMixin):
    """Klasa bazowa narzędzi kategorii Geologia (system MIDAS PIG-PIB)."""

    MIDAS_BASE_URL = "https://cbdgmapa.pgi.gov.pl/arcgis/rest/services/midas/MapServer"
    PAGE_SIZE = 1000
    MAX_WORKERS = 4
    MAX_EXTRA_PAGES = 500

    METHOD_TERYT = "Kaskadowy wybór z listy TERYT (Województwo -> Powiat -> Gmina)"
    METHOD_ALL = "Cały kraj"
    METHOD_GEOM = "Wskaż obszar na mapie lub wybierz warstwę"

    TOOL_LABEL = ""
    TOOL_DESCRIPTION = ""
    LAYERS_CONFIG = []

    MINERAL_TYPES = (
        "Azotowy gaz ziemny",
        "Baryty",
        "Bursztyny",
        "Diatomity",
        "Dolomity",
        "Fluoryty",
        "Fosforyty",
        "Gazy ziemne",
        "Gipsy i anhydryty",
        "Gliny ceramiczne białowypalające się",
        "Gliny ceramiczne kamionkowe",
        "Gliny ogniotrwałe",
        "Kalcyt",
        "Kamienie łamane i bloczne",
        "Kredy",
        "Krzemienie",
        "Kwarce żyłowe",
        "Kwarcyty",
        "Łupki fyllitowe",
        "Łupki kwarcowe",
        "Łupki łyszczykowe",
        "Magnezyty",
        "Metan pokładów węgli (MPW)",
        "Osady glaukonitonośne",
        "Piaski formierskie",
        "Piaski i żwiry",
        "Piaski kwarcowe d/p betonów komórkowych",
        "Piaski kwarcowe d/p cegły wapienno-piaskowej",
        "Piaski podsadzkowe",
        "Piaski z minerałami ciężkimi",
        "Ropy naftowe",
        "Rudy arsenu",
        "Rudy cynku i ołowiu",
        "Rudy cyny",
        "Rudy miedzi",
        "Rudy molibdenowo-wolframowo-miedziowe",
        "Rudy niklu",
        "Rudy złota",
        "Rudy żelaza",
        "Siarka",
        "Siarka z węglowodorów",
        "Solanka",
        "Sole kamienne",
        "Sole potasowe",
        "Surowce bentonitowe",
        "Surowce d/p farb mineralnych",
        "Surowce dla prac inżynierskich",
        "Surowce ilaste ceramiki budowlanej",
        "Surowce ilaste d/p cementu",
        "Surowce ilaste d/p kruszywa lekkiego",
        "Surowce kaolinowe",
        "Surowce skaleniowe",
        "Surowce szklarskie",
        "Torfy",
        "Wapienie i margle przemysłu cementowego",
        "Wapienie i margle przemysłu wapienniczego",
        "Węgle brunatne",
        "Węgle kamienne",
        "Wody lecznicze",
        "Wody termalne",
        "Ziemie krzemionkowe",
        "Żwirki filtracyjne",
    )

    _MINERAL_TYPO_ALIASES = {
        "kamienie łamane i boczne": "kamienie łamane i bloczne",
        "surowce ilaste ceraminki budowlanej": "surowce ilaste ceramiki budowlanej",
    }

    def getParameterInfo(self):
        if arcpy is None:
            return []

        param_method = arcpy.Parameter(
            displayName="Zasięg danych / Metoda określenia obszaru",
            name="area_method",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_method.filter.list = [
            self.METHOD_TERYT,
            self.METHOD_ALL,
            self.METHOD_GEOM,
        ]
        param_method.value = self.METHOD_TERYT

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
        param_geom.enabled = False

        db = load_teryt_db()
        woj_list = []
        if db and isinstance(db, dict) and "wojewodztwa" in db:
            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])

        param_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_woj.filter.list = woj_list if woj_list else ["(Ładowanie słownika...)"]
        param_woj.enabled = True

        param_pow = arcpy.Parameter(
            displayName="Powiat (opcjonalnie - puste oznacza całe województwo)",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_pow.filter.list = []
        param_pow.enabled = True

        param_gmi = arcpy.Parameter(
            displayName="Gmina (opcjonalnie - puste oznacza cały powiat)",
            name="gmina",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_gmi.filter.list = []
        param_gmi.enabled = True

        all_titles = [cfg["title"] for cfg in self.LAYERS_CONFIG]
        default_titles = [cfg["title"] for cfg in self.LAYERS_CONFIG if cfg.get("default_selected")]

        param_layers = arcpy.Parameter(
            displayName="Warstwy do pobrania",
            name="warstwy",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            multiValue=True,
        )
        param_layers.filter.list = all_titles
        param_layers.value = default_titles

        param_filter = arcpy.Parameter(
            displayName="Rodzaje kopalin (opcjonalnie - brak zaznaczenia oznacza wszystkie)",
            name="filtr_kopalina",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            multiValue=True,
        )
        param_filter.filter.list = list(self.MINERAL_TYPES)

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa (domyślnie: geobaza projektu)",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input",
        )
        param_out_ws.filter.list = ["Local Database"]
        default_ws = self._default_gdb()
        if default_ws:
            param_out_ws.value = default_ws

        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejące warstwy w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_overwrite.value = True

        param_out_layer = arcpy.Parameter(
            displayName="Wynikowa warstwa (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output",
        )

        return [
            param_method,     # 0
            param_geom,       # 1
            param_woj,        # 2
            param_pow,        # 3
            param_gmi,        # 4
            param_layers,     # 5
            param_filter,     # 6
            param_out_ws,     # 7
            param_overwrite,  # 8
            param_out_layer,  # 9
        ]

    def updateParameters(self, parameters):
        if arcpy is None or not parameters:
            return

        method = parameters[0].valueAsText or self.METHOD_TERYT

        if method == self.METHOD_ALL:
            parameters[1].enabled = False
            parameters[2].enabled = False
            parameters[3].enabled = False
            parameters[4].enabled = False
        elif method == self.METHOD_GEOM:
            parameters[1].enabled = True
            parameters[2].enabled = False
            parameters[3].enabled = False
            parameters[4].enabled = False
        else:
            parameters[1].enabled = False
            parameters[2].enabled = True
            parameters[3].enabled = True
            parameters[4].enabled = True

            db = load_teryt_db()
            if db:
                woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])
                if parameters[2].filter.list != woj_list:
                    parameters[2].filter.list = woj_list

                woj_id = extract_teryt_code(parameters[2].valueAsText)
                pow_list = []
                if woj_id and woj_id in db.get("powiaty", {}):
                    pow_list = sorted([f"{v} ({k})" for k, v in db["powiaty"][woj_id].items()])

                if parameters[3].filter.list != pow_list:
                    parameters[3].filter.list = pow_list
                if parameters[3].valueAsText and parameters[3].valueAsText not in pow_list:
                    parameters[3].value = None

                pow_id = extract_teryt_code(parameters[3].valueAsText)
                gmi_list = []
                if pow_id and pow_id in db.get("gminy", {}):
                    gmi_list = sorted([f"{v} ({k})" for k, v in db["gminy"][pow_id].items()])

                if parameters[4].filter.list != gmi_list:
                    parameters[4].filter.list = gmi_list
                if parameters[4].valueAsText and parameters[4].valueAsText not in gmi_list:
                    parameters[4].value = None

        if len(parameters) > 7 and not parameters[7].valueAsText:
            default_ws = self._default_gdb()
            if default_ws:
                parameters[7].value = default_ws

    def updateMessages(self, parameters):
        if arcpy is None or not parameters:
            return

        method = parameters[0].valueAsText or self.METHOD_TERYT
        if method == self.METHOD_TERYT:
            if not parameters[2].valueAsText or parameters[2].valueAsText.startswith("("):
                parameters[2].setErrorMessage("Wybierz województwo ze słownika TERYT.")
        elif method == self.METHOD_GEOM:
            if not parameters[1].value:
                parameters[1].setErrorMessage("Wskaż obszar na mapie rysując poligon ołówkiem lub wybierz warstwę.")

        if len(parameters) > 5:
            raw_layers = getattr(parameters[5], "values", None) or parameters[5].valueAsText or parameters[5].value
            if not self._parse_selected_layers(raw_layers):
                parameters[5].setErrorMessage("Wybierz co najmniej jedną warstwę do pobrania.")

    # ------------------------------------------------------------------
    # Metody pomocnicze (czysty Python, testowalne offline)
    # ------------------------------------------------------------------
    @classmethod
    def _parse_selected_layers(cls, raw_val):
        if not raw_val:
            return []
        if isinstance(raw_val, (list, tuple)):
            items = raw_val
        else:
            items = str(raw_val).split(";")
        result = []
        for item in items:
            s = str(item).strip()
            if len(s) >= 2 and ((s[0] == "'" and s[-1] == "'") or (s[0] == '"' and s[-1] == '"')):
                s = s[1:-1].strip()
            if s:
                result.append(s)
        return result

    @classmethod
    def _normalize_mineral_name(cls, text):
        norm = " ".join(str(text or "").split()).casefold()
        if not norm:
            return ""
        return cls._MINERAL_TYPO_ALIASES.get(norm, norm)

    @classmethod
    def _parse_selected_minerals(cls, raw_val):
        return {
            norm
            for norm in (cls._normalize_mineral_name(item) for item in cls._parse_selected_layers(raw_val))
            if norm
        }

    @classmethod
    def _matches_mineral_filter(cls, attrs, selected_minerals):
        if not selected_minerals:
            return True
        if not attrs:
            return False
        for key in ("KOPALINA", "KOPALINA_ALL"):
            val = attrs.get(key)
            if val is None:
                continue
            for part in re.split(r"[,;\r\n]+", str(val)):
                norm = cls._normalize_mineral_name(part)
                if norm and norm in selected_minerals:
                    return True
        return False

    @classmethod
    def _build_query_params(cls, envelope=None, offset=0, count_only=False):
        params = {
            "where": "1=1",
            "outSR": "2180",
            "f": "json",
        }
        if envelope is not None:
            xmin, ymin, xmax, ymax = envelope
            params["geometry"] = json.dumps(
                {
                    "xmin": float(xmin),
                    "ymin": float(ymin),
                    "xmax": float(xmax),
                    "ymax": float(ymax),
                    "spatialReference": {"wkid": 2180},
                }
            )
            params["geometryType"] = "esriGeometryEnvelope"
            params["inSR"] = "2180"
            params["spatialRel"] = "esriSpatialRelIntersects"

        if count_only:
            params["returnCountOnly"] = "true"
        else:
            params["outFields"] = "*"
            params["returnGeometry"] = "true"
            params["orderByFields"] = "OBJECTID ASC"
            params["resultOffset"] = str(int(offset))
            params["resultRecordCount"] = str(int(cls.PAGE_SIZE))
        return params

    @classmethod
    def _post_query(cls, layer_id, form_params, timeout=60):
        url = f"{cls.MIDAS_BASE_URL}/{int(layer_id)}/query"
        body = urllib.parse.urlencode(form_params).encode("utf-8")
        headers = {
            "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
            "Accept": "application/json",
        }
        raw = HttpClient.fetch_bytes(url, headers=headers, timeout=timeout, data=body)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise DownloadError(f"Nieprawidłowa odpowiedź JSON usługi MIDAS (warstwa {layer_id}): {exc}") from exc

        if isinstance(payload, dict) and payload.get("error"):
            err = payload["error"]
            if isinstance(err, dict):
                code = err.get("code", "")
                msg = err.get("message", "") or str(err)
                raise DownloadError(f"Błąd usługi MIDAS (warstwa {layer_id}, kod {code}): {msg}")
            raise DownloadError(f"Błąd usługi MIDAS (warstwa {layer_id}): {err}")
        return payload

    @classmethod
    def _fetch_layer_features(cls, layer_id, envelope=None, messages=None):
        count_res = cls._post_query(
            layer_id,
            cls._build_query_params(envelope=envelope, count_only=True),
        )
        total = int((count_res or {}).get("count") or 0)
        if total <= 0:
            return []

        offsets = list(range(0, total, cls.PAGE_SIZE))
        pages_by_offset = {}

        with HttpClient.worker_scope(messages):
            max_workers = min(cls.MAX_WORKERS, max(1, len(offsets)))
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                fut_to_offset = {
                    pool.submit(
                        cls._post_query,
                        layer_id,
                        cls._build_query_params(envelope=envelope, offset=off, count_only=False),
                    ): off
                    for off in offsets
                }
                for fut in HttpClient.iter_completed_cancellable(fut_to_offset.keys()):
                    off = fut_to_offset[fut]
                    pages_by_offset[off] = fut.result()

        all_features = []
        last_offset = offsets[-1]
        last_res = pages_by_offset.get(last_offset) or {}
        last_batch = last_res.get("features") or []

        for off in offsets:
            res = pages_by_offset.get(off) or {}
            all_features.extend(res.get("features") or [])

        extra_pages = 0
        while last_res.get("exceededTransferLimit") and last_batch and extra_pages < cls.MAX_EXTRA_PAGES:
            if HttpClient.is_cancelled():
                raise ToolCancelled("Operacja anulowana przez użytkownika.")
            next_offset = last_offset + len(last_batch)
            last_res = cls._post_query(
                layer_id,
                cls._build_query_params(envelope=envelope, offset=next_offset, count_only=False),
            )
            last_batch = last_res.get("features") or []
            if not last_batch:
                break
            all_features.extend(last_batch)
            last_offset = next_offset
            extra_pages += 1

        deduped = []
        seen_oids = set()
        for feat in all_features:
            attrs = (feat or {}).get("attributes") or {}
            oid = attrs.get("OBJECTID")
            if oid is not None:
                if oid in seen_oids:
                    continue
                seen_oids.add(oid)
            deduped.append(feat)
        return deduped

    @classmethod
    def _rings_to_polygon(cls, rings, sr_2180):
        if arcpy is None or not rings:
            return None
        valid_rings = []
        for ring in rings:
            if not isinstance(ring, (list, tuple)):
                continue
            pts = []
            for pt in ring:
                if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                    continue
                if pt[0] is None or pt[1] is None:
                    continue
                try:
                    pts.append(arcpy.Point(float(pt[0]), float(pt[1])))
                except (TypeError, ValueError):
                    continue
            if len(pts) >= 3:
                valid_rings.append(arcpy.Array(pts))
        if not valid_rings:
            return None
        return arcpy.Polygon(arcpy.Array(valid_rings), sr_2180)

    @classmethod
    def _coerce_attr_value(cls, val, field_type, field_len=None):
        if val is None:
            return None
        ftype = str(field_type).upper()
        if ftype == "TEXT":
            text = str(val).strip()
            if field_len and len(text) > int(field_len):
                text = text[: int(field_len)]
            return text
        if ftype in ("LONG", "SHORT"):
            try:
                return int(round(float(val)))
            except (TypeError, ValueError):
                return None
        if ftype == "DOUBLE":
            try:
                return float(val)
            except (TypeError, ValueError):
                return None
        return val

    # ------------------------------------------------------------------
    # Wykonanie narzędzia
    # ------------------------------------------------------------------
    def execute(self, parameters, messages):
        if arcpy is None:
            return

        check_for_updates(messages)

        out_ws = parameters[7].valueAsText or self._default_gdb()
        if not out_ws or not arcpy.Exists(out_ws):
            messages.addErrorMessage("Nie wskazano prawidłowej geobazy docelowej (.gdb).")
            return

        raw_layers = getattr(parameters[5], "values", None) or parameters[5].valueAsText or parameters[5].value
        selected_titles = set(self._parse_selected_layers(raw_layers))
        selected_configs = [cfg for cfg in self.LAYERS_CONFIG if cfg["title"] in selected_titles]
        if not selected_configs:
            messages.addErrorMessage("Wybierz co najmniej jedną warstwę do pobrania.")
            return

        raw_minerals = getattr(parameters[6], "values", None) or parameters[6].valueAsText or parameters[6].value
        selected_minerals = self._parse_selected_minerals(raw_minerals)
        overwrite = True if parameters[8].value is None else bool(parameters[8].value)

        method = parameters[0].valueAsText or self.METHOD_TERYT
        in_features = parameters[1].value
        woj_id = extract_teryt_code(parameters[2].valueAsText)
        pow_id = extract_teryt_code(parameters[3].valueAsText)
        gmi_id = extract_teryt_code(parameters[4].valueAsText)

        sr_2180 = arcpy.SpatialReference(2180)
        errors = []
        try:
            target_geom = self._resolve_target_geometry(
                method,
                in_features,
                woj_id,
                pow_id,
                sr_2180,
                errors,
                gmi_id=gmi_id,
            )
        except ToolCancelled as exc:
            messages.addWarningMessage(str(exc))
            return

        if errors:
            for err in errors:
                messages.addErrorMessage(err)
            return

        if method != self.METHOD_ALL and target_geom is None:
            messages.addErrorMessage("Nie udało się wyznaczyć geometrii obszaru wyszukiwania.")
            return

        envelope = None
        if target_geom is not None:
            ext = target_geom.extent
            envelope = (ext.XMin, ext.YMin, ext.XMax, ext.YMax)

        last_fc = None
        saved_layers = []
        total_written = 0

        try:
            for cfg in selected_configs:
                if HttpClient.is_cancelled():
                    raise ToolCancelled("Operacja anulowana przez użytkownika.")

                messages.addMessage(f"Pobieranie warstwy '{cfg['title']}' z systemu MIDAS (PIG-PIB)...")
                raw_features = self._fetch_layer_features(
                    cfg["layer_id"],
                    envelope=envelope,
                    messages=messages,
                )

                rows_to_write = []
                for feat in raw_features:
                    if HttpClient.is_cancelled():
                        raise ToolCancelled("Operacja anulowana przez użytkownika.")
                    attrs = (feat or {}).get("attributes") or {}
                    if not self._matches_mineral_filter(attrs, selected_minerals):
                        continue

                    rings = ((feat or {}).get("geometry") or {}).get("rings")
                    poly = self._rings_to_polygon(rings, sr_2180)
                    if poly is None:
                        continue

                    if target_geom is not None:
                        try:
                            if target_geom.disjoint(poly):
                                continue
                        except Exception:
                            pass

                    row = [poly]
                    for f_name, f_type, _, f_len in cfg["fields"]:
                        row.append(self._coerce_attr_value(attrs.get(f_name), f_type, f_len))
                    rows_to_write.append(row)

                if not rows_to_write:
                    messages.addMessage(
                        f"Warstwa '{cfg['title']}': brak obiektów spełniających kryteria – pominięto tworzenie klasy."
                    )
                    continue

                validated_name = arcpy.ValidateTableName(cfg["fc_name"], out_ws)
                existed_before = arcpy.Exists(os.path.join(out_ws, validated_name))
                out_fc = ensure_feature_class(out_ws, cfg["fc_name"], "POLYGON", overwrite, sr_2180)
                add_fields_bulk(out_fc, cfg["fields"])

                cursor_fields = ["SHAPE@"] + [f[0] for f in cfg["fields"]]
                written = 0
                with arcpy.da.InsertCursor(out_fc, cursor_fields) as cur:
                    for row in rows_to_write:
                        cur.insertRow(row)
                        written += 1

                if written == 0 and not existed_before:
                    try:
                        arcpy.management.Delete(out_fc)
                    except Exception:
                        pass
                    continue

                add_layer_to_map(out_fc, display_name=cfg["display_name"])
                last_fc = out_fc
                total_written += written
                saved_layers.append((cfg["title"], out_fc, written))
                messages.addMessage(f"Zapisano warstwę '{cfg['title']}' ({written} obiektów): {out_fc}")

        except ToolCancelled as exc:
            messages.addWarningMessage(str(exc))
            return
        except DownloadError as exc:
            messages.addErrorMessage(str(exc))
            return

        if last_fc:
            parameters[9].value = last_fc
            messages.addMessage(
                f"Zakończono. Zapisano łącznie {total_written} obiektów w {len(saved_layers)} warstwach."
            )
        else:
            messages.addWarningMessage("Nie zapisano żadnych obiektów dla wskazanych kryteriów.")
