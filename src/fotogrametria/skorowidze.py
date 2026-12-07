# -*- coding: utf-8 -*-
"""Narzędzia pobierania skorowidzów danych fotogrametrycznych i wysokościowych GUGiK (Ortofotomapa, LIDAR, NMT/NMPT)."""

import concurrent.futures
import datetime
import os
import re

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.core.gdb import (
    default_gdb,
    ensure_feature_class,
    refresh_feature_class_indexes,
    refresh_map_layer,
    truncate_existing_fc,
)
from src.fotogrametria.base_fotogrametria import BaseFotogrametriaTool
from src.fotogrametria.lidar import PobierzChmuryPunktowImpl
from src.fotogrametria.nmt import PobierzNMTNMPTImpl
from src.fotogrametria.orto import PobierzOrtofotomapeImpl
from src.utils import HttpClient, ToolCancelled, add_fields_bulk, check_for_updates


class BaseSkorowidzFotogrametriaTool(BaseFotogrametriaTool):
    """Wspólna klasa bazowa dla narzędzi pobierających skorowidze arkuszy WFS do geobazy."""

    MODE_LATEST = "Najbardziej aktualne pokrycie"
    MODE_SELECTED = "Wybrane lata"
    MODE_ALL = "Wszystkie dostępne lata"
    YEAR_MODES = [MODE_LATEST, MODE_SELECTED, MODE_ALL]

    DEFAULT_OUT_NAME = "Skorowidz"
    MIN_YEAR = 1990

    YEAR_PALETTE = [
        [228, 26, 28, 100],
        [55, 126, 184, 100],
        [77, 175, 74, 100],
        [152, 78, 163, 100],
        [255, 127, 0, 100],
        [166, 86, 40, 100],
        [247, 129, 191, 100],
        [0, 168, 168, 100],
        [180, 160, 0, 100],
        [117, 112, 179, 100],
        [231, 41, 138, 100],
        [102, 166, 30, 100],
    ]

    INDEX_FIELDS = [
        ("GODLO", "TEXT", "Godło arkusza", 50),
        ("ROK", "LONG", "Rok danych"),
        ("AKTUALNOSC", "TEXT", "Aktualność / data", 30),
        ("PRODUKT", "TEXT", "Produkt / układ", 80),
        ("WARSTWA_WFS", "TEXT", "Warstwa WFS skorowidza", 100),
        ("PIKSEL_M", "DOUBLE", "Rozdzielczość / piksel (m)"),
        ("SPEKTRUM_FORMAT", "TEXT", "Barwa / format", 60),
        ("UKLAD_XY", "TEXT", "Układ XY", 40),
        ("UKLAD_H", "TEXT", "Układ wysokościowy", 40),
        ("ZRODLO_DANYCH", "TEXT", "Źródło danych", 60),
        ("PELNY_ARKUSZ", "TEXT", "Pełny arkusz", 20),
        ("DT_PZGIK", "TEXT", "Data PZGiK", 30),
        ("URL_DO_POBRANIA", "TEXT", "URL do pobrania", 500),
    ]

    @classmethod
    def _default_years_list(cls):
        cur_year = datetime.datetime.now().year
        return [str(rok) for rok in range(cur_year, cls.MIN_YEAR - 1, -1)]

    @staticmethod
    def _parse_years_param(param):
        if param is None:
            return []
        raw = getattr(param, "values", None)
        if isinstance(raw, (list, tuple)) and raw:
            return [str(x).strip("'\" ") for x in raw if str(x).strip("'\" ")]
        txt = getattr(param, "valueAsText", None)
        if not txt:
            return []
        return [r.strip("'\" ") for r in str(txt).split(";") if r.strip("'\" ")]

    @staticmethod
    def _init_default_gdb_param(param_out_ws):
        gdb = default_gdb()
        if gdb:
            param_out_ws.value = gdb

    def _update_year_and_ws_params(self, p, mode_idx, years_idx, ws_idx):
        if not p or len(p) <= max(mode_idx, years_idx, ws_idx):
            return
        mode = p[mode_idx].valueAsText or self.MODE_LATEST
        is_selected = mode == self.MODE_SELECTED
        p[years_idx].enabled = is_selected
        if not is_selected:
            p[years_idx].value = None
        if not getattr(p[ws_idx], "valueAsText", None) and not getattr(p[ws_idx], "value", None):
            gdb = default_gdb()
            if gdb:
                p[ws_idx].value = gdb

    def _validate_year_mode_messages(self, p, mode_idx, years_idx):
        if not p or len(p) <= max(mode_idx, years_idx):
            return
        mode = p[mode_idx].valueAsText or self.MODE_LATEST
        if mode == self.MODE_SELECTED:
            if not self._parse_years_param(p[years_idx]):
                p[years_idx].setErrorMessage("Wybierz co najmniej jeden rok z listy.")
            else:
                p[years_idx].clearMessage()
        else:
            p[years_idx].clearMessage()

    @staticmethod
    def _safe_year_int(attrs):
        for k in ("rok_skorowidza", "akt_rok", "rok", "rok_nalotu", "rok_zdjecia"):
            v = attrs.get(k)
            if v:
                m = re.search(r"(19|20)\d{2}", str(v))
                if m:
                    return int(m.group(0))
        akt = attrs.get("aktualnosc") or attrs.get("akt_data") or ""
        m = re.search(r"(19|20)\d{2}", str(akt))
        return int(m.group(0)) if m else None

    @staticmethod
    def _norm_full_sheet(val):
        s = str(val or "").strip()
        if not s:
            return ""
        low = s.lower()
        if low in ("1", "true", "tak", "t"):
            return "Tak"
        if low in ("0", "false", "nie", "n"):
            return "Nie"
        return s[:20]

    def _fetch_editions_parallel(self, base_url, editions, bbox_2180, messages):
        """Pobiera listy obiektów ze wskazanych edycji WFS równolegle bez wywołań ArcPy w wątkach."""
        results_map = {}
        if not editions:
            return results_map

        def _fetch_one(item):
            yr, tn = item
            feats = self.wfs_client.get_features(base_url, tn, bbox_2180)
            return yr, tn, feats

        if len(editions) == 1:
            yr, tn = editions[0]
            try:
                results_map[tn] = self.wfs_client.get_features(base_url, tn, bbox_2180)
            except ToolCancelled:
                raise
            except Exception as e:
                messages.addWarningMessage(f"Ostrzeżenie: Błąd pobierania warstwy {tn}: {e}")
            return results_map

        max_workers = min(4, len(editions))
        cancelled = False
        with HttpClient.worker_scope(messages):
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
            try:
                future_to_item = {executor.submit(_fetch_one, item): item for item in editions}
                for fut in HttpClient.iter_completed_cancellable(future_to_item):
                    yr, tn = future_to_item[fut]
                    try:
                        _, _, feats = fut.result()
                        results_map[tn] = feats
                    except ToolCancelled:
                        cancelled = True
                        HttpClient.request_cancel()
                        raise
                    except Exception as e:
                        messages.addWarningMessage(f"Ostrzeżenie: Błąd pobierania warstwy {tn}: {e}")
            except ToolCancelled:
                cancelled = True
                HttpClient.request_cancel()
                raise
            finally:
                executor.shutdown(wait=not cancelled, cancel_futures=cancelled)
        return results_map

    def _enrich_and_locate(self, features, yr, typename, aoi_geom, sr_2180, year_mode, wybrane_lata, filter_fn):
        for f in features:
            if yr:
                f["rok_skorowidza"] = str(yr)
            if not f.get("aktualnosc"):
                f["aktualnosc"] = self._extract_date(f)
            f["_warstwa_wfs"] = typename

        if yr is None and year_mode == self.MODE_SELECTED and wybrane_lata:
            features = [f for f in features if self._extract_year(f) in wybrane_lata]

        features = [f for f in features if self._tile_url(f) or f.get("godlo")]
        if filter_fn is not None and features:
            features = filter_fn(features)

        located = []
        for f in features:
            g = self._get_tile_polygon_exact(f, sr_2180)
            if g is None:
                continue
            if aoi_geom is not None:
                try:
                    if g.disjoint(aoi_geom):
                        continue
                except Exception:
                    pass
            located.append((f, g))
        return located

    def _find_index_tiles(self, base_url, bbox_2180, aoi_geom, sr_2180, year_mode, wybrane_lata, filter_fn, messages):
        all_editions = sorted(
            self.wfs_client.get_all_typenames(base_url),
            key=lambda e: self._year_key(e[0]),
            reverse=True,
        )

        if year_mode == self.MODE_SELECTED:
            editions = self._filter_editions_by_years(all_editions, False, wybrane_lata)
        else:
            editions = all_editions

        selected = []
        seen_keys = set()

        if year_mode == self.MODE_LATEST:
            remaining = aoi_geom
            aoi_area = self._area(aoi_geom)
            tile_min_area, stop_rem_area = self._coverage_thresholds(aoi_area)

            for yr, typename in editions:
                if self.downloader.is_cancelled():
                    raise ToolCancelled()
                try:
                    features = self.wfs_client.get_features(base_url, typename, bbox_2180)
                except ToolCancelled:
                    raise
                except Exception as e:
                    messages.addWarningMessage(f"Ostrzeżenie: Błąd pobierania warstwy {typename}: {e}")
                    continue

                if not features:
                    continue

                located = self._enrich_and_locate(
                    features, yr, typename, aoi_geom, sr_2180, year_mode, wybrane_lata, filter_fn
                )
                if not located:
                    continue

                located.sort(key=lambda pair: self._tile_priority_key(pair[0]), reverse=True)
                picked = []
                sub_failed = False
                for attrs_f, g in located:
                    try:
                        new_area = self._area(g.intersect(remaining, 4))
                    except Exception:
                        new_area = tile_min_area
                    if new_area >= tile_min_area:
                        picked.append((attrs_f, g))
                        try:
                            remaining = remaining.difference(g)
                        except Exception:
                            sub_failed = True
                        if self._area(remaining) <= stop_rem_area:
                            break

                if not picked:
                    continue

                for attrs_f, g in picked:
                    key = (
                        self._tile_url(attrs_f) or attrs_f.get("godlo") or "",
                        self._safe_year_int(attrs_f),
                        typename,
                    )
                    if key not in seen_keys:
                        seen_keys.add(key)
                        selected.append((attrs_f, g))

                if sub_failed:
                    try:
                        remaining = remaining.difference(self._union_all([g for _, g in picked]))
                    except Exception:
                        pass

                rem_area = self._area(remaining)
                pct = 100.0 * (1.0 - rem_area / aoi_area) if aoi_area > 0 else 100.0
                messages.addMessage(
                    f"  Edycja {yr or typename}: {len(picked)} arkuszy, pokrycie: {min(100.0, max(0.0, pct)):.0f}%"
                )
                if rem_area <= stop_rem_area:
                    break
        else:
            fetched_map = self._fetch_editions_parallel(base_url, editions, bbox_2180, messages)
            for yr, typename in editions:
                features = fetched_map.get(typename)
                if not features:
                    continue
                located = self._enrich_and_locate(
                    features, yr, typename, aoi_geom, sr_2180, year_mode, wybrane_lata, filter_fn
                )
                added_ed = 0
                for attrs_f, g in located:
                    key = (
                        self._tile_url(attrs_f) or attrs_f.get("godlo") or "",
                        self._safe_year_int(attrs_f),
                        typename,
                    )
                    if key not in seen_keys:
                        seen_keys.add(key)
                        selected.append((attrs_f, g))
                        added_ed += 1
                if added_ed:
                    messages.addMessage(f"  Edycja {yr or typename}: {added_ed} arkuszy.")

        return selected

    @staticmethod
    def _enable_tile_labels(lyr):
        expr = (
            'Concatenate(['
            'Trim(Concatenate([IIf(IsEmpty($feature.ROK), "", Text($feature.ROK)), '
            'IIf(IsEmpty($feature.SPEKTRUM_FORMAT), "", $feature.SPEKTRUM_FORMAT)], " ")), '
            'IIf(IsEmpty($feature.GODLO), "", $feature.GODLO)'
            '], TextFormatting.NewLine)'
        )
        try:
            if hasattr(lyr, "listLabelClasses"):
                for lc in lyr.listLabelClasses():
                    lc.expression = expr
                    lc.visible = True
            if hasattr(lyr, "showLabels"):
                lyr.showLabels = True
        except Exception:
            pass

    @staticmethod
    def _apply_simple_outline_symbology(lyr, color_rgb):
        if not lyr or not hasattr(lyr, "symbology"):
            return
        try:
            sym = lyr.symbology
            if not hasattr(sym, "updateRenderer"):
                return
            sym.updateRenderer("SimpleRenderer")
            try:
                sym.renderer.symbol.color = {"RGB": [0, 0, 0, 0]}
                sym.renderer.symbol.outlineColor = {"RGB": color_rgb}
                sym.renderer.symbol.outlineWidth = 1.5
            except Exception:
                pass
            lyr.symbology = sym
        except Exception:
            pass

    def _visualize_index_layer(self, out_fc, out_name, year_counts, messages):
        refresh_feature_class_indexes(out_fc)
        try:
            aprx = arcpy.mp.ArcGISProject("CURRENT")
            active_map = aprx.activeMap
            if not active_map:
                return None

            norm_fc = os.path.normcase(os.path.abspath(out_fc))
            fc_base = os.path.basename(out_fc)
            for old_lyr in list(active_map.listLayers()):
                old_name = getattr(old_lyr, "name", None)
                try:
                    ds = getattr(old_lyr, "dataSource", None)
                    same_ds = bool(ds and os.path.normcase(os.path.abspath(ds)) == norm_fc)
                except Exception:
                    same_ds = False
                if old_name in (out_name, fc_base) or same_ds:
                    try:
                        active_map.removeLayer(old_lyr)
                    except Exception:
                        pass

            group_lyr = active_map.createGroupLayer(out_name)
            distinct_years = sorted(year_counts.keys(), key=lambda y: (y is None, -(y or 0)))
            for idx, yr in enumerate(distinct_years):
                count = year_counts[yr]
                label = f"{yr} ({count} ark.)" if yr is not None else f"Bez roku ({count} ark.)"
                def_query = f"ROK = {yr}" if yr is not None else "ROK IS NULL"
                color_rgb = self.YEAR_PALETTE[idx % len(self.YEAR_PALETTE)]

                added = active_map.addDataFromPath(out_fc)
                if not added:
                    continue
                sub_lyr = added[0] if isinstance(added, (list, tuple)) else added
                try:
                    sub_lyr.name = label
                except Exception:
                    pass
                try:
                    sub_lyr.definitionQuery = def_query
                except Exception:
                    pass
                self._apply_simple_outline_symbology(sub_lyr, color_rgb)
                self._enable_tile_labels(sub_lyr)
                try:
                    active_map.addLayerToGroup(group_lyr, sub_lyr, "BOTTOM")
                    active_map.removeLayer(sub_lyr)
                except Exception:
                    pass
                refresh_map_layer(sub_lyr)

            try:
                for sub in group_lyr.listLayers():
                    refresh_map_layer(sub)
            except Exception:
                pass
            messages.addMessage(
                f"Utworzono grupę '{out_name}' z {len(distinct_years)} podwarstwami roczników na aktywnej mapie."
            )
            return group_lyr
        except Exception as map_err:
            messages.addWarningMessage(f"Nie udało się automatycznie dodać warstw do mapy: {map_err}")
            return None

    def _build_record(self, attrs, geom, product_label, default_uklad_h="", spectrum_format_fn=None):
        godlo = str(attrs.get("godlo") or attrs.get("arkusz") or attrs.get("nr_arkusza") or "")[:50]
        rok_int = self._safe_year_int(attrs)
        aktualnosc = str(attrs.get("aktualnosc") or self._extract_date(attrs) or "")[:30]
        warstwa_wfs = str(attrs.get("_warstwa_wfs") or "")[:100]
        piksel_m = self._parse_resolution_value(attrs)
        if callable(spectrum_format_fn):
            spektrum_format = str(spectrum_format_fn(attrs) or "")[:60]
        else:
            spektrum_format = str(attrs.get("format") or attrs.get("kolor") or "")[:60]
        uklad_xy = str(attrs.get("uklad_xy") or "")[:40]
        uklad_h = str(attrs.get("uklad_h") or default_uklad_h or "")[:40]
        zrodlo = str(attrs.get("zrodlo_danych") or "")[:60]
        pelny = self._norm_full_sheet(attrs.get("czy_ark_wypelniony"))
        dt_pzgik = str(attrs.get("dt_pzgik") or attrs.get("timeposition") or "")[:30]
        url_val = str(self._tile_url(attrs) or "")[:500]
        return (
            geom,
            godlo,
            rok_int,
            aktualnosc,
            str(product_label or "")[:80],
            warstwa_wfs,
            piksel_m,
            spektrum_format,
            uklad_xy,
            uklad_h,
            zrodlo,
            pelny,
            dt_pzgik,
            url_val,
        )

    def _run_index_export(
        self,
        in_features,
        base_url,
        year_mode,
        wybrane_lata,
        out_ws,
        raw_out_name,
        overwrite,
        derived_param,
        product_label,
        filter_fn,
        messages,
        default_uklad_h="",
        spectrum_format_fn=None,
    ):
        if not in_features:
            arcpy.AddError("Wskaż obszar wejściowy na mapie lub warstwę poligonową.")
            return None
        if not out_ws:
            out_ws = default_gdb()
        if not out_ws or not arcpy.Exists(out_ws):
            arcpy.AddError("Wskazana geobaza docelowa nie istnieje.")
            return None

        sr_2180 = arcpy.SpatialReference(2180)
        try:
            aoi_geom, bbox = self._prepare_aoi(in_features, sr_2180)
        except ValueError as aoi_err:
            arcpy.AddError(str(aoi_err))
            return None

        safe_name = re.sub(r"[^\w]", "_", raw_out_name or self.DEFAULT_OUT_NAME)
        if safe_name and safe_name[0].isdigit():
            safe_name = "L_" + safe_name
        out_name = arcpy.ValidateTableName(safe_name, out_ws)
        out_fc = os.path.join(out_ws, out_name)

        messages.addMessage(f"Faza 1/2: Pobieranie skorowidza ({product_label}) w trybie '{year_mode}'...")
        try:
            selected = self._find_index_tiles(
                base_url, bbox, aoi_geom, sr_2180, year_mode, wybrane_lata, filter_fn, messages
            )
        except ToolCancelled:
            arcpy.AddWarning("Przerwano przez użytkownika.")
            return None
        except Exception as e:
            arcpy.AddError(f"Błąd pobierania skorowidza WFS: {e}")
            return None

        if not selected:
            if overwrite and arcpy.Exists(out_fc):
                if truncate_existing_fc(out_fc):
                    messages.addMessage(f"Wyczyszczono istniejącą warstwę (brak arkuszy w obszarze): {out_name}")
            arcpy.AddWarning("Nie znaleziono arkuszy w wybranym obszarze i dla zadanych filtrów.")
            return None

        messages.addMessage(f"Faza 2/2: Zapisywanie {len(selected)} arkuszy do klasy obiektów '{out_name}'...")
        out_fc = ensure_feature_class(out_ws, out_name, "POLYGON", overwrite, sr_2180)
        add_fields_bulk(out_fc, self.INDEX_FIELDS)

        existing_keys = set()
        if not overwrite:
            try:
                with arcpy.da.SearchCursor(out_fc, ["URL_DO_POBRANIA", "ROK", "WARSTWA_WFS"]) as scur:
                    for row in scur:
                        existing_keys.add((row[0] or "", row[1], row[2] or ""))
            except Exception:
                pass

        field_names = [f[0] for f in self.INDEX_FIELDS]
        insert_cols = ["SHAPE@"] + field_names
        inserted_count = 0
        with arcpy.da.InsertCursor(out_fc, insert_cols) as icur:
            for attrs, geom in selected:
                rec = self._build_record(
                    attrs,
                    geom,
                    product_label=product_label,
                    default_uklad_h=default_uklad_h,
                    spectrum_format_fn=spectrum_format_fn,
                )
                dup_key = (rec[-1], rec[2], rec[5])
                if not overwrite and dup_key in existing_keys:
                    continue
                existing_keys.add(dup_key)
                icur.insertRow(rec)
                inserted_count += 1

        year_counts = {}
        try:
            with arcpy.da.SearchCursor(out_fc, ["ROK"]) as ycur:
                for (yr_val,) in ycur:
                    year_counts[yr_val] = year_counts.get(yr_val, 0) + 1
        except Exception:
            for attrs, _ in selected:
                yr_val = self._safe_year_int(attrs)
                year_counts[yr_val] = year_counts.get(yr_val, 0) + 1

        messages.addMessage(
            f"Zapisano nowych arkuszy: {inserted_count} (łącznie w warstwie: {sum(year_counts.values())})."
        )
        self._visualize_index_layer(out_fc, out_name, year_counts, messages)
        if derived_param is not None:
            derived_param.value = out_fc
        messages.addMessage("Zakończono pomyślnie!")
        return out_fc


