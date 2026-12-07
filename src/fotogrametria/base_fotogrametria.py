# -*- coding: utf-8 -*-
import contextlib
import json
import os
import re
import urllib.parse

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.utils import FileDownloader, HttpClient, WFSClient, extract_date, union_geometries


class BaseFotogrametriaTool(object):
    """Wspólna klasa bazowa dla narzędzi pobierania danych fotogrametrycznych i wysokościowych GUGiK."""

    LARGE_TILE_COUNT_WARN = 50
    LARGE_SIZE_WARN_BYTES = 5 * 1024 ** 3
    ESTIMATE_AFTER_FILES = 3
    NON_POLYGON_BUFFER_M = 5.0
    COVERAGE_TOL_FRACTION = 0.005
    _EXTRACTED_INDEX_FILE = ".gugik_extracted_index.json"

    def __init__(self):
        self.wfs_client = WFSClient()
        self.downloader = FileDownloader()

    def updateMessages(self, p):
        return

    @staticmethod
    @contextlib.contextmanager
    def _managed_auto_cancelling():
        """Wyłącza autoCancelling ArcPy na czas wykonania narzędzia, aby umożliwić sprzątanie po anulowaniu."""
        orig = None
        changed = False
        if arcpy is not None:
            try:
                orig = arcpy.env.autoCancelling
                arcpy.env.autoCancelling = False
                changed = True
            except Exception:
                changed = False
        try:
            yield
        finally:
            if changed and arcpy is not None:
                try:
                    arcpy.env.autoCancelling = orig
                except Exception:
                    pass

    @staticmethod
    def _filter_editions_by_years(editions, tylko_aktualna, wybrane_lata):
        """Zachowuje wybrane roczniki oraz warstwy zbiorcze bez rocznika w nazwie (yr is None)."""
        if not tylko_aktualna and wybrane_lata:
            return [(y, tn) for y, tn in editions if y is None or str(y) in wybrane_lata]
        return editions

    @staticmethod
    def _parse_resolution_value(attrs):
        for key in ("piksel", "char_przestrz"):
            val = attrs.get(key)
            if val:
                m = re.search(r"(\d+(?:[\.,]\d+)?)", str(val))
                if m:
                    try:
                        return float(m.group(1).replace(",", "."))
                    except ValueError:
                        pass
        return None

    def _tile_priority_key(self, attrs):
        """Klucz sortowania malejącego w obrębie edycji: data aktualności, układ 2180, najwyższa rozdzielczość."""
        res = self._parse_resolution_value(attrs)
        return (
            str(attrs.get("aktualnosc") or ""),
            1 if self._parse_wkid(attrs.get("uklad_xy")) == 2180 else 0,
            -(res if res is not None else 9999.0),
        )

    @classmethod
    def _load_extracted_index(cls, out_folder):
        path = os.path.join(out_folder, cls._EXTRACTED_INDEX_FILE)
        if not os.path.exists(path):
            return {}
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @classmethod
    def _save_extracted_index(cls, out_folder, index):
        path = os.path.join(out_folder, cls._EXTRACTED_INDEX_FILE)
        try:
            os.makedirs(out_folder, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(index, fh, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _resolve_cached_zip_files(self, out_folder, url, prefix, target_exts, check_type, index):
        """Zwraca listę istniejących na dysku rozpakowanych plików dla archiwum ZIP (gdy overwrite=False)."""
        url_path = urllib.parse.urlparse(str(url)).path
        if not url_path.lower().endswith(".zip"):
            return None

        key = f"{prefix}|{url}"
        candidates = []
        recorded = index.get(key)
        if isinstance(recorded, list) and recorded:
            candidates = [os.path.join(out_folder, os.path.basename(n)) for n in recorded if n]
            if all(os.path.exists(p) and self.downloader.looks_valid(p, check_type) for p in candidates):
                total_sz = sum(os.path.getsize(p) for p in candidates)
                self.downloader.stat_skipped += 1
                self.downloader.stat_skipped_bytes += total_sz
                if arcpy is not None:
                    arcpy.AddMessage(
                        f"  Pominięto pobieranie (rozpakowane pliki już istnieją): {', '.join(os.path.basename(p) for p in candidates)}"
                    )
                return candidates

        stem = os.path.splitext(os.path.basename(url_path))[0]
        if stem:
            base_stem = f"{prefix}_{stem}" if prefix else stem
            for ext in target_exts:
                cand = os.path.join(out_folder, f"{base_stem}{ext}")
                if os.path.exists(cand) and self.downloader.looks_valid(cand, check_type):
                    total_sz = os.path.getsize(cand)
                    self.downloader.stat_skipped += 1
                    self.downloader.stat_skipped_bytes += total_sz
                    if arcpy is not None:
                        arcpy.AddMessage(
                            f"  Pominięto pobieranie (rozpakowany plik już istnieje): {os.path.basename(cand)}"
                        )
                    return [cand]
        return None

    @classmethod
    def _record_extracted_zip_files(cls, out_folder, url, prefix, files, index):
        if not files:
            return
        url_path = urllib.parse.urlparse(str(url)).path
        if not url_path.lower().endswith(".zip"):
            return
        key = f"{prefix}|{url}"
        index[key] = [os.path.basename(p) for p in files]
        cls._save_extracted_index(out_folder, index)

    def _extract_date(self, attrs):
        akt = extract_date(attrs)
        return akt if akt else self._extract_year(attrs)

    def _extract_year(self, attrs):
        if not attrs:
            return ""
        priority_keys = (
            "akt_rok", "rok", "rok_nalotu", "rok_zdjecia",
            "data_zdjecia", "rok_wydania", "aktualnosc", "akt_data", "rok_skorowidza",
        )
        for k in priority_keys:
            val = attrs.get(k)
            if val:
                match = re.search(r"(19|20)\d{2}", str(val))
                if match:
                    return match.group(0)
        return attrs.get("rok_skorowidza", "")

    def _coverage_thresholds(self, aoi_area):
        """Skaluje progi powierzchniowe dla małych AOI (< 1 m²), zachowując dotychczasowe dla dużych obszarów."""
        if aoi_area <= 0:
            return 1.0, 1.0
        tile_min_area = min(1.0, max(1e-6, 0.01 * aoi_area))
        stop_rem_area = min(max(1.0, self.COVERAGE_TOL_FRACTION * aoi_area), max(1e-6, 0.05 * aoi_area))
        return tile_min_area, stop_rem_area

    def _prepare_aoi(self, in_features, sr_2180):
        """Scala geometrie wejściowe do EPSG:2180 i zwraca (aoi_geom, bbox)."""
        user_geometries = []
        with arcpy.da.SearchCursor(in_features, ["SHAPE@"]) as cur:
            for row in cur:
                g = row[0]
                if g:
                    sr_g = getattr(g, "spatialReference", None)
                    if sr_g and getattr(sr_g, "name", "Unknown") != "Unknown" and getattr(sr_g, "factoryCode", 0) != 2180:
                        try:
                            g = g.projectAs(sr_2180)
                        except Exception as proj_err:
                            raise ValueError(
                                f"Nie można przeliczyć układu współrzędnych geometrii wejściowej do EPSG:2180: {proj_err}"
                            )
                    user_geometries.append(g)

        if not user_geometries:
            raise ValueError("Wskazana warstwa nie zawiera prawidłowej geometrii.")

        combined_geom = union_geometries(user_geometries)
        gtype = combined_geom.type.lower()
        if gtype in ("polygon", "multipolygon"):
            aoi_geom = combined_geom
        else:
            aoi_geom = combined_geom.buffer(self.NON_POLYGON_BUFFER_M)
        ext = aoi_geom.extent
        return aoi_geom, (ext.XMin, ext.YMin, ext.XMax, ext.YMax)

    @staticmethod
    def _year_key(yr):
        match = re.search(r"(19|20)\d{2}", str(yr)) if yr is not None else None
        return int(match.group(0)) if match else 0

    @staticmethod
    def _tile_url(attrs):
        url_key = next((k for k in attrs if "url_do_pobrania" in k), None)
        return attrs.get(url_key) if url_key and attrs.get(url_key) else None

    @staticmethod
    def _area(geom):
        try:
            return float(geom.area) if geom is not None else 0.0
        except Exception:
            return 0.0

    @staticmethod
    def _union_all(geoms):
        return union_geometries(list(geoms))

    def _get_tile_geometry(self, attrs, sr_2180):
        if arcpy is None:
            return None
        try:
            x_min = float(attrs.get("minx") or attrs.get("x_min") or attrs.get("xmin"))
            y_min = float(attrs.get("miny") or attrs.get("y_min") or attrs.get("ymin"))
            x_max = float(attrs.get("maxx") or attrs.get("x_max") or attrs.get("xmax"))
            y_max = float(attrs.get("maxy") or attrs.get("y_max") or attrs.get("ymax"))
            ext = arcpy.Extent(x_min, y_min, x_max, y_max)
            ext.spatialReference = sr_2180
            return ext.polygon
        except Exception:
            pass

        num_re = r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?"
        for k, v in attrs.items():
            kl = k.lower()
            if "poslist" in kl or "coordinates" in kl:
                try:
                    nums = [float(x) for x in re.findall(num_re, str(v))]
                    if len(nums) >= 8:
                        if "coordinates" in kl and "poslist" not in kl:
                            xs, ys = nums[0::2], nums[1::2]
                        else:
                            ys, xs = nums[0::2], nums[1::2]
                        ext = arcpy.Extent(min(xs), min(ys), max(xs), max(ys))
                        ext.spatialReference = sr_2180
                        return ext.polygon
                except Exception:
                    pass
        return None

    def _get_tile_polygon_exact(self, attrs, sr_2180):
        """Buduje dokładny poligon arkusza z posList/coordinates (z domykaniem pierścienia), z fallbackiem do BBOX."""
        if arcpy is None or not attrs:
            return None
        num_re = r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?"
        for k, v in attrs.items():
            kl = k.lower()
            if "poslist" in kl or "coordinates" in kl:
                try:
                    nums = [float(x) for x in re.findall(num_re, str(v))]
                    if len(nums) >= 6:
                        if "coordinates" in kl and "poslist" not in kl:
                            xs, ys = nums[0::2], nums[1::2]
                        else:
                            ys, xs = nums[0::2], nums[1::2]
                        if len(xs) >= 3:
                            if xs[0] != xs[-1] or ys[0] != ys[-1]:
                                xs.append(xs[0])
                                ys.append(ys[0])
                            if len(xs) >= 4:
                                ring = ", ".join(f"{x} {y}" for x, y in zip(xs, ys))
                                geom = arcpy.FromWKT(f"POLYGON (({ring}))", sr_2180)
                                if geom and float(getattr(geom, "area", 0.0) or 0.0) > 0:
                                    return geom
                except Exception:
                    pass
        return self._get_tile_geometry(attrs, sr_2180)

    @staticmethod
    def _parse_wkid(text):
        """
        Zamienia opis układu ze skorowidza (np. 'PL-1992', 'PL-2000:S5', 'PL-2000 (18)') na kod EPSG.
        PL-1992 -> 2180; PL-2000 strefy 5-8 -> 2176-2179. Zwraca None, gdy nie rozpoznano.
        """
        if not text:
            return None
        t = str(text).strip().upper().replace(" ", "")
        m_epsg = re.search(r"EPSG[:_]?(\d{4,5})", t)
        if m_epsg:
            return int(m_epsg.group(1))
        m_code = re.search(r"(?<!\d)(217[6-9]|2180)(?!\d)", t)
        if m_code:
            return int(m_code.group(1))
        if "1992" in t:
            return 2180
        if "2000" in t:
            tail = t.split("2000", 1)[1]
            m_mer = re.search(r"(?<!\d)(15|18|21|24)(?!\d)", tail)
            if m_mer:
                return {15: 2176, 18: 2177, 21: 2178, 24: 2179}[int(m_mer.group(1))]
            m = re.search(r"(?:S|STREFA|ZONE)?[:_\-(]?(?<!\d)([5-8])\b", tail)
            if m:
                return 2176 + int(m.group(1)) - 5
            return None
        return None

    @staticmethod
    def _unique_file_path(folder, filename):
        stem, ext = os.path.splitext(filename)
        path = os.path.join(folder, filename)
        n = 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(folder, f"{stem}_{n}{ext}")
        return path
