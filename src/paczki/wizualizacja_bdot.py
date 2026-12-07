# -*- coding: utf-8 -*-
"""Wizualizacja kartograficzna BDOT10k (PDF / GeoTIFF) oraz skorowidze arkuszy w układzie PL-1992."""

import concurrent.futures
import datetime
import os
import random
import re
import time
import urllib.parse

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
from src.core.godla import PL1992SheetGrid
from src.core.teryt_ui import BaseAreaTERYTMixin, extract_teryt_code
from src.utils import (
    DownloadError,
    FileDownloader,
    HttpClient,
    ToolCancelled,
    add_fields_bulk,
    check_for_updates,
    load_teryt_db,
    save_metadata_csv,
)

WMS_URL = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/BDOT/WMS/PobieranieArkuszeMapBDOT10k"
OPENDATA_BASE = "https://opendata.geoportal.gov.pl/Mapy/Topograficzne"

SCALE_ORDER = ["1:10 000", "1:25 000", "1:50 000", "1:100 000"]
SCALE_CONFIG = {
    "1:10 000": {
        "dir": "Wizualizacja_BDOT10k_10000",
        "wms_layer": "Mapy10k",
        "denom": 10000,
        "color": [228, 26, 28, 100],
    },
    "1:25 000": {
        "dir": "Wizualizacja_BDOT10k_25000",
        "wms_layer": "Mapy25k",
        "denom": 25000,
        "color": [55, 126, 184, 100],
    },
    "1:50 000": {
        "dir": "Wizualizacja_BDOT10k_50000",
        "wms_layer": "Mapy50k",
        "denom": 50000,
        "color": [77, 175, 74, 100],
    },
    "1:100 000": {
        "dir": "Wizualizacja_BDOT10k_100000",
        "wms_layer": "Mapy100k",
        "denom": 100000,
        "color": [152, 78, 163, 100],
    },
}


def build_wizualizacja_urls(godlo, scale=None):
    """Zwraca krotkę (url_pdf, url_tif) dla wskazanego godła PL-1992 i opcjonalnej skali."""
    info = PL1992SheetGrid.parse_godlo(godlo)
    eff_scale = PL1992SheetGrid._ensure_scale(scale) if scale else info["scale"]
    if eff_scale not in SCALE_CONFIG:
        raise ValueError(f"Skala '{eff_scale}' nie jest obsługiwana przez Wizualizację BDOT10k.")

    norm_godlo = info["godlo"]
    cfg = SCALE_CONFIG[eff_scale]
    if eff_scale == "1:100 000":
        subdir = f"{info['band']}-{info['zone']:02d}"
    else:
        subdir = info["parent_100k"]

    base = f"{OPENDATA_BASE}/{cfg['dir']}/{subdir}/{norm_godlo}"
    return f"{base}.pdf", f"{base}.tif"


def parse_wms_gfi_html(html_text):
    """Parsuje odpowiedź HTML z WMS GetFeatureInfo usługi PobieranieArkuszeMapBDOT10k."""
    txt = str(html_text or "")
    result = {
        "godlo": "",
        "nazwa": "",
        "url_pdf": "",
        "url_tif": "",
        "data_bdot": "",
    }
    if not txt.strip():
        return result

    m_godlo = re.search(r"God[^:]*:</th>\s*<td>(?:<a[^>]*>)?([^<\s]+)", txt, re.IGNORECASE)
    if m_godlo:
        result["godlo"] = m_godlo.group(1).strip()

    m_title = re.search(r'<th\s+colspan="2">([^<]+)</th>', txt, re.IGNORECASE)
    if m_title:
        raw_title = re.sub(r"\s+", " ", m_title.group(1)).strip()
        clean_name = re.sub(r"^Arkusz\s*-\s*[A-Za-z]-\d{1,2}-\d{1,3}(?:-[A-Za-z0-9]+)*\s*", "", raw_title).strip()
        result["nazwa"] = clean_name

    for href in re.findall(r'href="([^"]+)"', txt, re.IGNORECASE):
        low = href.lower()
        if low.endswith(".pdf") and not result["url_pdf"]:
            result["url_pdf"] = href.strip()
        elif low.endswith((".tif", ".tiff")) and not result["url_tif"]:
            result["url_tif"] = href.strip()

    m_date = re.search(
        r"Stan\s+bazy\s+BDOT10k[^<]*</th>\s*<td>\s*(\d{4}-\d{2}-\d{2})",
        txt,
        re.IGNORECASE | re.DOTALL,
    )
    if m_date:
        result["data_bdot"] = m_date.group(1).strip()

    return result


