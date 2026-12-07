# -*- coding: utf-8 -*-
import arcpy
import os
import re
import time
import random
import shutil
import datetime
import sys
import json
import queue
import tempfile
import threading
import subprocess
from src.core.gdb import default_gdb
from src.fotogrametria.base_fotogrametria import BaseFotogrametriaTool
from src.utils import ToolCancelled, check_for_updates, save_metadata_csv


def _cluster_into_rect_chunks(items, max_chunk_size):
    """
    Dzieli listę krotek (cx, cy, raster_path) na zwarte grupy
    o wielkości <= max_chunk_size, dzieląc rekurencyjnie wzdłuż dłuższego boku.
    """
    if len(items) <= max_chunk_size or max_chunk_size <= 0:
        return [sorted([it[2] for it in items])]

    xs = [it[0] for it in items]
    ys = [it[1] for it in items]
    dx = max(xs) - min(xs)
    dy = max(ys) - min(ys)

    if dx >= dy:
        items_sorted = sorted(items, key=lambda it: (it[0], it[1]))
    else:
        items_sorted = sorted(items, key=lambda it: (it[1], it[0]))

    mid = len(items_sorted) // 2
    left = items_sorted[:mid]
    right = items_sorted[mid:]

    return _cluster_into_rect_chunks(left, max_chunk_size) + _cluster_into_rect_chunks(right, max_chunk_size)


