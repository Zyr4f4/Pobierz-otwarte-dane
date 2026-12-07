# -*- coding: utf-8 -*-
"""Moduł narzędzia do pobierania i konwersji Bazy Danych Obiektów Ogólnogeograficznych (BDOO)."""

import datetime
import os
import re
import shutil
import xml.etree.ElementTree as ET

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.core.gdb import (
    add_group_layers_to_map,
    default_gdb,
    ensure_feature_class,
    refresh_feature_class_indexes,
)
from src.core.gml import (
    clean_field_name,
    parse_gml_geometry_wkt,
    pts_from_coordinates,
    pts_from_poslist,
)
from src.core.teryt_ui import extract_teryt_code
from src.utils import (
    FileDownloader,
    HttpClient,
    ToolCancelled,
    add_fields_bulk,
    check_for_updates,
    load_bdot_db,
    load_teryt_db,
)

_CLASS_CODE_RE = re.compile(r"(?:^|[_.\-])(O[TK]_[A-Za-z0-9]+_[ALP])$", re.IGNORECASE)
_URL_YEAR_RE = re.compile(r"<(?:\w+:)?URL_(\d{4})>")
_XSI_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_GML32_ID = "{http://www.opengis.net/gml/3.2}id"
_GML31_ID = "{http://www.opengis.net/gml}id"


