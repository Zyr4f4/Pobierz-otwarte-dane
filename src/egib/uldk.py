# -*- coding: utf-8 -*-
import arcpy
import os
import re
import urllib.error
import urllib.parse
from src.core.gdb import add_layer_to_map
from src.utils import HttpClient, load_teryt_db, ToolCancelled, check_for_updates


def extract_id(val):
    if not val:
        return None
    s = str(val).strip()
    if s.startswith("(") or s == "#":
        return None
    if "(" in s and ")" in s:
        return s.split("(")[-1].split(")")[0].strip()
    return s.strip()


_SHEET_PARCEL_RE = re.compile(
    r"^(?P<unit>\d{6}_\d)\.(?P<obr>\d{4})\.(?P<sheet>(?:(?P<prefix>AR|AM)_?(?P<num>\d+))|(?P<bare_num>\d+))\.(?P<nr>[^.]+)$",
    re.IGNORECASE,
)


def _split_query_items(raw_text):
    if not raw_text:
        return []
    return [part.strip() for part in re.split(r"[,;\r\n]+", str(raw_text)) if part.strip()]


def _normalize_parcel_token(raw_item):
    s = re.sub(r"\b(AR|AM)\s+(\d+)\b", r"\1_\2", str(raw_item).strip(), flags=re.IGNORECASE)
    clean = re.sub(r"\s+", "", s)
    if "." in clean:
        prefix_part, last_part = clean.rsplit(".", 1)
        return f"{prefix_part}.{last_part.replace('-', '/')}"
    return clean.replace("-", "/")


def _lookup_obreb_name(db, obr_teryt):
    if not db or not obr_teryt or "." not in obr_teryt:
        return None
    obreby = db.get("obreby")
    if not isinstance(obreby, dict):
        return None
    unit_code = obr_teryt.split(".", 1)[0]
    candidate_units = [unit_code]
    if unit_code.endswith(("_4", "_5")):
        candidate_units.append(f"{unit_code[:-1]}3")
    for u_key in candidate_units:
        unit_obreby = obreby.get(u_key)
        if isinstance(unit_obreby, dict) and obr_teryt in unit_obreby:
            return unit_obreby[obr_teryt]
    return None