class PobierzSkorowidzOrtofotomapyImpl(BaseSkorowidzFotogrametriaTool):
    """Pobiera skorowidz arkuszy ortofotomapy (Standardowa / True-Ortho) do geobazy."""

    WFS_ENDPOINTS = PobierzOrtofotomapeImpl.WFS_ENDPOINTS
    DEFAULT_OUT_NAME = "Skorowidz_Ortofotomapy"

    def __init__(self):
        super().__init__()
        self._orto_helper = PobierzOrtofotomapeImpl()

    def getParameterInfo(self):
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Required",
            direction="Input",
        )
        param_rodzaj = arcpy.Parameter(
            displayName="Rodzaj skorowidza",
            name="rodzaj_skorowidza",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_rodzaj.filter.list = list(self.WFS_ENDPOINTS.keys())
        param_rodzaj.value = "Standardowa"

        param_mode = arcpy.Parameter(
            displayName="Tryb wyboru roczników",
            name="tryb_rocznikow",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_mode.filter.list = list(self.YEAR_MODES)
        param_mode.value = self.MODE_LATEST

        param_lata = arcpy.Parameter(
            displayName="Wybierz interesujące Cię lata",
            name="wybrane_lata",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            multiValue=True,
        )
        param_lata.filter.list = self._default_years_list()
        param_lata.enabled = False

        param_scena = arcpy.Parameter(
            displayName="Rodzaj zdjęcia / spektrum",
            name="scena",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_scena.filter.list = ["Dowolna"] + list(PobierzOrtofotomapeImpl.SCENE_RULES.keys())
        param_scena.value = "Dowolna"

        param_piksel = arcpy.Parameter(
            displayName="Rozdzielczość piksela (m) [opcjonalnie]",
            name="piksel",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
        )
        param_piksel.filter.type = "Range"
        param_piksel.filter.list = [0.01, 10.0]

        param_pelny = arcpy.Parameter(
            displayName="Tylko w pełni wypełnione arkusze",
            name="pelny_arkusz",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_pelny.value = False

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Required",
            direction="Input",
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        self._init_default_gdb_param(param_out_ws)

        param_out_name = arcpy.Parameter(
            displayName="Nazwa warstwy skorowidza",
            name="out_name",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_out_name.value = self.DEFAULT_OUT_NAME

        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejącą warstwę",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_overwrite.value = True

        param_derived = arcpy.Parameter(
            displayName="Wynikowy skorowidz (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output",
        )

        return [
            param_geom,       # 0
            param_rodzaj,     # 1
            param_mode,       # 2
            param_lata,       # 3
            param_scena,      # 4
            param_piksel,     # 5
            param_pelny,      # 6
            param_out_ws,     # 7
            param_out_name,   # 8
            param_overwrite,  # 9
            param_derived,    # 10
        ]

    def updateParameters(self, p):
        self._update_year_and_ws_params(p, mode_idx=2, years_idx=3, ws_idx=7)

    def updateMessages(self, p):
        self._validate_year_mode_messages(p, mode_idx=2, years_idx=3)

    def _orto_spectrum(self, attrs):
        for key in PobierzOrtofotomapeImpl.SCENE_CANDIDATE_KEYS:
            val = attrs.get(key)
            if val:
                return str(val).strip()
        parsed = self._orto_helper._parse_feature_scene(attrs)
        return "" if parsed == "UNKNOWN" else parsed

    def execute(self, p, messages):
        with self._managed_auto_cancelling():
            check_for_updates(messages)
            in_features = p[0].value
            rodzaj = p[1].valueAsText or "Standardowa"
            year_mode = p[2].valueAsText or self.MODE_LATEST
            wybrane_lata = self._parse_years_param(p[3])
            scena = p[4].valueAsText or "Dowolna"
            piksel = float(p[5].value) if p[5].value is not None else None
            pelny_arkusz = bool(p[6].value)
            out_ws = p[7].valueAsText
            raw_out_name = p[8].valueAsText or self.DEFAULT_OUT_NAME
            overwrite = True if p[9].value is None else bool(p[9].value)
            derived = p[10] if len(p) > 10 else None

            base_url = self.WFS_ENDPOINTS.get(rodzaj)
            if not base_url:
                return arcpy.AddError(f"Nieznany rodzaj skorowidza: {rodzaj}")

            def _filter_fn(features):
                out = features
                if pelny_arkusz:
                    out = [
                        f for f in out
                        if str(f.get("czy_ark_wypelniony", "")).strip().lower() in ("1", "true", "tak", "t")
                    ]
                out = self._orto_helper._filter_by_scene(out, scena)
                if piksel is not None:
                    matched_pix = []
                    for f in out:
                        pix_val = f.get("piksel", "")
                        if pix_val:
                            m = re.search(r"(\d+(?:[\.,]\d+)?)", str(pix_val))
                            if m and abs(float(m.group(1).replace(",", ".")) - piksel) < 1e-4:
                                matched_pix.append(f)
                    out = matched_pix
                return out

            self._run_index_export(
                in_features=in_features,
                base_url=base_url,
                year_mode=year_mode,
                wybrane_lata=wybrane_lata,
                out_ws=out_ws,
                raw_out_name=raw_out_name,
                overwrite=overwrite,
                derived_param=derived,
                product_label=f"Ortofotomapa ({rodzaj})",
                filter_fn=_filter_fn,
                messages=messages,
                spectrum_format_fn=self._orto_spectrum,
            )


class PobierzSkorowidzChmurPunktowImpl(BaseSkorowidzFotogrametriaTool):
    """Pobiera skorowidz arkuszy chmur punktów LIDAR (PL-EVRF2007-NH / PL-KRON86-NH) do geobazy."""

    WFS_ENDPOINTS = PobierzChmuryPunktowImpl.WFS_ENDPOINTS
    DEFAULT_OUT_NAME = "Skorowidz_LIDAR"

    def getParameterInfo(self):
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Required",
            direction="Input",
        )
        param_uklad = arcpy.Parameter(
            displayName="Układ wysokościowy",
            name="uklad_wysokosciowy",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_uklad.filter.list = list(self.WFS_ENDPOINTS.keys())
        param_uklad.value = "PL-EVRF2007-NH"

        param_mode = arcpy.Parameter(
            displayName="Tryb wyboru roczników",
            name="tryb_rocznikow",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_mode.filter.list = list(self.YEAR_MODES)
        param_mode.value = self.MODE_LATEST

        param_lata = arcpy.Parameter(
            displayName="Wybierz interesujące Cię lata",
            name="wybrane_lata",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            multiValue=True,
        )
        param_lata.filter.list = [str(rok) for rok in range(datetime.datetime.now().year, 2010, -1)]
        param_lata.enabled = False

        param_pelny = arcpy.Parameter(
            displayName="Tylko w pełni wypełnione arkusze",
            name="pelny_arkusz",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_pelny.value = False

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Required",
            direction="Input",
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        self._init_default_gdb_param(param_out_ws)

        param_out_name = arcpy.Parameter(
            displayName="Nazwa warstwy skorowidza",
            name="out_name",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_out_name.value = self.DEFAULT_OUT_NAME

        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejącą warstwę",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_overwrite.value = True

        param_derived = arcpy.Parameter(
            displayName="Wynikowy skorowidz (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output",
        )

        return [
            param_geom,       # 0
            param_uklad,      # 1
            param_mode,       # 2
            param_lata,       # 3
            param_pelny,      # 4
            param_out_ws,     # 5
            param_out_name,   # 6
            param_overwrite,  # 7
            param_derived,    # 8
        ]

    def updateParameters(self, p):
        self._update_year_and_ws_params(p, mode_idx=2, years_idx=3, ws_idx=5)

    def updateMessages(self, p):
        self._validate_year_mode_messages(p, mode_idx=2, years_idx=3)

    @staticmethod
    def _lidar_format(attrs):
        fmt = attrs.get("format")
        if fmt:
            return str(fmt).strip()
        url_key = next((k for k in attrs if "url_do_pobrania" in k), None)
        url_val = str(attrs.get(url_key) or "").lower() if url_key else ""
        if ".laz" in url_val:
            return "LAZ"
        if ".las" in url_val:
            return "LAS"
        return "LAS/LAZ"

    def execute(self, p, messages):
        with self._managed_auto_cancelling():
            check_for_updates(messages)
            in_features = p[0].value
            uklad = p[1].valueAsText or "PL-EVRF2007-NH"
            year_mode = p[2].valueAsText or self.MODE_LATEST
            wybrane_lata = self._parse_years_param(p[3])
            pelny_arkusz = bool(p[4].value)
            out_ws = p[5].valueAsText
            raw_out_name = p[6].valueAsText or self.DEFAULT_OUT_NAME
            overwrite = True if p[7].value is None else bool(p[7].value)
            derived = p[8] if len(p) > 8 else None

            base_url = self.WFS_ENDPOINTS.get(uklad)
            if not base_url:
                return arcpy.AddError(f"Nieznany układ wysokościowy: {uklad}")

            def _filter_fn(features):
                if pelny_arkusz:
                    return [
                        f for f in features
                        if str(f.get("czy_ark_wypelniony", "")).strip().lower() in ("1", "true", "tak", "t")
                    ]
                return features

            self._run_index_export(
                in_features=in_features,
                base_url=base_url,
                year_mode=year_mode,
                wybrane_lata=wybrane_lata,
                out_ws=out_ws,
                raw_out_name=raw_out_name,
                overwrite=overwrite,
                derived_param=derived,
                product_label=f"LIDAR ({uklad})",
                filter_fn=_filter_fn,
                messages=messages,
                default_uklad_h=uklad,
                spectrum_format_fn=self._lidar_format,
            )


class PobierzSkorowidzNMTNMPTImpl(BaseSkorowidzFotogrametriaTool):
    """Pobiera skorowidz arkuszy NMT / NMPT (PL-EVRF2007-NH / PL-KRON86-NH) do geobazy."""

    WFS_ENDPOINTS = PobierzNMTNMPTImpl.WFS_ENDPOINTS
    DEFAULT_OUT_NAME = "Skorowidz_NMT"

    def __init__(self):
        super().__init__()
        self._nmt_helper = PobierzNMTNMPTImpl()

    def getParameterInfo(self):
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Required",
            direction="Input",
        )
        param_typ_danych = arcpy.Parameter(
            displayName="Typ danych",
            name="typ_danych",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_typ_danych.filter.list = ["NMT (Model Terenu)", "NMPT (Model Pokrycia Terenu)"]
        param_typ_danych.value = "NMT (Model Terenu)"

        param_uklad = arcpy.Parameter(
            displayName="Układ wysokościowy",
            name="uklad_wysokosciowy",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_uklad.filter.list = ["PL-EVRF2007-NH", "PL-KRON86-NH"]
        param_uklad.value = "PL-EVRF2007-NH"

        param_mode = arcpy.Parameter(
            displayName="Tryb wyboru roczników",
            name="tryb_rocznikow",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_mode.filter.list = list(self.YEAR_MODES)
        param_mode.value = self.MODE_LATEST

        param_lata = arcpy.Parameter(
            displayName="Wybierz interesujące Cię lata",
            name="wybrane_lata",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            multiValue=True,
        )
        param_lata.filter.list = [str(rok) for rok in range(datetime.datetime.now().year, 2000, -1)]
        param_lata.enabled = False

        param_format = arcpy.Parameter(
            displayName="Format danych (opcjonalny filtr)",
            name="format_danych",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_format.filter.list = ["Wszystkie", "Arc/Info ASCII Grid (.asc)", "TIFF (.tif / .tiff)"]
        param_format.value = "Wszystkie"

        param_rozdzielczosc = arcpy.Parameter(
            displayName="Rozdzielczość przestrzenna (m) [opcjonalnie]",
            name="rozdzielczosc",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
        )
        param_rozdzielczosc.filter.type = "Range"
        param_rozdzielczosc.filter.list = [0.1, 100.0]

        param_pelny = arcpy.Parameter(
            displayName="Tylko w pełni wypełnione arkusze",
            name="pelny_arkusz",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_pelny.value = False

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Required",
            direction="Input",
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        self._init_default_gdb_param(param_out_ws)

        param_out_name = arcpy.Parameter(
            displayName="Nazwa warstwy skorowidza",
            name="out_name",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_out_name.value = self.DEFAULT_OUT_NAME

        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejącą warstwę",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_overwrite.value = True

        param_derived = arcpy.Parameter(
            displayName="Wynikowy skorowidz (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output",
        )

        return [
            param_geom,          # 0
            param_typ_danych,    # 1
            param_uklad,         # 2
            param_mode,          # 3
            param_lata,          # 4
            param_format,        # 5
            param_rozdzielczosc, # 6
            param_pelny,         # 7
            param_out_ws,        # 8
            param_out_name,      # 9
            param_overwrite,     # 10
            param_derived,       # 11
        ]

    def updateParameters(self, p):
        self._update_year_and_ws_params(p, mode_idx=3, years_idx=4, ws_idx=8)
        if p and len(p) > 9:
            typ_val = p[1].valueAsText or "NMT"
            is_nmpt = "NMPT" in typ_val
            cur_name = p[9].valueAsText
            if is_nmpt and (not cur_name or cur_name == "Skorowidz_NMT"):
                p[9].value = "Skorowidz_NMPT"
            elif not is_nmpt and (not cur_name or cur_name == "Skorowidz_NMPT"):
                p[9].value = "Skorowidz_NMT"

    def updateMessages(self, p):
        self._validate_year_mode_messages(p, mode_idx=3, years_idx=4)

    def execute(self, p, messages):
        with self._managed_auto_cancelling():
            check_for_updates(messages)
            in_features = p[0].value
            typ_danych_val = p[1].valueAsText or "NMT (Model Terenu)"
            key_typ = "NMPT" if "NMPT" in typ_danych_val else "NMT"
            uklad = p[2].valueAsText or "PL-EVRF2007-NH"
            year_mode = p[3].valueAsText or self.MODE_LATEST
            wybrane_lata = self._parse_years_param(p[4])
            format_danych = p[5].valueAsText or "Wszystkie"
            rozdzielczosc = float(p[6].value) if p[6].value is not None else None
            pelny_arkusz = bool(p[7].value)
            out_ws = p[8].valueAsText
            raw_out_name = p[9].valueAsText or f"Skorowidz_{key_typ}"
            overwrite = True if p[10].value is None else bool(p[10].value)
            derived = p[11] if len(p) > 11 else None

            base_url = self.WFS_ENDPOINTS[key_typ].get(uklad)
            if not base_url:
                return arcpy.AddError(f"Nieznany układ wysokościowy: {uklad}")

            def _filter_fn(features):
                out = features
                if pelny_arkusz:
                    out = [
                        f for f in out
                        if str(f.get("czy_ark_wypelniony", "")).strip().lower() in ("1", "true", "tak", "t")
                    ]
                out = [f for f in out if self._nmt_helper._matches_format(f, format_danych, require_raster=False)]
                if rozdzielczosc is not None:
                    matched_res = []
                    for f in out:
                        res_val = f.get("char_przestrz", "")
                        if res_val:
                            m = re.search(r"(\d+(?:[\.,]\d+)?)", str(res_val))
                            if m and abs(float(m.group(1).replace(",", ".")) - rozdzielczosc) < 1e-4:
                                matched_res.append(f)
                    out = matched_res
                return out

            self._run_index_export(
                in_features=in_features,
                base_url=base_url,
                year_mode=year_mode,
                wybrane_lata=wybrane_lata,
                out_ws=out_ws,
                raw_out_name=raw_out_name,
                overwrite=overwrite,
                derived_param=derived,
                product_label=f"{key_typ} ({uklad})",
                filter_fn=_filter_fn,
                messages=messages,
                default_uklad_h=uklad,
                spectrum_format_fn=lambda a: str(a.get("format") or "").strip(),
            )