def fetch_wms_sheet_info(godlo, scale, timeout=20):
    """Pobiera metadane pojedynczego arkusza z usługi WMS (GetFeatureInfo HTML)."""
    eff_scale = PL1992SheetGrid._ensure_scale(scale)
    cfg = SCALE_CONFIG.get(eff_scale)
    if not cfg:
        return {}
    cx, cy = PL1992SheetGrid.sheet_center_2180(godlo)
    bbox = f"{cx - 500.0:.2f},{cy - 500.0:.2f},{cx + 500.0:.2f},{cy + 500.0:.2f}"
    layer = cfg["wms_layer"]
    params = urllib.parse.urlencode({
        "SERVICE": "WMS",
        "VERSION": "1.1.1",
        "REQUEST": "GetFeatureInfo",
        "LAYERS": layer,
        "QUERY_LAYERS": layer,
        "SRS": "EPSG:2180",
        "BBOX": bbox,
        "WIDTH": "101",
        "HEIGHT": "101",
        "X": "50",
        "Y": "50",
        "INFO_FORMAT": "text/html",
        "FEATURE_COUNT": "5",
    })
    html = HttpClient.fetch_text(f"{WMS_URL}?{params}", timeout=timeout)
    return parse_wms_gfi_html(html)


def _populate_teryt_cascade(p, db, woj_idx, pow_idx, gmi_idx=None):
    """Aktualizuje listy rozwijane województw, powiatów i gmin w parametrach ArcPy."""
    if not db or not isinstance(db, dict):
        return
    woj_id = extract_teryt_code(p[woj_idx].valueAsText)
    pow_list = []
    if woj_id and woj_id in db.get("powiaty", {}):
        pow_list = sorted([f"{v} ({k})" for k, v in db["powiaty"][woj_id].items()])
    if list(p[pow_idx].filter.list) != pow_list:
        p[pow_idx].filter.list = pow_list
        if p[pow_idx].valueAsText and p[pow_idx].valueAsText not in pow_list:
            p[pow_idx].value = None

    if gmi_idx is not None:
        pow_id = extract_teryt_code(p[pow_idx].valueAsText)
        gmi_list = []
        if pow_id and pow_id in db.get("gminy", {}):
            gmi_list = sorted([f"{v} ({k})" for k, v in db["gminy"][pow_id].items()])
        if list(p[gmi_idx].filter.list) != gmi_list:
            p[gmi_idx].filter.list = gmi_list
            if p[gmi_idx].valueAsText and p[gmi_idx].valueAsText not in gmi_list:
                p[gmi_idx].value = None