def _normalize_obreb_label(name):
    if not name:
        return ""
    s = str(name).strip().lower()
    s = re.sub(r"^(?:miasto\s+|m\.\s*|obr[eę]b\s+)", "", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip()


def _is_same_locality_numbered_obreb(orig_name, candidate_name, sheet_num):
    if candidate_name is None or str(candidate_name).strip() == "":
        return True
    if not orig_name:
        return False
    norm_orig = _normalize_obreb_label(orig_name)
    norm_cand = _normalize_obreb_label(candidate_name)
    if not norm_orig:
        return False
    if norm_cand == norm_orig:
        return True
    return bool(re.match(rf"^{re.escape(norm_orig)}[\s\-_]+0*{int(sheet_num)}$", norm_cand))


def build_parcel_fallback_candidates(parcel_id, db=None):
    """Buduje bezpieczną listę alternatywnych identyfikatorów działki ULDK dla formatów arkuszowych."""
    m = _SHEET_PARCEL_RE.match(str(parcel_id or "").strip())
    if not m:
        return []

    unit = m.group("unit")
    obr = m.group("obr")
    prefix = m.group("prefix")
    sheet_num_str = m.group("num") or m.group("bare_num")
    nr = m.group("nr")

    candidates = []
    seen = {parcel_id}

    def _add(cand_id, kind, meta=None):
        if cand_id not in seen:
            seen.add(cand_id)
            candidates.append((cand_id, kind, meta or {}))

    if prefix:
        up_prefix = prefix.upper()
        _add(f"{unit}.{obr}.{up_prefix}_{sheet_num_str}.{nr}", "sheet_prefix")
        alt_prefix = "AM" if up_prefix == "AR" else "AR"
        _add(f"{unit}.{obr}.{alt_prefix}_{sheet_num_str}.{nr}", "sheet_prefix")
    else:
        _add(f"{unit}.{obr}.AR_{sheet_num_str}.{nr}", "sheet_prefix")
        _add(f"{unit}.{obr}.AM_{sheet_num_str}.{nr}", "sheet_prefix")

    sheet_num_int = int(sheet_num_str)
    if obr == "0001" and 1 <= sheet_num_int <= 9999:
        target_obr = f"{sheet_num_int:04d}"
        target_obr_teryt = f"{unit}.{target_obr}"
        target_id = f"{target_obr_teryt}.{nr}"
        orig_name = _lookup_obreb_name(db, f"{unit}.{obr}") if db else None
        same_obreb = (target_obr == obr)
        if same_obreb:
            _add(
                target_id,
                "sheet_to_obreb",
                {"orig_name": orig_name, "sheet_num": sheet_num_int, "same_obreb": True},
            )
        elif db and isinstance(db.get("obreby"), dict) and db.get("obreby"):
            target_name = _lookup_obreb_name(db, target_obr_teryt)
            if _is_same_locality_numbered_obreb(orig_name, target_name, sheet_num_int):
                _add(
                    target_id,
                    "sheet_to_obreb",
                    {"orig_name": orig_name, "sheet_num": sheet_num_int, "same_obreb": False},
                )

    return candidates


class PobierzDzialkeULDKImpl(object):
    def getParameterInfo(self):
        param_method = arcpy.Parameter(
            displayName="Metoda wyszukiwania",
            name="search_method",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_method.filter.list = [
            "Kliknięcie na mapie",
            "Identyfikator TERYT",
            "Kaskadowy wybór z listy (Woj -> Pow -> Gmi -> Obr)"
        ]
        param_method.value = "Kaskadowy wybór z listy (Woj -> Pow -> Gmi -> Obr)"

        param_typ = arcpy.Parameter(
            displayName="Typ pobieranego obiektu",
            name="typ_obiektu",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_typ.filter.list = ["Działka", "Obręb", "Gmina", "Powiat", "Województwo"]
        param_typ.value = "Działka"

        param_point = arcpy.Parameter(
            displayName="Wskaż obiekt na mapie (ołówek)",
            name="click_points",
            datatype="GPFeatureRecordSetLayer",
            parameterType="Optional",
            direction="Input"
        )
        param_point.filter.list = ["Point"]

        param_id = arcpy.Parameter(
            displayName="Identyfikator TERYT (np. 141201_1.0001.1867/2 lub 141201_1). Kolejne obiekty oddziel przecinkiem.",
            name="parcel_id",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )

        param_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_woj.filter.list = ["(Ładowanie słownika...)"]

        param_pow = arcpy.Parameter(
            displayName="Powiat",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_pow.filter.list = ["(Ładowanie słownika...)"]

        param_gmi = arcpy.Parameter(
            displayName="Gmina",
            name="gmina",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_gmi.filter.list = ["(Ładowanie słownika...)"]

        param_obr = arcpy.Parameter(
            displayName="Obręb",
            name="obreb",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_obr.filter.list = ["(Ładowanie słownika...)"]

        param_dz_nr = arcpy.Parameter(
            displayName="Arkusz + Numer działki np. AR_6.1/7 lub 123/4",
            name="dzialka_nr",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Required",
            direction="Input"
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        try:
            if arcpy.env.workspace:
                param_out_ws.value = arcpy.env.workspace
        except Exception:
            pass

        param_out_name = arcpy.Parameter(
            displayName="Nazwa warstwy (istniejącej lub nowej)",
            name="out_name",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_out_name.value = "Pobrane_Obiekty_ULDK"

        param_derived = arcpy.Parameter(
            displayName="Wynikowa warstwa (Ukryta)",
            name="out_layer",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output"
        )

        return [
            param_method, param_typ, param_point, param_id,
            param_woj, param_pow, param_gmi, param_obr, param_dz_nr,
            param_out_ws, param_out_name, param_derived
        ]

    def updateParameters(self, p):
        if not p or not p[0].value:
            return

        method = p[0].valueAsText
        is_click = (method == "Kliknięcie na mapie")
        is_teryt = (method == "Identyfikator TERYT")
        is_list = (method == "Kaskadowy wybór z listy (Woj -> Pow -> Gmi -> Obr)")

        p[2].enabled = is_click
        p[3].enabled = is_teryt
        p[4].enabled = is_list
        p[5].enabled = is_list
        p[6].enabled = is_list
        p[7].enabled = is_list

        p[8].enabled = is_list and p[1].valueAsText == "Działka"

        if is_list:
            db = load_teryt_db()
            if not db:
                return

            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])
            if p[4].filter.list != woj_list:
                p[4].filter.list = woj_list

            woj_id = extract_id(p[4].valueAsText)

            pow_list = []
            if woj_id and woj_id in db.get("powiaty", {}):
                pow_list = sorted([f"{v} ({k})" for k, v in db["powiaty"][woj_id].items()])

            if p[5].filter.list != pow_list:
                p[5].filter.list = pow_list
                if p[5].valueAsText and p[5].valueAsText not in pow_list:
                    p[5].value = None

            pow_id = extract_id(p[5].valueAsText)

            gmi_list = []
            if pow_id and pow_id in db.get("gminy", {}):
                gmi_list = sorted([f"{v} ({k})" for k, v in db["gminy"][pow_id].items()])

            if p[6].filter.list != gmi_list:
                p[6].filter.list = gmi_list
                if p[6].valueAsText and p[6].valueAsText not in gmi_list:
                    p[6].value = None

            gmi_id = extract_id(p[6].valueAsText)

            obr_list = []
            if gmi_id and gmi_id in db.get("obreby", {}):
                obr_list = sorted([f"{v} ({k})" for k, v in db["obreby"][gmi_id].items()])

            if p[7].filter.list != obr_list:
                p[7].filter.list = obr_list
                if p[7].valueAsText and p[7].valueAsText not in obr_list:
                    p[7].value = None

    def updateMessages(self, p):
        if not p or not p[0].value:
            return
        method = p[0].valueAsText
        is_teryt = (method == "Identyfikator TERYT")
        is_list = (method == "Kaskadowy wybór z listy (Woj -> Pow -> Gmi -> Obr)")

        if is_list and p[1].valueAsText == "Działka" and p[8].valueAsText:
            pattern_nr = re.compile(r"^(?:[a-zA-Z0-9_-]+\.)?[0-9]+[a-zA-Z0-9_]*(?:[/-][0-9]+[a-zA-Z0-9_]*)*$")
            invalid_nrs = []
            for item in _split_query_items(p[8].valueAsText):
                norm_item = re.sub(r"\b(AR|AM)\s+(\d+)\b", r"\1_\2", item, flags=re.IGNORECASE)
                val = re.sub(r"\s+", "", norm_item)
                if val and not pattern_nr.match(val):
                    invalid_nrs.append(item)
            if invalid_nrs:
                p[8].setErrorMessage(f"Wykryto błędny numer działki: {', '.join(invalid_nrs)} (poprawny format to np. 123, 123/4 lub AR_6.1/7)")
            else:
                p[8].clearMessage()
        else:
            p[8].clearMessage()

        if is_teryt and p[3].valueAsText:
            pattern_teryt = re.compile(r"^\d{2,8}(?:_\d)?(?:\.\d{4})?(?:\.(?:[a-zA-Z0-9_-]+\.)?[0-9]+[a-zA-Z0-9_]*(?:[/-][0-9]+[a-zA-Z0-9_]*)*)?$")
            invalid_ids = []
            for item in _split_query_items(p[3].valueAsText):
                norm_item = re.sub(r"\b(AR|AM)\s+(\d+)\b", r"\1_\2", item, flags=re.IGNORECASE)
                val = re.sub(r"\s+", "", norm_item)
                if val and not pattern_teryt.match(val):
                    invalid_ids.append(item)
            if invalid_ids:
                p[3].setErrorMessage(f"Wykryto błędny identyfikator TERYT: {', '.join(invalid_ids)} (poprawny format to np. 141201_1.0001.1867/2)")
            else:
                p[3].clearMessage()
        else:
            p[3].clearMessage()

        if is_list:
            if not load_teryt_db():
                p[4].setErrorMessage("Błąd: Plik 'slownik_teryt.json' nie został odnaleziony!")
            else:
                p[4].clearMessage()
        else:
            p[4].clearMessage()

    def execute(self, p, messages):
        check_for_updates(messages)
        messages.addMessage("--- Uruchomiono pobieranie ULDK ---")
        method = p[0].valueAsText
        typ_obiektu = p[1].valueAsText
        point_fs = p[2].value
        parcel_id = p[3].valueAsText

        woj_id = extract_id(p[4].valueAsText)
        pow_id = extract_id(p[5].valueAsText)
        gmi_id = extract_id(p[6].valueAsText)
        obr_id = extract_id(p[7].valueAsText)
        dz_nr_val = p[8].valueAsText

        out_ws = p[9].valueAsText
        raw_out_name = p[10].valueAsText

        safe_name = re.sub(r'[^\w]', '_', raw_out_name)
        if safe_name and safe_name[0].isdigit():
            safe_name = "L_" + safe_name

        out_name = arcpy.ValidateTableName(safe_name, out_ws)
        if out_name != raw_out_name:
            messages.addMessage(f"Skorygowano nazwę warstwy do: '{out_name}'")

        out_fc = os.path.join(out_ws, out_name)
        url_base = "https://uldk.gugik.gov.pl/"
        sr_2180 = arcpy.SpatialReference(2180)

        api_map = {
            "Działka": ("Parcel", "id,wojewodztwo,powiat,gmina,obreb,numer,geom_wkt"),
            "Obręb": ("Region", "id,wojewodztwo,powiat,gmina,nazwa,geom_wkt"),
            "Gmina": ("Commune", "id,wojewodztwo,powiat,nazwa,geom_wkt"),
            "Powiat": ("County", "id,wojewodztwo,nazwa,geom_wkt"),
            "Województwo": ("Voivodeship", "id,nazwa,geom_wkt")
        }
        api_endpoint, result_param = api_map[typ_obiektu]

        processed_ids = set()
        full_extent = None
        errors = []
        not_found_items = []
        fallback_notes = []
        teryt_db = None
        stats = {"existing_skipped": 0}
        fc_created_now = not arcpy.Exists(out_fc)

        if fc_created_now:
            arcpy.CreateFeatureclass_management(out_ws, out_name, "POLYGON", spatial_reference=sr_2180)
            arcpy.management.AddFields(out_fc, [
                ["ID_TERYT", "TEXT", "ID_TERYT", 50], ["TYP_OBIEKTU", "TEXT", "TYP_OBIEKTU", 20],
                ["WOJEWODZTWO", "TEXT", "WOJ", 50], ["POWIAT", "TEXT", "POW", 50],
                ["GMINA", "TEXT", "GMI", 50], ["OBREB", "TEXT", "OBR", 50],
                ["NUMER_DZIALKI", "TEXT", "NUMER", 20], ["NAZWA", "TEXT", "NAZWA", 100]
            ])
        else:
            try:
                with arcpy.da.SearchCursor(out_fc, ["ID_TERYT"]) as search_cursor:
                    for row in search_cursor:
                        if row[0]:
                            processed_ids.add(str(row[0]).strip())
                messages.addMessage(f"Wczytano {len(processed_ids)} wcześniej pobranych obiektów z warstwy.")
            except Exception as e:
                arcpy.AddError(f"Warstwa istnieje, ale ma nieprawidłową strukturę: {e}")
                return

        initial_count = len(processed_ids)
        insert_fields = ["SHAPE@", "ID_TERYT", "TYP_OBIEKTU", "WOJEWODZTWO", "POWIAT", "GMINA", "OBREB", "NUMER_DZIALKI", "NAZWA"]

        queries = []
        if method == "Kliknięcie na mapie":
            if not point_fs:
                return arcpy.AddError("Proszę wskazać punkt na mapie.")
            with arcpy.da.SearchCursor(point_fs, ["SHAPE@"]) as s_cur:
                for row in s_cur:
                    g = row[0]
                    if not g:
                        continue
                    sr_g = getattr(g, "spatialReference", None)
                    if sr_g and getattr(sr_g, "name", "Unknown") != "Unknown" and getattr(sr_g, "factoryCode", 0) != 2180:
                        try:
                            g = g.projectAs(sr_2180)
                        except Exception as proj_err:
                            return arcpy.AddError(f"Nie można przeliczyć współrzędnych punktu do EPSG:2180: {proj_err}")
                    pt = g.firstPoint if hasattr(g, "firstPoint") and g.firstPoint else g.centroid
                    if pt and pt.X is not None and pt.Y is not None:
                        xy = f"{pt.X},{pt.Y}"
                        qs = urllib.parse.urlencode({"request": f"Get{api_endpoint}ByXY", "xy": xy, "result": result_param})
                        queries.append((f"{url_base}?{qs}", f"Punkt ({xy})"))

        elif method == "Identyfikator TERYT":
            if not parcel_id:
                return arcpy.AddError("Proszę podać identyfikator.")
            if typ_obiektu == "Działka":
                teryt_db = load_teryt_db()
            for p_id in _split_query_items(parcel_id):
                clean_id = _normalize_parcel_token(p_id)
                if clean_id:
                    qs = urllib.parse.urlencode({"request": f"Get{api_endpoint}ById", "id": clean_id, "result": result_param})
                    queries.append((f"{url_base}?{qs}", clean_id))

        elif method == "Kaskadowy wybór z listy (Woj -> Pow -> Gmi -> Obr)":
            db = load_teryt_db()
            if not db:
                return arcpy.AddError("Nie udało się załadować bazy slownik_teryt.json!")
            teryt_db = db

            if typ_obiektu == "Działka":
                if not obr_id or not dz_nr_val:
                    return arcpy.AddError("Do pobrania działek niezbędne jest wybranie obrębu oraz numeru działki.")
                for nr in _split_query_items(dz_nr_val):
                    clean_nr = _normalize_parcel_token(nr)
                    if clean_nr:
                        qs = urllib.parse.urlencode({"request": "GetParcelById", "id": f"{obr_id}.{clean_nr}", "result": result_param})
                        queries.append((f"{url_base}?{qs}", nr))
            else:
                to_fetch = []
                if typ_obiektu == "Województwo":
                    if woj_id:
                        to_fetch.append((woj_id, p[4].valueAsText))
                    else:
                        for k, v in db.get("wojewodztwa", {}).items():
                            to_fetch.append((k, v))
                elif typ_obiektu == "Powiat":
                    if pow_id:
                        to_fetch.append((pow_id, p[5].valueAsText))
                    elif woj_id:
                        for k, v in db.get("powiaty", {}).get(woj_id, {}).items():
                            to_fetch.append((k, v))
                    else:
                        for w_id, pow_dict in db.get("powiaty", {}).items():
                            for k, v in pow_dict.items():
                                to_fetch.append((k, v))
                elif typ_obiektu == "Gmina":
                    if gmi_id:
                        to_fetch.append((gmi_id, p[6].valueAsText))
                    elif pow_id:
                        for k, v in db.get("gminy", {}).get(pow_id, {}).items():
                            to_fetch.append((k, v))
                    elif woj_id:
                        for cur_pow in db.get("powiaty", {}).get(woj_id, {}).keys():
                            for k, v in db.get("gminy", {}).get(cur_pow, {}).items():
                                to_fetch.append((k, v))
                    else:
                        for cur_pow, gmi_dict in db.get("gminy", {}).items():
                            for k, v in gmi_dict.items():
                                to_fetch.append((k, v))
                elif typ_obiektu == "Obręb":
                    if obr_id:
                        to_fetch.append((obr_id, p[7].valueAsText))
                    elif gmi_id:
                        for k, v in db.get("obreby", {}).get(gmi_id, {}).items():
                            to_fetch.append((k, v))
                    elif pow_id:
                        for cur_gmi in db.get("gminy", {}).get(pow_id, {}).keys():
                            for k, v in db.get("obreby", {}).get(cur_gmi, {}).items():
                                to_fetch.append((k, v))
                    else:
                        return arcpy.AddError("Aby pobrać obręby, wskaż co najmniej powiat lub gminę.")

                for unit_id, unit_name in to_fetch:
                    clean_id = str(unit_id).strip().replace(" ", "")
                    qs = urllib.parse.urlencode({"request": f"Get{api_endpoint}ById", "id": clean_id, "result": result_param})
                    queries.append((f"{url_base}?{qs}", f"{unit_name} ({clean_id})"))

        total_queries = len(queries)
        if total_queries == 0:
            return arcpy.AddWarning("Brak obiektów spełniających podane kryteria do odpytania.")

        total_steps = total_queries + 1
        current_step = 0
        arcpy.SetProgressor("step", f"Pobieranie obiektów ULDK (0/{total_queries})...", 0, total_steps, 1)
        cancelled = False

        try:
            with arcpy.da.InsertCursor(out_fc, insert_fields) as cursor:
                for idx, (url, item_label) in enumerate(queries, start=1):
                    if HttpClient.is_cancelled():
                        cancelled = True
                        arcpy.AddWarning("Przerwano przez użytkownika.")
                        break

                    arcpy.SetProgressorLabel(f"Pobieranie z ULDK [{idx}/{total_queries}]: {item_label}")
                    full_extent = self.fetch_and_insert(
                        url,
                        cursor,
                        processed_ids,
                        full_extent,
                        sr_2180,
                        typ_obiektu,
                        errors,
                        item_label,
                        not_found_items=not_found_items,
                        stats=stats,
                        fallback_notes=fallback_notes,
                        teryt_db=teryt_db,
                    )
                    current_step += 1
                    arcpy.SetProgressorPosition(current_step)
        except ToolCancelled:
            cancelled = True
            arcpy.AddWarning("Przerwano przez użytkownika.")

        try:
            added_count = len(processed_ids) - initial_count
            has_any_valid = added_count > 0 or stats["existing_skipped"] > 0

            if added_count > 0 or initial_count > 0:
                arcpy.SetProgressorLabel("Aktualizacja widoku mapy...")
                add_layer_to_map(out_fc)
                try:
                    aprx = arcpy.mp.ArcGISProject("CURRENT")
                    active_view = aprx.activeView

                    if full_extent and active_view and hasattr(active_view, "camera"):
                        bx = (full_extent.XMax - full_extent.XMin) * 0.1 or 10
                        by = (full_extent.YMax - full_extent.YMin) * 0.1 or 10
                        full_extent.XMin -= bx
                        full_extent.YMin -= by
                        full_extent.XMax += bx
                        full_extent.YMax += by
                        active_view.camera.setExtent(full_extent)
                except Exception as e:
                    errors.append(f"Aktualizacja widoku mapy: {e}")

                if len(p) > 11:
                    p[11].value = out_fc
            elif fc_created_now:
                try:
                    arcpy.management.Delete(out_fc)
                except Exception:
                    pass

            arcpy.SetProgressorPosition(total_steps)
        finally:
            arcpy.ResetProgressor()

        for note in fallback_notes:
            messages.addMessage(note)

        if has_any_valid:
            if added_count > 0:
                messages.addMessage(f"Dodano {added_count} nowych obiektów.")
            else:
                messages.addMessage(
                    f"Wszystkie znalezione obiekty ({stats['existing_skipped']}) znajdowały się już w warstwie."
                )
            if not_found_items:
                messages.addWarningMessage(
                    f"Brak {len(not_found_items)} z {total_queries} wskazanych obiektów w bazie ULDK: {', '.join(not_found_items)}."
                )
            if errors:
                messages.addWarningMessage(f"--- Raport błędów i ostrzeżeń ({len(errors)}) ---")
                for err in errors:
                    messages.addWarningMessage(f"  • {err}")
            if not cancelled:
                if not_found_items or errors:
                    messages.addMessage("Zakończono z ostrzeżeniami (pobrano dostępne obiekty).")
                else:
                    messages.addMessage("Zakończono pomyślnie!")
        elif not cancelled:
            if not_found_items:
                if typ_obiektu == "Działka" and len(not_found_items) == 1:
                    messages.addErrorMessage(f"Brak działki o wybranym numerze: {not_found_items[0]}.")
                elif typ_obiektu == "Działka":
                    messages.addErrorMessage(
                        f"Brak działek o wybranych numerach ({len(not_found_items)}): {', '.join(not_found_items)}."
                    )
                else:
                    messages.addErrorMessage(
                        f"Brak obiektu ({typ_obiektu}) o wybranym identyfikatorze: {', '.join(not_found_items)}."
                    )
            else:
                messages.addErrorMessage(
                    "Nie pobrano żadnych obiektów. Sprawdź połączenie lub poprawność wprowadzonych danych."
                )
            if errors:
                messages.addWarningMessage(f"--- Raport błędów i ostrzeżeń ({len(errors)}) ---")
                for err in errors:
                    messages.addWarningMessage(f"  • {err}")

    @staticmethod
    def _is_uldk_ok(lines):
        if not lines or len(lines) < 2:
            return False
        status = lines[0].strip()
        return status == "0" or status.startswith("0 ")

    def _fetch_uldk_lines(self, req_url):
        try:
            resp_text = HttpClient.fetch_text(req_url, timeout=30)
        except ToolCancelled:
            raise
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None, None, True
            return None, str(e), False
        except Exception as e:
            return None, str(e), False

        lines = [line.strip() for line in resp_text.split('\n') if line.strip()]
        return lines, None, False

    def fetch_and_insert(
        self,
        req_url,
        cursor,
        processed_ids,
        extent,
        sr_2180,
        typ_obiektu,
        errors,
        item_label="obiekt",
        not_found_items=None,
        stats=None,
        fallback_notes=None,
        teryt_db=None,
    ):
        lines, err_msg, is_404 = self._fetch_uldk_lines(req_url)
        if err_msg is not None:
            errors.append(f"Błąd połączenia dla obiektu '{item_label}': {err_msg}")
            return extent

        if not is_404 and not lines:
            errors.append(f"Pusta odpowiedź serwera dla obiektu '{item_label}'.")
            return extent

        if (is_404 or not self._is_uldk_ok(lines)) and typ_obiektu == "Działka":
            parsed = urllib.parse.urlparse(req_url)
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("request", [None])[0] == "GetParcelById" and qs.get("id"):
                orig_id = qs["id"][0]
                db = teryt_db if teryt_db is not None else load_teryt_db()
                for cand_id, kind, meta in build_parcel_fallback_candidates(orig_id, db=db):
                    if HttpClient.is_cancelled():
                        raise ToolCancelled("Operacja anulowana przez użytkownika.")
                    cand_qs = dict(qs)
                    cand_qs["id"] = [cand_id]
                    cand_url = urllib.parse.urlunparse(
                        parsed._replace(query=urllib.parse.urlencode(cand_qs, doseq=True))
                    )
                    cand_lines, _cand_err, _cand_404 = self._fetch_uldk_lines(cand_url)
                    if not self._is_uldk_ok(cand_lines):
                        continue

                    if kind == "sheet_to_obreb" and not meta.get("same_obreb"):
                        parts = cand_lines[1].strip().split("|")
                        returned_obreb = parts[4].strip() if len(parts) >= 7 else ""
                        if not _is_same_locality_numbered_obreb(
                            meta.get("orig_name"),
                            returned_obreb,
                            meta.get("sheet_num"),
                        ):
                            continue

                    lines = cand_lines
                    is_404 = False
                    if fallback_notes is not None:
                        if kind == "sheet_to_obreb" and not meta.get("same_obreb"):
                            fallback_notes.append(
                                f"Dopasowano identyfikator ULDK dla '{item_label}': '{orig_id}' -> '{cand_id}' (arkusz mapy jako numer obrębu)."
                            )
                        elif kind == "sheet_to_obreb":
                            fallback_notes.append(
                                f"Dopasowano identyfikator ULDK dla '{item_label}': '{orig_id}' -> '{cand_id}' (pominięto oznaczenie arkusza 1)."
                            )
                        else:
                            fallback_notes.append(
                                f"Dopasowano identyfikator ULDK dla '{item_label}': '{orig_id}' -> '{cand_id}' (zamiana prefiksu arkusza)."
                            )
                    break

        if is_404:
            if not_found_items is not None:
                not_found_items.append(item_label)
            else:
                errors.append(f"Nie znaleziono obiektu '{item_label}' w bazie ULDK (HTTP 404).")
            return extent

        hint = ""
        if "," in item_label:
            hint = " (uwaga: wykryto przecinek w numerze – użyj ukośnika '/', np. 12/3)"
        elif "-" in item_label:
            hint = " (uwaga: wykryto myślnik – sprawdź poprawność formatu)"

        if not self._is_uldk_ok(lines):
            if not_found_items is not None:
                not_found_items.append(item_label)
                if hint:
                    errors.append(f"Wskazówka dla obiektu '{item_label}': {hint.strip()}")
            else:
                errors.append(f"Nie znaleziono obiektu '{item_label}' w bazie ULDK (brak działki lub błędny numer{hint})")
            return extent

        for data_line in lines[1:]:
            parts = data_line.strip().split('|')
            if len(parts) < 3:
                continue

            d_id = parts[0].strip()
            if d_id in processed_ids:
                if stats is not None:
                    stats["existing_skipped"] = stats.get("existing_skipped", 0) + 1
                continue

            try:
                geom_wkt = parts[-1].split(';')[-1].strip()
                geom = arcpy.FromWKT(geom_wkt, sr_2180)
                if not geom or geom.area == 0:
                    continue

                woj = pow_name = gmi = obr = num = nazwa = None
                if typ_obiektu == "Działka" and len(parts) >= 7:
                    woj, pow_name, gmi, obr, num = parts[1:6]
                elif typ_obiektu == "Obręb" and len(parts) >= 6:
                    woj, pow_name, gmi, nazwa = parts[1:5]
                elif typ_obiektu == "Gmina" and len(parts) >= 5:
                    woj, pow_name, nazwa = parts[1:4]
                elif typ_obiektu == "Powiat" and len(parts) >= 4:
                    woj, nazwa = parts[1:3]
                elif typ_obiektu == "Województwo" and len(parts) >= 3:
                    nazwa = parts[1]

                cursor.insertRow((
                    geom,
                    d_id[:50],
                    typ_obiektu[:20],
                    woj[:50] if woj else None,
                    pow_name[:50] if pow_name else None,
                    gmi[:50] if gmi else None,
                    obr[:50] if obr else None,
                    num[:20] if num else None,
                    nazwa[:100] if nazwa else None
                ))
                processed_ids.add(d_id)

                if extent is None:
                    extent = geom.extent
                else:
                    extent.XMin = min(extent.XMin, geom.extent.XMin)
                    extent.YMin = min(extent.YMin, geom.extent.YMin)
                    extent.XMax = max(extent.XMax, geom.extent.XMax)
                    extent.YMax = max(extent.YMax, geom.extent.YMax)
            except Exception as e:
                errors.append(f"Błąd zapisu obiektu '{item_label}' ({d_id}): {e}")
        return extent