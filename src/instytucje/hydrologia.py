# -*- coding: utf-8 -*-
try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

import os
import re
import time
import json
from datetime import datetime

from src.utils import HttpClient, ToolCancelled, add_fields_bulk, load_teryt_db, check_for_updates
from src.core.gdb import add_layer_to_map
from src.core.teryt_ui import BaseAreaTERYTMixin, extract_teryt_code as _clean_code


class PobierzDaneHydrologiczneImpl(BaseAreaTERYTMixin):
    """
    Pobiera dane o bieżących stanach wód i temperaturach ze stacji hydrologicznych
    Instytutu Meteorologii i Gospodarki Wodnej (IMGW-PIB) – modułu IoT Geoportalu.

    Pobiera:
    - Lokalizację i metadane stacji (nazwa, rzeka, województwo, rok założenia, rzędna wodowskazu),
    - Bieżący stan wody [cm] wraz z datą pomiaru,
    - Stany ostrzegawcze i alarmowe oraz status zagrożenia hydrologicznego,
    - Temperaturę wody [°C], przepływ [m³/s] oraz zjawiska lodowe i zarastania.

    Obsługuje pobieranie dla:
    - Kaskadowego wyboru ze słownika TERYT (Województwo -> Powiat) z granicą z ULDK / PRG,
    - Całego kraju,
    - Wskazanego obszaru na mapie (ołówek / warstwa poligonowa).
    """

    IMGW_HYDRO_URL = "https://danepubliczne.imgw.pl/api/data/hydro/"
    DEFAULT_FC_NAME = "Stacje_hydrologiczne_IMGW"
    DISPLAY_LAYER_NAME = "Stacje hydrologiczne (IMGW)"

    METHOD_TERYT = "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)"
    METHOD_ALL = "Cały kraj"
    METHOD_GEOM = "Wskaż obszar na mapie lub wybierz warstwę"

    FILTER_ALL = "Wszystkie stacje"
    FILTER_ACTIVE = "Tylko stacje z aktywnym pomiarem stanu wody"

    FIELDS_CONFIG = [
        ("ID_STACJI", "TEXT", "Identyfikator stacji IMGW", 30),
        ("NAZWA_STACJI", "TEXT", "Nazwa posterunku wodowskazowego", 150),
        ("RZEKA", "TEXT", "Nazwa rzeki / cieku wodnego", 100),
        ("WOJEWODZTWO", "TEXT", "Województwo", 100),
        ("STAN_WODY_CM", "DOUBLE", "Bieżący stan wody [cm]", None),
        ("DATA_STANU_WODY", "TEXT", "Data i czas pomiaru stanu wody", 30),
        ("STAN_OSTRZEGAWCZY_CM", "DOUBLE", "Poziom ostrzegawczy [cm]", None),
        ("STAN_ALARMOWY_CM", "DOUBLE", "Poziom alarmowy [cm]", None),
        ("STATUS_ZAGROZENIA", "TEXT", "Status zagrożenia hydrologicznego", 50),
        ("ROZNICA_DO_ALARMU_CM", "DOUBLE", "Różnica do stanu alarmowego [cm]", None),
        ("ROZNICA_DO_OSTRZEG_CM", "DOUBLE", "Różnica do stanu ostrzegawczego [cm]", None),
        ("TEMPERATURA_WODY_C", "DOUBLE", "Temperatura wody [°C]", None),
        ("DATA_TEMPERATURY", "TEXT", "Data i czas pomiaru temperatury", 30),
        ("PRZEPLYW_M3S", "DOUBLE", "Przepływ [m³/s]", None),
        ("DATA_PRZEPLYWU", "TEXT", "Data i czas pomiaru przepływu", 30),
        ("ZJAWISKO_LODOWE", "TEXT", "Zjawisko lodowe", 50),
        ("ZJAWISKO_ZARASTANIA", "TEXT", "Zjawisko zarastania", 50),
        ("ROK_ZALOZENIA", "SHORT", "Rok założenia stacji", None),
        ("RZEDNA_ZERA_M", "DOUBLE", "Rzędna zera wodowskazu [m n.p.m.]", None),
        ("KM_BIEGU_RZEKI", "DOUBLE", "Kilometr biegu rzeki", None),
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

        # 4. Kryterium filtracji stacji
        param_filter = arcpy.Parameter(
            displayName="Kryterium filtracji stacji hydrologicznych",
            name="filter_criteria",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_filter.filter.list = [
            self.FILTER_ALL,
            self.FILTER_ACTIVE
        ]
        param_filter.value = self.FILTER_ALL

        # 5. Geobaza docelowa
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

        # 6. Nadpisz istniejące warstwy
        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejące warstwy w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = True

        # 7. Wynikowa warstwa (wyjście)
        param_out_layer = arcpy.Parameter(
            displayName="Pobrana warstwa stacji hydrologicznych",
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
            param_filter,       # 4
            param_out_ws,       # 5
            param_overwrite,    # 6
            param_out_layer     # 7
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

        if len(parameters) > 5 and not parameters[5].valueAsText:
            default_gdb = self._default_gdb()
            if default_gdb:
                parameters[5].value = default_gdb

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
    # Komunikacja z API IMGW
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_float(val):
        if val is None:
            return None
        s = str(val).strip().replace(",", ".")
        if not s:
            return None
        try:
            return float(s)
        except (ValueError, TypeError):
            return None

    @classmethod
    def _fetch_imgw_hydro_data(cls):
        """Pobiera pełny wykaz bieżących stanów stacji hydrologicznych IMGW."""
        headers = {
            "Accept": "application/json, text/plain, */*"
        }
        raw = HttpClient.fetch_bytes(cls.IMGW_HYDRO_URL, headers=headers, timeout=20, retries=2, delay=1.5).decode("utf-8")
        return json.loads(raw)

    # ------------------------------------------------------------------
    # Wykonanie narzędzia
    # ------------------------------------------------------------------
    def execute(self, parameters, messages):
        check_for_updates(messages)

        method = parameters[0].valueAsText or self.METHOD_TERYT
        in_features = parameters[1].value
        woj_text = parameters[2].valueAsText
        pow_text = parameters[3].valueAsText
        filter_criteria = parameters[4].valueAsText or self.FILTER_ALL
        out_ws = parameters[5].valueAsText or self._default_gdb()

        if not out_ws or not arcpy.Exists(out_ws):
            arcpy.AddError("Nie wskazano poprawnej geobazy docelowej, a projekt nie posiada domyślnej geobazy.")
            return

        overwrite = bool(parameters[6].value)
        sr_4326 = arcpy.SpatialReference(4326)
        sr_2180 = arcpy.SpatialReference(2180)

        # 1. Geometria obszaru analizy
        woj_id = _clean_code(woj_text)
        pow_id = _clean_code(pow_text)
        errors = []

        try:
            arcpy.SetProgressor("default", "Określanie geometrii obszaru...")
            try:
                input_geom = self._resolve_target_geometry(method, in_features, woj_id, pow_id, sr_2180, errors)
            except ToolCancelled:
                arcpy.AddWarning("Przerwano przez użytkownika.")
                return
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

            # 2. Pobranie danych ze stacji hydrologicznych IMGW
            arcpy.SetProgressor("default", "Pobieranie danych ze stacji hydrologicznych IMGW-PIB...")
            arcpy.AddMessage("Pobieranie bieżących danych hydrologicznych z oficjalnego portalu IMGW-PIB...")
            try:
                hydro_records = self._fetch_imgw_hydro_data()
            except ToolCancelled:
                arcpy.AddWarning("Przerwano przez użytkownika.")
                return
            except Exception as e:
                arcpy.AddError(f"Błąd podczas pobierania danych z IMGW: {e}")
                return

            if not isinstance(hydro_records, list):
                arcpy.AddError("Nieoczekiwany format odpowiedzi z API IMGW (oczekiwano listy stacji).")
                return

            total_all = len(hydro_records)
            arcpy.AddMessage(f"Pobrano rejestr IMGW: {total_all} stacji hydrologicznych w Polsce.")

            # 3. Szybka dwustopniowa filtracja przestrzenna (BBOX w WGS84 + contains w EPSG:2180)
            candidate_stations = []

            if input_geom is not None:
                geom_4326 = input_geom.projectAs(sr_4326)
                ext_4326 = geom_4326.extent
                min_lon, min_lat = ext_4326.XMin, ext_4326.YMin
                max_lon, max_lat = ext_4326.XMax, ext_4326.YMax

                t_filter_start = time.time()
                bbox_candidates = []
                for item in hydro_records:
                    lat = item.get("lat")
                    lon = item.get("lon")
                    if lat is None or lon is None:
                        continue
                    try:
                        lat_f = float(lat)
                        lon_f = float(lon)
                    except (ValueError, TypeError):
                        continue

                    if min_lon <= lon_f <= max_lon and min_lat <= lat_f <= max_lat:
                        bbox_candidates.append((item, lat_f, lon_f))

                for item, lat_f, lon_f in bbox_candidates:
                    pt_geom_2180 = arcpy.PointGeometry(arcpy.Point(lon_f, lat_f), sr_4326).projectAs(sr_2180)
                    if input_geom.contains(pt_geom_2180) or input_geom.touches(pt_geom_2180):
                        candidate_stations.append((item, pt_geom_2180))

                t_filter_end = time.time()
                arcpy.AddMessage(f"Filtracja przestrzenna zakończona w {t_filter_end - t_filter_start:.3f} s.")
            else:
                for item in hydro_records:
                    lat = item.get("lat")
                    lon = item.get("lon")
                    if lat is None or lon is None:
                        continue
                    try:
                        lat_f = float(lat)
                        lon_f = float(lon)
                    except (ValueError, TypeError):
                        continue
                    pt_geom_2180 = arcpy.PointGeometry(arcpy.Point(lon_f, lat_f), sr_4326).projectAs(sr_2180)
                    candidate_stations.append((item, pt_geom_2180))

            total_candidates = len(candidate_stations)
            if total_candidates == 0:
                arcpy.AddWarning(f"Brak stacji hydrologicznych spełniających kryteria przestrzenne dla obszaru: {area_desc}.")
                return

            arcpy.AddMessage(f"Stacje w granicach wybranego obszaru: {total_candidates}.")

            # 4. Przetworzenie atrybutów i statusów hydrologicznych
            processed_candidates = []

            for item, pt_geom in candidate_stations:
                stan_wody = self._parse_float(item.get("stan_wody"))
                stan_ostrz = self._parse_float(item.get("stan_ostrzegawczy"))
                stan_alarm = self._parse_float(item.get("stan_alarmowy"))

                # Wyznaczenie statusu zagrożenia
                if stan_wody is not None:
                    if stan_alarm is not None and stan_wody >= stan_alarm:
                        status_str = "Stan alarmowy"
                    elif stan_ostrz is not None and stan_wody >= stan_ostrz:
                        status_str = "Stan ostrzegawczy"
                    else:
                        status_str = "Stan normalny"
                else:
                    status_str = "Brak bieżącego pomiaru"

                # Różnice do stanów ostrzegawczych i alarmowych
                roznica_alarm = (stan_wody - stan_alarm) if (stan_wody is not None and stan_alarm is not None) else None
                roznica_ostrz = (stan_wody - stan_ostrz) if (stan_wody is not None and stan_ostrz is not None) else None

                # Filtrowanie według wybranego kryterium
                if filter_criteria == self.FILTER_ACTIVE and stan_wody is None:
                    continue

                entry = {
                    "pt_geom": pt_geom,
                    "id_stacji": str(item.get("id_stacji") or ""),
                    "nazwa_stacji": str(item.get("stacja") or ""),
                    "rzeka": str(item.get("rzeka") or ""),
                    "wojewodztwo": str(item.get("wojewodztwo") or "").capitalize(),
                    "stan_wody": stan_wody,
                    "data_stanu": str(item.get("stan_wody_data_pomiaru") or ""),
                    "stan_ostrz": stan_ostrz,
                    "stan_alarm": stan_alarm,
                    "status_zagrozenia": status_str,
                    "roznica_alarm": roznica_alarm,
                    "roznica_ostrz": roznica_ostrz,
                    "temp_wody": self._parse_float(item.get("temperatura_wody")),
                    "data_temp": str(item.get("temperatura_wody_data_pomiaru") or ""),
                    "przeplyw": self._parse_float(item.get("przeplyw")),
                    "data_przeplyw": str(item.get("przeplyw_data") or ""),
                    "zjawisko_lod": str(item.get("zjawisko_lodowe") or ""),
                    "zjawisko_zarast": str(item.get("zjawisko_zarastania") or ""),
                    "rok_zal": int(item.get("rok_zalozenia_stacji")) if str(item.get("rok_zalozenia_stacji") or "").isdigit() else None,
                    "rzedna": self._parse_float(item.get("rzedna_zerawodowskazu")),
                    "km_rzeki": self._parse_float(item.get("kilometr_biegu_rzeki")),
                }

                processed_candidates.append(entry)

            if not processed_candidates:
                arcpy.AddWarning(f"Brak stacji hydrologicznych spełniających wybrane kryterium ({filter_criteria}).")
                return

            arcpy.AddMessage(f"Stacje do zapisu: {len(processed_candidates)} obiektów.")

            # 5. Zapis do geobazy
            fc_safe_name = arcpy.ValidateTableName(self.DEFAULT_FC_NAME, out_ws)
            out_fc = os.path.join(out_ws, fc_safe_name)
            recreate_fc = True
            if arcpy.Exists(out_fc):
                if overwrite:
                    existing_fields = {f.name.upper() for f in arcpy.ListFields(out_fc)}
                    req_fields = {f[0].upper() for f in self.FIELDS_CONFIG}
                    if req_fields.issubset(existing_fields):
                        try:
                            arcpy.management.TruncateTable(out_fc)
                            recreate_fc = False
                            arcpy.AddMessage(f"Wyczyszczono istniejącą warstwę: {fc_safe_name}...")
                        except Exception:
                            pass
                    if recreate_fc:
                        arcpy.AddMessage(f"Usuwanie istniejącej warstwy: {fc_safe_name}...")
                        arcpy.management.Delete(out_fc)
                else:
                    out_fc = arcpy.CreateUniqueName(fc_safe_name, out_ws)

            current_fc_name = os.path.basename(out_fc)
            if recreate_fc:
                arcpy.AddMessage(f"Tworzenie klasy obiektów: {current_fc_name} ({len(processed_candidates)} stacji)...")
                arcpy.management.CreateFeatureclass(out_ws, current_fc_name, "POINT", spatial_reference=sr_2180)
                add_fields_bulk(out_fc, self.FIELDS_CONFIG)

            insert_field_names = ["SHAPE@"] + [f[0] for f in self.FIELDS_CONFIG]
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            saved_count = 0

            with arcpy.da.InsertCursor(out_fc, insert_field_names) as cursor:
                for e in processed_candidates:
                    row_vals = [
                        e["pt_geom"],
                        e["id_stacji"][:30],
                        e["nazwa_stacji"][:150],
                        e["rzeka"][:100],
                        e["wojewodztwo"][:100],
                        e["stan_wody"],
                        e["data_stanu"][:30],
                        e["stan_ostrz"],
                        e["stan_alarm"],
                        e["status_zagrozenia"][:50],
                        e["roznica_alarm"],
                        e["roznica_ostrz"],
                        e["temp_wody"],
                        e["data_temp"][:30],
                        e["przeplyw"],
                        e["data_przeplyw"][:30],
                        e["zjawisko_lod"][:50],
                        e["zjawisko_zarast"][:50],
                        e["rok_zal"],
                        e["rzedna"],
                        e["km_rzeki"],
                        now_str
                    ]
                    try:
                        cursor.insertRow(row_vals)
                        saved_count += 1
                    except Exception as ins_err:
                        arcpy.AddWarning(f"Nie udało się zapisać stacji #{e['id_stacji']}: {ins_err}")

            arcpy.AddMessage(f"  • Zapisano {saved_count} obiektów do warstwy: {current_fc_name}")

            # 6. Dodanie warstwy do aktywnej mapy z pełną polską nazwą w spisie treści
            if add_layer_to_map(out_fc, display_name=self.DISPLAY_LAYER_NAME):
                arcpy.AddMessage(f"Dodano/odświeżono warstwę '{self.DISPLAY_LAYER_NAME}' na aktywnej mapie.")

            try:
                parameters[7].value = out_fc
            except Exception:
                pass

            arcpy.AddMessage("=" * 60)
            arcpy.AddMessage("Pobieranie danych hydrologicznych zakończone sukcesem!")
            arcpy.AddMessage("=" * 60)
        finally:
            arcpy.ResetProgressor()