class PobierzWizualizacjeBDOT10kImpl(BaseAreaTERYTMixin):
    """Pobiera arkusze wizualizacji kartograficznej BDOT10k (PDF / GeoTIFF) w 4 skalach."""

    METHOD_AREA = "Wskaż obszar na mapie lub wybierz warstwę"
    METHOD_TERYT = "Kaskadowy wybór z listy TERYT (Województwo -> Powiat -> Gmina)"
    METHOD_GODLA = "Wpisz godło / listę godeł PL-1992"

    FMT_TIF = "GeoTIFF (.tif)"
    FMT_PDF = "PDF (.pdf)"
    FMT_BOTH = "Oba (GeoTIFF + PDF)"

    LARGE_SHEET_WARN = 50
    MAX_DIRECT_LAYERS = 50

    def __init__(self):
        self.downloader = FileDownloader()

    def getParameterInfo(self):
        if arcpy is None:
            return []

        p_skala = arcpy.Parameter(
            displayName="Skala opracowania",
            name="skala",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_skala.filter.list = list(SCALE_ORDER)
        p_skala.value = "1:10 000"

        p_fmt = arcpy.Parameter(
            displayName="Format pliku",
            name="format_pliku",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_fmt.filter.list = [self.FMT_TIF, self.FMT_PDF, self.FMT_BOTH]
        p_fmt.value = self.FMT_TIF

        p_method = arcpy.Parameter(
            displayName="Metoda określenia obszaru",
            name="area_method",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_method.filter.list = [self.METHOD_AREA, self.METHOD_TERYT, self.METHOD_GODLA]
        p_method.value = self.METHOD_AREA

        p_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Optional",
            direction="Input",
        )
        try:
            p_geom.filter.list = ["Polygon"]
        except Exception:
            pass

        db = load_teryt_db()
        woj_list = []
        if db and isinstance(db, dict) and "wojewodztwa" in db:
            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])

        p_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_woj.filter.list = woj_list
        p_woj.enabled = False

        p_pow = arcpy.Parameter(
            displayName="Powiat (opcjonalnie - puste oznacza całe województwo)",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_pow.filter.list = []
        p_pow.enabled = False

        p_gmi = arcpy.Parameter(
            displayName="Gmina (opcjonalnie - puste oznacza cały powiat)",
            name="gmina",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_gmi.filter.list = []
        p_gmi.enabled = False

        p_godla = arcpy.Parameter(
            displayName="Godło lub lista godeł PL-1992 (np. N-34-139-A-c-1; N-34-139)",
            name="godla_input",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_godla.enabled = False

        p_out_folder = arcpy.Parameter(
            displayName="Folder docelowy na pobrane pliki",
            name="out_folder",
            datatype="DEFolder",
            parameterType="Required",
            direction="Input",
        )

        p_add_map = arcpy.Parameter(
            displayName="Dodaj pobrane rastry GeoTIFF do aktywnej mapy",
            name="add_to_map",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        p_add_map.value = True

        p_overwrite = arcpy.Parameter(
            displayName="Pobierz ponownie, jeśli plik już istnieje",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        p_overwrite.value = False

        p_derived = arcpy.Parameter(
            displayName="Folder z pobranymi plikami (Ukryta)",
            name="out_path",
            datatype="DEFolder",
            parameterType="Derived",
            direction="Output",
        )

        return [
            p_skala,       # 0
            p_fmt,         # 1
            p_method,      # 2
            p_geom,        # 3
            p_woj,         # 4
            p_pow,         # 5
            p_gmi,         # 6
            p_godla,       # 7
            p_out_folder,  # 8
            p_add_map,     # 9
            p_overwrite,   # 10
            p_derived,     # 11
        ]

    def updateParameters(self, p):
        if not p or len(p) < 10:
            return
        method = p[2].valueAsText or self.METHOD_AREA
        is_area = method == self.METHOD_AREA
        is_teryt = method == self.METHOD_TERYT
        is_godla = method == self.METHOD_GODLA

        p[3].enabled = is_area
        p[4].enabled = is_teryt
        p[5].enabled = is_teryt
        p[6].enabled = is_teryt
        p[7].enabled = is_godla

        if is_teryt:
            _populate_teryt_cascade(p, load_teryt_db(), woj_idx=4, pow_idx=5, gmi_idx=6)

        fmt = p[1].valueAsText or self.FMT_TIF
        p[9].enabled = fmt != self.FMT_PDF

    def updateMessages(self, p):
        if not p or len(p) < 8:
            return
        for idx in (3, 4, 5, 6, 7):
            p[idx].clearMessage()

        skala = p[0].valueAsText or "1:10 000"
        method = p[2].valueAsText or self.METHOD_AREA

        if method == self.METHOD_AREA:
            if not p[3].value:
                p[3].setErrorMessage("Wskaż obszar na mapie lub wybierz warstwę poligonową.")
        elif method == self.METHOD_TERYT:
            if not p[4].valueAsText:
                p[4].setErrorMessage("Wybierz co najmniej województwo ze słownika TERYT.")
            elif not p[5].valueAsText and skala in ("1:10 000", "1:25 000"):
                p[4].setWarningMessage(
                    f"Pobieranie całego województwa w skali {skala} może obejmować kilkaset–ponad tysiąc arkuszy."
                )
        elif method == self.METHOD_GODLA:
            raw_godla = p[7].valueAsText
            if not raw_godla or not str(raw_godla).strip():
                p[7].setErrorMessage("Wpisz co najmniej jedno godło arkusza PL-1992 (np. N-34-139-A-c-1).")
            else:
                try:
                    valid, invalid = PL1992SheetGrid.expand_godlo_input(raw_godla, skala)
                except ValueError as err:
                    p[7].setErrorMessage(str(err))
                    return
                if invalid:
                    p[7].setErrorMessage(f"Nieprawidłowe godło PL-1992: {', '.join(invalid[:5])}")
                elif not valid:
                    p[7].setErrorMessage("Podane godła nie pokrywają obszaru Polski w wybranej skali.")
                elif len(valid) > self.LARGE_SHEET_WARN:
                    p[7].setWarningMessage(
                        f"Wskazane godła rozwijają się do {len(valid)} arkuszy w skali {skala}."
                    )

    def _add_rasters_to_map(self, tif_paths, skala, messages):
        if not tif_paths:
            return
        if len(tif_paths) > self.MAX_DIRECT_LAYERS:
            messages.addWarningMessage(
                f"Pobrano {len(tif_paths)} rastrów GeoTIFF — pominięto automatyczne dodawanie pojedynczych warstw "
                f"(limit: {self.MAX_DIRECT_LAYERS}, ryzyko spowolnienia ArcGIS Pro)."
            )
            return
        try:
            aprx = arcpy.mp.ArcGISProject("CURRENT")
            active_map = aprx.activeMap
            if not active_map:
                return
            group_name = f"Wizualizacja BDOT10k ({skala})"
            group_lyr = active_map.createGroupLayer(group_name)
            added_count = 0
            for tif_path in tif_paths:
                try:
                    added = active_map.addDataFromPath(tif_path)
                    if added:
                        lyr_list = added if isinstance(added, (list, tuple)) else [added]
                        for lyr in lyr_list:
                            active_map.addLayerToGroup(group_lyr, lyr, "BOTTOM")
                            active_map.removeLayer(lyr)
                        added_count += 1
                except Exception as lyr_err:
                    messages.addWarningMessage(f"Nie udało się dodać rastra {os.path.basename(tif_path)}: {lyr_err}")
            if added_count > 0:
                messages.addMessage(f"Dodano {added_count} rastrów GeoTIFF do grupy '{group_name}' na mapie.")
        except Exception as map_err:
            messages.addWarningMessage(f"Nie udało się dodać rastrów do aktywnej mapy: {map_err}")

    def execute(self, p, messages):
        check_for_updates(messages)
        skala = p[0].valueAsText or "1:10 000"
        fmt = p[1].valueAsText or self.FMT_TIF
        method = p[2].valueAsText or self.METHOD_AREA
        in_features = p[3].value
        woj_id = extract_teryt_code(p[4].valueAsText)
        pow_id = extract_teryt_code(p[5].valueAsText)
        gmi_id = extract_teryt_code(p[6].valueAsText)
        godla_raw = p[7].valueAsText
        out_folder = p[8].valueAsText
        add_to_map = True if p[9].value is None else bool(p[9].value)
        overwrite = bool(p[10].value)

        if skala not in SCALE_CONFIG:
            return arcpy.AddError(f"Nieobsługiwana skala: {skala}")
        if not out_folder:
            return arcpy.AddError("Wskaż folder docelowy.")

        sr_2180 = arcpy.SpatialReference(2180)
        sheets = []

        if method == self.METHOD_GODLA:
            valid, invalid = PL1992SheetGrid.expand_godlo_input(godla_raw, skala)
            if invalid:
                return arcpy.AddError(f"Nieprawidłowe godła PL-1992: {', '.join(invalid)}")
            sheets = valid
        else:
            errors = []
            aoi_geom = self._resolve_target_geometry(method, in_features, woj_id, pow_id, sr_2180, errors, gmi_id=gmi_id)
            if aoi_geom is None:
                return arcpy.AddError(errors[0] if errors else "Nie udało się ustalić obszaru docelowego.")
            sheets = [g for g, _ in PL1992SheetGrid.sheets_intersecting_geometry(aoi_geom, skala, sr_2180)]

        if not sheets:
            return arcpy.AddWarning("Nie znaleziono żadnych arkuszy dla wybranego obszaru i skali.")

        want_tif = fmt in (self.FMT_TIF, self.FMT_BOTH)
        want_pdf = fmt in (self.FMT_PDF, self.FMT_BOTH)
        tasks = []
        for godlo in sheets:
            url_pdf, url_tif = build_wizualizacja_urls(godlo, skala)
            if want_tif:
                tasks.append((godlo, "GeoTIFF", url_tif, f"{godlo}.tif", "raster"))
            if want_pdf:
                tasks.append((godlo, "PDF", url_pdf, f"{godlo}.pdf", "pdf"))

        if len(sheets) > self.LARGE_SHEET_WARN:
            messages.addWarningMessage(
                f"Wybrano {len(sheets)} arkuszy ({len(tasks)} plików; pojedynczy plik to zwykle 10–65 MB)."
            )

        os.makedirs(out_folder, exist_ok=True)
        self.downloader.reset_stats()
        total = len(tasks)
        messages.addMessage(f"Rozpoczynam pobieranie {total} plików ({len(sheets)} arkuszy) w skali {skala}...")

        downloaded_tifs = []
        all_metadata = []
        failed = []
        consecutive_fails = 0
        run_start = time.time()

        try:
            arcpy.SetProgressor("step", f"Pobieranie wizualizacji BDOT10k ({skala})...", 0, total, 1)
            for idx, (godlo, f_fmt, url, fname, check_type) in enumerate(tasks, 1):
                if self.downloader.is_cancelled():
                    raise ToolCancelled("Przerwano przez użytkownika.")

                arcpy.SetProgressorLabel(f"Pobieranie {idx}/{total}: {fname}")
                arcpy.SetProgressorPosition(idx - 1)
                files_before = self.downloader.stat_files
                meta_row = {
                    "godlo": godlo,
                    "skala": skala,
                    "format": f_fmt,
                    "nazwa_100k": PL1992SheetGrid.get_name_100k(godlo),
                    "url_do_pobrania": url,
                    "status": "ok",
                    "lokalna_sciezka": "",
                    "rozmiar_bajty": 0,
                    "blad": "",
                }
                try:
                    out_path = self.downloader.download(
                        url=url,
                        out_folder=out_folder,
                        target_filename=fname,
                        overwrite=overwrite,
                        check_type=check_type,
                    )
                    meta_row["lokalna_sciezka"] = out_path
                    meta_row["rozmiar_bajty"] = os.path.getsize(out_path) if os.path.exists(out_path) else 0
                    all_metadata.append(meta_row)
                    if f_fmt == "GeoTIFF":
                        downloaded_tifs.append(out_path)
                    consecutive_fails = 0
                    if idx < total and self.downloader.stat_files > files_before:
                        self.downloader.interruptible_sleep(self.downloader.pause_between + random.uniform(0.0, 0.3))
                except ToolCancelled:
                    meta_row.update({"status": "nie_pobrano", "blad": "Przerwano"})
                    all_metadata.append(meta_row)
                    raise
                except DownloadError as dl_err:
                    err_txt = str(dl_err)
                    meta_row.update({"status": "blad", "blad": err_txt})
                    all_metadata.append(meta_row)
                    failed.append((url, err_txt))
                    messages.addWarningMessage(f"  Nie udało się pobrać {fname}: {err_txt}")
                    if "HTTP 404" not in err_txt:
                        consecutive_fails += 1
                    if consecutive_fails >= self.downloader.max_consecutive_fails and idx < total:
                        messages.addWarningMessage(
                            f"{consecutive_fails} błędy pobierania z rzędu — przerywam dalsze pobieranie."
                        )
                        break
                    if idx < total:
                        self.downloader.interruptible_sleep(self.downloader.cooldown_fail)
                except Exception as exc:
                    err_txt = str(exc)
                    meta_row.update({"status": "blad", "blad": err_txt})
                    all_metadata.append(meta_row)
                    failed.append((url, err_txt))
                    consecutive_fails += 1
                    messages.addWarningMessage(f"  Błąd pobierania {fname}: {err_txt}")
                    if consecutive_fails >= self.downloader.max_consecutive_fails and idx < total:
                        break
                    if idx < total:
                        self.downloader.interruptible_sleep(self.downloader.cooldown_fail)

            arcpy.SetProgressorPosition(total)
        except ToolCancelled:
            messages.addWarningMessage("Przerwano pobieranie przez użytkownika.")
        finally:
            try:
                arcpy.ResetProgressor()
            except Exception:
                pass

        if all_metadata:
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            csv_path = os.path.join(out_folder, f"metadane_wizualizacja_bdot10k_{ts}.csv")
            try:
                save_metadata_csv(csv_path, all_metadata)
                messages.addMessage(f"Zapisano metadane CSV: {csv_path}")
            except Exception as csv_err:
                messages.addWarningMessage(f"Nie udało się zapisać CSV z metadanymi: {csv_err}")

        ok_count = sum(1 for row in all_metadata if row.get("status") == "ok")
        messages.addMessage(
            f"Zakończono pobieranie: {ok_count}/{total} plików w {time.time() - run_start:.1f} s "
            f"(błędów: {len(failed)})."
        )

        if add_to_map and want_tif and downloaded_tifs:
            self._add_rasters_to_map(downloaded_tifs, skala, messages)

        if len(p) > 11:
            p[11].value = out_folder
        if ok_count > 0:
            messages.addMessage("Zakończono pomyślnie!")


class PobierzSkorowidzWizualizacjiBDOT10kImpl(BaseAreaTERYTMixin):
    """Buduje w geobazie skorowidz arkuszy Wizualizacji kartograficznej BDOT10k (1:10k–1:100k)."""

    METHOD_COUNTRY = "Cały kraj"
    METHOD_TERYT = "Kaskadowy wybór z listy TERYT (Województwo -> Powiat -> Gmina)"
    METHOD_AREA = "Wskaż obszar na mapie lub wybierz warstwę"
    DEFAULT_OUT_NAME = "Skorowidz_Wizualizacja_BDOT10k"

    INDEX_FIELDS = [
        ("GODLO", "TEXT", "Godło arkusza", 32),
        ("SKALA", "TEXT", "Skala opracowania", 20),
        ("MIANOWNIK", "LONG", "Mianownik skali"),
        ("GODLO_100K", "TEXT", "Arkusz nadrzędny 1:100 000", 16),
        ("NAZWA_100K", "TEXT", "Nazwa arkusza 1:100 000", 80),
        ("DATA_BDOT10K", "TEXT", "Stan bazy BDOT10k na dzień", 30),
        ("URL_PDF", "TEXT", "URL do pobrania (PDF)", 300),
        ("URL_GEOTIFF", "TEXT", "URL do pobrania (GeoTIFF)", 300),
    ]

    def getParameterInfo(self):
        if arcpy is None:
            return []

        p_method = arcpy.Parameter(
            displayName="Zasięg danych / Metoda określenia obszaru",
            name="area_method",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_method.filter.list = [self.METHOD_COUNTRY, self.METHOD_TERYT, self.METHOD_AREA]
        p_method.value = self.METHOD_COUNTRY

        p_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Optional",
            direction="Input",
        )
        try:
            p_geom.filter.list = ["Polygon"]
        except Exception:
            pass
        p_geom.enabled = False

        db = load_teryt_db()
        woj_list = []
        if db and isinstance(db, dict) and "wojewodztwa" in db:
            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])

        p_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_woj.filter.list = woj_list
        p_woj.enabled = False

        p_pow = arcpy.Parameter(
            displayName="Powiat (opcjonalnie - puste oznacza całe województwo)",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_pow.filter.list = []
        p_pow.enabled = False

        p_gmi = arcpy.Parameter(
            displayName="Gmina (opcjonalnie - puste oznacza cały powiat)",
            name="gmina",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_gmi.filter.list = []
        p_gmi.enabled = False

        p_skale = arcpy.Parameter(
            displayName="Skale opracowań",
            name="skale",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            multiValue=True,
        )
        p_skale.filter.list = ["1:100 000", "1:50 000", "1:25 000", "1:10 000"]
        p_skale.value = ["1:100 000"]

        p_dates = arcpy.Parameter(
            displayName="Pobierz daty aktualności BDOT10k z usługi WMS (wolniejsze dla dużych obszarów)",
            name="fetch_dates",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        p_dates.value = False

        p_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Required",
            direction="Input",
        )
        p_out_ws.filter.list = ["Local Database", "Remote Database"]
        gdb = default_gdb()
        if gdb:
            p_out_ws.value = gdb

        p_out_name = arcpy.Parameter(
            displayName="Nazwa warstwy skorowidza",
            name="out_name",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_out_name.value = self.DEFAULT_OUT_NAME

        p_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejącą warstwę",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        p_overwrite.value = True

        p_derived = arcpy.Parameter(
            displayName="Wynikowy skorowidz (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output",
        )

        return [
            p_method,     # 0
            p_geom,       # 1
            p_woj,        # 2
            p_pow,        # 3
            p_gmi,        # 4
            p_skale,      # 5
            p_dates,      # 6
            p_out_ws,     # 7
            p_out_name,   # 8
            p_overwrite,  # 9
            p_derived,    # 10
        ]

    @staticmethod
    def _parse_scales_param(param):
        if param is None:
            return []
        raw = getattr(param, "values", None)
        if isinstance(raw, (list, tuple)) and raw:
            vals = [str(x).strip("'\" ") for x in raw]
        else:
            txt = getattr(param, "valueAsText", None) or ""
            vals = [x.strip("'\" ") for x in str(txt).split(";")]
        if not [v for v in vals if v] and isinstance(getattr(param, "value", None), (list, tuple)):
            vals = [str(v).strip("'\" ") for v in param.value]
        out = []
        for v in vals:
            if not v:
                continue
            try:
                sc = PL1992SheetGrid._ensure_scale(v)
            except ValueError:
                continue
            if sc in SCALE_CONFIG and sc not in out:
                out.append(sc)
        return out

    def updateParameters(self, p):
        if not p or len(p) < 8:
            return
        method = p[0].valueAsText or self.METHOD_COUNTRY
        is_area = method == self.METHOD_AREA
        is_teryt = method == self.METHOD_TERYT

        p[1].enabled = is_area
        p[2].enabled = is_teryt
        p[3].enabled = is_teryt
        p[4].enabled = is_teryt

        if is_teryt:
            _populate_teryt_cascade(p, load_teryt_db(), woj_idx=2, pow_idx=3, gmi_idx=4)

        if not getattr(p[7], "valueAsText", None) and not getattr(p[7], "value", None):
            gdb = default_gdb()
            if gdb:
                p[7].value = gdb

    def updateMessages(self, p):
        if not p or len(p) < 7:
            return
        for idx in (1, 2, 5, 6):
            p[idx].clearMessage()

        method = p[0].valueAsText or self.METHOD_COUNTRY
        if method == self.METHOD_AREA and not p[1].value:
            p[1].setErrorMessage("Wskaż obszar na mapie lub wybierz warstwę poligonową.")
        if method == self.METHOD_TERYT and not p[2].valueAsText:
            p[2].setErrorMessage("Wybierz co najmniej województwo ze słownika TERYT.")

        scales = self._parse_scales_param(p[5])
        if not scales:
            p[5].setErrorMessage("Wybierz co najmniej jedną skalę opracowania.")

        if bool(p[6].value) and method == self.METHOD_COUNTRY and any(s in ("1:10 000", "1:25 000") for s in scales):
            p[6].setWarningMessage(
                "Pobieranie dat aktualności z WMS dla całego kraju w skali 1:10 000 / 1:25 000 "
                "wymaga tysięcy zapytań i może potrwać kilkanaście minut."
            )

    def _fetch_dates_parallel(self, items, messages):
        """Pobiera daty BDOT10k równolegle z WMS GetFeatureInfo (bez wywołań ArcPy w wątkach)."""
        dates_map = {}
        if not items:
            return dates_map
        if len(items) > 200:
            messages.addWarningMessage(
                f"Pobieranie dat aktualności BDOT10k z WMS dla {len(items)} arkuszy — może to potrwać kilka minut..."
            )

        def _fetch_one(pair):
            godlo, scale = pair
            info = fetch_wms_sheet_info(godlo, scale)
            return godlo, scale, info.get("data_bdot", "")

        max_workers = min(8, len(items))
        cancelled = False
        with HttpClient.worker_scope(messages):
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
            try:
                fut_map = {executor.submit(_fetch_one, pair): pair for pair in items}
                for fut in HttpClient.iter_completed_cancellable(fut_map):
                    g, sc = fut_map[fut]
                    try:
                        _, _, d_str = fut.result()
                        dates_map[(g, sc)] = d_str
                    except ToolCancelled:
                        cancelled = True
                        HttpClient.request_cancel()
                        raise
                    except Exception:
                        dates_map[(g, sc)] = ""
            except ToolCancelled:
                cancelled = True
                HttpClient.request_cancel()
                raise
            finally:
                executor.shutdown(wait=not cancelled, cancel_futures=cancelled)
        return dates_map

    @staticmethod
    def _enable_sheet_labels(lyr, skala):
        if skala == "1:100 000":
            expr = (
                'Trim(Concatenate([IIf(IsEmpty($feature.GODLO), "", $feature.GODLO), '
                'IIf(IsEmpty($feature.NAZWA_100K), "", $feature.NAZWA_100K)], TextFormatting.NewLine))'
            )
        else:
            expr = '$feature.GODLO'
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
    def _apply_outline_symbology(lyr, color_rgb):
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
                sym.renderer.symbol.outlineWidth = 1.4
            except Exception:
                pass
            lyr.symbology = sym
        except Exception:
            pass

    def _visualize_index_layer(self, out_fc, out_name, scale_counts, messages):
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
            ordered_scales = sorted(
                scale_counts.keys(),
                key=lambda s: SCALE_CONFIG.get(s, {}).get("denom", 0),
                reverse=True,
            )
            for skala in ordered_scales:
                count = scale_counts[skala]
                cfg = SCALE_CONFIG.get(skala, {})
                color_rgb = cfg.get("color", [55, 126, 184, 100])
                added = active_map.addDataFromPath(out_fc)
                if not added:
                    continue
                sub_lyr = added[0] if isinstance(added, (list, tuple)) else added
                try:
                    sub_lyr.name = f"{skala} ({count} ark.)"
                except Exception:
                    pass
                try:
                    sub_lyr.definitionQuery = f"SKALA = '{skala}'"
                except Exception:
                    pass
                self._apply_outline_symbology(sub_lyr, color_rgb)
                self._enable_sheet_labels(sub_lyr, skala)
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
                f"Utworzono grupę '{out_name}' z {len(ordered_scales)} podwarstwami skal na aktywnej mapie."
            )
            return group_lyr
        except Exception as map_err:
            messages.addWarningMessage(f"Nie udało się automatycznie dodać warstw do mapy: {map_err}")
            return None

    def execute(self, p, messages):
        check_for_updates(messages)
        method = p[0].valueAsText or self.METHOD_COUNTRY
        in_features = p[1].value
        woj_id = extract_teryt_code(p[2].valueAsText)
        pow_id = extract_teryt_code(p[3].valueAsText)
        gmi_id = extract_teryt_code(p[4].valueAsText)
        scales = self._parse_scales_param(p[5])
        fetch_dates = bool(p[6].value)
        out_ws = p[7].valueAsText or default_gdb()
        raw_out_name = p[8].valueAsText or self.DEFAULT_OUT_NAME
        overwrite = True if p[9].value is None else bool(p[9].value)

        if not scales:
            return arcpy.AddError("Wybierz co najmniej jedną skalę opracowania.")
        if not out_ws or not arcpy.Exists(out_ws):
            return arcpy.AddError("Wskaż poprawną geobazę docelową (.gdb).")

        sr_2180 = arcpy.SpatialReference(2180)
        aoi_geom = None
        if method != self.METHOD_COUNTRY:
            errors = []
            aoi_geom = self._resolve_target_geometry(method, in_features, woj_id, pow_id, sr_2180, errors, gmi_id=gmi_id)
            if aoi_geom is None:
                return arcpy.AddError(errors[0] if errors else "Nie udało się ustalić obszaru docelowego.")

        safe_name = re.sub(r"[^\w]", "_", raw_out_name or self.DEFAULT_OUT_NAME)
        if safe_name and safe_name[0].isdigit():
            safe_name = "L_" + safe_name
        out_name = arcpy.ValidateTableName(safe_name, out_ws)
        target_fc = os.path.join(out_ws, out_name)

        records = []
        for skala in scales:
            sheet_pairs = PL1992SheetGrid.sheets_intersecting_geometry(aoi_geom, skala, sr_2180)
            messages.addMessage(f"  Skala {skala}: {len(sheet_pairs)} arkuszy.")
            for godlo, wkt in sheet_pairs:
                records.append((godlo, skala, wkt))

        if not records:
            if overwrite and arcpy.Exists(target_fc):
                if truncate_existing_fc(target_fc):
                    messages.addMessage(f"Wyczyszczono istniejącą warstwę (brak arkuszy w obszarze): {out_name}")
            return arcpy.AddWarning("Nie znaleziono arkuszy w wybranym zasięgu.")

        dates_map = {}
        if fetch_dates:
            messages.addMessage(f"Pobieranie dat aktualności BDOT10k z usługi WMS dla {len(records)} arkuszy...")
            try:
                dates_map = self._fetch_dates_parallel([(g, s) for g, s, _ in records], messages)
            except ToolCancelled:
                return arcpy.AddWarning("Przerwano przez użytkownika.")

        existed_before = arcpy.Exists(target_fc)
        out_fc = ensure_feature_class(out_ws, out_name, "POLYGON", overwrite, sr_2180)
        add_fields_bulk(out_fc, self.INDEX_FIELDS)

        existing_keys = set()
        if not overwrite:
            try:
                with arcpy.da.SearchCursor(out_fc, ["GODLO", "SKALA"]) as scur:
                    for row in scur:
                        existing_keys.add((row[0] or "", row[1] or ""))
            except Exception:
                pass

        cols = ["SHAPE@"] + [f[0] for f in self.INDEX_FIELDS]
        inserted = 0
        try:
            arcpy.SetProgressor("step", f"Zapis skorowidza '{out_name}'...", 0, len(records), 1)
            with arcpy.da.InsertCursor(out_fc, cols) as icur:
                for idx, (godlo, skala, wkt) in enumerate(records, 1):
                    if idx % 200 == 0 and HttpClient.is_cancelled():
                        raise ToolCancelled("Przerwano przez użytkownika.")
                    key = (godlo, skala)
                    if not overwrite and key in existing_keys:
                        continue
                    existing_keys.add(key)

                    info = PL1992SheetGrid.parse_godlo(godlo)
                    url_pdf, url_tif = build_wizualizacja_urls(godlo, skala)
                    nazwa_100k = PL1992SheetGrid.get_name_100k(godlo)[:80]
                    data_bdot = str(dates_map.get(key, "") or "")[:30]
                    geom = arcpy.FromWKT(wkt, sr_2180)
                    icur.insertRow((
                        geom,
                        godlo[:32],
                        skala[:20],
                        int(SCALE_CONFIG[skala]["denom"]),
                        info["parent_100k"][:16],
                        nazwa_100k,
                        data_bdot,
                        url_pdf[:300],
                        url_tif[:300],
                    ))
                    inserted += 1
                    if idx % 200 == 0:
                        arcpy.SetProgressorPosition(idx)
            arcpy.SetProgressorPosition(len(records))
        except ToolCancelled:
            if inserted == 0 and not existed_before:
                try:
                    arcpy.management.Delete(out_fc)
                except Exception:
                    pass
            return arcpy.AddWarning("Przerwano zapis skorowidza przez użytkownika.")
        finally:
            try:
                arcpy.ResetProgressor()
            except Exception:
                pass

        if inserted == 0 and not existed_before:
            try:
                arcpy.management.Delete(out_fc)
            except Exception:
                pass
            return arcpy.AddWarning("Nie zapisano żadnych nowych arkuszy.")

        scale_counts = {}
        try:
            with arcpy.da.SearchCursor(out_fc, ["SKALA"]) as ycur:
                for (sc_val,) in ycur:
                    scale_counts[sc_val] = scale_counts.get(sc_val, 0) + 1
        except Exception:
            for _, skala, _ in records:
                scale_counts[skala] = scale_counts.get(skala, 0) + 1

        messages.addMessage(
            f"Zapisano nowych arkuszy: {inserted} (łącznie w warstwie: {sum(scale_counts.values())})."
        )
        self._visualize_index_layer(out_fc, out_name, scale_counts, messages)
        if len(p) > 10:
            p[10].value = out_fc
        messages.addMessage("Zakończono pomyślnie!")