class PobierzOrtofotomapeImpl(BaseFotogrametriaTool):
    WFS_ENDPOINTS = {
        "Standardowa": "https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WFS/Skorowidze",
        "Prawdziwa (true-ortho)": "https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WFS/SkorowidzPrawdziwejOrtofotomapy",
    }

    SCENE_CANDIDATE_KEYS = [
        "kolor", "typ_barw", "barwa", "rodzaj_zdjecia",
        "typ_kanalow", "spektrum", "typ", "rodzaj", "typ_ortofotomapy"
    ]
    SCENE_RULES = {
        "RGB": ("RGB", r"rgb"),
        "CIR (podczerwień)": ("CIR", r"cir|\bir\b|podczerwie"),
        "Czarno-biała": ("BM", r"czarno|panchromat|szaro|\bbw\b|\bmz\b|\bbm\b|monochrom|b/w|cz-b|cz/b|cz_b"),
    }

    LARGE_TILE_COUNT_WARN = 100

    RASTER_EXT = (".tif", ".tiff", ".jp2", ".ecw")
    AUX_EXT = (".tfw", ".jgw", ".j2w", ".wld", ".prj", ".xml", ".aux", ".ovr", ".tab", ".eww")

    # Budowa mozaiki
    DEFAULT_MOSAIC_TIMEOUT_MIN = 30
    MAX_FALLBACK_LAYERS = 50  # powyżej tej liczby nie dodajemy pojedynczych rastrów do mapy (zawieszenie Pro)
    PIXEL_TYPE_MAP = {
        "U1": "1_BIT", "U2": "2_BIT", "U4": "4_BIT",
        "U8": "8_BIT_UNSIGNED", "S8": "8_BIT_SIGNED",
        "U16": "16_BIT_UNSIGNED", "S16": "16_BIT_SIGNED",
        "U32": "32_BIT_UNSIGNED", "S32": "32_BIT_SIGNED",
        "F32": "32_BIT_FLOAT", "F64": "64_BIT",
    }

    def getParameterInfo(self):
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Required",
            direction="Input"
        )
        param_rodzaj = arcpy.Parameter(
            displayName="Rodzaj skorowidza",
            name="rodzaj_skorowidza",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_rodzaj.filter.list = list(self.WFS_ENDPOINTS.keys())
        param_rodzaj.value = "Standardowa"

        param_tylko_aktualna = arcpy.Parameter(
            displayName="Pobierz najbardziej aktualne dane dla wybranego skorowidza",
            name="tylko_aktualna",
            datatype="GPBoolean",
            parameterType="Required",
            direction="Input"
        )
        param_tylko_aktualna.value = True

        param_lata = arcpy.Parameter(
            displayName="Wybierz interesujące Cię lata (jeśli odznaczono opcję wyżej)",
            name="wybrane_lata",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            multiValue=True
        )
        param_lata.filter.list = [str(rok) for rok in range(datetime.datetime.now().year, 1995, -1)]

        param_scena = arcpy.Parameter(
            displayName="Typ barwny sceny",
            name="typ_barwny",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_scena.filter.list = ["Dowolna"] + list(self.SCENE_RULES.keys())
        param_scena.value = "RGB"

        param_piksel = arcpy.Parameter(
            displayName="Wielkość piksela (m) [opcjonalnie]",
            name="wielkosc_piksela",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input"
        )
        param_piksel.filter.type = "Range"
        param_piksel.filter.list = [0.01, 10.0]

        param_out_folder = arcpy.Parameter(
            displayName="Folder docelowy na pobrane pliki",
            name="out_folder",
            datatype="DEFolder",
            parameterType="Required",
            direction="Input"
        )
        param_add_to_map = arcpy.Parameter(
            displayName="Dodaj wynik do aktywnej mapy",
            name="add_to_map",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_add_to_map.value = True

        param_mosaic = arcpy.Parameter(
            displayName="Utwórz mozaikę z pobranych rastrów (Mosaic Dataset)",
            name="create_mosaic",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_mosaic.value = False

        param_mosaic_name = arcpy.Parameter(
            displayName="Nazwa bazowa dla tworzonej mozaiki",
            name="mosaic_name",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_mosaic_name.value = "Mozaika_ortofotomapa_GUGiK"

        param_mosaic_per_year = arcpy.Parameter(
            displayName="Utwórz osobną mozaikę dla każdego roku",
            name="mosaic_per_year",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_mosaic_per_year.value = False

        param_max_tiles = arcpy.Parameter(
            displayName="Maksymalna liczba rastrów na jedną mozaikę (0 = bez podziału)",
            name="max_rasters_per_mosaic",
            datatype="GPLong",
            parameterType="Optional",
            direction="Input"
        )
        param_max_tiles.value = 100

        param_out_gdb = arcpy.Parameter(
            displayName="Geobaza docelowa dla mozaiki",
            name="out_gdb",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input"
        )
        param_out_gdb.filter.list = ["Local Database", "Remote Database"]
        try:
            aprx = arcpy.mp.ArcGISProject("CURRENT")
            if aprx.defaultGeodatabase:
                param_out_gdb.value = aprx.defaultGeodatabase
        except Exception:
            if arcpy.env.workspace:
                param_out_gdb.value = arcpy.env.workspace

        param_timeout = arcpy.Parameter(
            displayName="Limit czasu tworzenia jednej mozaiki (minuty, 0 = bez limitu)",
            name="mosaic_timeout_min",
            datatype="GPLong",
            parameterType="Optional",
            direction="Input"
        )
        param_timeout.value = self.DEFAULT_MOSAIC_TIMEOUT_MIN
        param_timeout.filter.type = "Range"
        param_timeout.filter.list = [0, 1440]

        param_overwrite = arcpy.Parameter(
            displayName="Pobierz ponownie, jeśli plik już istnieje",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = False

        param_pelny = arcpy.Parameter(
            displayName="Pobierz tylko w pełni wypełnione arkusze",
            name="pelny_arkusz",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_pelny.value = False

        param_derived = arcpy.Parameter(
            displayName="Wynikowe rastry/mozaiki (Ukryta)",
            name="out_rasters",
            datatype="DERasterDataset",
            parameterType="Derived",
            direction="Output",
            multiValue=True
        )

        return [
            param_geom, param_rodzaj, param_tylko_aktualna, param_lata,
            param_scena, param_piksel, param_out_folder, param_add_to_map,
            param_mosaic, param_mosaic_name, param_mosaic_per_year, param_max_tiles, param_out_gdb,
            param_timeout, param_overwrite, param_pelny, param_derived
        ]

    def updateParameters(self, p):
        is_aktualna = bool(p[2].value)
        p[3].enabled = not is_aktualna

        # Stara opcja mozaikowania - dostępna tylko przy pobieraniu aktualnych danych
        p[8].enabled = is_aktualna
        if not is_aktualna:
            p[8].value = False

        # Nowa opcja mozaikowania z podziałem na lata - dostępna przy pobieraniu dla wielu lat
        p[10].enabled = not is_aktualna
        if is_aktualna:
            p[10].value = False

        # Parametry mozaiki aktywne gdy którakolwiek opcja mozaikowania jest włączona
        is_mosaic = (is_aktualna and bool(p[8].value)) or (not is_aktualna and bool(p[10].value))
        p[9].enabled = is_mosaic   # mosaic_name
        p[11].enabled = is_mosaic  # max_rasters_per_mosaic
        p[12].enabled = is_mosaic  # out_gdb
        p[13].enabled = is_mosaic  # mosaic_timeout_min

        if not p[12].value:
            try:
                aprx = arcpy.mp.ArcGISProject("CURRENT")
                if aprx.defaultGeodatabase:
                    p[12].value = aprx.defaultGeodatabase
            except Exception:
                if arcpy.env.workspace:
                    p[12].value = arcpy.env.workspace

        if len(p) > 16:
            p[16].enabled = False

    def updateMessages(self, p):
        if not p or len(p) <= 10:
            return
        if bool(p[8].value):
            p[8].setWarningMessage(
                "Tworzenie mozaiki (Mosaic Dataset) może chwilę potrwać w zależności od wielkości mozaiki i liczby pobranych rastrów."
            )
        if bool(p[10].value):
            p[10].setWarningMessage(
                "Tworzenie osobnych mozaik dla każdego roku może chwilę potrwać w zależności od wielkości mozaik i liczby pobranych rastrów."
            )

    def _parse_feature_scene(self, attrs):
        for key in self.SCENE_CANDIDATE_KEYS:
            val = attrs.get(key)
            if val:
                val_lower = str(val).lower()
                for _label, (code, pattern) in self.SCENE_RULES.items():
                    if re.search(pattern, val_lower):
                        return code
        return "UNKNOWN"

    def _filter_by_scene(self, features, scena):
        if not scena or scena == "Dowolna":
            return features
        pattern = self.SCENE_RULES.get(scena, (None, None))[1]
        if not pattern:
            return features

        matched = []
        for attrs in features:
            for key in self.SCENE_CANDIDATE_KEYS:
                val = attrs.get(key)
                if val and re.search(pattern, str(val).lower()):
                    matched.append(attrs)
                    break
        return matched

    def _find_tiles(self, base_url, bbox_2180, aoi_geom, sr_2180, tylko_aktualna, wybrane_lata,
                    scena, piksel, pelny_arkusz):
        editions = self._filter_editions_by_years(self.wfs_client.get_all_typenames(base_url), tylko_aktualna, wybrane_lata)

        editions = sorted(editions, key=lambda e: self._year_key(e[0]), reverse=True)
        stats = {"candidates": 0, "outside": 0}
        failed_editions = []
        all_found = []
        selected = []
        seen_edition = False
        remaining = aoi_geom
        aoi_area = self._area(aoi_geom)
        tile_min_area, stop_rem_area = self._coverage_thresholds(aoi_area)
        current_bbox = bbox_2180

        for yr, typename in editions:
            if self.downloader.is_cancelled():
                raise ToolCancelled()

            try:
                features = self.wfs_client.get_features(base_url, typename, current_bbox)
            except ToolCancelled:
                raise
            except Exception as e:
                failed_editions.append(str(typename))
                arcpy.AddWarning(f"Ostrzeżenie: Błąd pobierania warstwy {typename}: {e}")
                continue

            if not features:
                continue

            for f in features:
                if yr: f['rok_skorowidza'] = str(yr)
                if not f.get('aktualnosc'):
                    f['aktualnosc'] = self._extract_date(f)

            if yr is None and not tylko_aktualna and wybrane_lata:
                features = [f for f in features if self._extract_year(f) in wybrane_lata]

            features = [f for f in features if self._tile_url(f)]
            if pelny_arkusz:
                features = [f for f in features if str(f.get('czy_ark_wypelniony', '')).strip().lower() in ['1', 'true', 'tak', 't']]

            features = self._filter_by_scene(features, scena)

            if piksel is not None:
                filtered_by_pix = []
                for f in features:
                    pix_val = f.get('piksel', '')
                    if pix_val:
                        try:
                            match = re.search(r"(\d+(?:[\.,]\d+)?)", str(pix_val))
                            if match and abs(float(match.group(1).replace(',', '.')) - piksel) < 1e-4:
                                filtered_by_pix.append(f)
                        except ValueError:
                            pass
                features = filtered_by_pix

            if not features:
                continue

            stats["candidates"] += len(features)
            located, no_geom = [], []
            for f in features:
                g = self._get_tile_geometry(f, sr_2180) if aoi_geom is not None else None
                if g is None:
                    no_geom.append(f)
                    continue
                try:
                    if g.disjoint(aoi_geom):
                        stats["outside"] += 1
                        continue
                except Exception:
                    pass
                located.append((f, g))

            if not located and not no_geom:
                continue

            if not tylko_aktualna:
                all_found.extend([a for a, _ in located] + no_geom)
                continue

            if not located:
                if not seen_edition:
                    selected = list(no_geom)
                    break
                continue

            if not seen_edition and no_geom:
                selected.extend(no_geom)
            seen_edition = True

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

            selected.extend(a for a, _ in picked)
            if sub_failed:
                try:
                    remaining = remaining.difference(self._union_all([g for _, g in picked]))
                except Exception:
                    pass

            rem_area = self._area(remaining)
            pct = 100.0 * (1.0 - rem_area / aoi_area) if aoi_area > 0 else 100.0
            arcpy.AddMessage(f"  Edycja {yr or typename}: {len(picked)} kafli, pokrycie: {min(100.0, max(0.0, pct)):.0f}%")

            if rem_area <= stop_rem_area:
                break

            try:
                rext = remaining.extent
                current_bbox = (rext.XMin, rext.YMin, rext.XMax, rext.YMax)
            except Exception:
                pass

        if failed_editions:
            arcpy.AddWarning("UWAGA: Nie udało się odpytać edycji: " + ", ".join(failed_editions))

        result = selected if tylko_aktualna else all_found
        if not result:
            raise RuntimeError("Nie znaleziono kafli spełniających podane kryteria.")
        return result

    def _unique_mosaic_base(self, out_gdb, base, n_parts, reserved=None):
        reserved = reserved or set()
        suffixes = [f"_part{i}" for i in range(1, n_parts + 1)] if n_parts > 1 else [""]
        def names_for(candidate):
            return [arcpy.ValidateTableName(f"{candidate}{s}", out_gdb) for s in suffixes]

        n = 1
        while n <= 999:
            candidate = base if n == 1 else f"{base}_{n}"
            nms = names_for(candidate)
            if not any(nm.lower() in reserved or arcpy.Exists(os.path.join(out_gdb, nm)) for nm in nms):
                return candidate
            n += 1
        return f"{base}_{datetime.datetime.now().strftime('%H%M%S')}"

    # ------------------------------------------------------------------ mozaiki

    def _raster_info(self, r_path, sr_2180=None):
        """Zwraca (cx, cy, liczba_kanałów, typ_piksela, nazwa_układu, wkid) dla rastra (preferuje arcpy.Raster)."""
        cx = cy = None
        bands = ptype = sr_name = wkid = None
        sr = None
        try:
            r_obj = arcpy.Raster(r_path)
            ext = r_obj.extent
            cx = (ext.XMin + ext.XMax) / 2.0
            cy = (ext.YMin + ext.YMax) / 2.0
            bands = getattr(r_obj, "bandCount", None)
            ptype = getattr(r_obj, "pixelType", None)
            sr = getattr(r_obj, "spatialReference", None)
        except Exception:
            try:
                desc = arcpy.Describe(r_path)
                ext = desc.extent
                cx = (ext.XMin + ext.XMax) / 2.0
                cy = (ext.YMin + ext.YMax) / 2.0
                bands = getattr(desc, "bandCount", None)
                sr = getattr(desc, "spatialReference", None)
                try:
                    ptype = getattr(desc, "pixelType", None) or arcpy.Describe(os.path.join(r_path, "Band_1")).pixelType
                except Exception:
                    ptype = None
            except Exception:
                return cx, cy, bands, ptype, sr_name, wkid

        try:
            sr_name = f"{sr.name} ({sr.factoryCode})" if sr and sr.name else "Nieznany"
            wkid = sr.factoryCode if sr and sr.factoryCode else None
            if sr and cx is not None and cy is not None and getattr(sr, "name", "Unknown") != "Unknown" and wkid != 2180:
                target_sr = sr_2180 or arcpy.SpatialReference(2180)
                pg = arcpy.PointGeometry(arcpy.Point(cx, cy), sr).projectAs(target_sr)
                cx, cy = pg.firstPoint.X, pg.firstPoint.Y
        except Exception:
            pass
        return cx, cy, bands, ptype, sr_name, wkid

    @staticmethod
    def _python_exe():
        """Ścieżka do python.exe środowiska ArcGIS Pro (w Pro sys.executable wskazuje na ArcGISPro.exe)."""
        candidates = [
            os.path.join(sys.exec_prefix, "python.exe"),
            os.path.join(os.path.dirname(sys.executable), "python.exe"),
        ]
        if os.path.basename(sys.executable).lower().startswith("python"):
            candidates.insert(0, sys.executable)
        for c in candidates:
            if c and os.path.isfile(c):
                return c
        return None

    @staticmethod
    def _norm_path(p):
        return os.path.normcase(os.path.abspath(p))

    @staticmethod
    def _kill_proc(proc):
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(30)
        except Exception:
            pass
        time.sleep(1)  # czas na zwolnienie plików blokad (*.lock) geobazy

    def _cleanup_mosaic(self, md_path):
        """Usuwa częściowo utworzoną mozaikę (po przerwaniu/błędzie). Kilka prób - blokady znikają z opóźnieniem."""
        for _ in range(5):
            try:
                if not arcpy.Exists(md_path):
                    return True
                arcpy.management.Delete(md_path)
                return True
            except Exception:
                time.sleep(2)
        arcpy.AddWarning(f"  Nie udało się usunąć niekompletnej mozaiki {md_path} - usuń ją ręcznie.")
        return False

    def _build_mosaic_inprocess(self, job):
        """Tryb awaryjny (bez możliwości przerwania) - gdy nie da się uruchomić osobnego procesu."""
        arcpy.env.overwriteOutput = True
        kwargs = {}
        if job.get("num_bands"):
            kwargs["num_bands"] = int(job["num_bands"])
        if job.get("pixel_type"):
            kwargs["pixel_type"] = job["pixel_type"]
        try:
            arcpy.management.CreateMosaicDataset(job["out_gdb"], job["md_name"], arcpy.SpatialReference(job["wkid"]), **kwargs)
        except Exception:
            if not kwargs:
                raise
            arcpy.management.CreateMosaicDataset(job["out_gdb"], job["md_name"], arcpy.SpatialReference(job["wkid"]))
        arcpy.management.AddRastersToMosaicDataset(
            in_mosaic_dataset=job["md_path"], raster_type="Raster Dataset", input_path=job["rasters"],
            update_cellsize_ranges="UPDATE_CELL_SIZES", update_boundary="UPDATE_BOUNDARY",
            update_overviews="NO_OVERVIEWS", sub_folder="NO_SUBFOLDERS",
            duplicate_items_action="EXCLUDE_DUPLICATES", build_pyramids="NO_PYRAMIDS",
            calculate_statistics="NO_STATISTICS", build_thumbnails="NO_THUMBNAILS",
            estimate_statistics="NO_STATISTICS")

    def _run_mosaic_job(self, job, timeout_s):
        """
        Buduje mozaikę w osobnym procesie z limitem czasu.
        Zwraca (ok: bool, powód: str). Rzuca ToolCancelled przy anulowaniu przez użytkownika.
        """
        worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mosaic_worker.py")
        py = self._python_exe()
        if not py or not os.path.isfile(worker):
            arcpy.AddWarning("  Nie znaleziono python.exe środowiska ArcGIS Pro - tworzę mozaikę w bieżącym procesie (bez limitu czasu).")
            t_fb = time.time()
            self._build_mosaic_inprocess(job)
            arcpy.AddMessage(f"  DONE: {job['md_path']} ({time.time() - t_fb:.0f} s)")
            return True, ""

        fd, job_file = tempfile.mkstemp(prefix="gugik_mosaic_", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False)

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = None
        try:
            proc = subprocess.Popen(
                [py, "-u", worker, job_file],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                env=env, creationflags=creationflags,
            )
            lines = queue.Queue()

            def _reader():
                for raw in iter(proc.stdout.readline, b""):
                    lines.put(raw.decode("utf-8", errors="replace").rstrip())
                proc.stdout.close()

            reader_thread = threading.Thread(target=_reader, daemon=True)
            reader_thread.start()

            start = time.time()
            last_heartbeat = start
            last_error = ""
            import_error = False
            while True:
                try:
                    while True:
                        ln = lines.get_nowait()
                        if not ln:
                            continue
                        if ln.startswith("IMPORT_ERROR"):
                            import_error = True
                        if ln.startswith(("ERROR", "IMPORT_ERROR")):
                            last_error = ln
                            arcpy.AddWarning("  " + ln)
                        else:
                            arcpy.AddMessage("  " + ln)
                except queue.Empty:
                    pass

                if proc.poll() is not None:
                    reader_thread.join(timeout=5)
                    while not lines.empty():
                        ln = lines.get_nowait()
                        if ln:
                            if ln.startswith("IMPORT_ERROR"):
                                import_error = True
                            if ln.startswith(("ERROR", "IMPORT_ERROR")):
                                last_error = ln
                                arcpy.AddWarning("  " + ln)
                            else:
                                arcpy.AddMessage("  " + ln)
                    break

                elapsed = time.time() - start
                if self.downloader.is_cancelled():
                    self._kill_proc(proc)
                    self._cleanup_mosaic(job["md_path"])
                    raise ToolCancelled()
                if timeout_s and elapsed > timeout_s:
                    self._kill_proc(proc)
                    self._cleanup_mosaic(job["md_path"])
                    return False, f"przekroczono limit czasu ({timeout_s / 60:.0f} min)"
                if time.time() - last_heartbeat >= 60:
                    last_heartbeat = time.time()
                    arcpy.AddMessage(f"  ...trwa budowa mozaiki {job['md_name']} ({elapsed / 60:.1f} min)")
                try:
                    arcpy.SetProgressorLabel(f"Mozaika {job['md_name']}: {elapsed:.0f} s")
                except Exception:
                    pass
                time.sleep(0.5)

            if proc.returncode == 0:
                return True, ""
            if proc.returncode == 3 or import_error:
                arcpy.AddWarning("  Proces pomocniczy nie mógł uruchomić arcpy (licencja?) - tworzę mozaikę w bieżącym procesie (bez limitu czasu).")
                self._cleanup_mosaic(job["md_path"])
                t_fb = time.time()
                self._build_mosaic_inprocess(job)
                arcpy.AddMessage(f"  DONE: {job['md_path']} ({time.time() - t_fb:.0f} s)")
                return True, ""
            self._cleanup_mosaic(job["md_path"])
            return False, last_error or f"kod wyjścia {proc.returncode}"
        finally:
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=10)
                except Exception:
                    pass
            try:
                os.remove(job_file)
            except OSError:
                pass

    def execute(self, p, messages):
        with self._managed_auto_cancelling():
            return self._execute_inner(p, messages)

    def _execute_inner(self, p, messages):
        check_for_updates(messages)
        in_features = p[0].value
        rodzaj = p[1].valueAsText
        tylko_aktualna = p[2].value
        wybrane_lata = [rok.strip("'\"") for rok in (p[3].valueAsText or "").split(';')] if p[3].valueAsText else []
        scena = p[4].valueAsText
        piksel = float(p[5].value) if p[5].value is not None else None
        out_folder = p[6].valueAsText
        add_to_map = p[7].value if p[7].value is not None else True
        create_mosaic = p[8].value or False
        mosaic_name = p[9].valueAsText or f"Mozaika_{datetime.datetime.now().strftime('%H%M%S')}"
        mosaic_per_year = p[10].value or False
        max_tiles = int(p[11].value) if p[11].value is not None else 0
        out_gdb = p[12].valueAsText
        mosaic_timeout_s = (
            max(0, int(p[13].value)) * 60
            if len(p) > 13 and p[13].value is not None
            else self.DEFAULT_MOSAIC_TIMEOUT_MIN * 60
        )
        overwrite = p[14].value or False
        pelny_arkusz = p[15].value or False

        self.downloader.reset_stats()

        if not out_gdb or not arcpy.Exists(out_gdb):
            out_gdb = default_gdb()

        if not in_features or not out_folder:
            return arcpy.AddError("Brak wymaganych parametrów wejściowych.")

        base_url = self.WFS_ENDPOINTS.get(rodzaj)
        sr_2180 = arcpy.SpatialReference(2180)

        try:
            aoi_geom, bbox = self._prepare_aoi(in_features, sr_2180)
        except ValueError as aoi_err:
            return arcpy.AddError(str(aoi_err))

        arcpy.AddMessage("Faza 1/2: Przeszukiwanie wybranych skorowidzów WFS GUGiK...")
        try:
            features = self._find_tiles(base_url, bbox, aoi_geom, sr_2180, tylko_aktualna, wybrane_lata,
                                        scena, piksel, pelny_arkusz)
        except ToolCancelled:
            return arcpy.AddWarning("Przerwano przez użytkownika.")
        except Exception as e:
            return arcpy.AddError(f"Błąd wyszukiwania kafli: {e}")

        tiles_to_download = {}
        for attrs in features:
            url = self._tile_url(attrs)
            if url and url not in tiles_to_download:
                tiles_to_download[url] = attrs

        total = len(tiles_to_download)
        if total == 0:
            return arcpy.AddWarning("Nie znaleziono kafli wewnątrz wskazanego obrysu.")

        arcpy.AddMessage(f"Wyselekcjonowano {total} kafli. Faza 2/2: Pobieranie i rozpakowywanie...")
        all_downloaded_rasters = set()
        rasters_by_year = {}
        crs_by_raster = {}  # znormalizowana ścieżka rastra -> kod EPSG z kolumny 'uklad_xy' skorowidza
        all_metadata = []
        failed, pending = [], []
        consecutive_fails = 0
        size_estimated = False
        extracted_index = self._load_extracted_index(out_folder)

        run_start = time.time()
        try:
            arcpy.SetProgressor("step", "Pobieranie ortofotomapy...", 0, total, 1)
        except Exception:
            pass

        try:
            items = list(tiles_to_download.items())
            for idx, (url, attrs) in enumerate(items, 1):
                if self.downloader.is_cancelled():
                    for u, a in items[idx - 1:]:
                        pending.append(u)
                        if not a.get('aktualnosc'):
                            a['aktualnosc'] = self._extract_date(a)
                        a.update({'status': "nie_pobrano", 'blad': "Przerwano"})
                        all_metadata.append(a)
                    arcpy.AddWarning("Przerwano przez użytkownika.")
                    break

                arcpy.AddMessage(f"[{idx}/{total}] (dotąd: {self.downloader.fmt_size(self.downloader.stat_bytes)})")
                try:
                    arcpy.SetProgressorPosition(idx - 1)
                except Exception:
                    pass

                files_before = self.downloader.stat_files
                try:
                    scene_type = self._parse_feature_scene(attrs)
                    year_str = self._extract_year(attrs)
                    prefix = "_".join([x for x in [year_str, scene_type] if x])

                    cached_rasters = None if overwrite else self._resolve_cached_zip_files(
                        out_folder, url, prefix, self.RASTER_EXT, "raster", extracted_index
                    )
                    if cached_rasters:
                        rasters = cached_rasters
                        dl_size = sum(os.path.getsize(f) for f in rasters if os.path.exists(f))
                        local_path = rasters[0]
                        was_zip = False
                    else:
                        local_path = self.downloader.download(url, out_folder, prefix=prefix, overwrite=overwrite, check_type="raster")
                        dl_size = os.path.getsize(local_path) if os.path.exists(local_path) else ""
                        was_zip = local_path.lower().endswith(".zip")
                        rasters = self.downloader.extract_files(
                            local_path, out_folder, prefix=prefix, target_exts=self.RASTER_EXT, aux_exts=self.AUX_EXT,
                            overwrite=overwrite, remove_archive=True
                        )
                        if was_zip:
                            self._record_extracted_zip_files(out_folder, url, prefix, rasters, extracted_index)
                    all_downloaded_rasters.update(rasters)
                    meta_wkid = self._parse_wkid(attrs.get('uklad_xy'))
                    if meta_wkid:
                        for r in rasters:
                            crs_by_raster[self._norm_path(r)] = meta_wkid
                    if rasters:
                        rasters_by_year.setdefault(year_str or "Nieznany_rok", []).extend(rasters)

                    if was_zip and rasters:
                        arcpy.AddMessage(f"  Rozpakowano z archiwum: {', '.join(os.path.basename(f) for f in rasters)}")

                    if not attrs.get('aktualnosc'):
                        attrs['aktualnosc'] = self._extract_date(attrs)
                    attrs.update({
                        'lokalna_sciezka': ", ".join(rasters) if rasters else local_path,
                        'rastry': ", ".join(rasters),
                        'rozmiar_bajty': dl_size,
                        'status': "ok",
                        'blad': ""
                    })
                    all_metadata.append(attrs)
                    consecutive_fails = 0

                    if not size_estimated and self.downloader.stat_files >= self.ESTIMATE_AFTER_FILES and total - idx > 0:
                        size_estimated = True
                        avg = self.downloader.stat_bytes / self.downloader.stat_files
                        est = avg * (total - self.downloader.stat_skipped)
                        try:
                            free = shutil.disk_usage(out_folder).free
                        except OSError:
                            free = None
                        msg = f"Szacunkowy łączny rozmiar: ok. {self.downloader.fmt_size(est)} (wolne na dysku: {self.downloader.fmt_size(free) if free else '?'})"
                        if free and est > 0.9 * free:
                            arcpy.AddWarning(msg + " - UWAGA: Może zabraknąć miejsca na dysku!")
                        else:
                            arcpy.AddMessage(msg)

                    if idx < total and self.downloader.stat_files > files_before:
                        self.downloader.interruptible_sleep(self.downloader.pause_between + random.uniform(0, 0.4))

                except ToolCancelled:
                    for u, a in items[idx - 1:]:
                        pending.append(u)
                        if not a.get('aktualnosc'):
                            a['aktualnosc'] = self._extract_date(a)
                        a.update({'status': "nie_pobrano", 'blad': "Przerwano"})
                        all_metadata.append(a)
                    arcpy.AddWarning("Przerwano przez użytkownika.")
                    break
                except Exception as e:
                    consecutive_fails += 1
                    failed.append((url, str(e)))
                    if not attrs.get('aktualnosc'):
                        attrs['aktualnosc'] = self._extract_date(attrs)
                    attrs.update({'status': "blad", 'blad': str(e)})
                    all_metadata.append(attrs)
                    arcpy.AddWarning(f"Błąd pobierania {url}: {e}")

                    if consecutive_fails >= self.downloader.max_consecutive_fails and idx < total:
                        arcpy.AddWarning(f"{consecutive_fails} nieudane pobrania z rzędu (rate limit). Przerywam pobieranie.")
                        for u, a in items[idx:]:
                            pending.append(u)
                            if not a.get('aktualnosc'):
                                a['aktualnosc'] = self._extract_date(a)
                            a.update({'status': "nie_pobrano", 'blad': "Bezpiecznik rate limit"})
                            all_metadata.append(a)
                        break

                    if idx < total:
                        self.downloader.interruptible_sleep(self.downloader.cooldown_fail)

            all_downloaded_rasters = sorted(all_downloaded_rasters)
            ok_count = total - len(failed) - len(pending)

            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            if all_metadata:
                csv_path = os.path.join(out_folder, f"metadane_pobierania_{timestamp}.csv")
                try:
                    save_metadata_csv(csv_path, all_metadata)
                    arcpy.AddMessage(f"Zapisano metadane: {csv_path}")
                except Exception as e:
                    arcpy.AddWarning(f"Błąd zapisu CSV: {e}")

            if failed or pending:
                retry_path = os.path.join(out_folder, f"do_pobrania_ortofotomapa_{timestamp}.txt")
                with open(retry_path, "w", encoding="utf-8") as f:
                    for u in [x[0] for x in failed] + pending:
                        f.write(u + "\n")
                arcpy.AddMessage(f"Zapisano listę nieudanych adresów: {retry_path}")

            arcpy.AddMessage(f"Pobrano {ok_count}/{total} kafli w {time.time() - run_start:.0f} s.")

            layers_to_add = [] if (create_mosaic or mosaic_per_year) else all_downloaded_rasters
            if (create_mosaic or mosaic_per_year) and all_downloaded_rasters:
                # Roczniki, w których coś się nie pobrało - tylko dla nich pomijamy mozaikę
                # (wcześniej jeden błąd w dowolnym roku blokował mozaiki dla WSZYSTKICH lat).
                incomplete_years = set()
                for u in [x[0] for x in failed] + pending:
                    a = tiles_to_download.get(u) or {}
                    incomplete_years.add(self._extract_year(a) or "Nieznany_rok")

                def _dedup_paths(paths):
                    seen = set()
                    out = []
                    for r in paths:
                        k = self._norm_path(r)
                        if k not in seen:
                            seen.add(k)
                            out.append(r)
                    return out

                created_mosaics = []
                direct_rasters = []
                mosaic_failures = []
                fallback_rasters = []

                if (failed or pending) and not mosaic_per_year:
                    arcpy.AddWarning("Pominięto tworzenie mozaiki z powodu niekompletnych kafli.")
                    if len(all_downloaded_rasters) <= self.MAX_FALLBACK_LAYERS:
                        layers_to_add = all_downloaded_rasters
                else:
                    candidate_sets = []
                    if mosaic_per_year and rasters_by_year:
                        for yr in sorted(rasters_by_year.keys(), key=lambda y: self._year_key(y)):
                            yr_rasters = _dedup_paths([r for r in rasters_by_year[yr] if os.path.exists(r)])
                            if not yr_rasters:
                                continue
                            if yr in incomplete_years:
                                arcpy.AddWarning(f"Pominięto mozaikę dla roku {yr} - nie wszystkie kafle tego rocznika zostały pobrane.")
                                fallback_rasters.extend(yr_rasters)
                                continue
                            if len(yr_rasters) <= 1:
                                arcpy.AddMessage(f"Rok {yr}: tylko 1 kafelek - pominięto tworzenie mozaiki (raster zostanie dodany bezpośrednio).")
                                direct_rasters.extend(yr_rasters)
                                continue
                            candidate_sets.append((yr_rasters, f"{mosaic_name}_{yr}"))
                    else:
                        unique_all = _dedup_paths([r for r in all_downloaded_rasters if os.path.exists(r)])
                        if len(unique_all) <= 1:
                            if unique_all:
                                arcpy.AddMessage("Pobrano tylko 1 kafelek - pominięto tworzenie mozaiki (raster zostanie dodany bezpośrednio).")
                                direct_rasters.extend(unique_all)
                        else:
                            candidate_sets.append((unique_all, mosaic_name))

                    if candidate_sets:
                        if not out_gdb or not arcpy.Exists(out_gdb):
                            arcpy.AddError(f"Brak poprawnej geobazy docelowej dla mozaiki ({out_gdb}).")
                            direct_rasters.clear()
                        else:
                            def _plan_mosaics_for_rasters(raster_list, name_base, reserved_names, direct_list):
                                """Planuje zadania utworzenia mozaik bez natychmiastowego uruchamiania."""
                                raster_list = sorted(_dedup_paths(raster_list), key=lambda p: self._norm_path(p))

                                groups = {}
                                sr_counter = {}
                                for r_path in raster_list:
                                    if self.downloader.is_cancelled():
                                        raise ToolCancelled()
                                    cx, cy, bands, ptype, _sr_name, file_wkid = self._raster_info(r_path, sr_2180)
                                    if cx is None:
                                        cx, cy = 0.0, 0.0
                                    # Układ: najpierw z metadanych skorowidza (kolumna uklad_xy), potem z samego rastra, na końcu 2180
                                    meta_wkid = crs_by_raster.get(self._norm_path(r_path))
                                    wkid = meta_wkid or file_wkid or 2180
                                    if meta_wkid and file_wkid and meta_wkid != file_wkid:
                                        arcpy.AddWarning(f"  {os.path.basename(r_path)}: układ w metadanych (EPSG:{meta_wkid}) "
                                                         f"różni się od układu pliku (EPSG:{file_wkid}) - przyjęto metadane.")
                                    elif not meta_wkid and not file_wkid:
                                        arcpy.AddWarning(f"  {os.path.basename(r_path)}: nie rozpoznano układu - przyjęto EPSG:2180.")
                                    sr_counter[f"EPSG:{wkid}"] = sr_counter.get(f"EPSG:{wkid}", 0) + 1
                                    groups.setdefault((bands, ptype, wkid), []).append((cx, cy, r_path))

                                # Osobne mozaiki dla różnych układów / liczby kanałów / typu piksela
                                plan = []
                                multi_group = len(groups) > 1
                                n_other = len(set((b, pt) for (b, pt, _w) in groups))
                                if n_other > 1:
                                    arcpy.AddMessage("  Rastry mają różną liczbę kanałów/typ piksela - zostaną utworzone osobne mozaiki.")
                                for (bands, ptype, wkid), items_g in sorted(groups.items(), key=lambda kv: -len(kv[1])):
                                    g_base = name_base
                                    if multi_group:
                                        if len(sr_counter) > 1:
                                            g_base += f"_EPSG{wkid}"
                                        if n_other > 1:
                                            g_base += f"_{bands or 'x'}b_{ptype or 'x'}"
                                    chunks = _cluster_into_rect_chunks(items_g, max_tiles) if (max_tiles and max_tiles > 0) else [sorted(r[2] for r in items_g)]
                                    for c in chunks:
                                        if len(c) == 1:
                                            arcpy.AddMessage(f"Pominięto tworzenie mozaiki dla pojedynczego kafla: {os.path.basename(c[0])}.")
                                            direct_list.append(c[0])
                                    multi_chunks = [c for c in chunks if len(c) > 1]
                                    if not multi_chunks:
                                        continue
                                    plan.append((g_base, bands, ptype, wkid, multi_chunks))

                                planned_jobs = []
                                for g_base, bands, ptype, wkid, chunks in plan:
                                    base_name = self._unique_mosaic_base(out_gdb, g_base, len(chunks), reserved=reserved_names)
                                    for idx, chunk_rasters in enumerate(chunks, 1):
                                        suffix = f"_part{idx}" if len(chunks) > 1 else ""
                                        md_name = arcpy.ValidateTableName(f"{base_name}{suffix}", out_gdb)
                                        reserved_names.add(md_name.lower())
                                        md_path = os.path.join(out_gdb, md_name)
                                        planned_jobs.append({
                                            "out_gdb": out_gdb, "md_name": md_name, "md_path": md_path,
                                            "rasters": list(chunk_rasters), "wkid": int(wkid),
                                            "num_bands": int(bands) if bands else None,
                                            "pixel_type": self.PIXEL_TYPE_MAP.get(str(ptype).upper()) if ptype else None,
                                        })
                                return planned_jobs

                            try:
                                all_jobs = []
                                reserved_names = set()
                                for r_list, r_base in candidate_sets:
                                    all_jobs.extend(_plan_mosaics_for_rasters(r_list, r_base, reserved_names, direct_rasters))

                                if all_jobs:
                                    if mosaic_timeout_s:
                                        arcpy.AddMessage(f"Limit czasu na jedną mozaikę: {mosaic_timeout_s // 60} min.")
                                    else:
                                        arcpy.AddMessage("Limit czasu na jedną mozaikę: brak.")

                                    total_mosaics = len(all_jobs)
                                    try:
                                        arcpy.SetProgressor("step", "Tworzenie mozaik...", 0, total_mosaics, 1)
                                    except Exception:
                                        pass

                                    for job_idx, job in enumerate(all_jobs, 1):
                                        if self.downloader.is_cancelled():
                                            raise ToolCancelled()
                                        try:
                                            arcpy.SetProgressorPosition(job_idx - 1)
                                        except Exception:
                                            pass

                                        arcpy.AddMessage(
                                            f"Tworzenie mozaiki ({job_idx}/{total_mosaics}): {job['md_name']} ({len(job['rasters'])} rastrów)..."
                                        )
                                        orig_overwrite = arcpy.env.overwriteOutput
                                        try:
                                            ok, reason = self._run_mosaic_job(job, mosaic_timeout_s)
                                        except ToolCancelled:
                                            raise
                                        except Exception as e:
                                            ok, reason = False, str(e)
                                            self._cleanup_mosaic(job["md_path"])
                                        finally:
                                            arcpy.env.overwriteOutput = orig_overwrite

                                        if ok:
                                            created_mosaics.append(job["md_path"])
                                        else:
                                            arcpy.AddWarning(f"Nie udało się utworzyć mozaiki {job['md_name']}: {reason}")
                                            mosaic_failures.append(job["md_name"])
                                            fallback_rasters.extend(job["rasters"])
                            except ToolCancelled:
                                arcpy.AddWarning("Przerwano tworzenie mozaik przez użytkownika.")

                    if mosaic_failures:
                        arcpy.AddWarning("Nieudane mozaiki: " + ", ".join(mosaic_failures))

                    result_layers = created_mosaics + direct_rasters
                    if fallback_rasters:
                        if len(fallback_rasters) <= self.MAX_FALLBACK_LAYERS:
                            arcpy.AddWarning(f"Dodaję {len(fallback_rasters)} pojedynczych arkuszy, których nie objęła mozaika.")
                            result_layers.extend(fallback_rasters)
                        else:
                            arcpy.AddWarning(
                                f"{len(fallback_rasters)} arkuszy nie trafiło do mozaiki - NIE dodaję ich pojedynczo do mapy "
                                f"(ryzyko zawieszenia ArcGIS Pro). Pliki są w folderze: {out_folder}")

                    if result_layers or fallback_rasters:
                        layers_to_add = result_layers

            map_layers = list(layers_to_add)
            if add_to_map and len(layers_to_add) > self.MAX_FALLBACK_LAYERS and not (create_mosaic or mosaic_per_year):
                arcpy.AddWarning(
                    f"Pobrano {len(layers_to_add)} rastrów - pomijam automatyczne dodawanie pojedynczych warstw "
                    f"(limit: {self.MAX_FALLBACK_LAYERS}, ryzyko zawieszenia ArcGIS Pro). Pliki są w folderze: {out_folder}")
                map_layers = []

            if len(p) > 16:
                p[16].values = layers_to_add

            if add_to_map and map_layers:
                try:
                    active_map = arcpy.mp.ArcGISProject("CURRENT").activeMap
                    if active_map:
                        added_count = 0
                        for layer_path in map_layers:
                            try:
                                active_map.addDataFromPath(layer_path)
                                added_count += 1
                            except Exception as e_layer:
                                arcpy.AddWarning(f"  Nie udało się dodać warstwy {os.path.basename(layer_path)}: {e_layer}")
                        if added_count > 0:
                            arcpy.AddMessage(f"Dodano {added_count} wyników do aktywnej mapy.")
                except Exception as e:
                    arcpy.AddWarning(f"Nie udało się dodać warstw do mapy: {e}")
        finally:
            try:
                arcpy.ResetProgressor()
            except Exception:
                pass