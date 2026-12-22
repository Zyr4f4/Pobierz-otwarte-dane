# -*- coding: utf-8 -*-
"""Narzędzie pobierania osuwisk i terenów zagrożonych ruchami masowymi (SOPO, PIG-PIB)."""

import concurrent.futures
from datetime import datetime, timezone
import json
import math
import os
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


class PobierzOsuwiskaSOPOImpl(BaseAreaTERYTMixin):
    """Pobiera dane osuwiskowe z usługi ArcGIS REST SOPO (PIG-PIB) przez POST /identify."""

    SOPO_BASE_URL = "https://geologia.pgi.gov.pl/srv/rest/services/geozagrozenia/sopo_obszary/MapServer"
    SOPO_FULL_EXTENT = (170000.0, 135000.0, 865000.0, 780000.0)
    MAX_IDENTIFY_RECORDS = 1000
    INITIAL_TILE_SIZE = 50000.0
    MIN_TILE_SIZE = 250.0
    MAX_TILE_DEPTH = 10
    MAX_WORKERS = 4

    METHOD_TERYT = "Kaskadowy wybór z listy TERYT (Województwo -> Powiat -> Gmina)"
    METHOD_ALL = "Cały kraj"
    METHOD_GEOM = "Wskaż obszar na mapie lub wybierz warstwę"

    TOOL_LABEL = "Osuwiska i tereny zagrożone ruchami masowymi"
    TOOL_DESCRIPTION = (
        "Pobiera granice osuwisk, terenów zagrożonych ruchami masowymi oraz opcjonalnie "
        "szczegółowe elementy morfologii i strefy aktywności z systemu SOPO Państwowego "
        "Instytutu Geologicznego – PIB (PIG-PIB) do geobazy."
    )

    _DATE_FIELDS = {"DATA_USTALENIA", "DATA_WYPELNIENIA"}

    _DOMAINS = {
        "WERSJA": {1: "2007", 2: "2020"},
        "WERSJA_KARTY": {1: "2007", 2: "2020"},
        "TYP_WODY_PKT_DOM": {"zrodlo": "źródło", "wysiek": "wysięk"},
        "FORMA_LIN_DOM": {"krawedz": "krawędź niszy", "sciana": "ściana obrywu"},
        "STAN_DOM": {"wyrazne": "wyraźne", "slabe": "słabo zachowane"},
        "WYSOKOSC_FORMY_DOM": {
            "niskie": "niskie do 3 m",
            "srednie": "średnie 3-6 m",
            "wysokie": "wysokie 6-10 m",
            "bardzo_wysokie": "bardzo wysokie ponad 10 m",
        },
        "TYP_WODY_POW_DOM": {
            "zbiornik": "zbiornik wód powierzchniowych",
            "mokradlo": "podmokłość (młaka), mokradło",
        },
        "GRAN_OSUW_DOM": {
            "granica_osuwiska": "granica osuwiska",
            "granica_strefy": "granica strefy aktywności",
        },
        "ROZPOZNANIE_DOM": {
            "pewne": "granica pewna",
            "przypuszczalne": "granica przypuszczalna",
        },
        "TYP_AKTYWNOSCI_DOM": {
            "ciagle": "aktywne ciągle",
            "okresowe": "aktywne okresowo",
            "nieaktywne": "nieaktywne",
        },
    }

    LAYERS_CONFIG = [
        {
            "layer_id": 14,
            "title": "Osuwiska",
            "default_selected": True,
            "geom_type": "POLYGON",
            "fc_name": "SOPO_osuwiska",
            "display_name": "SOPO – osuwiska",
            "fields": [
                ("NUMER_IDENTYFIKACYJNY", "LONG", "Numer identyfikacyjny", None),
                ("STOPIEN_AKTYWNOSCI", "TEXT", "Stopień aktywności", 250),
                ("WERSJA", "TEXT", "Wersja karty", 20),
                ("DATA_USTALENIA", "TEXT", "Data ustalenia", 20),
                ("DATA_WYPELNIENIA", "TEXT", "Data wypełnienia", 20),
            ],
        },
        {
            "layer_id": 12,
            "title": "Tereny zagrożone ruchami masowymi",
            "default_selected": True,
            "geom_type": "POLYGON",
            "fc_name": "SOPO_tereny_zagrozone",
            "display_name": "SOPO – tereny zagrożone",
            "fields": [
                ("NUMER_IDENTYFIKACYJNY", "LONG", "Numer identyfikacyjny", None),
                ("WERSJA_KARTY", "TEXT", "Wersja karty", 20),
                ("DATA_USTALENIA", "TEXT", "Data ustalenia", 20),
                ("DATA_WYPELNIENIA", "TEXT", "Data wypełnienia", 20),
            ],
        },
        {
            "layer_id": 13,
            "title": "Strefy aktywności osuwisk",
            "default_selected": False,
            "geom_type": "POLYGON",
            "fc_name": "SOPO_strefy_aktywnosci",
            "display_name": "SOPO – strefy aktywności osuwisk",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
                ("TYP_AKTYWNOSCI_DOM", "TEXT", "Stopień aktywności", 60),
            ],
        },
        {
            "layer_id": 8,
            "title": "Granice osuwisk",
            "default_selected": False,
            "geom_type": "POLYLINE",
            "fc_name": "SOPO_granice_osuwisk",
            "display_name": "SOPO – granice osuwisk",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
                ("GRAN_OSUW_DOM", "TEXT", "Rodzaj granicy", 60),
                ("ROZPOZNANIE_DOM", "TEXT", "Rozpoznanie granicy", 60),
            ],
        },
        {
            "layer_id": 2,
            "title": "Skarpy główne",
            "default_selected": False,
            "geom_type": "POLYLINE",
            "fc_name": "SOPO_skarpy_glowne",
            "display_name": "SOPO – skarpy główne",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
                ("FORMA_LIN_DOM", "TEXT", "Rodzaj formy", 60),
                ("STAN_DOM", "TEXT", "Stan zachowania formy", 60),
                ("WYSOKOSC_FORMY_DOM", "TEXT", "Wysokość formy", 60),
            ],
        },
        {
            "layer_id": 3,
            "title": "Skarpy wtórne",
            "default_selected": False,
            "geom_type": "POLYLINE",
            "fc_name": "SOPO_skarpy_wtorne",
            "display_name": "SOPO – skarpy wtórne",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
                ("STAN_DOM", "TEXT", "Stan zachowania formy", 60),
                ("WYSOKOSC_FORMY_DOM", "TEXT", "Wysokość formy", 60),
            ],
        },
        {
            "layer_id": 4,
            "title": "Rowy osuwiskowe",
            "default_selected": False,
            "geom_type": "POLYLINE",
            "fc_name": "SOPO_rowy_osuwiskowe",
            "display_name": "SOPO – rowy osuwiskowe",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
                ("WYSOKOSC_FORMY_DOM", "TEXT", "Wysokość formy", 60),
                ("STAN_DOM", "TEXT", "Stan zachowania formy", 60),
            ],
        },
        {
            "layer_id": 5,
            "title": "Progi akumulacyjne",
            "default_selected": False,
            "geom_type": "POLYLINE",
            "fc_name": "SOPO_progi_akumulacyjne",
            "display_name": "SOPO – progi akumulacyjne",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
            ],
        },
        {
            "layer_id": 6,
            "title": "Czoła osuwisk",
            "default_selected": False,
            "geom_type": "POLYLINE",
            "fc_name": "SOPO_czola",
            "display_name": "SOPO – czoła",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
                ("WYSOKOSC_FORMY", "DOUBLE", "Wysokość formy [m]", None),
            ],
        },
        {
            "layer_id": 7,
            "title": "Szczeliny",
            "default_selected": False,
            "geom_type": "POLYLINE",
            "fc_name": "SOPO_szczeliny",
            "display_name": "SOPO – szczeliny",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
            ],
        },
        {
            "layer_id": 9,
            "title": "Rumosze i blokowiska",
            "default_selected": False,
            "geom_type": "POLYGON",
            "fc_name": "SOPO_rumosze_blokowiska",
            "display_name": "SOPO – rumosze i blokowiska",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
            ],
        },
        {
            "layer_id": 10,
            "title": "Zagłębienia wewnątrzosuwiskowe",
            "default_selected": False,
            "geom_type": "POLYGON",
            "fc_name": "SOPO_zaglebienia",
            "display_name": "SOPO – zagłębienia wewnątrzosuwiskowe",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
            ],
        },
        {
            "layer_id": 11,
            "title": "Zbiorniki i podmokłości",
            "default_selected": False,
            "geom_type": "POLYGON",
            "fc_name": "SOPO_zbiorniki_podmoklosci",
            "display_name": "SOPO – zbiorniki i podmokłości",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
                ("TYP_WODY_POW_DOM", "TEXT", "Typ obiektu", 60),
            ],
        },
        {
            "layer_id": 1,
            "title": "Źródła i wysięki",
            "default_selected": False,
            "geom_type": "POINT",
            "fc_name": "SOPO_zrodla_wysieki",
            "display_name": "SOPO – źródła i wysięki",
            "fields": [
                ("OSUWISKO_NUMER_IDENTYFIKACYJNY", "LONG", "Numer osuwiska", None),
                ("TYP_WODY_PKT_DOM", "TEXT", "Typ obiektu", 60),
            ],
        },
    ]

    # ------------------------------------------------------------------
    # Parametry UI ArcGIS Pro
    # ------------------------------------------------------------------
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
            param_out_ws,     # 6
            param_overwrite,  # 7
            param_out_layer,  # 8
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

        if len(parameters) > 6 and not parameters[6].valueAsText:
            default_ws = self._default_gdb()
            if default_ws:
                parameters[6].value = default_ws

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
    def _build_identify_params(cls, layer_id, tile):
        xmin, ymin, xmax, ymax = (float(v) for v in tile)
        return {
            "geometry": json.dumps(
                {
                    "xmin": xmin,
                    "ymin": ymin,
                    "xmax": xmax,
                    "ymax": ymax,
                    "spatialReference": {"wkid": 2180},
                }
            ),
            "geometryType": "esriGeometryEnvelope",
            "sr": "2180",
            "layers": f"all:{int(layer_id)}",
            "tolerance": "0",
            "mapExtent": f"{xmin},{ymin},{xmax},{ymax}",
            "imageDisplay": "1000,1000,96",
            "returnGeometry": "true",
            "returnFieldName": "true",
            "returnUnformattedValues": "true",
            "f": "json",
        }

    @classmethod
    def _post_identify(cls, layer_id, tile, timeout=60):
        url = f"{cls.SOPO_BASE_URL}/identify"
        body = urllib.parse.urlencode(cls._build_identify_params(layer_id, tile)).encode("utf-8")
        headers = {
            "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
            "Accept": "application/json",
        }
        raw = HttpClient.fetch_bytes(url, headers=headers, timeout=timeout, data=body)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise DownloadError(f"Nieprawidłowa odpowiedź JSON usługi SOPO (warstwa {layer_id}): {exc}") from exc

        if isinstance(payload, dict) and payload.get("error"):
            err = payload["error"]
            if isinstance(err, dict):
                code = err.get("code", "")
                msg = err.get("message", "") or str(err)
                raise DownloadError(f"Błąd usługi SOPO (warstwa {layer_id}, kod {code}): {msg}")
            raise DownloadError(f"Błąd usługi SOPO (warstwa {layer_id}): {err}")
        return payload if isinstance(payload, dict) else {}

    @classmethod
    def _tile_intersects_target(cls, tile, target_geom, sr_2180):
        if target_geom is None or arcpy is None:
            return True
        xmin, ymin, xmax, ymax = tile
        ring = arcpy.Array(
            [
                arcpy.Point(xmin, ymin),
                arcpy.Point(xmax, ymin),
                arcpy.Point(xmax, ymax),
                arcpy.Point(xmin, ymax),
                arcpy.Point(xmin, ymin),
            ]
        )
        tile_poly = arcpy.Polygon(ring, sr_2180)
        try:
            return not target_geom.disjoint(tile_poly)
        except Exception:
            return True

    @classmethod
    def _make_initial_tiles(cls, envelope, target_geom=None, sr_2180=None):
        xmin, ymin, xmax, ymax = (float(v) for v in envelope)
        width = xmax - xmin
        height = ymax - ymin
        if width <= 0 or height <= 0:
            return []

        step = cls.INITIAL_TILE_SIZE
        nx = max(1, int(math.ceil(width / step)))
        ny = max(1, int(math.ceil(height / step)))
        dx = width / nx
        dy = height / ny

        tiles = []
        for ix in range(nx):
            tx0 = xmin + ix * dx
            tx1 = xmax if ix == nx - 1 else xmin + (ix + 1) * dx
            for iy in range(ny):
                ty0 = ymin + iy * dy
                ty1 = ymax if iy == ny - 1 else ymin + (iy + 1) * dy
                tile = (tx0, ty0, tx1, ty1)
                if cls._tile_intersects_target(tile, target_geom, sr_2180):
                    tiles.append((tile, 0))
        return tiles

    @classmethod
    def _subdivide_tile(cls, tile):
        xmin, ymin, xmax, ymax = tile
        mx = (xmin + xmax) / 2.0
        my = (ymin + ymax) / 2.0
        return [
            (xmin, ymin, mx, my),
            (mx, ymin, xmax, my),
            (xmin, my, mx, ymax),
            (mx, my, xmax, ymax),
        ]

    @classmethod
    def _fetch_layer_features(cls, layer_id, envelope, target_geom=None, sr_2180=None, messages=None):
        pending = cls._make_initial_tiles(envelope, target_geom=target_geom, sr_2180=sr_2180)
        if not pending:
            return []

        deduped = []
        seen_oids = set()
        truncated_tiles = 0

        while pending:
            if HttpClient.is_cancelled():
                raise ToolCancelled("Operacja anulowana przez użytkownika.")

            wave = pending
            pending = []
            next_wave = []

            with HttpClient.worker_scope(messages):
                max_workers = min(cls.MAX_WORKERS, max(1, len(wave)))
                with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                    fut_to_tile = {
                        pool.submit(cls._post_identify, layer_id, tile): (tile, depth)
                        for tile, depth in wave
                    }
                    for fut in HttpClient.iter_completed_cancellable(fut_to_tile.keys()):
                        tile, depth = fut_to_tile[fut]
                        payload = fut.result()
                        results = payload.get("results") or []
                        exceeded = bool(payload.get("exceededTransferLimit")) or len(results) >= cls.MAX_IDENTIFY_RECORDS

                        if exceeded:
                            xmin, ymin, xmax, ymax = tile
                            max_dim = max(xmax - xmin, ymax - ymin)
                            if depth < cls.MAX_TILE_DEPTH and max_dim > cls.MIN_TILE_SIZE:
                                next_wave.extend((sub, depth + 1) for sub in cls._subdivide_tile(tile))
                                continue
                            truncated_tiles += 1

                        for item in results:
                            if not isinstance(item, dict):
                                continue
                            if item.get("layerId") is not None and int(item["layerId"]) != int(layer_id):
                                continue
                            attrs = item.get("attributes") or {}
                            oid = attrs.get("OBJECTID")
                            if oid is not None:
                                oid_key = str(oid)
                                if oid_key in seen_oids:
                                    continue
                                seen_oids.add(oid_key)
                            deduped.append(item)

            if next_wave:
                # Filtrowanie ArcPy wykonujemy wyłącznie w wątku głównym (poza worker_scope).
                for sub_tile, sub_depth in next_wave:
                    if cls._tile_intersects_target(sub_tile, target_geom, sr_2180):
                        pending.append((sub_tile, sub_depth))

        if truncated_tiles and messages is not None:
            try:
                messages.addWarningMessage(
                    f"Uwaga: dla {truncated_tiles} najgęstszych kafli warstwy {layer_id} osiągnięto limit "
                    f"{cls.MAX_IDENTIFY_RECORDS} obiektów (minimalny rozmiar kafla {int(cls.MIN_TILE_SIZE)} m)."
                )
            except Exception:
                pass

        return deduped

    @classmethod
    def _format_date_value(cls, val):
        if val is None:
            return None
        if isinstance(val, bool):
            return None
        if isinstance(val, (int, float)):
            try:
                return datetime.fromtimestamp(float(val) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")
            except (OSError, OverflowError, ValueError):
                return None
        text = str(val).strip()
        if not text or text.casefold() in ("null", "none"):
            return None
        return text

    @classmethod
    def _coerce_attr_value(cls, val, field_name, field_type, field_len=None):
        if val is None:
            return None
        if isinstance(val, str) and val.strip().casefold() in ("null", "none", ""):
            return None

        if field_name in cls._DATE_FIELDS:
            formatted = cls._format_date_value(val)
            if formatted is not None and field_len and len(formatted) > int(field_len):
                return formatted[: int(field_len)]
            return formatted

        domain = cls._DOMAINS.get(field_name)
        if domain is not None:
            if val in domain:
                val = domain[val]
            else:
                try:
                    int_key = int(val)
                    if int_key in domain:
                        val = domain[int_key]
                except (TypeError, ValueError):
                    if str(val) in domain:
                        val = domain[str(val)]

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
                return float(str(val).replace(",", "."))
            except (TypeError, ValueError):
                return None
        return val

    @classmethod
    def _esri_geom_to_arcpy(cls, geom_dict, geom_type, sr_2180):
        if arcpy is None or not isinstance(geom_dict, dict):
            return None
        gtype = str(geom_type).upper()

        if gtype == "POLYGON":
            rings = geom_dict.get("rings")
            if not rings:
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

        if gtype == "POLYLINE":
            paths = geom_dict.get("paths")
            if not paths:
                return None
            valid_paths = []
            for path in paths:
                if not isinstance(path, (list, tuple)):
                    continue
                pts = []
                for pt in path:
                    if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                        continue
                    if pt[0] is None or pt[1] is None:
                        continue
                    try:
                        pts.append(arcpy.Point(float(pt[0]), float(pt[1])))
                    except (TypeError, ValueError):
                        continue
                if len(pts) >= 2:
                    valid_paths.append(arcpy.Array(pts))
            if not valid_paths:
                return None
            return arcpy.Polyline(arcpy.Array(valid_paths), sr_2180)

        if gtype == "POINT":
            x = geom_dict.get("x")
            y = geom_dict.get("y")
            if x is None or y is None:
                return None
            try:
                return arcpy.PointGeometry(arcpy.Point(float(x), float(y)), sr_2180)
            except (TypeError, ValueError):
                return None

        return None

    # ------------------------------------------------------------------
    # Wykonanie narzędzia
    # ------------------------------------------------------------------
    def execute(self, parameters, messages):
        if arcpy is None:
            return

        check_for_updates(messages)

        out_ws = parameters[6].valueAsText or self._default_gdb()
        if not out_ws or not arcpy.Exists(out_ws):
            messages.addErrorMessage("Nie wskazano prawidłowej geobazy docelowej (.gdb).")
            return

        raw_layers = getattr(parameters[5], "values", None) or parameters[5].valueAsText or parameters[5].value
        selected_titles = set(self._parse_selected_layers(raw_layers))
        selected_configs = [cfg for cfg in self.LAYERS_CONFIG if cfg["title"] in selected_titles]
        if not selected_configs:
            messages.addErrorMessage("Wybierz co najmniej jedną warstwę do pobrania.")
            return

        overwrite = True if parameters[7].value is None else bool(parameters[7].value)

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

        if target_geom is not None:
            ext = target_geom.extent
            envelope = (ext.XMin, ext.YMin, ext.XMax, ext.YMax)
        else:
            envelope = self.SOPO_FULL_EXTENT
            messages.addMessage(
                "Wybrano cały kraj – pobieranie danych SOPO z adaptacyjnym podziałem na kafle może potrwać dłużej."
            )

        last_fc = None
        saved_layers = []
        total_written = 0

        try:
            for cfg in selected_configs:
                if HttpClient.is_cancelled():
                    raise ToolCancelled("Operacja anulowana przez użytkownika.")

                messages.addMessage(f"Pobieranie warstwy '{cfg['title']}' z systemu SOPO (PIG-PIB)...")
                raw_features = self._fetch_layer_features(
                    cfg["layer_id"],
                    envelope=envelope,
                    target_geom=target_geom,
                    sr_2180=sr_2180,
                    messages=messages,
                )

                rows_to_write = []
                for feat in raw_features:
                    if HttpClient.is_cancelled():
                        raise ToolCancelled("Operacja anulowana przez użytkownika.")
                    attrs = (feat or {}).get("attributes") or {}
                    geom_dict = (feat or {}).get("geometry")
                    geom = self._esri_geom_to_arcpy(geom_dict, cfg["geom_type"], sr_2180)
                    if geom is None:
                        continue

                    if target_geom is not None:
                        try:
                            if target_geom.disjoint(geom):
                                continue
                        except Exception:
                            pass

                    row = [geom]
                    for f_name, f_type, _, f_len in cfg["fields"]:
                        row.append(self._coerce_attr_value(attrs.get(f_name), f_name, f_type, f_len))
                    rows_to_write.append(row)

                if not rows_to_write:
                    messages.addMessage(
                        f"Warstwa '{cfg['title']}': brak obiektów spełniających kryteria – pominięto tworzenie klasy."
                    )
                    continue

                validated_name = arcpy.ValidateTableName(cfg["fc_name"], out_ws)
                existed_before = arcpy.Exists(os.path.join(out_ws, validated_name))
                out_fc = ensure_feature_class(out_ws, cfg["fc_name"], cfg["geom_type"], overwrite, sr_2180)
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
            parameters[8].value = last_fc
            messages.addMessage(
                f"Zakończono. Zapisano łącznie {total_written} obiektów w {len(saved_layers)} warstwach."
            )
        else:
            messages.addWarningMessage("Nie zapisano żadnych obiektów dla wskazanych kryteriów.")
