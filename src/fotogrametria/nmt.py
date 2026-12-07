# -*- coding: utf-8 -*-
import arcpy
import contextlib
import os
import re
import time
import random
import shutil
import datetime
from src.fotogrametria.base_fotogrametria import BaseFotogrametriaTool
from src.utils import ToolCancelled, check_for_updates, save_metadata_csv


class PobierzNMTNMPTImpl(BaseFotogrametriaTool):
    WFS_ENDPOINTS = {
        "NMT": {
            "PL-EVRF2007-NH": "https://mapy.geoportal.gov.pl/wss/service/PZGIK/NumerycznyModelTerenuEVRF2007/WFS/Skorowidze",
            "PL-KRON86-NH": "https://mapy.geoportal.gov.pl/wss/service/PZGIK/NumerycznyModelTerenuKRON86/WFS/Skorowidze",
        },
        "NMPT": {
            "PL-EVRF2007-NH": "https://mapy.geoportal.gov.pl/wss/service/PZGIK/NumerycznyModelPokryciaTerenuEVRF2007/WFS/Skorowidze",
            "PL-KRON86-NH": "https://mapy.geoportal.gov.pl/wss/service/PZGIK/NumerycznyModelPokryciaTerenuKRON86/WFS/Skorowidze",
        }
    }

    RASTER_EXT = (".asc", ".tif", ".tiff", ".img", ".xyz")
    AUX_EXT = (".prj", ".tfw", ".xml")
    MAX_DIRECT_LAYERS = 50

    @staticmethod
    def _lzw_env():
        if hasattr(arcpy, "EnvManager"):
            return arcpy.EnvManager(compression="LZW")
        return contextlib.nullcontext()

    def getParameterInfo(self):
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Required",
            direction="Input"
        )
        param_typ_danych = arcpy.Parameter(
            displayName="Typ danych",
            name="typ_danych",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_typ_danych.filter.list = ["NMT (Model Terenu)", "NMPT (Model Pokrycia Terenu)"]
        param_typ_danych.value = "NMT (Model Terenu)"

        param_uklad = arcpy.Parameter(
            displayName="Układ wysokościowy",
            name="uklad_wysokosciowy",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_uklad.filter.list = ["PL-EVRF2007-NH", "PL-KRON86-NH"]
        param_uklad.value = "PL-EVRF2007-NH"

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
        param_lata.filter.list = [str(rok) for rok in range(datetime.datetime.now().year, 2000, -1)]

        param_format = arcpy.Parameter(
            displayName="Format danych (opcjonalny filtr)",
            name="format_danych",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_format.filter.list = ["Wszystkie", "Arc/Info ASCII Grid (.asc)", "TIFF (.tif / .tiff)"]
        param_format.value = "Wszystkie"

        param_rozdzielczosc = arcpy.Parameter(
            displayName="Rozdzielczość przestrzenna (m) [opcjonalnie]",
            name="rozdzielczosc",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input"
        )
        param_rozdzielczosc.filter.type = "Range"
        param_rozdzielczosc.filter.list = [0.1, 100.0]

        param_out_folder = arcpy.Parameter(
            displayName="Folder docelowy na pobrane pliki",
            name="out_folder",
            datatype="DEFolder",
            parameterType="Required",
            direction="Input"
        )
        param_mosaic = arcpy.Parameter(
            displayName="Zmozaikuj pobrane rastry do nowego pliku TIF i dodaj do mapy",
            name="create_mosaic",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_mosaic.value = False

        param_mosaic_name = arcpy.Parameter(
            displayName="Nazwa pliku mozaiki (.tif)",
            name="mosaic_name",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_mosaic_name.value = "Mozaika_NMT.tif"

        param_mosaic_per_year = arcpy.Parameter(
            displayName="Utwórz osobną mozaikę dla każdego roku",
            name="mosaic_per_year",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_mosaic_per_year.value = False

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
            displayName="Wynikowe pliki/zbiory danych (Ukryta)",
            name="out_datasets",
            datatype="DERasterDataset",
            parameterType="Derived",
            direction="Output",
            multiValue=True
        )

        return [
            param_geom, param_typ_danych, param_uklad, param_tylko_aktualna, param_lata,
            param_format, param_rozdzielczosc, param_out_folder, param_mosaic, param_mosaic_name,
            param_mosaic_per_year,
            param_overwrite, param_pelny, param_derived
        ]

    def updateParameters(self, p):
        is_aktualna = bool(p[3].value)
        p[4].enabled = not is_aktualna

        # Stara opcja mozaikowania - dostępna tylko przy pobieraniu aktualnych danych
        p[8].enabled = is_aktualna
        if not is_aktualna:
            p[8].value = False

        # Nowa opcja mozaikowania z podziałem na lata - dostępna przy pobieraniu dla wielu lat
        p[10].enabled = not is_aktualna
        if is_aktualna:
            p[10].value = False

        # Nazwa mozaiki aktywna gdy którakolwiek opcja mozaikowania jest zaznaczona
        is_mosaic = (is_aktualna and bool(p[8].value)) or (not is_aktualna and bool(p[10].value))
        p[9].enabled = is_mosaic

    @classmethod
    def _matches_format(cls, attrs, format_danych, require_raster=False):
        fmt_low = str(attrs.get("format", "")).lower()
        url_low = str(cls._tile_url(attrs) or "").lower()
        is_xyz = ("xyz" in fmt_low) or url_low.endswith(".xyz") or ("_xyz" in url_low)
        is_tif = ("tif" in fmt_low) or ("geotiff" in fmt_low) or url_low.endswith((".tif", ".tiff"))
        is_asc = ("arc/info" in fmt_low) or ("ascii" in fmt_low and not is_xyz) or url_low.endswith(".asc")

        if format_danych and format_danych != "Wszystkie":
            if "ASCII" in format_danych:
                return is_asc and not is_xyz
            return is_tif
        if require_raster:
            return not is_xyz
        return True

    def _find_tiles(self, base_url, bbox_2180, aoi_geom, sr_2180, tylko_aktualna, wybrane_lata, format_danych, rozdzielczosc, pelny_arkusz, require_raster=False):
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

            features = [f for f in features if self._matches_format(f, format_danych, require_raster=require_raster)]

            if rozdzielczosc is not None:
                filtered_by_res = []
                for f in features:
                    res_val = f.get('char_przestrz', '')
                    if res_val:
                        try:
                            match = re.search(r"(\d+(?:[\.,]\d+)?)", str(res_val))
                            if match and abs(float(match.group(1).replace(',', '.')) - rozdzielczosc) < 1e-4:
                                filtered_by_res.append(f)
                        except ValueError:
                            pass
                features = filtered_by_res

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
            arcpy.AddMessage(f"  Edycja {yr or typename}: {len(picked)} arkuszy, pokrycie: {min(100.0, max(0.0, pct)):.0f}%")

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

    def execute(self, p, messages):
        with self._managed_auto_cancelling():
            return self._execute_inner(p, messages)

    def _execute_inner(self, p, messages):
        check_for_updates(messages)
        in_features = p[0].value
        typ_danych_val = p[1].valueAsText
        key_typ = "NMPT" if "NMPT" in typ_danych_val else "NMT"
        uklad = p[2].valueAsText
        tylko_aktualna = p[3].value
        wybrane_lata = [rok.strip("'\"") for rok in (p[4].valueAsText or "").split(';')] if p[4].valueAsText else []
        format_danych = p[5].valueAsText
        rozdzielczosc = float(p[6].value) if p[6].value is not None else None
        out_folder = p[7].valueAsText
        create_mosaic = p[8].value or False
        mosaic_name = os.path.basename(p[9].valueAsText or f"Mozaika_{key_typ}.tif")
        if not mosaic_name.lower().endswith('.tif'): mosaic_name += '.tif'
        mosaic_per_year = p[10].value or False
        overwrite = p[11].value or False
        pelny_arkusz = p[12].value or False

        self.downloader.reset_stats()

        if not in_features or not out_folder:
            return arcpy.AddError("Brak wymaganych parametrów wejściowych.")

        base_url = self.WFS_ENDPOINTS[key_typ].get(uklad)
        sr_2180 = arcpy.SpatialReference(2180)

        try:
            aoi_geom, bbox = self._prepare_aoi(in_features, sr_2180)
        except ValueError as aoi_err:
            return arcpy.AddError(str(aoi_err))

        arcpy.AddMessage(f"Wyszukiwanie arkuszy {key_typ} ({uklad})...")
        try:
            features = self._find_tiles(
                base_url, bbox, aoi_geom, sr_2180, tylko_aktualna, wybrane_lata,
                format_danych, rozdzielczosc, pelny_arkusz,
                require_raster=bool(create_mosaic or mosaic_per_year),
            )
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
            return arcpy.AddWarning(f"Nie znaleziono arkuszy {key_typ} w wybranym obszarze.")

        arcpy.AddMessage(f"Wyselekcjonowano {total} arkuszy {key_typ}. Rozpoczynam pobieranie...")
        DISPLAYABLE_RASTER_EXT = (".asc", ".tif", ".tiff", ".img", ".jp2")
        all_rasters = set()
        rasters_by_year = {}
        all_metadata = []
        failed, pending = [], []
        consecutive_fails = 0
        size_estimated = False
        prj_cache = {2180: sr_2180.exportToString()}
        crs_by_raster = {}
        extracted_index = self._load_extracted_index(out_folder)

        run_start = time.time()
        try:
            arcpy.SetProgressor("step", f"Pobieranie {key_typ}...", 0, total, 1)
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
                    year_str = self._extract_year(attrs)
                    cached_files = None if overwrite else self._resolve_cached_zip_files(
                        out_folder, url, year_str, self.RASTER_EXT, "raster", extracted_index
                    )
                    if cached_files:
                        files = cached_files
                        dl_size = sum(os.path.getsize(f) for f in files if os.path.exists(f))
                        was_zip = False
                    else:
                        local_path = self.downloader.download(url, out_folder, prefix=year_str, overwrite=overwrite, check_type="raster")
                        dl_size = os.path.getsize(local_path) if os.path.exists(local_path) else ""
                        was_zip = local_path.lower().endswith(".zip")
                        files = self.downloader.extract_files(
                            local_path, out_folder, prefix=year_str, target_exts=self.RASTER_EXT, aux_exts=self.AUX_EXT,
                            overwrite=overwrite, remove_archive=True
                        )
                        if was_zip:
                            self._record_extracted_zip_files(out_folder, url, year_str, files, extracted_index)
                    all_rasters.update(files)
                    disp_files = [f for f in files if f.lower().endswith(DISPLAYABLE_RASTER_EXT)]
                    if disp_files:
                        rasters_by_year.setdefault(year_str or "Nieznany_rok", []).extend(disp_files)

                    if was_zip and files:
                        arcpy.AddMessage(f"  Rozpakowano z archiwum: {', '.join(os.path.basename(f) for f in files)}")

                    tile_wkid = self._parse_wkid(attrs.get('uklad_xy')) or 2180
                    if tile_wkid not in prj_cache:
                        try:
                            prj_cache[tile_wkid] = arcpy.SpatialReference(tile_wkid).exportToString()
                        except Exception:
                            prj_cache[tile_wkid] = prj_cache[2180]
                    tile_prj_wkt = prj_cache[tile_wkid]

                    # Generowanie .prj dla plików ESRI ASCII Grid (.asc)
                    for r_file in files:
                        crs_by_raster[os.path.normcase(os.path.abspath(r_file))] = tile_wkid
                        if r_file.lower().endswith(".asc"):
                            prj_file = os.path.splitext(r_file)[0] + ".prj"
                            if not os.path.exists(prj_file) or overwrite:
                                try:
                                    with open(prj_file, "w", encoding="utf-8") as f_prj:
                                        f_prj.write(tile_prj_wkt)
                                except Exception:
                                    pass

                    if not attrs.get('aktualnosc'):
                        attrs['aktualnosc'] = self._extract_date(attrs)
                    attrs.update({
                        'lokalna_sciezka': ", ".join(files),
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

            all_rasters = sorted(all_rasters)
            ok_count = total - len(failed) - len(pending)

            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            if all_metadata:
                csv_path = os.path.join(out_folder, f"metadane_{key_typ.lower()}_{timestamp}.csv")
                try:
                    save_metadata_csv(csv_path, all_metadata)
                    arcpy.AddMessage(f"Zapisano metadane {key_typ}: {csv_path}")
                except Exception as e:
                    arcpy.AddWarning(f"Błąd zapisu CSV: {e}")

            if failed or pending:
                retry_path = os.path.join(out_folder, f"do_pobrania_{key_typ.lower()}_{timestamp}.txt")
                with open(retry_path, "w", encoding="utf-8") as f:
                    for u in [x[0] for x in failed] + pending:
                        f.write(u + "\n")
                arcpy.AddMessage(f"Zapisano listę nieudanych adresów: {retry_path}")

            arcpy.AddMessage(f"Pobrano {ok_count}/{total} plików {key_typ} w {time.time() - run_start:.0f} s.")

            layers_to_add = []
            if (create_mosaic or mosaic_per_year):
                valid_rasters = [r for r in all_rasters if os.path.exists(r) and r.lower().endswith(DISPLAYABLE_RASTER_EXT)]
                non_raster_files = [r for r in all_rasters if not r.lower().endswith(DISPLAYABLE_RASTER_EXT)]
                if non_raster_files:
                    arcpy.AddMessage(f"Pominięto {len(non_raster_files)} plików w tworzeniu mozaiki (formaty niebędące rastrami, np. XYZ).")
                if failed or pending:
                    arcpy.AddWarning("Pominięto tworzenie mozaiki z powodu brakujących plików (mozaika miałaby luki).")
                elif not valid_rasters:
                    arcpy.AddWarning("Nie można utworzyć mozaiki: brak plików rastrowych.")
                elif mosaic_per_year and rasters_by_year:
                    base_name = os.path.splitext(mosaic_name)[0]
                    created_mosaics = []
                    for yr in sorted(rasters_by_year.keys(), key=lambda y: self._year_key(y)):
                        if self.downloader.is_cancelled():
                            arcpy.AddWarning("Przerwano tworzenie mozaik przez użytkownika.")
                            break
                        yr_rasters = sorted(set(r for r in rasters_by_year[yr] if os.path.exists(r)))
                        if not yr_rasters:
                            continue
                        yr_mosaic_name = f"{base_name}_{yr}.tif"
                        yr_mosaic_path = os.path.join(out_folder, yr_mosaic_name) if overwrite else self._unique_file_path(out_folder, yr_mosaic_name)
                        actual_yr_mosaic_name = os.path.basename(yr_mosaic_path)

                        # Upewnij się, że każdy plik .asc ma plik .prj
                        for r in yr_rasters:
                            if r.lower().endswith(".asc"):
                                prj_p = os.path.splitext(r)[0] + ".prj"
                                if not os.path.exists(prj_p) or overwrite:
                                    r_wkid = crs_by_raster.get(os.path.normcase(os.path.abspath(r)), 2180)
                                    try:
                                        with open(prj_p, "w", encoding="utf-8") as f_prj:
                                            f_prj.write(prj_cache.get(r_wkid, prj_cache[2180]))
                                    except Exception:
                                        pass

                        arcpy.AddMessage(f"Tworzenie mozaiki rastrowej dla roku {yr} ({len(yr_rasters)} plików): {actual_yr_mosaic_name}...")
                        orig_overwrite = arcpy.env.overwriteOutput
                        arcpy.env.overwriteOutput = True
                        try:
                            with self._lzw_env():
                                arcpy.management.MosaicToNewRaster(
                                    input_rasters=yr_rasters,
                                    output_location=out_folder,
                                    raster_dataset_name_with_extension=actual_yr_mosaic_name,
                                    coordinate_system_for_the_raster=sr_2180,
                                    pixel_type="32_BIT_FLOAT",
                                    cellsize="",
                                    number_of_bands=1,
                                    mosaic_method="LAST",
                                    mosaic_colormap_mode="FIRST"
                                )
                            created_mosaics.append(yr_mosaic_path)
                            arcpy.AddMessage(f"Pomyślnie utworzono mozaikę dla roku {yr}: {actual_yr_mosaic_name}")
                        except Exception as e:
                            arcpy.AddWarning(f"Nie udało się utworzyć mozaiki dla roku {yr} ({e}). Dodaję pojedyncze arkusze tego rocznika.")
                            created_mosaics.extend(yr_rasters)
                        finally:
                            arcpy.env.overwriteOutput = orig_overwrite

                    layers_to_add = created_mosaics if created_mosaics else valid_rasters
                else:
                    mosaic_path = os.path.join(out_folder, mosaic_name) if overwrite else self._unique_file_path(out_folder, mosaic_name)
                    actual_mosaic_name = os.path.basename(mosaic_path)
                    for r in valid_rasters:
                        if r.lower().endswith(".asc"):
                            prj_p = os.path.splitext(r)[0] + ".prj"
                            if not os.path.exists(prj_p) or overwrite:
                                r_wkid = crs_by_raster.get(os.path.normcase(os.path.abspath(r)), 2180)
                                try:
                                    with open(prj_p, "w", encoding="utf-8") as f_prj:
                                        f_prj.write(prj_cache.get(r_wkid, prj_cache[2180]))
                                except Exception:
                                    pass

                    arcpy.AddMessage(f"Tworzenie mozaiki rastrowej ({len(valid_rasters)} plików): {mosaic_path}...")
                    orig_overwrite = arcpy.env.overwriteOutput
                    arcpy.env.overwriteOutput = True
                    try:
                        with self._lzw_env():
                            arcpy.management.MosaicToNewRaster(
                                input_rasters=valid_rasters,
                                output_location=out_folder,
                                raster_dataset_name_with_extension=actual_mosaic_name,
                                coordinate_system_for_the_raster=sr_2180,
                                pixel_type="32_BIT_FLOAT",
                                cellsize="",
                                number_of_bands=1,
                                mosaic_method="LAST",
                                mosaic_colormap_mode="FIRST"
                            )
                        layers_to_add = [mosaic_path]
                        arcpy.AddMessage(f"Pomyślnie utworzono mozaikę: {actual_mosaic_name}")
                    except Exception as e:
                        arcpy.AddWarning(f"Nie udało się utworzyć mozaiki ({e}). Dodaję pojedyncze arkusze.")
                        layers_to_add = valid_rasters
                    finally:
                        arcpy.env.overwriteOutput = orig_overwrite
            else:
                layers_to_add = all_rasters

            displayable_layers = [r for r in layers_to_add if r.lower().endswith(DISPLAYABLE_RASTER_EXT)]
            if len(p) > 13:
                p[13].values = displayable_layers

            map_layers = list(layers_to_add)
            if len(displayable_layers) > self.MAX_DIRECT_LAYERS and not (create_mosaic or mosaic_per_year):
                arcpy.AddWarning(
                    f"Pobrano {len(displayable_layers)} arkuszy NMT/NMPT - pomijam automatyczne dodawanie pojedynczych warstw "
                    f"(limit: {self.MAX_DIRECT_LAYERS}, ryzyko zawieszenia ArcGIS Pro). Pliki są w folderze: {out_folder}"
                )
                map_layers = []

            if map_layers:
                try:
                    active_map = arcpy.mp.ArcGISProject("CURRENT").activeMap
                    if active_map:
                        added_count = 0
                        for layer in map_layers:
                            if not layer.lower().endswith(DISPLAYABLE_RASTER_EXT):
                                arcpy.AddMessage(f"  Pominięto dodawanie do mapy: {os.path.basename(layer)} (format {os.path.splitext(layer)[1]} jest chmurą punktów/tabelą współrzędnych, a nie rastrem)")
                                continue
                            try:
                                active_map.addDataFromPath(layer)
                                added_count += 1
                            except Exception as e_layer:
                                arcpy.AddWarning(f"  Nie udało się dodać warstwy {os.path.basename(layer)}: {e_layer}")
                        if added_count > 0:
                            arcpy.AddMessage(f"Dodano {added_count} rastrów do aktywnej mapy.")
                except Exception as e:
                    arcpy.AddWarning(f"Błąd dodawania wyników do mapy: {e}")
        finally:
            try:
                arcpy.ResetProgressor()
            except Exception:
                pass