class PobierzBDOOImpl(object):
    """Implementacja narzędzia pobierania i konwersji paczek BDOO (GML/ZIP) z zasobów GUGiK."""

    WMS_INFO_URL = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/BDOO/WMS/PobieranieBDOO"
    URL_WOJ_TEMPLATE = "https://opendata.geoportal.gov.pl/bdoo/{year}/PL.PZGiK.201.{woj_code}.zip"
    URL_POLSKA_TEMPLATE = "https://opendata.geoportal.gov.pl/bdoo/{year}/Polska_BDOO.zip"
    SCOPE_WOJ = "Województwo"
    SCOPE_POLSKA = "Cała Polska"
    YEAR_LATEST = "Najnowsza (automatycznie)"
    DEFAULT_FALLBACK_YEAR = "2026"

    def __init__(self):
        self.downloader = FileDownloader()

    @staticmethod
    def _param_text(param):
        val = getattr(param, "valueAsText", None)
        if val is not None and str(val) != "":
            return str(val)
        raw = getattr(param, "value", None)
        return str(raw) if raw is not None and str(raw) != "" else None

    @staticmethod
    def _param_bool(param):
        val = getattr(param, "value", None)
        if isinstance(val, bool):
            return val
        txt = getattr(param, "valueAsText", None)
        if txt is not None:
            return str(txt).strip().lower() in ("true", "1", "yes", "tak")
        return bool(val)

    def getParameterInfo(self):
        if arcpy is None:
            return []

        param_scope = arcpy.Parameter(
            displayName="Zakres danych",
            name="zakres",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_scope.filter.list = [self.SCOPE_WOJ, self.SCOPE_POLSKA]
        param_scope.value = self.SCOPE_WOJ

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
        param_woj.filter.list = woj_list

        max_year = max(datetime.datetime.now().year, int(self.DEFAULT_FALLBACK_YEAR))
        year_choices = [self.YEAR_LATEST] + [str(r) for r in range(max_year, 2020, -1)] + ["2015"]
        param_year = arcpy.Parameter(
            displayName="Wersja / rok danych",
            name="rok",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_year.filter.list = year_choices
        param_year.value = self.YEAR_LATEST

        param_out_dir = arcpy.Parameter(
            displayName="Folder docelowy na pobrane paczki ZIP",
            name="out_dir",
            datatype="DEFolder",
            parameterType="Required",
            direction="Input",
        )

        param_process_all = arcpy.Parameter(
            displayName="Wypakuj ZIP, konwertuj GML do geobazy i dodaj warstwy do aktywnej mapy",
            name="process_all",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_process_all.value = True

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa dla importu",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input",
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        ws_default = default_gdb()
        if ws_default:
            param_out_ws.value = ws_default

        param_overwrite = arcpy.Parameter(
            displayName="Pobierz ponownie / nadpisz w geobazie, jeśli istnieje",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_overwrite.value = False

        param_derived = arcpy.Parameter(
            displayName="Ścieżka do pobranych danych (Ukryta)",
            name="out_path",
            datatype="DEFolder",
            parameterType="Derived",
            direction="Output",
        )

        return [
            param_scope,
            param_woj,
            param_year,
            param_out_dir,
            param_process_all,
            param_out_ws,
            param_overwrite,
            param_derived,
        ]

    def updateParameters(self, p):
        if not p or len(p) < 6:
            return
        is_woj = self._param_text(p[0]) == self.SCOPE_WOJ
        p[1].enabled = is_woj
        p[5].enabled = self._param_bool(p[4])
        if not self._param_text(p[5]):
            ws_default = default_gdb()
            if ws_default:
                p[5].value = ws_default

    def updateMessages(self, p):
        if not p or len(p) < 6:
            return
        is_woj = self._param_text(p[0]) == self.SCOPE_WOJ
        if is_woj and not self._param_text(p[1]):
            p[1].setErrorMessage("Wybierz województwo z listy.")
        else:
            p[1].clearMessage()

        if self._param_bool(p[4]) and not self._param_text(p[5]) and not default_gdb():
            p[5].setErrorMessage(
                "Wskaż geobazę docelową (.gdb) dla importu warstw BDOO lub odznacz opcję importu."
            )
        else:
            p[5].clearMessage()

    def _discover_latest_year(self, messages=None):
        query_url = (
            f"{self.WMS_INFO_URL}?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetFeatureInfo"
            "&LAYERS=Panstwo&QUERY_LAYERS=Panstwo&STYLES=&SRS=EPSG:2180"
            "&BBOX=630000,480000,640000,490000&WIDTH=100&HEIGHT=100&X=50&Y=50"
            "&INFO_FORMAT=application/vnd.ogc.gml"
        )
        try:
            raw = HttpClient.fetch_bytes(query_url, timeout=20, retries=2)
            text = raw.decode("utf-8", errors="ignore")
            years = [int(y) for y in _URL_YEAR_RE.findall(text)]
            if years:
                return str(max(years))
        except ToolCancelled:
            raise
        except Exception as exc:
            if messages is not None:
                messages.addWarningMessage(
                    f"Nie udało się automatycznie odczytać najnowszej wersji BDOO z WMS ({exc}); "
                    f"używam domyślnego rocznika {self.DEFAULT_FALLBACK_YEAR}."
                )
        if messages is not None:
            messages.addWarningMessage(
                f"Brak informacji o rocznikach BDOO w odpowiedzi WMS; używam rocznika {self.DEFAULT_FALLBACK_YEAR}."
            )
        return self.DEFAULT_FALLBACK_YEAR

    @classmethod
    def _validate_inputs(cls, scope, woj_val, year_val):
        scope_clean = str(scope or "").strip()
        if scope_clean not in (cls.SCOPE_WOJ, cls.SCOPE_POLSKA):
            raise ValueError(f"Nieprawidłowy zakres danych BDOO: '{scope}'.")

        year_clean = str(year_val or "").strip()
        if year_clean != cls.YEAR_LATEST and not re.fullmatch(r"\d{4}", year_clean):
            raise ValueError(f"Nieprawidłowy rok danych BDOO: '{year_val}'.")

        if scope_clean == cls.SCOPE_WOJ:
            woj_code = extract_teryt_code(woj_val)
            if not re.fullmatch(r"\d{2}", str(woj_code or "")):
                raise ValueError(f"Nieprawidłowy kod TERYT województwa: '{woj_val}'.")
            woj_nazwa = re.sub(r"\s*\([^()]+\)\s*$", "", str(woj_val or "").strip()).strip() or str(woj_code)
            return scope_clean, str(woj_code), woj_nazwa, year_clean

        return scope_clean, None, "Polska", year_clean

    def _build_download_spec(self, scope, year, woj_code=None, woj_nazwa=None):
        if scope == self.SCOPE_POLSKA:
            return {
                "url": self.URL_POLSKA_TEMPLATE.format(year=year),
                "file_name": f"Polska_BDOO_{year}.zip",
                "folder_name": f"Polska_BDOO_{year}",
                "fc_prefix": f"BDOO_PL_{year}_",
                "group_name": f"BDOO {year} - Polska",
                "progress_download": f"Pobieranie krajowej paczki BDOO ({year})...",
                "download_error_prefix": f"Nie udało się pobrać krajowej paczki BDOO za rok {year}",
            }

        nazwa_txt = woj_nazwa or str(woj_code)
        clean_woj = re.sub(r'[\\/*?:"<>| ]', "_", nazwa_txt)
        return {
            "url": self.URL_WOJ_TEMPLATE.format(year=year, woj_code=woj_code),
            "file_name": f"PL.PZGiK.201.{woj_code}_{clean_woj}_BDOO_{year}.zip",
            "folder_name": f"{woj_code}_{clean_woj}_BDOO_{year}",
            "fc_prefix": f"BDOO_{woj_code}_{year}_",
            "group_name": f"BDOO {year} - {nazwa_txt} ({woj_code})",
            "progress_download": f"Pobieranie paczki BDOO dla woj. {nazwa_txt} ({year})...",
            "download_error_prefix": f"Nie udało się pobrać paczki BDOO za rok {year} dla woj. {nazwa_txt} ({woj_code})",
        }

    def _extract_zip_recursive(self, zip_path, target_extract_path, overwrite, messages=None):
        """Bezpiecznie rozpakowuje archiwum ZIP oraz zagnieżdżone paczki wojewódzkie (np. w Polska_BDOO.zip)."""
        if overwrite and os.path.exists(target_extract_path):
            shutil.rmtree(target_extract_path, ignore_errors=True)

        already_extracted = False
        if os.path.exists(target_extract_path):
            with os.scandir(target_extract_path) as it:
                already_extracted = any(it)

        if not already_extracted:
            if messages is not None:
                messages.addMessage(f"Wypakowywanie do: {target_extract_path}...")
            self.downloader.safe_extract_all(zip_path, target_extract_path)
        elif messages is not None:
            messages.addMessage(f"Używam istniejącego folderu z danymi: {os.path.basename(target_extract_path)}")

        nested_zips = []
        for root_d, _, files in os.walk(target_extract_path):
            for fn in sorted(files):
                if fn.lower().endswith(".zip"):
                    nested_zips.append(os.path.join(root_d, fn))

        for nested_zip in nested_zips:
            if self.downloader.is_cancelled():
                raise ToolCancelled("Przerwano przez użytkownika.")
            stem = os.path.splitext(os.path.basename(nested_zip))[0]
            parent_dir = os.path.dirname(nested_zip)
            stem_dir = os.path.join(parent_dir, stem)
            nested_ready = False
            if not overwrite and os.path.isdir(stem_dir):
                with os.scandir(stem_dir) as it:
                    nested_ready = any(it)
            if not nested_ready:
                if messages is not None:
                    messages.addMessage(f"  Rozpakowywanie archiwum składowego: {os.path.basename(nested_zip)}...")
                self.downloader.safe_extract_all(nested_zip, parent_dir)

    @staticmethod
    def _extract_class_code(filename):
        stem = os.path.splitext(os.path.basename(str(filename)))[0]
        match = _CLASS_CODE_RE.search(stem)
        return match.group(1).upper() if match else None

    @classmethod
    def _collect_gml_by_class(cls, folder_path):
        class_files = {}
        for root_d, dirnames, files in os.walk(folder_path):
            dirnames[:] = sorted(d for d in dirnames if d.upper() != "XSD")
            for fn in sorted(files):
                if not fn.lower().endswith((".gml", ".xml")):
                    continue
                class_code = cls._extract_class_code(fn)
                if class_code:
                    class_files.setdefault(class_code, []).append(os.path.join(root_d, fn))
        return class_files

    @staticmethod
    def _extract_line_points(elem):
        pl = elem.find("./{*}posList")
        if pl is not None and pl.text:
            dim = 2
            raw_dim = pl.attrib.get("srsDimension")
            if raw_dim:
                try:
                    dim = max(2, int(raw_dim))
                except ValueError:
                    dim = 2
            return pts_from_poslist(pl.text, dim=dim, swap_axes=False)

        coords_el = elem.find("./{*}coordinates")
        if coords_el is not None and coords_el.text:
            return pts_from_coordinates(coords_el.text, swap_axes=False)

        pos_els = elem.findall("./{*}pos")
        if pos_els:
            pts = []
            for p_el in pos_els:
                if p_el.text:
                    pts.extend(pts_from_poslist(p_el.text, dim=2, swap_axes=False))
            return pts
        return []

    @classmethod
    def _parse_bdoo_geometry_wkt(cls, geom_el):
        """Parsuje geometrię GML BDOO w EPSG:2180 (kolejność osi Easting Northing -> swap_axes=False)."""
        if geom_el is None:
            return None

        has_poly = False
        curve_els = []
        line_els = []
        for sub in geom_el.iter():
            tag = sub.tag.split("}")[-1]
            if tag in ("Polygon", "PolygonPatch"):
                has_poly = True
                break
            if tag == "Curve":
                curve_els.append(sub)
            elif tag == "LineString":
                line_els.append(sub)

        if not has_poly and (curve_els or line_els):
            all_lines = []
            for curve_el in curve_els:
                curve_parts = []
                seg_container = curve_el.find("./{*}segments")
                segments = list(seg_container) if seg_container is not None else [curve_el]
                for seg in segments:
                    pts = cls._extract_line_points(seg)
                    if not pts:
                        # Fallback dla nietypowych segmentów z głębszym zagnieżdżeniem posList
                        deep_pl = seg.find(".//{*}posList")
                        if deep_pl is not None and deep_pl.text:
                            pts = pts_from_poslist(deep_pl.text, dim=2, swap_axes=False)
                    if len(pts) < 2:
                        continue
                    if curve_parts and curve_parts[-1][-1] == pts[0]:
                        curve_parts[-1].extend(pts[1:])
                    else:
                        curve_parts.append(list(pts))
                all_lines.extend(curve_parts)

            if not curve_els:
                for line_el in line_els:
                    pts = cls._extract_line_points(line_el)
                    if len(pts) >= 2:
                        all_lines.append(pts)

            if len(all_lines) == 1:
                return f"LINESTRING ({', '.join(all_lines[0])})"
            if len(all_lines) > 1:
                parts = ", ".join(f"({', '.join(pts)})" for pts in all_lines)
                return f"MULTILINESTRING ({parts})"
            return None

        return parse_gml_geometry_wkt(geom_el, default_swap_axes=False)

    @staticmethod
    def _extract_feature_attrs(feat_el):
        collected = {}

        def _push(raw_name, val):
            text = str(val or "").strip()
            if not text:
                return
            col = clean_field_name(raw_name, max_len=31)
            bucket = collected.setdefault(col, [])
            if text not in bucket:
                bucket.append(text)

        gml_id = feat_el.attrib.get(_GML32_ID) or feat_el.attrib.get(_GML31_ID) or feat_el.attrib.get("id")
        if gml_id:
            _push("GML_ID", gml_id)

        for child in feat_el:
            ctag = child.tag.split("}")[-1]
            if ctag.lower() in ("geometria", "boundedby"):
                continue
            if child.attrib.get(_XSI_NIL, "").lower() == "true":
                continue

            sub_elems = list(child)
            if not sub_elems:
                val = (child.text or "").strip()
                if not val:
                    val = (child.attrib.get(_XLINK_HREF) or child.attrib.get("href") or "").strip()
                _push(ctag, val)
            else:
                added_leaf = False
                for sub in child.iter():
                    if sub is child or list(sub):
                        continue
                    if sub.attrib.get(_XSI_NIL, "").lower() == "true":
                        continue
                    stag = sub.tag.split("}")[-1]
                    val = (sub.text or "").strip()
                    if not val:
                        val = (sub.attrib.get(_XLINK_HREF) or sub.attrib.get("href") or "").strip()
                    if val:
                        _push(stag, val)
                        added_leaf = True
                if not added_leaf:
                    href = (child.attrib.get(_XLINK_HREF) or child.attrib.get("href") or "").strip()
                    if href:
                        _push(ctag, href)

        return {k: "; ".join(v) for k, v in collected.items()}

    @classmethod
    def _parse_gml_file(cls, gml_path, cancel_check=None):
        records = []
        count = 0
        for _, elem in ET.iterparse(gml_path, events=("end",)):
            local_tag = elem.tag.split("}")[-1]
            if local_tag not in ("featureMember", "member"):
                continue
            count += 1
            if cancel_check is not None and count % 200 == 0 and cancel_check():
                raise ToolCancelled("Przerwano przez użytkownika.")
            feat_el = next(iter(elem), None)
            if feat_el is not None:
                geom_el = None
                for child in feat_el:
                    if child.tag.split("}")[-1].lower() == "geometria":
                        geom_el = child
                        break
                wkt = cls._parse_bdoo_geometry_wkt(geom_el)
                if wkt:
                    attrs = cls._extract_feature_attrs(feat_el)
                    records.append((wkt, attrs))
            elem.clear()
        return records

    @staticmethod
    def _geom_type_for_class(class_code, records=None):
        upper = str(class_code or "").upper()
        if upper.endswith("_A"):
            return "POLYGON"
        if upper.endswith("_L"):
            return "POLYLINE"
        if upper.endswith("_P"):
            return "POINT"
        for wkt, _ in (records or ()):
            u = wkt.upper()
            if u.startswith(("POLYGON", "MULTIPOLYGON")):
                return "POLYGON"
            if u.startswith(("LINESTRING", "MULTILINESTRING")):
                return "POLYLINE"
            if u.startswith("POINT"):
                return "POINT"
        return "POLYGON"

    def _write_class_to_gdb(self, out_ws, fc_raw, geom_type, records, overwrite, sr_2180, messages=None):
        if not records:
            return (None, 0)

        priority = {"GML_ID": 0, "LOKALNYID": 1, "NAZWA": 2}
        max_lens = {}
        for _, attrs in records:
            for k, v in attrs.items():
                cur = max_lens.get(k, 0)
                vlen = len(str(v))
                if vlen > cur:
                    max_lens[k] = vlen

        field_names = sorted(max_lens.keys(), key=lambda name: (priority.get(name, 99), name))
        fields_def = []
        field_limits = {}
        for name in field_names:
            limit = min(max(max_lens[name] + 16, 64), 4000)
            field_limits[name] = limit
            fields_def.append((name, "TEXT", name, limit))

        fc_name = arcpy.ValidateTableName(fc_raw, out_ws)
        fc_path_guess = os.path.join(out_ws, fc_name)
        fc_existed = bool(arcpy.Exists(fc_path_guess))

        out_fc = ensure_feature_class(out_ws, fc_raw, geom_type, overwrite, sr_2180)
        add_fields_bulk(out_fc, fields_def)

        inserted = 0
        cursor_fields = ["SHAPE@WKT"] + field_names
        with arcpy.da.InsertCursor(out_fc, cursor_fields) as cursor:
            for idx, (wkt, attrs) in enumerate(records, 1):
                if idx % 200 == 0 and self.downloader.is_cancelled():
                    raise ToolCancelled("Przerwano przez użytkownika.")
                if not wkt:
                    continue
                row = [wkt]
                for fname in field_names:
                    val = attrs.get(fname)
                    if val is not None:
                        lim = field_limits[fname]
                        sval = str(val)
                        row.append(sval[:lim] if len(sval) > lim else sval)
                    else:
                        row.append(None)
                try:
                    cursor.insertRow(row)
                    inserted += 1
                except Exception:
                    continue

        if inserted == 0:
            if not fc_existed:
                try:
                    arcpy.management.Delete(out_fc)
                except Exception:
                    pass
            return (None, 0)

        if fc_existed:
            refresh_feature_class_indexes(out_fc)
        return (out_fc, inserted)

    def execute(self, p, messages):
        check_for_updates(messages)
        overwrite = self._param_bool(p[6])
        original_overwrite = arcpy.env.overwriteOutput
        arcpy.env.overwriteOutput = overwrite
        try:
            self._execute_impl(p, messages, overwrite)
        finally:
            arcpy.env.overwriteOutput = original_overwrite
            arcpy.ResetProgressor()

    def _execute_impl(self, p, messages, overwrite):
        scope_raw = self._param_text(p[0]) or self.SCOPE_WOJ
        woj_val = self._param_text(p[1])
        year_raw = self._param_text(p[2]) or self.YEAR_LATEST
        out_dir = self._param_text(p[3])
        process_all = self._param_bool(p[4])
        out_ws = self._param_text(p[5])
        if process_all and not out_ws:
            out_ws = default_gdb()

        if not out_dir:
            return arcpy.AddError("Wskaż folder docelowy na pobrane paczki ZIP.")

        try:
            scope, woj_code, woj_nazwa, year_input = self._validate_inputs(scope_raw, woj_val, year_raw)
        except ValueError as val_err:
            return arcpy.AddError(str(val_err))

        try:
            if year_input == self.YEAR_LATEST:
                arcpy.SetProgressor("default", "Sprawdzanie najnowszej wersji danych BDOO...")
                year = self._discover_latest_year(messages)
                messages.addMessage(f"Wykryta najnowsza wersja BDOO: {year}")
            else:
                year = year_input

            os.makedirs(out_dir, exist_ok=True)
            spec = self._build_download_spec(scope, year, woj_code=woj_code, woj_nazwa=woj_nazwa)

            arcpy.SetProgressor("step", spec["progress_download"], 0, 1, 1)
            try:
                zip_path = self.downloader.download(
                    url=spec["url"],
                    out_folder=out_dir,
                    target_filename=spec["file_name"],
                    overwrite=overwrite,
                    check_type="zip",
                )
                arcpy.SetProgressorPosition(1)
            except ToolCancelled:
                return arcpy.AddWarning("Przerwano przez użytkownika.")
            except Exception as exc:
                return arcpy.AddError(f"{spec['download_error_prefix']}: {exc}")

            if not process_all:
                if len(p) > 7:
                    p[7].value = out_dir
                messages.addMessage("Zakończono pomyślnie!")
                return

            out_dir_abs = os.path.abspath(out_dir)
            target_extract_path = os.path.abspath(os.path.join(out_dir_abs, spec["folder_name"]))
            if (
                not self.downloader._is_inside(out_dir_abs, target_extract_path)
                or os.path.normcase(target_extract_path) == os.path.normcase(out_dir_abs)
            ):
                return arcpy.AddError(f"Niedozwolona ścieżka folderu rozpakowania: {spec['folder_name']}")

            arcpy.SetProgressor("default", "Rozpakowywanie paczki BDOO...")
            try:
                self._extract_zip_recursive(zip_path, target_extract_path, overwrite, messages=messages)
            except ToolCancelled:
                return arcpy.AddWarning("Przerwano przez użytkownika.")
            except Exception as ext_err:
                return arcpy.AddError(f"Nie udało się rozpakować archiwum ZIP: {ext_err}")

            if out_ws and arcpy.Exists(out_ws):
                class_files = self._collect_gml_by_class(target_extract_path)
                if not class_files:
                    messages.addWarningMessage("Brak warstw przestrzennych GML/XML w rozpakowanej paczce BDOO.")
                else:
                    bdot_raw = load_bdot_db()
                    if isinstance(bdot_raw, dict) and "slownik_klas" in bdot_raw:
                        bdot_dict = bdot_raw.get("slownik_klas", {})
                        layer_order = bdot_raw.get("kolejnosc_warstw", [])
                    else:
                        bdot_dict = bdot_raw if isinstance(bdot_raw, dict) else {}
                        layer_order = []
                    bdot_dict_upper = {str(k).upper(): v for k, v in bdot_dict.items()}
                    layer_order_map = {str(c).upper(): i for i, c in enumerate(layer_order)}

                    sorted_classes = sorted(
                        class_files.keys(),
                        key=lambda code: (layer_order_map.get(code.upper(), 9999), code.upper()),
                    )
                    total_classes = len(sorted_classes)
                    total_steps = total_classes + 1
                    current_step = 0
                    arcpy.SetProgressor(
                        "step",
                        f"Konwersja BDOO {year} (0/{total_classes})...",
                        0,
                        total_steps,
                        1,
                    )

                    sr_2180 = arcpy.SpatialReference(2180)
                    imported_layers = []
                    messages.addMessage(f"Konwersja {total_classes} klas BDOO do geobazy: {out_ws}...")

                    for idx, class_code in enumerate(sorted_classes, 1):
                        if self.downloader.is_cancelled():
                            raise ToolCancelled("Przerwano przez użytkownika.")

                        opis_klasy = bdot_dict_upper.get(class_code.upper(), "Obiekt ogólnogeograficzny")
                        fc_raw = f"{spec['fc_prefix']}{class_code}"
                        fc_name = arcpy.ValidateTableName(fc_raw, out_ws)
                        out_fc_path = os.path.join(out_ws, fc_name)
                        layer_display_name = f"[{class_code}] {opis_klasy} ({year})"

                        arcpy.SetProgressorLabel(f"Konwersja BDOO [{idx}/{total_classes}]: {fc_name}")

                        if not arcpy.Exists(out_fc_path) or overwrite:
                            all_records = []
                            for gml_file in class_files[class_code]:
                                try:
                                    all_records.extend(
                                        self._parse_gml_file(gml_file, cancel_check=self.downloader.is_cancelled)
                                    )
                                except ToolCancelled:
                                    raise
                                except Exception as parse_err:
                                    messages.addWarningMessage(
                                        f"  [{idx}/{total_classes}] Błąd parsowania {os.path.basename(gml_file)}: {parse_err}"
                                    )

                            if all_records:
                                geom_type = self._geom_type_for_class(class_code, all_records)
                                try:
                                    saved_fc, inserted = self._write_class_to_gdb(
                                        out_ws, fc_raw, geom_type, all_records, overwrite, sr_2180, messages=messages
                                    )
                                    if saved_fc and inserted > 0:
                                        imported_layers.append((saved_fc, layer_display_name, geom_type))
                                        messages.addMessage(
                                            f"  [{idx}/{total_classes}] Zaimportowano: {fc_name} ({inserted} obiektów)"
                                        )
                                except ToolCancelled:
                                    raise
                                except Exception as imp_err:
                                    messages.addWarningMessage(
                                        f"  [{idx}/{total_classes}] Pominięto klasę {class_code}: {imp_err}"
                                    )
                        else:
                            geom_type = self._geom_type_for_class(class_code)
                            imported_layers.append((out_fc_path, layer_display_name, geom_type))
                            messages.addMessage(f"  [{idx}/{total_classes}] Istnieje w bazie: {fc_name}")

                        current_step += 1
                        arcpy.SetProgressorPosition(current_step)

                    messages.addMessage(
                        f"Zaimportowano łącznie {len(imported_layers)} warstw BDOO do geobazy."
                    )

                    if imported_layers and not self.downloader.is_cancelled():
                        arcpy.SetProgressorLabel(
                            f"Dodawanie {len(imported_layers)} warstw BDOO do mapy..."
                        )
                        add_group_layers_to_map(spec["group_name"], imported_layers, messages=messages)
                        arcpy.SetProgressorPosition(total_steps)
            else:
                messages.addWarningMessage("Nie wskazano poprawnej geobazy docelowej (.gdb) — pominięto konwersję GML.")

            if len(p) > 7:
                p[7].value = out_dir

            if not self.downloader.is_cancelled():
                messages.addMessage("Zakończono pomyślnie!")
        except ToolCancelled:
            return arcpy.AddWarning("Przerwano przez użytkownika.")
