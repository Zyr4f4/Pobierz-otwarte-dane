# -*- coding: utf-8 -*-
try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

import os
import re
import time
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from src.utils import HttpClient, ToolCancelled, add_fields_bulk, load_teryt_db, check_for_updates
from src.core.gdb import add_layer_to_map
from src.core.teryt_ui import BaseAreaTERYTMixin, extract_teryt_code as _clean_code


class PobierzStacjeLadowaniaITankowaniaImpl(BaseAreaTERYTMixin):
    """
    Pobiera dane o ogólnodostępnych stacjach ładowania pojazdów elektrycznych (EV) oraz
    stacjach tankowania paliw alternatywnych: wodoru (H2), CNG i LNG z oficjalnego rejestru
    EIPA UDT (Ewidencja Infrastruktury Paliw Alternatywnych – modułu IoT Geoportalu).

    Obsługuje pobieranie dla:
    - Kaskadowego wyboru ze słownika TERYT (Województwo -> Powiat) z granicą z ULDK / PRG,
    - Całego kraju,
    - Wskazanego obszaru na mapie (ołówek / warstwa poligonowa).
    Domyślnie zapisuje obiekty do osobnych warstw tematycznych w geobazie.
    """

    EIPA_BASE_URL = "https://eipa.udt.gov.pl"
    AJAX_STATUS_URL = "https://eipa.udt.gov.pl/ajax/status"
    POOL_HTML_URL = "https://eipa.udt.gov.pl/ajax/pool_html/{}"

    METHOD_TERYT = "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)"
    METHOD_ALL = "Cały kraj"
    METHOD_GEOM = "Wskaż obszar na mapie lub wybierz warstwę"

    LAYER_EV = "Stacje ładowania pojazdów elektrycznych (EV)"
    LAYER_H2 = "Stacje tankowania wodoru (H2)"
    LAYER_CNG = "Stacje tankowania sprężonego gazu ziemnego (CNG)"
    LAYER_LNG = "Stacje tankowania skroplonego gazu ziemnego (LNG)"

    LAYERS_CONFIG = [
        {
            "key": "charging",
            "title": "Stacje ładowania pojazdów elektrycznych (EV)",
            "fc_name": "Stacje_ładowania_EV",
            "desc": "Stacje ładowania pojazdów elektrycznych"
        },
        {
            "key": "h2refilling",
            "title": "Stacje tankowania wodoru (H2)",
            "fc_name": "Stacje_tankowania_wodoru",
            "desc": "Stacje tankowania wodoru (H2)"
        },
        {
            "key": "cng",
            "title": "Stacje tankowania sprężonego gazu ziemnego (CNG)",
            "fc_name": "Stacje_tankowania_CNG",
            "desc": "Stacje tankowania sprężonego gazu ziemnego (CNG)"
        },
        {
            "key": "lng",
            "title": "Stacje tankowania skroplonego gazu ziemnego (LNG)",
            "fc_name": "Stacje_tankowania_LNG",
            "desc": "Stacje tankowania skroplonego gazu ziemnego (LNG)"
        }
    ]

    DEFAULT_FC_NAME = "Stacje_ładowania_EV_i_paliw_alternatywnych"
    DEFAULT_DISPLAY_TITLE = "Stacje ładowania EV i paliw alternatywnych"

    # Konfiguracja pól tabeli atrybutów: (nazwa_pola, typ_arcpy, alias, dlugosc)
    FIELDS_CONFIG = [
        ("ID_BAZY", "LONG", "Identyfikator bazy EIPA", None),
        ("KOD_EIPA", "TEXT", "Kod stacji w EIPA", 50),
        ("NAZWA", "TEXT", "Nazwa stacji / bazy", 250),
        ("OPERATOR", "TEXT", "Operator infrastruktury", 200),
        ("KOD_OPERATORA", "TEXT", "Kod operatora", 50),
        ("ADRES", "TEXT", "Adres stacji", 250),
        ("MIEJSCOWOSC", "TEXT", "Miejscowość", 100),
        ("KOD_POCZTOWY", "TEXT", "Kod pocztowy", 20),
        ("RODZAJ_PALIW", "TEXT", "Dostępne paliwa / energia", 150),
        ("CZY_EV", "TEXT", "Czy stacja ładowania EV", 5),
        ("CZY_WODOR", "TEXT", "Czy wodór (H2)", 5),
        ("CZY_CNG", "TEXT", "Czy gaz CNG", 5),
        ("CZY_LNG", "TEXT", "Czy gaz LNG", 5),
        ("LICZBA_PUNKTOW", "SHORT", "Liczba punktów ładowania", None),
        ("PUNKTY_WOLNE", "SHORT", "Punkty wolne (dostępne)", None),
        ("PUNKTY_ZAJETE", "SHORT", "Punkty zajęte", None),
        ("PUNKTY_AWARIA", "SHORT", "Punkty w awarii / niedostępne", None),
        ("STATUS_BIEZACY", "TEXT", "Bieżący stan dostępności", 150),
        ("ZLACZA_OPIS", "TEXT", "Zestawienie złączy i mocy", 255),
        ("MOC_MAX_KW", "DOUBLE", "Maksymalna moc stacji [kW]", None),
        ("CENNIK", "TEXT", "Informacje o cenniku", 255),
        ("GODZINY_OTWARCIA", "TEXT", "Godziny otwarcia", 250),
        ("METODY_PLATNOSCI", "TEXT", "Obsługiwane płatności", 255),
        ("AUTORYZACJA", "TEXT", "Metody autoryzacji", 255),
        ("TELEFON", "TEXT", "Telefon operatora", 50),
        ("EMAIL", "TEXT", "E-mail operatora", 100),
        ("WWW", "TEXT", "Strona WWW", 200),
        ("LEGALIZACJA", "TEXT", "Zbadana technicznie przez UDT", 10),
        ("ZAWIESZONA", "TEXT", "Czy stacja jest zawieszona", 10),
        ("DATA_POBRANIA", "TEXT", "Data i czas pobrania danych", 30),
        ("URL_EIPA", "TEXT", "Link do stacji w portalu EIPA", 150),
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

        # 4. Rodzaje stacji i paliw do pobrania
        param_types = arcpy.Parameter(
            displayName="Rodzaje stacji i paliw alternatywnych do pobrania",
            name="fuel_types",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            multiValue=True
        )
        all_titles = [cfg["title"] for cfg in self.LAYERS_CONFIG]
        param_types.filter.list = all_titles
        param_types.value = all_titles

        # 5. Zapis do osobnych warstw w geobazie (domyślnie zaznaczony)
        param_split = arcpy.Parameter(
            displayName="Zapisz do osobnych warstw dla każdego rodzaju paliwa",
            name="split_layers",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_split.value = True

        # 6. Pobierz bieżący status dostępności w czasie rzeczywistym
        param_status = arcpy.Parameter(
            displayName="Pobierz bieżący status dostępności punktów (w czasie rzeczywistym)",
            name="fetch_status",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_status.value = True

        # 7. Pobierz pełne dane szczegółowe (operator, adres, złącza, ceny)
        param_details = arcpy.Parameter(
            displayName="Pobierz pełne dane szczegółowe (operator, adres, złącza, cennik)",
            name="fetch_details",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_details.value = True

        # 8. Geobaza docelowa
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

        # 9. Nadpisz istniejące warstwy
        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejące warstwy w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = True

        # 10. Wynikowe warstwy (wyjście)
        param_derived = arcpy.Parameter(
            displayName="Pobrane warstwy stacji",
            name="out_layers",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output",
            multiValue=True
        )

        return [
            param_method,   # 0
            param_geom,     # 1
            param_woj,      # 2
            param_pow,      # 3
            param_types,    # 4
            param_split,    # 5
            param_status,   # 6
            param_details,  # 7
            param_out_ws,   # 8
            param_overwrite,# 9
            param_derived   # 10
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

        if len(parameters) > 8 and not parameters[8].valueAsText:
            default_gdb = self._default_gdb()
            if default_gdb:
                parameters[8].value = default_gdb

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

        val_types = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
        if not val_types:
            parameters[4].setErrorMessage("Wybierz co najmniej jeden rodzaj stacji do pobrania.")

    # ------------------------------------------------------------------
    # Metody pomocnicze
    # ------------------------------------------------------------------
    @staticmethod
    def _clean_html_text(text):
        if not text:
            return ""
        text = re.sub(r'<[^>]+>', ' ', text)
        text = (
            text.replace('&nbsp;', ' ')
            .replace('&amp;', '&')
            .replace('&#039;', "'")
            .replace('&quot;', '"')
        )
        return re.sub(r'\s+', ' ', text).strip()

    @classmethod
    def _fetch_eipa_pools(cls):
        """Pobiera główną listę obiektów (pools) z portalu EIPA UDT."""
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
        }
        req = urllib.request.Request(cls.EIPA_BASE_URL, headers=headers)
        with urllib.request.urlopen(req, timeout=25) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        m = re.search(r'let\s+pools\s*=\s*', html)
        if not m:
            raise ValueError("Nie odnaleziono tablicy obiektów 'let pools' w źródle strony EIPA UDT.")

        pools_obj, _ = json.JSONDecoder().raw_decode(html, m.end())
        return pools_obj

    @classmethod
    def _fetch_points_status(cls):
        """Pobiera mapę bieżącego statusu punktów ładowania (1=wolny, 0=zajęty, itd.)."""
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest"
        }
        req = urllib.request.Request(cls.AJAX_STATUS_URL, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            status_dict = {}
            for row in data:
                pid = row.get("id")
                st = row.get("status")
                if pid is not None:
                    try:
                        status_dict[int(pid)] = int(st)
                    except (ValueError, TypeError):
                        pass
            return status_dict
        except Exception as e:
            if arcpy:
                arcpy.AddWarning(f"Nie udało się pobrać statusu punktów w czasie rzeczywistym: {e}")
            return {}

    @classmethod
    def _fetch_pool_detail(cls, pool_id):
        """Pobiera szczegółowy fragment HTML stacji / bazy o zadanym ID (z retry przez HttpClient)."""
        url = cls.POOL_HTML_URL.format(pool_id)
        headers = {
            "Accept": "text/html, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest"
        }
        try:
            raw = HttpClient.fetch_bytes(url, headers=headers, timeout=15, retries=3, delay=1.5)
            return pool_id, raw.decode("utf-8", errors="ignore"), False
        except ToolCancelled:
            raise
        except Exception:
            return pool_id, "", True

    @classmethod
    def _parse_pool_html(cls, pool_id, html_content, status_map):
        """Parsuje fragment HTML okna szczegółów stacji z portalu EIPA."""
        parsed = {
            "kod_eipa": "",
            "nazwa": "",
            "operator": "",
            "kod_operatora": "",
            "adres": "",
            "miejscowosc": "",
            "kod_pocztowy": "",
            "telefon": "",
            "email": "",
            "www": "",
            "liczba_punktow": 0,
            "punkty_wolne": 0,
            "punkty_zajete": 0,
            "punkty_awaria": 0,
            "status_biezacy": "Brak danych",
            "zlacza_opis": "",
            "cennik": "",
            "godziny_otwarcia": "",
            "metody_platnosci": "",
            "autoryzacja": "",
        }

        if not html_content:
            return parsed

        title_m = re.search(r'<h4[^>]*class="modal-title"[^>]*>(.*?)</h4>', html_content, re.DOTALL)
        if title_m:
            raw_title = cls._clean_html_text(title_m.group(1))
            code_m = re.match(r'^(.*?)\s*-\s*(.*)$', raw_title)
            if code_m:
                parsed["kod_eipa"] = code_m.group(1).strip()
                parsed["nazwa"] = code_m.group(2).strip()
            else:
                parsed["nazwa"] = raw_title

        addr_m = re.search(r'Adres:\s*</span>\s*([^<]+)', html_content)
        if addr_m:
            parsed["adres"] = cls._clean_html_text(addr_m.group(1))
            city_m = re.search(r'(\d{2}-\d{3})\s+([^,]+)', parsed["adres"])
            if city_m:
                parsed["kod_pocztowy"] = city_m.group(1)
                parsed["miejscowosc"] = city_m.group(2).strip()

        op_m = re.search(r'Operator:\s*</span>\s*([^<]+)', html_content)
        if op_m:
            raw_op = cls._clean_html_text(op_m.group(1))
            op_code_m = re.match(r'^(.*?)\s*\((.*?)\)$', raw_op)
            if op_code_m:
                parsed["operator"] = op_code_m.group(1).strip()
                parsed["kod_operatora"] = op_code_m.group(2).strip()
            else:
                parsed["operator"] = raw_op

        tel_m = re.search(r'Telefon:\s*</span>\s*([^<]+)', html_content)
        if tel_m:
            parsed["telefon"] = cls._clean_html_text(tel_m.group(1))

        em_m = re.search(r'E-mail:\s*</span>\s*([^<]+)', html_content)
        if em_m:
            parsed["email"] = cls._clean_html_text(em_m.group(1))

        www_m = re.search(r'Strona www:\s*</span>\s*<a[^>]*href="([^"]+)"', html_content)
        if www_m:
            parsed["www"] = www_m.group(1).strip()

        hours_m = re.search(r'Godziny otwarcia:\s*</span>\s*([^<]+)', html_content)
        if hours_m:
            parsed["godziny_otwarcia"] = cls._clean_html_text(hours_m.group(1))

        pay_m = re.search(r'Płatność:\s*</span>\s*([^<]+)', html_content)
        if pay_m:
            parsed["metody_platnosci"] = cls._clean_html_text(pay_m.group(1))

        auth_m = re.search(r'Autoryzacja:\s*</span>\s*([^<]+)', html_content)
        if auth_m:
            parsed["autoryzacja"] = cls._clean_html_text(auth_m.group(1))

        price_m = re.search(r'Cennik:\s*</span>\s*([^<]+)', html_content)
        if price_m:
            parsed["cennik"] = cls._clean_html_text(price_m.group(1))

        point_ids = []
        for pm in re.finditer(r'point-status-(\d+)', html_content):
            try:
                point_ids.append(int(pm.group(1)))
            except ValueError:
                pass
        point_ids = list(dict.fromkeys(point_ids))
        parsed["liczba_punktow"] = len(point_ids)

        connectors = []
        for row_m in re.finditer(r'<tr>\s*<td>([^<]+)</td>\s*<td>([^<]+)</td>\s*<td>([^<]+)</td>', html_content):
            c_name = cls._clean_html_text(row_m.group(1))
            c_type = cls._clean_html_text(row_m.group(2))
            c_power = cls._clean_html_text(row_m.group(3))
            connectors.append(f"{c_name} {c_power}".strip())

        if connectors:
            parsed["zlacza_opis"] = ", ".join(connectors)

        if point_ids and status_map:
            n_free, n_busy, n_broken, n_unknown = 0, 0, 0, 0
            for pt_id in point_ids:
                st = status_map.get(pt_id)
                if st is None:
                    n_unknown += 1
                elif st == 1:
                    n_free += 1
                elif st == 0:
                    n_busy += 1
                else:
                    n_broken += 1

            parsed["punkty_wolne"] = n_free
            parsed["punkty_zajete"] = n_busy
            parsed["punkty_awaria"] = n_broken

            if n_unknown == len(point_ids):
                parsed["status_biezacy"] = f"Liczba punktów: {len(point_ids)}"
            else:
                status_str = f"Wolne: {n_free}/{len(point_ids)}"
                if n_busy > 0:
                    status_str += f", Zajęte: {n_busy}"
                if n_broken > 0:
                    status_str += f", Awaria: {n_broken}"
                parsed["status_biezacy"] = status_str
        elif point_ids:
            parsed["status_biezacy"] = f"Liczba punktów: {len(point_ids)}"
        else:
            parsed["status_biezacy"] = "Brak danych o punktach"

        return parsed

    # ------------------------------------------------------------------
    # Wykonanie narzędzia
    # ------------------------------------------------------------------
    def execute(self, parameters, messages):
        check_for_updates(messages)

        method = parameters[0].valueAsText or self.METHOD_TERYT
        in_features = parameters[1].value
        woj_text = parameters[2].valueAsText
        pow_text = parameters[3].valueAsText

        raw_types = []
        if hasattr(parameters[4], "values") and parameters[4].values:
            raw_types = [str(v).strip().strip("'\"") for v in parameters[4].values]
        elif parameters[4].valueAsText:
            raw_types = [v.strip().strip("'\"") for v in parameters[4].valueAsText.split(";") if v.strip()]

        split_layers = bool(parameters[5].value)
        fetch_status = bool(parameters[6].value)
        fetch_details = bool(parameters[7].value)
        out_ws = parameters[8].valueAsText or self._default_gdb()
        if not out_ws:
            arcpy.AddError("Nie wskazano geobazy docelowej, a projekt nie ma domyślnej geobazy.")
            return

        overwrite = bool(parameters[9].value)
        sr_4326 = arcpy.SpatialReference(4326)
        sr_2180 = arcpy.SpatialReference(2180)

        # 1. Określenie geometrii obszaru (z uniwersalnej metody BasePRGTool)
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

        # 2. Pobranie rejestru stacji EIPA UDT
        arcpy.SetProgressor("default", "Pobieranie rejestru bazy stacji z portalu EIPA UDT...")
        arcpy.AddMessage("Pobieranie rejestru stacji paliw alternatywnych z EIPA UDT...")
        try:
            pools = self._fetch_eipa_pools()
        except Exception as e:
            arcpy.AddError(f"Błąd podczas pobierania bazy EIPA: {e}")
            return

        total_pools_all = len(pools)
        arcpy.AddMessage(f"Pobrano rejestr EIPA: {total_pools_all} stacji i baz w Polsce.")

        # 3. Filtracja według wybranego rodzaju paliwa / stacji
        selected_configs = [cfg for cfg in self.LAYERS_CONFIG if cfg["title"] in raw_types]
        if not selected_configs:
            arcpy.AddError("Nie wybrano żadnego prawidłowego rodzaju stacji.")
            return

        filtered_pools = []
        for pool in pools:
            match_any = False
            for cfg in selected_configs:
                if bool(pool.get(cfg["key"])):
                    match_any = True
                    break
            if match_any:
                filtered_pools.append(pool)

        arcpy.AddMessage(f"Stacje zgodne z wybranymi rodzajami paliw: {len(filtered_pools)} obiektów.")

        # 4. Szybka dwustopniowa filtracja przestrzenna (BBOX pre-filter w WGS84 + contains w EPSG:2180)
        candidate_pools = []

        if input_geom is not None:
            geom_4326 = input_geom.projectAs(sr_4326)
            ext_4326 = geom_4326.extent
            min_lon, min_lat = ext_4326.XMin, ext_4326.YMin
            max_lon, max_lat = ext_4326.XMax, ext_4326.YMax

            t_filter_start = time.time()
            bbox_candidates = []
            for pool in filtered_pools:
                lat = pool.get("latitude")
                lon = pool.get("longitude")
                if lat is None or lon is None:
                    continue
                try:
                    lat_f = float(lat)
                    lon_f = float(lon)
                except ValueError:
                    continue

                if min_lon <= lon_f <= max_lon and min_lat <= lat_f <= max_lat:
                    bbox_candidates.append((pool, lat_f, lon_f))

            for pool, lat_f, lon_f in bbox_candidates:
                pt_geom_2180 = arcpy.PointGeometry(arcpy.Point(lon_f, lat_f), sr_4326).projectAs(sr_2180)
                if input_geom.contains(pt_geom_2180) or input_geom.touches(pt_geom_2180):
                    candidate_pools.append((pool, pt_geom_2180))

            t_filter_end = time.time()
            arcpy.AddMessage(f"Filtracja przestrzenna zakończona w {t_filter_end - t_filter_start:.3f} s.")
        else:
            for pool in filtered_pools:
                lat = pool.get("latitude")
                lon = pool.get("longitude")
                if lat is None or lon is None:
                    continue
                try:
                    lat_f = float(lat)
                    lon_f = float(lon)
                except ValueError:
                    continue
                pt_geom_2180 = arcpy.PointGeometry(arcpy.Point(lon_f, lat_f), sr_4326).projectAs(sr_2180)
                candidate_pools.append((pool, pt_geom_2180))

        total_candidates = len(candidate_pools)
        if total_candidates == 0:
            arcpy.AddWarning(f"Brak stacji spełniających kryteria dla obszaru: {area_desc}.")
            return

        arcpy.AddMessage(f"Wyselekcjonowano do pobrania: {total_candidates} stacji.")

        # 5. Pobranie statusu zajętości punktów (tylko gdy pobieramy szczegóły stacji)
        status_map = {}
        if fetch_status and fetch_details:
            arcpy.SetProgressor("default", "Pobieranie bieżącego statusu dostępności punktów (czas rzeczywisty)...")
            arcpy.AddMessage("Pobieranie bieżącego statusu dostępności punktów ładowania...")
            status_map = self._fetch_points_status()
            if status_map:
                arcpy.AddMessage(f"Pobrano status dla {len(status_map)} punktów w Polsce.")

        # 6. Pobranie danych szczegółowych dla wyselekcjonowanych stacji (ThreadPool)
        details_map = {}
        failed_detail_ids = set()
        cancelled = False
        try:
            if fetch_details:
                arcpy.AddMessage(f"Pobieranie pełnych danych szczegółowych dla {total_candidates} stacji...")
                arcpy.SetProgressor("step", "Pobieranie danych szczegółowych stacji...", 0, total_candidates, 1)

                pool_ids = [p[0]["id"] for p in candidate_pools if p[0].get("id") is not None]
                max_workers = min(6, max(2, len(pool_ids) // 10))

                done_count = 0
                with HttpClient.worker_scope(messages):
                    executor = ThreadPoolExecutor(max_workers=max_workers)
                    try:
                        futures = {executor.submit(self._fetch_pool_detail, pid): pid for pid in pool_ids}
                        for fut in HttpClient.iter_completed_cancellable(futures):
                            pid = futures[fut]
                            try:
                                _, detail, err_flag = fut.result()
                                if err_flag:
                                    failed_detail_ids.add(pid)
                                elif detail:
                                    details_map[pid] = detail
                            except ToolCancelled:
                                cancelled = True
                                HttpClient.request_cancel()
                                executor.shutdown(wait=False, cancel_futures=True)
                                break
                            except Exception:
                                failed_detail_ids.add(pid)
                            done_count += 1
                            if done_count % 25 == 0 or done_count == len(pool_ids):
                                arcpy.SetProgressorPosition(done_count)
                                arcpy.SetProgressorLabel(f"Pobrano szczegóły: {done_count} z {len(pool_ids)} stacji...")
                    except ToolCancelled:
                        cancelled = True
                        HttpClient.request_cancel()
                        executor.shutdown(wait=False, cancel_futures=True)
                    finally:
                        executor.shutdown(wait=True)

            if cancelled:
                arcpy.AddWarning("Przerwano przez użytkownika.")
                return

            if failed_detail_ids:
                arcpy.AddWarning(
                    f"Nie udało się pobrać szczegółów HTML dla {len(failed_detail_ids)} z {len(candidate_pools)} stacji (błąd HTTP/sieci)."
                )

            # 7. Zapis do geobazy (osobne warstwy domyślnie lub jedna wspólna)
            insert_field_names = ["SHAPE@"] + [f[0] for f in self.FIELDS_CONFIG]
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            created_fcs_with_titles = []

            # Przygotowanie planu zapisu (nazwy klas obiektów i tytuły z polskimi znakami)
            save_plan = []
            if split_layers:
                for cfg in selected_configs:
                    matching_pools = [item for item in candidate_pools if bool(item[0].get(cfg["key"]))]
                    if matching_pools:
                        save_plan.append((cfg["fc_name"], cfg["title"], matching_pools))
            else:
                save_plan.append((self.DEFAULT_FC_NAME, self.DEFAULT_DISPLAY_TITLE, candidate_pools))

            arcpy.SetProgressor("default", "Zapisywanie warstw do geobazy...")

            for fc_base_name, layer_title, pools_to_save in save_plan:
                fc_safe_name = arcpy.ValidateTableName(fc_base_name, out_ws)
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
                    arcpy.AddMessage(f"Tworzenie klasy obiektów: {current_fc_name} ({len(pools_to_save)} stacji)...")
                    arcpy.management.CreateFeatureclass(out_ws, current_fc_name, "POINT", spatial_reference=sr_2180)
                    add_fields_bulk(out_fc, self.FIELDS_CONFIG)

                # Wstawianie rekordów
                saved_count = 0
                with arcpy.da.InsertCursor(out_fc, insert_field_names) as cursor:
                    for pool, pt_geom in pools_to_save:
                        pid = pool.get("id")
                        is_ev = bool(pool.get("charging"))
                        is_h2 = bool(pool.get("h2refilling"))
                        is_cng = bool(pool.get("cng"))
                        is_lng = bool(pool.get("lng"))

                        p_range = pool.get("power_range") or {}
                        max_p = p_range.get("max")
                        moc_kw = None
                        if max_p is not None:
                            try:
                                max_p_f = float(max_p)
                                if max_p_f > 0:
                                    moc_kw = max_p_f
                            except (ValueError, TypeError):
                                moc_kw = None

                        fuels_list = []
                        if is_ev:
                            fuels_list.append("Energia elektryczna (EV)")
                        if is_h2:
                            fuels_list.append("Wodór (H2)")
                        if is_cng:
                            fuels_list.append("Gaz CNG")
                        if is_lng:
                            fuels_list.append("Gaz LNG")
                        rodzaj_str = ", ".join(fuels_list)

                        detail_html = details_map.get(pid)
                        if detail_html:
                            parsed = self._parse_pool_html(pid, detail_html, status_map)
                        else:
                            status_msg = "Błąd pobierania szczegółów" if pid in failed_detail_ids else "Brak szczegółów"
                            parsed = {
                                "kod_eipa": f"ID-{pid}",
                                "nazwa": f"Stacja EIPA #{pid}",
                                "operator": "",
                                "kod_operatora": "",
                                "adres": "",
                                "miejscowosc": "",
                                "kod_pocztowy": "",
                                "telefon": "",
                                "email": "",
                                "www": "",
                                "liczba_punktow": 0,
                                "punkty_wolne": 0,
                                "punkty_zajete": 0,
                                "punkty_awaria": 0,
                                "status_biezacy": status_msg,
                                "zlacza_opis": "",
                                "cennik": "",
                                "godziny_otwarcia": "",
                                "metody_platnosci": "",
                                "autoryzacja": "",
                            }

                        legal_str = "TAK" if pool.get("legalized") else "NIE"
                        susp_str = "TAK" if pool.get("suspended") else "NIE"
                        eipa_url = f"{self.EIPA_BASE_URL}/ajax/pool_html/{pid}"

                        row_values = [
                            pt_geom,
                            pid,
                            parsed["kod_eipa"][:50],
                            parsed["nazwa"][:250],
                            parsed["operator"][:200],
                            parsed["kod_operatora"][:50],
                            parsed["adres"][:250],
                            parsed["miejscowosc"][:100],
                            parsed["kod_pocztowy"][:20],
                            rodzaj_str[:150],
                            "TAK" if is_ev else "NIE",
                            "TAK" if is_h2 else "NIE",
                            "TAK" if is_cng else "NIE",
                            "TAK" if is_lng else "NIE",
                            parsed["liczba_punktow"],
                            parsed["punkty_wolne"],
                            parsed["punkty_zajete"],
                            parsed["punkty_awaria"],
                            parsed["status_biezacy"][:150],
                            parsed["zlacza_opis"][:255],
                            moc_kw,
                            parsed["cennik"][:255],
                            parsed["godziny_otwarcia"][:250],
                            parsed["metody_platnosci"][:255],
                            parsed["autoryzacja"][:255],
                            parsed["telefon"][:50],
                            parsed["email"][:100],
                            parsed["www"][:200],
                            legal_str,
                            susp_str,
                            now_str,
                            eipa_url[:150]
                        ]

                        try:
                            cursor.insertRow(row_values)
                            saved_count += 1
                        except Exception as ins_err:
                            arcpy.AddWarning(f"Nie udało się zapisać stacji #{pid}: {ins_err}")

                created_fcs_with_titles.append((out_fc, current_fc_name, layer_title))
                arcpy.AddMessage(f"  • Zapisano {saved_count} stacji do warstwy: {current_fc_name}")

            # 8. Dodanie warstw do mapy z pełnymi polskimi nazwami w spisie treści
            for fc_path, _current_fc_name, layer_title in created_fcs_with_titles:
                if add_layer_to_map(fc_path, display_name=layer_title):
                    arcpy.AddMessage(f"Dodano/odświeżono warstwę '{layer_title}' na aktywnej mapie.")

            try:
                parameters[10].value = [item[0] for item in created_fcs_with_titles]
            except Exception:
                pass

            arcpy.AddMessage("=" * 60)
            arcpy.AddMessage(f"Zakończono pomyślnie! Utworzono {len(created_fcs_with_titles)} warstw w geobazie.")
            arcpy.AddMessage("=" * 60)
        finally:
            arcpy.ResetProgressor()
