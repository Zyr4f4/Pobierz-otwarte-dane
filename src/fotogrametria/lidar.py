# -*- coding: utf-8 -*-
import arcpy
import os
import re
import time
import random
import shutil
import datetime
from src.fotogrametria.base_fotogrametria import BaseFotogrametriaTool
from src.utils import ToolCancelled, check_for_updates, save_metadata_csv


class PobierzChmuryPunktowImpl(BaseFotogrametriaTool):
    WFS_ENDPOINTS = {
        "PL-KRON86-NH": "https://mapy.geoportal.gov.pl/wss/service/PZGIK/DanePomiaroweLidarKRON86/WFS/Skorowidze",
        "PL-EVRF2007-NH": "https://mapy.geoportal.gov.pl/wss/service/PZGIK/DanePomiaroweLidarEVRF2007/WFS/Skorowidze",
    }

    VERTICAL_WKID = {
        "PL-EVRF2007-NH": 9651,
        "PL-KRON86-NH": 9650,
    }
    HORIZONTAL_WKID = 2180

    POINT_EXT = (".las", ".laz")
    AUX_EXT = (".lax", ".prj", ".xml")

    def getParameterInfo(self):
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar na mapie (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Required",
            direction="Input"
        )
        param_uklad = arcpy.Parameter(
            displayName="Układ wysokościowy",
            name="uklad_wysokosciowy",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_uklad.filter.list = list(self.WFS_ENDPOINTS.keys())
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
        param_lata.filter.list = [str(rok) for rok in range(datetime.datetime.now().year, 2010, -1)]

        param_out_folder = arcpy.Parameter(
            displayName="Folder docelowy na pobrane pliki chmur punktów",
            name="out_folder",
            datatype="DEFolder",
            parameterType="Required",
            direction="Input"
        )
        param_mosaic = arcpy.Parameter(
            displayName="Utwórz strukturę LAS Dataset z pobranych plików i dodaj do mapy",
            name="create_las_dataset",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_mosaic.value = False

        param_mosaic_name = arcpy.Parameter(
            displayName="Nazwa tworzonego pliku LAS Dataset (.lasd)",
            name="las_dataset_name",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_mosaic_name.value = "Mozaika_LIDAR.lasd"

        param_mosaic_per_year = arcpy.Parameter(
            displayName="Utwórz osobną strukturę LAS Dataset dla każdego roku",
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
            datatype="DELasDataset",
            parameterType="Derived",
            direction="Output",
            multiValue=True
        )

        return [
            param_geom, param_uklad, param_tylko_aktualna, param_lata,
            param_out_folder, param_mosaic, param_mosaic_name,
            param_mosaic_per_year,
            param_overwrite, param_pelny, param_derived
        ]

    def updateParameters(self, p):
        is_aktualna = bool(p[2].value)
        p[3].enabled = not is_aktualna

        # Stara opcja tworzenia LAS Dataset - dostępna tylko przy pobieraniu aktualnych danych
        p[5].enabled = is_aktualna
        if not is_aktualna:
            p[5].value = False

        # Nowa opcja LAS Dataset z podziałem na lata - dostępna przy pobieraniu dla wielu lat
        p[7].enabled = not is_aktualna
        if is_aktualna:
            p[7].value = False

        # Nazwa pliku LASD aktywna gdy którakolwiek opcja tworzenia LASD jest zaznaczona
        is_lasd = (is_aktualna and bool(p[5].value)) or (not is_aktualna and bool(p[7].value))
        p[6].enabled = is_lasd

    def _find_tiles(self, base_url, bbox_2180, aoi_geom, sr_2180, tylko_aktualna, wybrane_lata, pelny_arkusz):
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
            raise RuntimeError("Nie znaleziono arkuszy spełniających kryteria.")
        return result

    def _build_las_sr(self, uklad, sr_2180, horizontal_wkid=None):
        h_wkid = horizontal_wkid or self.HORIZONTAL_WKID
        vcs = self.VERTICAL_WKID.get(uklad)
        if vcs:
            try:
                sr = arcpy.SpatialReference(h_wkid, vcs)
                if getattr(sr, "VCS", None) is not None:
                    return sr
            except Exception:
                pass
        try:
            return arcpy.SpatialReference(h_wkid)
        except Exception:
            return sr_2180

    @staticmethod
    def _group_files_by_wkid(file_list, wkid_by_file, default_wkid=2180):
        grouped = {}
        for f_path in file_list:
            wkid = wkid_by_file.get(os.path.normcase(os.path.abspath(f_path)), default_wkid) or default_wkid
            grouped.setdefault(wkid, []).append(f_path)
        return {wkid: sorted(set(paths)) for wkid, paths in sorted(grouped.items())}

    def execute(self, p, messages):
        with self._managed_auto_cancelling():
            return self._execute_inner(p, messages)

    def _execute_inner(self, p, messages):
        check_for_updates(messages)
        in_features = p[0].value
        uklad = p[1].valueAsText
        tylko_aktualna = p[2].value
        wybrane_lata = [rok.strip("'\"") for rok in (p[3].valueAsText or "").split(';')] if p[3].valueAsText else []
        out_folder = p[4].valueAsText
        create_lasd = p[5].value or False
        lasd_name = os.path.basename(p[6].valueAsText or "Mozaika_LIDAR.lasd")
        if not lasd_name.lower().endswith('.lasd'): lasd_name += '.lasd'
        mosaic_per_year = p[7].value or False
        overwrite = p[8].value or False
        pelny_arkusz = p[9].value or False

        self.downloader.reset_stats()

        if not in_features or not out_folder:
            return arcpy.AddError("Brak wymaganych parametrów wejściowych.")

        base_url = self.WFS_ENDPOINTS.get(uklad)
        sr_2180 = arcpy.SpatialReference(2180)

        try:
            aoi_geom, bbox = self._prepare_aoi(in_features, sr_2180)
        except ValueError as aoi_err:
            return arcpy.AddError(str(aoi_err))

        arcpy.AddMessage(f"Wyszukiwanie arkuszy chmur punktów ({uklad})...")
        try:
            features = self._find_tiles(base_url, bbox, aoi_geom, sr_2180, tylko_aktualna, wybrane_lata, pelny_arkusz)
        except ToolCancelled:
            return arcpy.AddWarning("Przerwano przez użytkownika.")
        except Exception as e:
            return arcpy.AddError(f"Błąd wyszukiwania: {e}")

        tiles_to_download = {}
        for attrs in features:
            url = self._tile_url(attrs)
            if url and url not in tiles_to_download:
                tiles_to_download[url] = attrs

        total = len(tiles_to_download)
        if total == 0:
            return arcpy.AddWarning("Nie znaleziono chmur punktów w wybranym obszarze.")

        arcpy.AddMessage(f"Wyselekcjonowano {total} arkuszy. Rozpoczynam pobieranie...")
        all_point_clouds = set()
        point_clouds_by_year = {}
        wkid_by_file = {}
        all_metadata = []
        failed, pending = [], []
        consecutive_fails = 0
        size_estimated = False
        extracted_index = self._load_extracted_index(out_folder)

        run_start = time.time()
        try:
            arcpy.SetProgressor("step", "Pobieranie chmur punktów...", 0, total, 1)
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
                    year_str = self._extract_year(attrs) or "Nieznany_rok"
                    cached_files = None if overwrite else self._resolve_cached_zip_files(
                        out_folder, url, year_str, self.POINT_EXT, "lidar", extracted_index
                    )
                    if cached_files:
                        files = cached_files
                        dl_size = sum(os.path.getsize(f) for f in files if os.path.exists(f))
                        local_path = files[0]
                        was_zip = False
                    else:
                        local_path = self.downloader.download(url, out_folder, prefix=year_str, overwrite=overwrite, check_type="lidar")
                        dl_size = os.path.getsize(local_path) if os.path.exists(local_path) else ""
                        was_zip = local_path.lower().endswith(".zip")
                        files = self.downloader.extract_files(
                            local_path, out_folder, prefix=year_str, target_exts=self.POINT_EXT, aux_exts=self.AUX_EXT,
                            overwrite=overwrite, remove_archive=True
                        )
                        if was_zip:
                            self._record_extracted_zip_files(out_folder, url, year_str, files, extracted_index)
                    all_point_clouds.update(files)
                    point_clouds_by_year.setdefault(year_str, []).extend(files)
                    tile_wkid = self._parse_wkid(attrs.get("uklad_xy")) or self.HORIZONTAL_WKID
                    for f_item in files:
                        wkid_by_file[os.path.normcase(os.path.abspath(f_item))] = tile_wkid

                    if was_zip and files:
                        arcpy.AddMessage(f"  Rozpakowano z archiwum: {', '.join(os.path.basename(f) for f in files)}")

                    if not attrs.get('aktualnosc'):
                        attrs['aktualnosc'] = self._extract_date(attrs)
                    attrs.update({
                        'lokalna_sciezka': ", ".join(files) if files else local_path,
                        'pliki_las': ", ".join(files),
                        'uklad_h': uklad,
                        'uklad_wysokosciowy': uklad,
                        'rozmiar_bajty': dl_size,
                        'status': "ok",
                        'blad': ""
                    })
                    all_metadata.append(attrs)
                    consecutive_fails = 0

                    # Szacowanie łącznego rozmiaru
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
                    attrs.update({'status': "blad", 'blad': str(e), 'uklad_wysokosciowy': uklad})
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

            all_point_clouds = sorted(all_point_clouds)
            ok_count = total - len(failed) - len(pending)

            # Raport CSV i URL-e do ponowienia
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            if all_metadata:
                csv_path = os.path.join(out_folder, f"metadane_lidar_{timestamp}.csv")
                try:
                    save_metadata_csv(csv_path, all_metadata)
                    arcpy.AddMessage(f"Zapisano metadane: {csv_path}")
                except Exception as e:
                    arcpy.AddWarning(f"Błąd zapisu CSV: {e}")

            if failed or pending:
                retry_path = os.path.join(out_folder, f"do_pobrania_lidar_{timestamp}.txt")
                with open(retry_path, "w", encoding="utf-8") as f:
                    for u in [x[0] for x in failed] + pending:
                        f.write(u + "\n")
                arcpy.AddMessage(f"Zapisano listę nieudanych adresów: {retry_path}")

            arcpy.AddMessage(f"Pobrano {ok_count}/{total} arkuszy w {time.time() - run_start:.0f} s.")

            layers_to_add = []
            if (create_lasd or mosaic_per_year) and all_point_clouds:
                if failed or pending:
                    arcpy.AddWarning("Pominięto tworzenie LAS Dataset z powodu brakujących arkuszy.")
                else:
                    if mosaic_per_year and point_clouds_by_year:
                        base_lasd = os.path.splitext(lasd_name)[0]
                        created_lasds = []
                        for yr in sorted(point_clouds_by_year.keys(), key=lambda y: self._year_key(y)):
                            if self.downloader.is_cancelled():
                                arcpy.AddWarning("Przerwano tworzenie LAS Dataset przez użytkownika.")
                                break
                            yr_files = sorted(set(f for f in point_clouds_by_year[yr] if os.path.exists(f)))
                            if not yr_files:
                                continue
                            grouped = self._group_files_by_wkid(yr_files, wkid_by_file, self.HORIZONTAL_WKID)
                            multi_crs = len(grouped) > 1
                            for wkid, grp_files in grouped.items():
                                las_sr = self._build_las_sr(uklad, sr_2180, horizontal_wkid=wkid)
                                yr_lasd_name = f"{base_lasd}_{yr}_EPSG{wkid}.lasd" if multi_crs else f"{base_lasd}_{yr}.lasd"
                                lasd_path = os.path.join(out_folder, yr_lasd_name) if overwrite else self._unique_file_path(out_folder, yr_lasd_name)

                                arcpy.AddMessage(f"Tworzenie LAS Dataset dla roku {yr} ({len(grp_files)} plików, EPSG:{wkid}): {os.path.basename(lasd_path)}...")
                                orig_overwrite = arcpy.env.overwriteOutput
                                arcpy.env.overwriteOutput = True
                                try:
                                    arcpy.management.CreateLasDataset(input=grp_files, out_las_dataset=lasd_path, spatial_reference=las_sr)
                                    created_lasds.append(lasd_path)
                                    arcpy.AddMessage(f"Pomyślnie utworzono LAS Dataset dla roku {yr}: {os.path.basename(lasd_path)}")
                                except Exception as e:
                                    arcpy.AddWarning(f"Nie udało się utworzyć LAS Dataset dla roku {yr} ({e}).")
                                finally:
                                    arcpy.env.overwriteOutput = orig_overwrite
                        layers_to_add = created_lasds
                    else:
                        existing_clouds = [f for f in all_point_clouds if os.path.exists(f)]
                        grouped = self._group_files_by_wkid(existing_clouds, wkid_by_file, self.HORIZONTAL_WKID)
                        multi_crs = len(grouped) > 1
                        base_lasd = os.path.splitext(lasd_name)[0]
                        created_lasds = []
                        for wkid, grp_files in grouped.items():
                            las_sr = self._build_las_sr(uklad, sr_2180, horizontal_wkid=wkid)
                            target_name = f"{base_lasd}_EPSG{wkid}.lasd" if multi_crs else lasd_name
                            lasd_path = os.path.join(out_folder, target_name) if overwrite else self._unique_file_path(out_folder, target_name)
                            arcpy.AddMessage(f"Tworzenie LAS Dataset ({len(grp_files)} plików, EPSG:{wkid}): {os.path.basename(lasd_path)}...")
                            orig_overwrite = arcpy.env.overwriteOutput
                            arcpy.env.overwriteOutput = True
                            try:
                                arcpy.management.CreateLasDataset(input=grp_files, out_las_dataset=lasd_path, spatial_reference=las_sr)
                                created_lasds.append(lasd_path)
                                arcpy.AddMessage(f"Pomyślnie utworzono LAS Dataset: {os.path.basename(lasd_path)}")
                            except Exception as e:
                                arcpy.AddWarning(f"Nie udało się utworzyć LAS Dataset ({e}).")
                            finally:
                                arcpy.env.overwriteOutput = orig_overwrite
                        layers_to_add = created_lasds

            if len(p) > 10:
                p[10].values = layers_to_add

            if (create_lasd or mosaic_per_year) and layers_to_add:
                try:
                    active_map = arcpy.mp.ArcGISProject("CURRENT").activeMap
                    if active_map:
                        added_count = 0
                        for l in layers_to_add:
                            try:
                                active_map.addDataFromPath(l)
                                added_count += 1
                            except Exception as e_add:
                                arcpy.AddWarning(f"  Nie udało się dodać warstwy {os.path.basename(l)}: {e_add}")
                        if added_count > 0:
                            arcpy.AddMessage(f"Dodano {added_count} struktur LAS Dataset do aktywnej mapy.")
                except Exception as e:
                    arcpy.AddWarning(f"Błąd dodawania do mapy: {e}")
        finally:
            try:
                arcpy.ResetProgressor()
            except Exception:
                pass