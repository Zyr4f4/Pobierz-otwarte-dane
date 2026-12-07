# -*- coding: utf-8 -*-
try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

import os
import time
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from src.utils import HttpClient, ToolCancelled, add_fields_bulk, load_teryt_db, check_for_updates
from src.core.gdb import add_layer_to_map
from src.core.teryt_ui import BaseAreaTERYTMixin, extract_teryt_code as _clean_code


class PobierzJakoscPowietrzaImpl(BaseAreaTERYTMixin):
    """
    Pobiera dane o stacjach pomiarowych jakości powietrza z oficjalnego API
    Głównego Inspektoratu Ochrony Środowiska (GIOŚ) – tożsamego z modułem IoT Geoportalu.

    Pobiera:
    - Lokalizację i metadane stacji (miejscowość, adres, gmina, powiat, województwo),
    - Bieżący Polski Indeks Jakości Powietrza (ogólny oraz dla poszczególnych substancji: PM10, PM2.5, NO2, SO2, O3),
    - Rzeczywiste stężenia zanieczyszczeń w [µg/m³] z najświeższych odczytów ze stanowisk pomiarowych.

    Obsługuje pobieranie dla:
    - Kaskadowego wyboru ze słownika TERYT (Województwo -> Powiat) z granicą z ULDK / PRG,
    - Całego kraju,
    - Wskazanego obszaru na mapie (ołówek / warstwa poligonowa).
    """

    GIOS_BASE_URL = "https://api.gios.gov.pl/pjp-api/v1/rest"
    DEFAULT_FC_NAME = "Stacje_jakości_powietrza_GIOŚ"
    DISPLAY_LAYER_NAME = "Stacje jakości powietrza (GIOŚ)"

    METHOD_TERYT = "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)"
    METHOD_ALL = "Cały kraj"
    METHOD_GEOM = "Wskaż obszar na mapie lub wybierz warstwę"

    FIELDS_CONFIG = [
        ("ID_STACJI", "LONG", "Identyfikator stacji GIOŚ", None),
        ("KOD_STACJI", "TEXT", "Kod stacji", 50),
        ("NAZWA_STACJI", "TEXT", "Nazwa stacji", 250),
        ("MIEJSCOWOSC", "TEXT", "Miejscowość", 100),
        ("ADRES", "TEXT", "Adres stacji", 250),
        ("GMINA", "TEXT", "Gmina", 100),
        ("POWIAT", "TEXT", "Powiat", 100),
        ("WOJEWODZTWO", "TEXT", "Województwo", 100),
        ("INDEKS_OGOLNY", "TEXT", "Polski Indeks Jakości Powietrza", 50),
        ("INDEKS_WARTOSC", "SHORT", "Wartość liczbowa indeksu (0-5)", None),
        ("CZYNNIK_KRYTYCZNY", "TEXT", "Zanieczyszczenie krytyczne", 50),
        ("DATA_INDEKSU", "TEXT", "Data obliczenia indeksu", 30),
        ("INDEKS_PM10", "TEXT", "Indeks dla PM10", 50),
        ("INDEKS_PM25", "TEXT", "Indeks dla PM2.5", 50),
        ("INDEKS_NO2", "TEXT", "Indeks dla NO2", 50),
        ("INDEKS_SO2", "TEXT", "Indeks dla SO2", 50),
        ("INDEKS_O3", "TEXT", "Indeks dla O3", 50),
        ("STEZENIE_PM10", "DOUBLE", "Stężenie PM10 [µg/m³]", None),
        ("STEZENIE_PM25", "DOUBLE", "Stężenie PM2.5 [µg/m³]", None),
        ("STEZENIE_NO2", "DOUBLE", "Stężenie NO2 [µg/m³]", None),
        ("STEZENIE_SO2", "DOUBLE", "Stężenie SO2 [µg/m³]", None),
        ("STEZENIE_O3", "DOUBLE", "Stężenie O3 [µg/m³]", None),
        ("STEZENIE_CO", "DOUBLE", "Stężenie CO [µg/m³]", None),
        ("DATA_POMIARU_STEZEN", "TEXT", "Czas ostatniego pomiaru stężeń", 30),
        ("STATUS_STACJI", "TEXT", "Status stacji", 30),
        ("DATA_POBRANIA", "TEXT", "Data pobrania danych", 30),
    ]

    # ------------------------------------------------------------------
    # Parametry narzędzia
    # ------------------------------------------------------------------
    def getParameterInfo(self):
        if arcpy is None:
            return []

        # 0. Metoda określenia obszaru
        param_method = arcpy.Parameter(
            displayName="Zasięg danych / Metoda określenia obszaru",
            name="area_method",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_method.filter.list = [
            self.METHOD_TERYT,
            self.METHOD_ALL,
            self.METHOD_GEOM
        ]
        param_method.value = self.METHOD_TERYT

        # 1. Obszar (ołówek lub warstwa poligonowa)
        param_geom = arcpy.Parameter(
            displayName="Wskaż obszar (ołówek) lub wybierz warstwę",
            name="input_features",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Optional",
            direction="Input"
        )
        try:
            param_geom.filter.list = ["Polygon"]
        except Exception:
            pass
        param_geom.enabled = False

        # Inicjalizacja listy województw ze słownika TERYT
        db = load_teryt_db()
        woj_list = []
        if db and isinstance(db, dict) and "wojewodztwa" in db:
            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])

        # 2. Województwo (TERYT)
        param_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_woj.filter.list = woj_list if woj_list else ["(Ładowanie słownika...)"]
        param_woj.enabled = True

        # 3. Powiat (TERYT)
        param_pow = arcpy.Parameter(
            displayName="Powiat (opcjonalnie - puste oznacza całe województwo)",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_pow.filter.list = []
        param_pow.enabled = True

        # 4. Pobierz szczegółowe stężenia substancji [µg/m³]
        param_stezenia = arcpy.Parameter(
            displayName="Pobierz bieżące stężenia substancji (PM10, PM2.5, NO2, SO2, O3, CO) [µg/m³]",
            name="fetch_measurements",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_stezenia.value = True

        # 5. Tylko stacje z aktualnym indeksem
        param_only_active = arcpy.Parameter(
            displayName="Pobierz tylko stacje posiadające aktualny indeks jakości",
            name="only_with_index",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_only_active.value = False

        # 6. Geobaza docelowa
        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa (domyślnie: geobaza projektu)",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input"
        )
        param_out_ws.filter.list = ["Local Database"]
        default_gdb = self._default_gdb()
        if default_gdb:
            param_out_ws.value = default_gdb

        # 7. Nadpisz istniejące warstwy
        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejące warstwy w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = True

        # 8. Wynikowa warstwa (wyjście)
        param_out_layer = arcpy.Parameter(
            displayName="Pobrana warstwa stacji jakości powietrza",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output"
        )

        return [
            param_method,       # 0
            param_geom,         # 1
            param_woj,          # 2
            param_pow,          # 3
            param_stezenia,     # 4
            param_only_active,  # 5
            param_out_ws,       # 6
            param_overwrite,    # 7
            param_out_layer     # 8
        ]

    def updateParameters(self, parameters):
        if arcpy is None or not parameters:
            return

        method = parameters[0].valueAsText or self.METHOD_TERYT

        if method == self.METHOD_ALL:
            parameters[1].enabled = False
            parameters[2].enabled = False
            parameters[3].enabled = False
        elif method == self.METHOD_GEOM:
            parameters[1].enabled = True
            parameters[2].enabled = False
            parameters[3].enabled = False
        else:  # Kaskadowy wybór z listy TERYT (Województwo -> Powiat)
            parameters[1].enabled = False
            parameters[2].enabled = True
            parameters[3].enabled = True

            db = load_teryt_db()
            if db:
                woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])
                if parameters[2].filter.list != woj_list:
                    parameters[2].filter.list = woj_list

                woj_id = _clean_code(parameters[2].valueAsText)

                pow_list = []
                if woj_id and woj_id in db.get("powiaty", {}):
                    pow_list = sorted([f"{v} ({k})" for k, v in db["powiaty"][woj_id].items()])

                if parameters[3].filter.list != pow_list:
                    parameters[3].filter.list = pow_list
                    if parameters[3].valueAsText and parameters[3].valueAsText not in pow_list:
                        parameters[3].value = None

        if len(parameters) > 6 and not parameters[6].valueAsText:
            default_gdb = self._default_gdb()
            if default_gdb:
                parameters[6].value = default_gdb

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

    # ------------------------------------------------------------------
    # Komunikacja z API GIOŚ
    # ------------------------------------------------------------------
    @classmethod
    def _fetch_all_stations(cls):
        """Pobiera pełną listę wszystkich stacji pomiarowych GIOŚ w Polsce (ze stronicowaniem)."""
        headers = {
            "Accept": "application/json, text/plain, */*"
        }
        all_stations = []
        page = 0
        total_pages = 1
        while page < total_pages:
            if HttpClient.is_cancelled():
                raise ToolCancelled("Przerwano przez użytkownika.")
            url = f"{cls.GIOS_BASE_URL}/station/findAll?page={page}&size=500"
            raw = HttpClient.fetch_bytes(url, headers=headers, timeout=20, retries=2, delay=1.5).decode("utf-8")
            data = json.loads(raw)
            batch = data.get("Lista stacji pomiarowych") or []
            if not batch:
                break
            all_stations.extend(batch)
            tp = data.get("totalPages")
            if tp is not None:
                try:
                    total_pages = int(tp)
                except (ValueError, TypeError):
                    pass
            elif len(batch) < 500:
                break
            else:
                total_pages = page + 2
            page += 1
        return all_stations

    @classmethod
    def _fetch_aqindex(cls, station_id):
        """Pobiera bieżący Polski Indeks Jakości Powietrza dla danej stacji."""
        url = f"{cls.GIOS_BASE_URL}/aqindex/getIndex/{station_id}"
        headers = {
            "Accept": "application/json, text/plain, */*"
        }
        try:
            raw = HttpClient.fetch_bytes(url, headers=headers, timeout=10, retries=2, delay=1.0).decode("utf-8")
            data = json.loads(raw)
            return station_id, data.get("AqIndex", {})
        except ToolCancelled:
            raise
        except Exception:
            return station_id, {}

    @classmethod
    def _fetch_measurements_for_station(cls, station_id):
        """Pobiera najświeższe odczyty stężeń [µg/m³] z wybranych czujników danej stacji."""
        headers = {
            "Accept": "application/json, text/plain, */*"
        }
        res = {
            "PM10": None, "PM25": None, "NO2": None,
            "SO2": None, "O3": None, "CO": None,
            "data_pomiaru": ""
        }
        tracked = {"PM10", "PM25", "NO2", "SO2", "O3", "CO"}

        try:
            url_sensors = f"{cls.GIOS_BASE_URL}/station/sensors/{station_id}"
            s_data = json.loads(HttpClient.fetch_bytes(url_sensors, headers=headers, timeout=8, retries=2, delay=1.0).decode("utf-8"))

            sensors = s_data.get("Lista stanowisk pomiarowych dla podanej stacji", [])
            for s in sensors:
                if HttpClient.is_cancelled():
                    raise ToolCancelled("Przerwano przez użytkownika.")
                sid = s.get("Identyfikator stanowiska")
                code = s.get("Wskaźnik - kod") or s.get("Wskanik - kod") or ""
                code_clean = code.upper().replace(".", "").strip()
                if not sid or code_clean not in tracked:
                    continue

                url_data = f"{cls.GIOS_BASE_URL}/data/getData/{sid}"
                try:
                    d = json.loads(HttpClient.fetch_bytes(url_data, headers=headers, timeout=6, retries=1, delay=1.0).decode("utf-8"))

                    vals = d.get("Lista danych pomiarowych", [])
                    for item in vals:
                        val = item.get("Wartość")
                        if val is None:
                            val = item.get("Warto")
                        dt_str = item.get("Data")
                        if val is not None:
                            try:
                                v_float = float(val)
                                res[code_clean] = v_float
                                if dt_str and (not res["data_pomiaru"] or dt_str > res["data_pomiaru"]):
                                    res["data_pomiaru"] = dt_str
                            except (ValueError, TypeError):
                                pass
                            break
                except ToolCancelled:
                    raise
                except Exception:
                    pass
        except ToolCancelled:
            raise
        except Exception:
            pass

        return station_id, res

    # ------------------------------------------------------------------
    # Wykonanie narzędzia
    # ------------------------------------------------------------------
    def execute(self, parameters, messages):
        check_for_updates(messages)

        method = parameters[0].valueAsText or self.METHOD_TERYT
        in_features = parameters[1].value
        woj_text = parameters[2].valueAsText
        pow_text = parameters[3].valueAsText
        fetch_measurements = bool(parameters[4].value)
        only_with_index = bool(parameters[5].value)
        out_ws = parameters[6].valueAsText or self._default_gdb()

        if not out_ws or not arcpy.Exists(out_ws):
            arcpy.AddError("Nie wskazano istniejącej geobazy/folderu docelowego, a projekt nie posiada domyślnej geobazy.")
            return

        overwrite = bool(parameters[7].value)
        sr_4326 = arcpy.SpatialReference(4326)
        sr_2180 = arcpy.SpatialReference(2180)

        try:
            # 1. Geometria obszaru analizy
            woj_id = _clean_code(woj_text)
            pow_id = _clean_code(pow_text)
            errors = []

            arcpy.SetProgressor("default", "Określanie geometrii obszaru...")
            input_geom = self._resolve_target_geometry(method, in_features, woj_id, pow_id, sr_2180, errors)
            if errors:
                for err in errors:
                    arcpy.AddError(err)
                return

            area_desc = "Cały kraj"
            if method == self.METHOD_TERYT:
                area_desc = pow_text if pow_id else woj_text
            elif method == self.METHOD_GEOM:
                area_desc = "Wskazany obszar na mapie"
            arcpy.AddMessage(f"Obszar analizy: {area_desc}")

            # 2. Pobranie bazy stacji z API GIOŚ
            arcpy.SetProgressor("default", "Pobieranie rejestru stacji pomiarowych z API GIOŚ...")
            arcpy.AddMessage("Pobieranie rejestru stacji jakości powietrza z oficjalnego API GIOŚ...")
            try:
                stations = self._fetch_all_stations()
            except ToolCancelled:
                arcpy.AddWarning("Przerwano przez użytkownika.")
                return
            except Exception as e:
                arcpy.AddError(f"Błąd podczas pobierania stacji z API GIOŚ: {e}")
                return

            arcpy.AddMessage(f"Pobrano rejestr GIOŚ: {len(stations)} stacji pomiarowych w Polsce.")

            # 3. Szybka dwustopniowa filtracja przestrzenna (BBOX w WGS84 + contains w EPSG:2180)
            candidate_stations = []

            if input_geom is not None:
                geom_4326 = input_geom.projectAs(sr_4326)
                ext_4326 = geom_4326.extent
                min_lon, min_lat = ext_4326.XMin, ext_4326.YMin
                max_lon, max_lat = ext_4326.XMax, ext_4326.YMax

                t_filter_start = time.time()
                bbox_candidates = []
                for st in stations:
                    if st.get("Identyfikator stacji") is None:
                        continue
                    lat = st.get("WGS84 φ N") or st.get("WGS84 \u03c6 N") or st.get("lat")
                    lon = st.get("WGS84 λ E") or st.get("WGS84 \u03bb E") or st.get("lon")
                    if lat is None or lon is None:
                        continue
                    try:
                        lat_f = float(lat)
                        lon_f = float(lon)
                    except (TypeError, ValueError):
                        continue

                    if min_lon <= lon_f <= max_lon and min_lat <= lat_f <= max_lat:
                        bbox_candidates.append((st, lat_f, lon_f))

                for st, lat_f, lon_f in bbox_candidates:
                    pt_geom_2180 = arcpy.PointGeometry(arcpy.Point(lon_f, lat_f), sr_4326).projectAs(sr_2180)
                    if input_geom.contains(pt_geom_2180) or input_geom.touches(pt_geom_2180):
                        candidate_stations.append((st, pt_geom_2180))

                t_filter_end = time.time()
                arcpy.AddMessage(f"Filtracja przestrzenna zakończona w {t_filter_end - t_filter_start:.3f} s.")
            else:
                for st in stations:
                    if st.get("Identyfikator stacji") is None:
                        continue
                    lat = st.get("WGS84 φ N") or st.get("WGS84 \u03c6 N") or st.get("lat")
                    lon = st.get("WGS84 λ E") or st.get("WGS84 \u03bb E") or st.get("lon")
                    if lat is None or lon is None:
                        continue
                    try:
                        lat_f = float(lat)
                        lon_f = float(lon)
                    except (TypeError, ValueError):
                        continue
                    pt_geom_2180 = arcpy.PointGeometry(arcpy.Point(lon_f, lat_f), sr_4326).projectAs(sr_2180)
                    candidate_stations.append((st, pt_geom_2180))

            total_candidates = len(candidate_stations)
            if total_candidates == 0:
                arcpy.AddWarning(f"Brak stacji jakości powietrza spełniających kryteria dla obszaru: {area_desc}.")
                return

            arcpy.AddMessage(f"Wyselekcjonowano do pobrania: {total_candidates} stacji.")

            # 4. Pobieranie Polskiego Indeksu Jakości Powietrza (wielowątkowo)
            arcpy.SetProgressor("step", "Pobieranie indeksu jakości powietrza...", 0, total_candidates, 1)
            arcpy.AddMessage("Pobieranie bieżących indeksów jakości powietrza...")
            aqi_map = {}
            st_ids = [item[0]["Identyfikator stacji"] for item in candidate_stations]
            max_workers = min(8, max(2, len(st_ids)))

            done_aqi = 0
            try:
                with HttpClient.worker_scope(messages):
                    executor = ThreadPoolExecutor(max_workers=max_workers)
                    try:
                        futs = {executor.submit(self._fetch_aqindex, sid): sid for sid in st_ids}
                        for fut in HttpClient.iter_completed_cancellable(futs):
                            sid, aqi = fut.result()
                            if aqi:
                                aqi_map[sid] = aqi
                            done_aqi += 1
                            if done_aqi % 10 == 0 or done_aqi == total_candidates:
                                arcpy.SetProgressorPosition(done_aqi)
                    except ToolCancelled:
                        HttpClient.request_cancel()
                        executor.shutdown(wait=False, cancel_futures=True)
                        raise
                    finally:
                        executor.shutdown(wait=True)
            except ToolCancelled:
                arcpy.AddWarning("Przerwano przez użytkownika.")
                return

            # 5. Opcjonalne odfiltrowanie stacji bez aktywnego indeksu PRZED pobieraniem stężeń
            if only_with_index:
                candidate_stations = [
                    item for item in candidate_stations
                    if aqi_map.get(item[0]["Identyfikator stacji"], {}).get("Nazwa kategorii indeksu")
                ]
                arcpy.AddMessage(f"Stacje z aktywnym wyliczonym indeksem: {len(candidate_stations)}.")
                if not candidate_stations:
                    arcpy.AddWarning("Żadna z wyselekcjonowanych stacji nie posiada aktualnie wyliczonego indeksu jakości.")
                    return

            # 6. Opcjonalne pobieranie szczegółowych stężeń substancji [µg/m³]
            meas_map = {}
            if fetch_measurements:
                meas_st_ids = [item[0]["Identyfikator stacji"] for item in candidate_stations]
                total_meas = len(meas_st_ids)
                arcpy.SetProgressor("step", "Pobieranie stężeń substancji z czujników...", 0, total_meas, 1)
                arcpy.AddMessage("Pobieranie rzeczywistych stężeń substancji (PM10, PM2.5, NO2, SO2, O3, CO)...")
                done_meas = 0
                try:
                    with HttpClient.worker_scope(messages):
                        executor = ThreadPoolExecutor(max_workers=min(8, max(2, total_meas)))
                        try:
                            futs = {executor.submit(self._fetch_measurements_for_station, sid): sid for sid in meas_st_ids}
                            for fut in HttpClient.iter_completed_cancellable(futs):
                                sid, m_data = fut.result()
                                if m_data:
                                    meas_map[sid] = m_data
                                done_meas += 1
                                if done_meas % 10 == 0 or done_meas == total_meas:
                                    arcpy.SetProgressorPosition(done_meas)
                                    arcpy.SetProgressorLabel(f"Pobrano stężenia: {done_meas} z {total_meas} stacji...")
                        except ToolCancelled:
                            HttpClient.request_cancel()
                            executor.shutdown(wait=False, cancel_futures=True)
                            raise
                        finally:
                            executor.shutdown(wait=True)
                except ToolCancelled:
                    arcpy.AddWarning("Przerwano przez użytkownika.")
                    return

            # 7. Zapis do Geobazy (nazwa klasy obiektów z polskimi znakami)
            safe_fc_name = arcpy.ValidateTableName(self.DEFAULT_FC_NAME, out_ws)
            out_fc = os.path.join(out_ws, safe_fc_name)
            recreate_fc = True
            if arcpy.Exists(out_fc):
                if overwrite:
                    existing_fields = {f.name.upper() for f in arcpy.ListFields(out_fc)}
                    req_fields = {f[0].upper() for f in self.FIELDS_CONFIG}
                    if req_fields.issubset(existing_fields):
                        try:
                            arcpy.management.TruncateTable(out_fc)
                            recreate_fc = False
                            arcpy.AddMessage(f"Wyczyszczono istniejącą warstwę: {safe_fc_name}...")
                        except Exception:
                            recreate_fc = True
                    if recreate_fc:
                        arcpy.AddMessage(f"Usuwanie istniejącej warstwy: {safe_fc_name}...")
                        arcpy.management.Delete(out_fc)
                else:
                    out_fc = arcpy.CreateUniqueName(safe_fc_name, out_ws)

            current_fc_name = os.path.basename(out_fc)
            if recreate_fc:
                arcpy.AddMessage(f"Tworzenie klasy obiektów: {current_fc_name} ({len(candidate_stations)} stacji)...")
                arcpy.management.CreateFeatureclass(out_ws, current_fc_name, "POINT", spatial_reference=sr_2180)
                add_fields_bulk(out_fc, self.FIELDS_CONFIG)

            insert_field_names = ["SHAPE@"] + [f[0] for f in self.FIELDS_CONFIG]
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            saved_count = 0

            with arcpy.da.InsertCursor(out_fc, insert_field_names) as cursor:
                for st, pt_geom in candidate_stations:
                    sid = st.get("Identyfikator stacji")
                    kod = st.get("Kod stacji") or f"ST-{sid}"
                    nazwa = st.get("Nazwa stacji") or ""
                    miasto = st.get("Nazwa miasta") or ""
                    ulica = st.get("Ulica") or ""
                    gmina = st.get("Gmina") or ""
                    powiat = st.get("Powiat") or ""
                    woj = st.get("Województwo") or st.get("Wojewodztwo") or ""

                    aq = aqi_map.get(sid, {})
                    idx_nazwa = aq.get("Nazwa kategorii indeksu") or "Brak indeksu"
                    idx_wart = aq.get("Wartość indeksu")
                    idx_wart_val = int(idx_wart) if idx_wart is not None and isinstance(idx_wart, (int, float)) and not isinstance(idx_wart, bool) else None
                    kryt = aq.get("Kod zanieczyszczenia krytycznego") or ""
                    data_idx = aq.get("Data wykonania obliczeń indeksu") or ""

                    idx_pm10 = aq.get("Nazwa kategorii indeksu dla wskażnika PM10") or aq.get("Nazwa kategorii indeksu dla wskaźnika PM10") or ""
                    idx_pm25 = aq.get("Nazwa kategorii indeksu dla wskażnika PM2.5") or aq.get("Nazwa kategorii indeksu dla wskaźnika PM2.5") or ""
                    idx_no2 = aq.get("Nazwa kategorii indeksu dla wskażnika NO2") or aq.get("Nazwa kategorii indeksu dla wskaźnika NO2") or ""
                    idx_so2 = aq.get("Nazwa kategorii indeksu dla wskażnika SO2") or aq.get("Nazwa kategorii indeksu dla wskażnika SO2") or ""
                    idx_o3 = aq.get("Nazwa kategorii indeksu dla wskażnika O3") or aq.get("Nazwa kategorii indeksu dla wskaźnika O3") or ""

                    meas = meas_map.get(sid, {})
                    pm10_val = meas.get("PM10")
                    pm25_val = meas.get("PM25")
                    no2_val = meas.get("NO2")
                    so2_val = meas.get("SO2")
                    o3_val = meas.get("O3")
                    co_val = meas.get("CO")
                    meas_dt = meas.get("data_pomiaru") or ""

                    row_values = [
                        pt_geom,
                        sid,
                        kod[:50],
                        nazwa[:250],
                        miasto[:100],
                        ulica[:250],
                        gmina[:100],
                        powiat[:100],
                        woj[:100],
                        idx_nazwa[:50],
                        idx_wart_val,
                        kryt[:50],
                        data_idx[:30],
                        idx_pm10[:50],
                        idx_pm25[:50],
                        idx_no2[:50],
                        idx_so2[:50],
                        idx_o3[:50],
                        pm10_val,
                        pm25_val,
                        no2_val,
                        so2_val,
                        o3_val,
                        co_val,
                        meas_dt[:30],
                        "Aktywna",
                        now_str
                    ]

                    try:
                        cursor.insertRow(row_values)
                        saved_count += 1
                    except Exception as ins_err:
                        arcpy.AddWarning(f"Nie udało się zapisać stacji #{sid}: {ins_err}")

            arcpy.AddMessage(f"Pomyślnie zapisano {saved_count} z {len(candidate_stations)} stacji do warstwy: {current_fc_name}")

            # 8. Dodanie warstwy do aktywnej mapy projektu (z pełną polską nazwą w spisie treści TOC)
            if add_layer_to_map(out_fc, display_name=self.DISPLAY_LAYER_NAME):
                arcpy.AddMessage(f"Dodano/odświeżono warstwę '{self.DISPLAY_LAYER_NAME}' na aktywnej mapie.")

            try:
                parameters[8].value = out_fc
            except Exception:
                pass

            arcpy.AddMessage("=" * 60)
            arcpy.AddMessage("Pobieranie danych jakości powietrza zakończone sukcesem!")
            arcpy.AddMessage("=" * 60)
        finally:
            try:
                arcpy.ResetProgressor()
            except Exception:
                pass
