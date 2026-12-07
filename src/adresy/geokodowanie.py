# -*- coding: utf-8 -*-
import arcpy
import os
import re
import json
import urllib.parse
from src.core.gdb import add_layer_to_map
from src.utils import HttpClient, ToolCancelled, check_for_updates, load_teryt_db


class GeokodowanieAdresuUUGImpl(object):
    """Narzędzie do wyszukiwania i lokalizacji adresów za pomocą Uniwersalnej Usługi Geokodowania (UUG) GUGiK.

    Obsługuje zarówno adresy ze strukturą ulic (np. "Wrocław, Mielecka 3"),
    jak i miejscowości bez wydzielonych ulic (np. "Królewskie Brzeziny 13").

    Endpoint usługi: https://services.gugik.gov.pl/uug?request=GetAddress&address={address}
    """

    UUG_BASE_URL = "https://services.gugik.gov.pl/uug"

    FIELDS_DEFINITION = [
        ["ADRES_WEJSCIOWY", "TEXT", "Adres wejściowy", 200],
        ["MIEJSCOWOSC", "TEXT", "Miejscowość", 100],
        ["CZESC_MIASTA", "TEXT", "Część miasta", 100],
        ["ULICA", "TEXT", "Ulica", 150],
        ["NUMER", "TEXT", "Numer porządkowy", 20],
        ["KOD_POCZTOWY", "TEXT", "Kod pocztowy", 10],
        ["WOJEWODZTWO", "TEXT", "Województwo", 60],
        ["POWIAT", "TEXT", "Powiat", 60],
        ["GMINA", "TEXT", "Gmina", 60],
        ["TERYT", "TEXT", "Kod TERYT gminy", 10],
        ["SIMC", "TEXT", "Kod SIMC miejscowości", 10],
        ["ULIC", "TEXT", "Kod ULIC ulicy", 10],
        ["DOKLADNOSC", "DOUBLE", "Dokładność dopasowania", None],
        ["DOKLADNOSC_MIASTO", "DOUBLE", "Dokładność – miejscowość", None],
        ["DOKLADNOSC_ULICA", "DOUBLE", "Dokładność – ulica", None],
        ["X_2180", "DOUBLE", "Współrzędna X (PL-1992)", None],
        ["Y_2180", "DOUBLE", "Współrzędna Y (PL-1992)", None],
        ["LICZBA_DOPASOWAN", "LONG", "Liczba dopasowań UUG", None],
    ]

    _ADMIN_PREFIX_RE = re.compile(
        r"^(?:powiat|pow\.|gmina\s+miejsko-wiejska|gmina\s+wiejska|gmina\s+miejska|"
        r"gmina|gm\.|miasto\s+na\s+prawach\s+powiatu|m\.\s*st\.|m\.|wojew[óo]dztwo|woj\.)\s+",
        re.IGNORECASE,
    )

    def getParameterInfo(self):
        param_table = arcpy.Parameter(
            displayName="Warstwa lub tabela z adresami",
            name="input_table",
            datatype=["DETable", "GPTableView", "GPFeatureLayer", "DEFeatureClass"],
            parameterType="Required",
            direction="Input"
        )

        param_field_city = arcpy.Parameter(
            displayName="Kolumna z miejscowością",
            name="city_field",
            datatype="Field",
            parameterType="Required",
            direction="Input"
        )
        param_field_city.parameterDependencies = [param_table.name]

        param_field_street = arcpy.Parameter(
            displayName="Kolumna z ulicą (opcjonalnie)",
            name="street_field",
            datatype="Field",
            parameterType="Optional",
            direction="Input"
        )
        param_field_street.parameterDependencies = [param_table.name]

        param_field_number = arcpy.Parameter(
            displayName="Kolumna z numerem porządkowym (opcjonalnie)",
            name="number_field",
            datatype="Field",
            parameterType="Optional",
            direction="Input"
        )
        param_field_number.parameterDependencies = [param_table.name]

        param_field_admin = arcpy.Parameter(
            displayName="Kolumna z gminą, powiatem lub kodem TERYT (opcjonalnie)",
            name="admin_field",
            datatype="Field",
            parameterType="Optional",
            direction="Input"
        )
        param_field_admin.parameterDependencies = [param_table.name]

        param_exact = arcpy.Parameter(
            displayName="Wymagaj dokładnego numeru porządkowego",
            name="exact_number",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_exact.value = True

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Required",
            direction="Input"
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        try:
            aprx = arcpy.mp.ArcGISProject("CURRENT")
            if aprx.defaultGeodatabase:
                param_out_ws.value = aprx.defaultGeodatabase
        except Exception:
            if arcpy.env.workspace:
                param_out_ws.value = arcpy.env.workspace

        param_out_name = arcpy.Parameter(
            displayName="Nazwa warstwy wynikowej",
            name="out_name",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_out_name.value = "Geokodowane_Adresy_UUG"

        teryt_cat = "Filtr obszaru TERYT (opcjonalnie)"

        param_filter_woj = arcpy.Parameter(
            displayName="Województwo (opcjonalnie)",
            name="filter_wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category=teryt_cat
        )
        try:
            db = load_teryt_db()
            if db and db.get("wojewodztwa"):
                param_filter_woj.filter.list = sorted(
                    f"{name} ({code})" for code, name in db["wojewodztwa"].items()
                )
        except Exception:
            pass

        param_filter_pow = arcpy.Parameter(
            displayName="Powiat (opcjonalnie)",
            name="filter_powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category=teryt_cat
        )

        param_filter_gmi = arcpy.Parameter(
            displayName="Gmina (opcjonalnie)",
            name="filter_gmina",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category=teryt_cat
        )

        param_derived = arcpy.Parameter(
            displayName="Wynikowa warstwa (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output"
        )

        return [
            param_table,        # 0
            param_field_city,   # 1 – miejscowość
            param_field_street, # 2 – ulica
            param_field_number, # 3 – numer
            param_field_admin,  # 4 – gmina / powiat / TERYT (opcjonalnie)
            param_exact,        # 5
            param_out_ws,       # 6
            param_out_name,     # 7
            param_filter_woj,   # 8 – filtr TERYT: województwo
            param_filter_pow,   # 9 – filtr TERYT: powiat
            param_filter_gmi,   # 10 – filtr TERYT: gmina
            param_derived       # 11
        ]

    def updateParameters(self, p):
        if not p:
            return

        if len(p) > 6 and not p[6].value:
            try:
                aprx = arcpy.mp.ArcGISProject("CURRENT")
                if aprx.defaultGeodatabase:
                    p[6].value = aprx.defaultGeodatabase
            except Exception:
                if arcpy.env.workspace:
                    p[6].value = arcpy.env.workspace

        if len(p) >= 11:
            db = load_teryt_db()
            if not db:
                return

            woj_dict = db.get("wojewodztwa", {})
            woj_list = sorted(f"{name} ({code})" for code, name in woj_dict.items())
            p[8].filter.list = woj_list

            woj_id = self._extract_dropdown_code(p[8].valueAsText) if p[8].value else None
            if woj_id and woj_id in db.get("powiaty", {}):
                pow_dict = db["powiaty"][woj_id]
                pow_list = sorted(f"{name} ({code})" for code, name in pow_dict.items())
                p[9].filter.list = pow_list
                if p[9].value and p[9].valueAsText not in pow_list:
                    p[9].value = None
                    p[10].value = None
            else:
                p[9].filter.list = []
                p[9].value = None
                p[10].filter.list = []
                p[10].value = None

            pow_id = self._extract_dropdown_code(p[9].valueAsText) if p[9].value else None
            if pow_id and pow_id in db.get("gminy", {}):
                gmi_dict = db["gminy"][pow_id]
                gmi_list = sorted(f"{name} ({code})" for code, name in gmi_dict.items())
                p[10].filter.list = gmi_list
                if p[10].value and p[10].valueAsText not in gmi_list:
                    p[10].value = None
            else:
                p[10].filter.list = []
                p[10].value = None

    def updateMessages(self, p):
        if not p or len(p) < 11:
            return
        if p[8].value or p[9].value or p[10].value:
            if not load_teryt_db():
                p[8].setWarningMessage(
                    "Brak lokalnego słownika TERYT (teryt.json). Filtr obszaru może nie zadziałać."
                )

    @staticmethod
    def _clean_val(val):
        if val is None:
            return ""
        s = str(val).strip()
        if s.lower() in ("<null>", "none", "null"):
            return ""
        return s

    @staticmethod
    def _trunc(val, max_len):
        if val is None:
            return None
        s = str(val).strip()
        if not s:
            return None
        return s[:max_len]

    @staticmethod
    def _safe_float(val):
        try:
            return float(val) if val is not None else None
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _extract_dropdown_code(val):
        if not val:
            return None
        s = str(val).strip()
        if s.startswith("(") or s == "#":
            return None
        m = re.search(r"\(([^()]+)\)\s*$", s)
        if m:
            return m.group(1).strip()
        return s

    @staticmethod
    def _to_uug_teryt(code):
        if not code:
            return None
        c = str(code).strip().split("_")[0]
        if c.isdigit() and len(c) in (2, 4, 6):
            return c
        return None

    @classmethod
    def _extract_row_teryt(cls, raw_val):
        """Próbuje wyłuskać 2-, 4- lub 6-cyfrowy kod TERYT z wartości wiersza (np. '080803_2', 80803.0, 'Skąpe (080803_2)')."""
        if raw_val is None:
            return None
        if isinstance(raw_val, float) and raw_val.is_integer():
            s = str(int(raw_val))
        else:
            s = str(raw_val).strip()
        if not s or s.lower() in ("<null>", "none", "null"):
            return None

        m_paren = re.search(r"\((\d{1,7}(?:_\d+)?)\)\s*$", s)
        if m_paren:
            s = m_paren.group(1)

        m = re.fullmatch(r"(\d{1,7})(?:_\d+)?", s)
        if not m:
            return None

        digits = m.group(1)
        if len(digits) == 7:
            digits = digits[:6]
        elif len(digits) in (1, 3, 5):
            digits = "0" + digits
        if len(digits) in (2, 4, 6):
            return digits
        return None

    @classmethod
    def _normalize_admin_name(cls, text):
        if not text:
            return ""
        s = " ".join(str(text).strip().lower().split())
        for _ in range(3):
            new_s = cls._ADMIN_PREFIX_RE.sub("", s).strip()
            if new_s == s:
                break
            s = new_s
        s = re.sub(r"\s*\([^)]*\)\s*$", "", s).strip()
        return s

    @classmethod
    def _build_admin_lookups(cls, db):
        gmi_map = {}
        pow_map = {}
        woj_map = {}
        if not db:
            return gmi_map, pow_map, woj_map

        for w_code, w_name in db.get("wojewodztwa", {}).items():
            t = cls._to_uug_teryt(w_code)
            key = cls._normalize_admin_name(w_name)
            if t and key:
                woj_map.setdefault(key, set()).add(t)

        for _, pows in db.get("powiaty", {}).items():
            for p_code, p_name in pows.items():
                t = cls._to_uug_teryt(p_code)
                key = cls._normalize_admin_name(p_name)
                if t and key:
                    pow_map.setdefault(key, set()).add(t)

        for _, gmis in db.get("gminy", {}).items():
            for g_code, g_name in gmis.items():
                t = cls._to_uug_teryt(g_code)
                key = cls._normalize_admin_name(g_name)
                if t and key:
                    gmi_map.setdefault(key, set()).add(t)

        return gmi_map, pow_map, woj_map

    @staticmethod
    def _more_specific_teryt(t1, t2):
        if not t1:
            return t2
        if not t2:
            return t1
        if t1.startswith(t2):
            return t1
        if t2.startswith(t1):
            return t2
        return None

    @classmethod
    def _resolve_filter(cls, row_admin_raw, global_teryt, lookups):
        """
        Zwraca krotkę (query_teryt, allowed_teryts, filter_norm_name, conflict_reason).
        - query_teryt: kod TERYT (2/4/6 cyfr) wysyłany w parametrze `teryt=` do UUG
        - allowed_teryts: zbiór dopuszczalnych kodów TERYT przy wieloznacznych nazwach gmin/powiatów
        - filter_norm_name: znormalizowana nazwa jednostki do fallbackowego filtrowania po `jednostka`
        - conflict_reason: opis konfliktu, jeśli filtr wiersza jest sprzeczny z globalnym filtrem TERYT
        """
        row_clean = cls._clean_val(row_admin_raw)
        if not row_clean:
            return global_teryt, None, None, None

        row_teryt = cls._extract_row_teryt(row_admin_raw)
        if row_teryt:
            if global_teryt:
                eff = cls._more_specific_teryt(row_teryt, global_teryt)
                if eff is None:
                    return None, None, None, f"TERYT z wiersza ({row_teryt}) nie pasuje do filtra ({global_teryt})"
                return eff, None, None, None
            return row_teryt, None, None, None

        norm_name = cls._normalize_admin_name(row_clean)
        if not norm_name:
            return global_teryt, None, None, None

        gmi_map, pow_map, woj_map = lookups
        all_cands = set()
        all_cands.update(gmi_map.get(norm_name, ()))
        all_cands.update(pow_map.get(norm_name, ()))
        all_cands.update(woj_map.get(norm_name, ()))

        if all_cands:
            if global_teryt:
                compat = {
                    eff for c in all_cands
                    for eff in (cls._more_specific_teryt(c, global_teryt),)
                    if eff is not None
                }
                if not compat:
                    return None, None, None, f"Jednostka '{row_clean}' nie leży w filtrze TERYT ({global_teryt})"
                cands = compat
            else:
                cands = all_cands

            if len(cands) == 1:
                only_code = next(iter(cands))
                return only_code, None, None, None

            return global_teryt, frozenset(cands), norm_name, None

        return global_teryt, None, norm_name, None

    @classmethod
    def _filter_candidates(cls, results, allowed_teryts, filter_norm_name):
        if not results:
            return []
        if not allowed_teryts and not filter_norm_name:
            return results

        matched = []
        for item in results:
            item_teryt = str(item.get("teryt") or "").strip()
            if allowed_teryts and item_teryt:
                if any(item_teryt.startswith(c) or c.startswith(item_teryt) for c in allowed_teryts):
                    matched.append(item)
                continue

            if filter_norm_name:
                woj, pow_val, gmi = cls._parse_jednostka(item.get("jednostka"))
                unit_norms = {cls._normalize_admin_name(u) for u in (woj, pow_val, gmi) if u}
                if filter_norm_name in unit_norms:
                    matched.append(item)
        return matched

    @staticmethod
    def _parse_jednostka(raw_jednostka):
        """Rozbija jednostkę administracyjną (np. '{Polska,dolnośląskie,Wrocław,Wrocław}') na (wojewodztwo, powiat, gmina)."""
        if not raw_jednostka:
            return None, None, None
        clean = str(raw_jednostka).strip().strip("{}")
        parts = [p.strip().strip('"').strip() for p in clean.split(",") if p.strip().strip('"').strip()]
        if not parts:
            return None, None, None
        if parts[0].lower() in ("polska", "poland"):
            parts = parts[1:]
        woj = parts[0] if len(parts) > 0 else None
        powiat = parts[1] if len(parts) > 1 else None
        gmina = parts[2] if len(parts) > 2 else None
        return woj, powiat, gmina

    def _build_address_string(self, city, street, number):
        """Buduje pełną frazę adresu z osobnych pól, obsługując brak ulicy.

        Przykłady:
          - miejscowość + ulica + numer  → "Wrocław, Mielecka 3"
          - miejscowość + numer (brak ulicy) → "Królewskie Brzeziny 13"
          - miejscowość + ulica (brak numeru) → "Wrocław, Mielecka"
          - sama miejscowość                 → "Wrocław"
        """
        city = self._clean_val(city)
        street = self._clean_val(street)
        number = self._clean_val(number)

        if not city:
            return None

        if street:
            street_with_num = f"{street} {number}" if number else street
            return f"{city}, {street_with_num}"
        elif number:
            return f"{city} {number}"
        else:
            return city

    def _query_uug(self, address, exact_number=1, teryt=None, limit=None):
        """Wysyła zapytanie do usługi UUG (GetAddress) i zwraca listę dopasowań."""
        params = {
            "request": "GetAddress",
            "address": address,
        }
        if exact_number is not None:
            params["exact_number"] = str(int(exact_number))
        if teryt:
            params["teryt"] = str(teryt)
        if limit is not None:
            params["limit"] = str(int(limit))

        url = f"{self.UUG_BASE_URL}?{urllib.parse.urlencode(params)}"
        resp_text = HttpClient.fetch_text(url, timeout=30)

        try:
            data = json.loads(resp_text)
        except json.JSONDecodeError:
            return []

        if not isinstance(data, dict):
            return []

        results = []
        raw_results = data.get("results", {})
        if isinstance(raw_results, dict):
            for key in sorted(raw_results.keys(), key=lambda k: (0, int(k)) if str(k).isdigit() else (1, str(k))):
                item = raw_results[key]
                if isinstance(item, dict):
                    results.append(item)
        return results

    def execute(self, p, messages):
        check_for_updates(messages)
        input_table = p[0].value
        city_field = p[1].valueAsText
        street_field = p[2].valueAsText
        number_field = p[3].valueAsText
        admin_field = p[4].valueAsText
        exact_number = bool(p[5].value) if p[5].value is not None else True

        out_ws = p[6].valueAsText
        raw_out_name = p[7].valueAsText

        filter_woj_text = p[8].valueAsText if len(p) > 8 else None
        filter_pow_text = p[9].valueAsText if len(p) > 9 else None
        filter_gmi_text = p[10].valueAsText if len(p) > 10 else None

        global_teryt = (
            self._to_uug_teryt(self._extract_dropdown_code(filter_gmi_text))
            or self._to_uug_teryt(self._extract_dropdown_code(filter_pow_text))
            or self._to_uug_teryt(self._extract_dropdown_code(filter_woj_text))
        )

        safe_name = re.sub(r'[^\w]', '_', raw_out_name)
        if safe_name and safe_name[0].isdigit():
            safe_name = "L_" + safe_name
        out_name = arcpy.ValidateTableName(safe_name, out_ws)
        out_fc = os.path.join(out_ws, out_name)

        sr_2180 = arcpy.SpatialReference(2180)
        errors = []

        # --- Weryfikacja danych wejściowych i odczyt adresów ---
        if not input_table or not city_field:
            arcpy.AddError("Wskaż tabelę wejściową oraz kolumnę zawierającą nazwę miejscowości.")
            return

        read_fields = [city_field]
        street_idx = None
        number_idx = None
        admin_idx = None

        if street_field:
            street_idx = len(read_fields)
            read_fields.append(street_field)
        if number_field:
            number_idx = len(read_fields)
            read_fields.append(number_field)
        if admin_field:
            admin_idx = len(read_fields)
            read_fields.append(admin_field)

        addresses = []
        with arcpy.da.SearchCursor(input_table, read_fields) as cur:
            for row in cur:
                city_val = str(row[0]).strip() if row[0] is not None else ""
                street_val = str(row[street_idx]).strip() if street_idx is not None and row[street_idx] is not None else ""
                raw_num = row[number_idx] if number_idx is not None else None
                if raw_num is None:
                    number_val = ""
                elif isinstance(raw_num, float) and raw_num.is_integer():
                    number_val = str(int(raw_num))
                else:
                    number_val = str(raw_num).strip()

                raw_admin_val = row[admin_idx] if admin_idx is not None else None
                addr = self._build_address_string(city_val, street_val, number_val)
                if addr:
                    addresses.append((addr, raw_admin_val))

        if not addresses:
            arcpy.AddError("Wskazana tabela nie zawiera żadnych poprawnych adresów do przetworzenia.")
            return

        total = len(addresses)
        arcpy.AddMessage(f"Wczytano adresów do geokodowania: {total}.")
        if global_teryt:
            arcpy.AddMessage(f"Aktywny filtr obszaru TERYT: {global_teryt}")
        if admin_field:
            arcpy.AddMessage(f"Aktywna kolumna jednostki administracyjnej / TERYT: {admin_field}")

        lookups = self._build_admin_lookups(load_teryt_db() if admin_field else None)

        # --- Utworzenie warstwy wynikowej ---
        fc_created_now = not arcpy.Exists(out_fc)
        if fc_created_now:
            arcpy.CreateFeatureclass_management(out_ws, out_name, "POINT", spatial_reference=sr_2180)
            arcpy.management.AddFields(out_fc, self.FIELDS_DEFINITION)
        else:
            existing_fields = {f.name.upper() for f in arcpy.ListFields(out_fc)}
            missing_defs = [f for f in self.FIELDS_DEFINITION if f[0].upper() not in existing_fields]
            if missing_defs:
                arcpy.management.AddFields(out_fc, missing_defs)

        field_names = [f[0] for f in self.FIELDS_DEFINITION]
        insert_fields = ["SHAPE@"] + field_names

        arcpy.SetProgressor("step", "Lokalizowanie adresów w usłudze UUG GUGiK...", 0, total, 1)

        inserted_count = 0
        skipped_count = 0
        ambiguous_count = 0
        cancelled = False
        addr_cache = {}

        try:
            with arcpy.da.InsertCursor(out_fc, insert_fields) as cursor:
                for idx, (addr, raw_admin_val) in enumerate(addresses, start=1):
                    if HttpClient.is_cancelled():
                        cancelled = True
                        arcpy.AddWarning("Przetwarzanie zostało przerwane przez użytkownika.")
                        break

                    arcpy.SetProgressorLabel(f"Lokalizowanie adresu [{idx}/{total}]: {addr[:60]}...")

                    query_teryt, allowed_teryts, filter_norm_name, conflict = self._resolve_filter(
                        raw_admin_val, global_teryt, lookups
                    )
                    if conflict:
                        arcpy.AddWarning(f"  Pominięto '{addr}': {conflict}")
                        skipped_count += 1
                        arcpy.SetProgressorPosition(idx)
                        continue

                    use_limit = 100 if (allowed_teryts or filter_norm_name) else None
                    cache_key = (addr, int(exact_number), query_teryt or "", use_limit)
                    if cache_key in addr_cache:
                        results = addr_cache[cache_key]
                    else:
                        try:
                            results = self._query_uug(
                                addr,
                                exact_number=int(exact_number),
                                teryt=query_teryt,
                                limit=use_limit,
                            )
                            addr_cache[cache_key] = results
                        except ToolCancelled:
                            cancelled = True
                            arcpy.AddWarning("Przetwarzanie zostało przerwane przez użytkownika.")
                            break
                        except Exception as e:
                            errors.append(f"Błąd zapytania do usługi dla adresu '{addr}': {e}")
                            skipped_count += 1
                            arcpy.SetProgressorPosition(idx)
                            continue

                    filtered = self._filter_candidates(results, allowed_teryts, filter_norm_name)
                    if not filtered:
                        ctx_note = f" (filtr: {raw_admin_val or global_teryt})" if (raw_admin_val or global_teryt) else ""
                        arcpy.AddWarning(f"  Nie odnaleziono adresu w bazie: {addr}{ctx_note}")
                        skipped_count += 1
                        arcpy.SetProgressorPosition(idx)
                        continue

                    num_matches = len(filtered)
                    if num_matches > 1:
                        ambiguous_count += 1

                    # Pobranie najlepiej dopasowanego wyniku (pierwszy element)
                    item = filtered[0]

                    x_str = item.get("x")
                    y_str = item.get("y")
                    if x_str is None or y_str is None or x_str == "" or y_str == "":
                        arcpy.AddWarning(f"  Brak współrzędnych w odpowiedzi usługi dla adresu: {addr}")
                        skipped_count += 1
                        arcpy.SetProgressorPosition(idx)
                        continue

                    try:
                        x = float(x_str)
                        y = float(y_str)
                    except (ValueError, TypeError):
                        arcpy.AddWarning(f"  Niepoprawny format współrzędnych geograficznych dla adresu: {addr}")
                        skipped_count += 1
                        arcpy.SetProgressorPosition(idx)
                        continue

                    try:
                        point = arcpy.PointGeometry(arcpy.Point(x, y), sr_2180)
                        woj, pow_val, gmi = self._parse_jednostka(item.get("jednostka"))

                        row_vals = [
                            point,
                            self._trunc(addr, 200),                               # ADRES_WEJSCIOWY
                            self._trunc(item.get("city"), 100),                   # MIEJSCOWOSC
                            self._trunc(item.get("citypart"), 100),               # CZESC_MIASTA
                            self._trunc(item.get("street"), 150),                 # ULICA
                            self._trunc(item.get("number"), 20),                  # NUMER
                            self._trunc(item.get("code"), 10),                    # KOD_POCZTOWY
                            self._trunc(woj, 60),                                 # WOJEWODZTWO
                            self._trunc(pow_val, 60),                             # POWIAT
                            self._trunc(gmi, 60),                                 # GMINA
                            self._trunc(item.get("teryt"), 10),                   # TERYT
                            self._trunc(item.get("simc"), 10),                    # SIMC
                            self._trunc(item.get("ulic"), 10),                    # ULIC
                            self._safe_float(item.get("accuracy")),               # DOKLADNOSC
                            self._safe_float(item.get("city_accuracy")),          # DOKLADNOSC_MIASTO
                            self._safe_float(item.get("street_accuracy")),        # DOKLADNOSC_ULICA
                            x,                                                    # X_2180
                            y,                                                    # Y_2180
                            num_matches,                                          # LICZBA_DOPASOWAN
                        ]
                        cursor.insertRow(row_vals)
                        inserted_count += 1
                    except Exception as ins_err:
                        errors.append(f"Nie udało się zapisać punktu dla adresu '{addr}': {ins_err}")

                    arcpy.SetProgressorPosition(idx)

            arcpy.AddMessage(f"Pomyślnie zlokalizowano i zapisano punktów: {inserted_count}.")
            if skipped_count:
                arcpy.AddWarning(f"Nie odnaleziono lokalizacji dla {skipped_count} adresów.")
            if ambiguous_count:
                arcpy.AddWarning(
                    f"Dla {ambiguous_count} adresów usługa UUG zwróciła więcej niż 1 dopasowanie "
                    f"(kolumna LICZBA_DOPASOWAN > 1). Aby zawęzić wyniki, wskaż kolumnę gminy/powiatu/TERYT "
                    f"lub ustaw filtr obszaru TERYT."
                )

            if inserted_count > 0:
                arcpy.SetProgressorLabel("Dodawanie i odświeżanie warstwy na aktywnej mapie...")
                add_layer_to_map(out_fc)
                if len(p) > 11:
                    p[11].value = out_fc
            elif fc_created_now:
                try:
                    arcpy.management.Delete(out_fc)
                except Exception:
                    pass
        finally:
            arcpy.ResetProgressor()

        if errors:
            arcpy.AddWarning(f"--- Podsumowanie ostrzeżeń i błędów ({len(errors)}) ---")
            for err in errors:
                arcpy.AddWarning(f"  • {err}")

        if not cancelled:
            if inserted_count == 0:
                arcpy.AddError("Nie odnaleziono lokalizacji dla żadnego ze wskazanych adresów.")
            elif skipped_count > 0 or errors:
                arcpy.AddMessage("Przetwarzanie zakończone z ostrzeżeniami (zlokalizowano dostępne adresy).")
            else:
                arcpy.AddMessage("Przetwarzanie zakończone pomyślnie!")
