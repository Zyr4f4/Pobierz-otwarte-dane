# -*- coding: utf-8 -*-
import os
import re
import shutil
import datetime
import arcpy
from src.utils import FileDownloader, ToolCancelled, load_teryt_db, load_bdot_db, check_for_updates
from src.core.gdb import add_group_layers_to_map, default_gdb
from src.core.teryt_ui import extract_teryt_code


class BaseBDOTTool(object):
    """Wspólna klasa bazowa dla pobierania aktualnych i archiwalnych paczek BDOT10k."""

    HAS_YEAR = False
    URL_SHP = "https://opendata.geoportal.gov.pl/bdot10k/SHP/{woj_code}/{teryt}_SHP.zip"
    URL_GML = "https://opendata.geoportal.gov.pl/bdot10k/{woj_code}/{teryt}_GML.zip"
    URL_TEMPLATE = ""

    def __init__(self):
        self.downloader = FileDownloader()

    @property
    def _offset(self):
        return 1 if self.HAS_YEAR else 0

    def getParameterInfo(self):
        params = []

        if self.HAS_YEAR:
            current_year = datetime.datetime.now().year
            available_years = [str(r) for r in range(current_year - 1, 2013, -1)]
            param_year = arcpy.Parameter(
                displayName="Stan na koniec roku",
                name="rok",
                datatype="GPString",
                parameterType="Required",
                direction="Input",
            )
            param_year.filter.list = available_years
            param_year.value = available_years[0] if available_years else "2023"
            params.append(param_year)

        param_format = arcpy.Parameter(
            displayName="Format paczki",
            name="format_paczki",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_format.filter.list = ["SHP", "GML"]
        param_format.value = "SHP"

        db = load_teryt_db()
        woj_list = []
        if db and isinstance(db, dict) and "wojewodztwa" in db:
            woj_list = sorted([f"{v} ({k})" for k, v in db.get("wojewodztwa", {}).items()])

        param_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_woj.filter.list = woj_list

        param_pow = arcpy.Parameter(
            displayName="Powiat",
            name="powiat",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        param_pow.filter.list = []

        param_out_dir = arcpy.Parameter(
            displayName="Folder docelowy na pobrane paczki ZIP",
            name="out_dir",
            datatype="DEFolder",
            parameterType="Required",
            direction="Input",
        )

        param_process_all = arcpy.Parameter(
            displayName="Wypakuj ZIP, dodaj warstwy do geobazy i okna aktywnej mapy (tylko SHP)",
            name="process_all",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_process_all.value = True

        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa dla importu (tylko SHP)",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input",
        )
        param_out_ws.filter.list = ["Local Database", "Remote Database"]
        ws_default = default_gdb()
        if ws_default:
            param_out_ws.value = ws_default

        param_overwrite = arcpy.Parameter(
            displayName="Pobierz ponownie / nadpisz w geobazie, jeśli istnieje",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_overwrite.value = False

        param_derived = arcpy.Parameter(
            displayName="Ścieżka do pobranych danych (Ukryta)",
            name="out_path",
            datatype="DEFolder",
            parameterType="Derived",
            direction="Output",
        )

        params.extend([
            param_format,
            param_woj,
            param_pow,
            param_out_dir,
            param_process_all,
            param_out_ws,
            param_overwrite,
            param_derived,
        ])
        return params

    def updateParameters(self, p):
        off = self._offset
        is_shp = (p[off].valueAsText == "SHP")
        if not is_shp:
            p[4 + off].value = False
            p[4 + off].enabled = False
            p[5 + off].enabled = False
        else:
            p[4 + off].enabled = True
            p[5 + off].enabled = bool(p[4 + off].value)
            if not p[5 + off].valueAsText:
                ws_default = default_gdb()
                if ws_default:
                    p[5 + off].value = ws_default

        db = load_teryt_db()
        if db:
            woj_val = p[1 + off].valueAsText
            woj_id = woj_val.split("(")[-1].replace(")", "").strip() if woj_val and "(" in woj_val else None

            pow_list = []
            if woj_id and woj_id in db.get("powiaty", {}):
                pow_list = sorted([f"{v} ({k})" for k, v in db["powiaty"][woj_id].items()])

            if p[2 + off].filter.list != pow_list:
                p[2 + off].filter.list = pow_list
                if p[2 + off].valueAsText and p[2 + off].valueAsText not in pow_list:
                    p[2 + off].value = None

    def updateMessages(self, p):
        if not p:
            return
        off = self._offset
        is_shp = (p[off].valueAsText == "SHP")
        process_all = bool(p[4 + off].value) and is_shp
        if process_all and not p[5 + off].valueAsText and not default_gdb():
            p[5 + off].setErrorMessage(
                "Wskaż geobazę docelową (.gdb) dla importu warstw SHP lub odznacz opcję importu."
            )
        else:
            p[5 + off].clearMessage()

    @staticmethod
    def _extract_class_code(old_base, expected_prefix):
        if old_base.upper().startswith(expected_prefix.upper()):
            return old_base[len(expected_prefix):].upper()
        m = re.search(r"(?:^|[_.\-])(O[TK]_[A-Za-z0-9]+_[ALP])$", old_base, re.IGNORECASE)
        if m:
            return m.group(1).upper()
        if "__" in old_base:
            return old_base.split("__")[-1].upper()
        return old_base.replace(".", "_").upper()

    def _sanitize_shp_dir(self, folder_path, expected_prefix):
        """Ujednolica nazwy plików składowych SHP zgodnie z prefiksem docelowym."""
        processed_shp = []
        for root_d, _, files in os.walk(folder_path):
            file_bases = {}
            for f in files:
                low_f = f.lower()
                if low_f.endswith(".shp.xml"):
                    base = f[:-8]
                    ext = f[-8:]
                    file_bases.setdefault(base, []).append(ext)
                else:
                    dot_idx = f.rfind(".")
                    if dot_idx != -1:
                        base = f[:dot_idx]
                        ext = f[dot_idx:]
                        file_bases.setdefault(base, []).append(ext)

            for old_base, extensions in file_bases.items():
                if ".shp" not in [e.lower() for e in extensions]:
                    continue

                class_code = self._extract_class_code(old_base, expected_prefix)

                new_base = f"{expected_prefix}{class_code}"

                for ext in extensions:
                    old_file = os.path.join(root_d, f"{old_base}{ext}")
                    new_file = os.path.join(root_d, f"{new_base}{ext}")
                    if os.path.normcase(old_file) != os.path.normcase(new_file):
                        if os.path.exists(new_file):
                            try:
                                os.remove(new_file)
                            except OSError:
                                pass
                        os.rename(old_file, new_file)

                renamed_shp = os.path.join(root_d, f"{new_base}.shp")
                if os.path.exists(renamed_shp):
                    processed_shp.append((renamed_shp, class_code))

        return processed_shp

    def _build_download_spec(self, year, fmt, woj_code, teryt, clean_pow_nazwa, pow_nazwa):
        raise NotImplementedError

    def _rename_shp_for_run(self, target_extract_path, teryt, year):
        raise NotImplementedError

    def _layer_naming(self, teryt, class_code, opis_klasy, pow_nazwa, year):
        raise NotImplementedError

    def execute(self, p, messages):
        check_for_updates(messages)
        off = self._offset
        overwrite = bool(p[6 + off].value)
        original_overwrite = arcpy.env.overwriteOutput
        arcpy.env.overwriteOutput = overwrite
        try:
            self._execute_impl(p, messages, overwrite)
        finally:
            arcpy.env.overwriteOutput = original_overwrite

    @staticmethod
    def _validate_bdot_inputs(pow_val, year=None, has_year=False):
        teryt = extract_teryt_code(pow_val)
        if not re.fullmatch(r"\d{4}", str(teryt or "")):
            raise ValueError(f"Nieprawidłowy kod TERYT powiatu: '{pow_val}'.")
        year_str = None
        if has_year:
            year_str = str(year or "").strip()
            if not re.fullmatch(r"\d{4}", year_str):
                raise ValueError(f"Nieprawidłowy rok danych BDOT10k: '{year}'.")
        pow_nazwa = re.sub(r"\s*\([^()]+\)\s*$", "", str(pow_val or "").strip()).strip() or str(teryt)
        return str(teryt), pow_nazwa, year_str

    def _execute_impl(self, p, messages, overwrite):
        off = self._offset
        year = (p[0].valueAsText or "2023") if self.HAS_YEAR else None
        fmt = (p[off].valueAsText or "SHP").upper()
        pow_val = p[2 + off].valueAsText
        out_dir = p[3 + off].valueAsText
        process_all = bool(p[4 + off].value) and (fmt == "SHP")
        out_ws = p[5 + off].valueAsText
        if process_all and not out_ws:
            out_ws = default_gdb()
        derived_idx = 7 + off

        if not pow_val:
            return arcpy.AddError("Wybierz powiat z listy.")

        try:
            teryt, pow_nazwa, year = self._validate_bdot_inputs(pow_val, year=year, has_year=self.HAS_YEAR)
        except ValueError as val_err:
            return arcpy.AddError(str(val_err))
        woj_code = teryt[:2]

        bdot_raw = load_bdot_db()
        if isinstance(bdot_raw, dict) and "slownik_klas" in bdot_raw:
            bdot_dict = bdot_raw.get("slownik_klas", {})
            layer_order = bdot_raw.get("kolejnosc_warstw", [])
        else:
            bdot_dict = bdot_raw if isinstance(bdot_raw, dict) else {}
            layer_order = []
        bdot_dict_upper = {str(k).upper(): v for k, v in bdot_dict.items()}
        layer_order_map = {str(c).upper(): i for i, c in enumerate(layer_order)}

        os.makedirs(out_dir, exist_ok=True)
        clean_pow_nazwa = re.sub(r'[\\/*?:"<>| ]', "_", pow_nazwa)
        spec = self._build_download_spec(year, fmt, woj_code, teryt, clean_pow_nazwa, pow_nazwa)

        try:
            arcpy.SetProgressor("step", spec["progress_download"], 0, 1, 1)
            try:
                zip_path = self.downloader.download(
                    url=spec["url"],
                    out_folder=out_dir,
                    target_filename=spec["file_name"],
                    overwrite=overwrite,
                    check_type="zip",
                )
                arcpy.SetProgressorPosition(1)
            except ToolCancelled:
                return arcpy.AddWarning("Przerwano przez użytkownika.")
            except Exception as e:
                return arcpy.AddError(f"{spec['download_error_prefix']}: {e}")

            if fmt == "GML" or not process_all:
                if len(p) > derived_idx:
                    p[derived_idx].value = out_dir
                messages.addMessage("Zakończono pomyślnie!")
                return

            folder_name = spec["folder_name"]
            out_dir_abs = os.path.abspath(out_dir)
            target_extract_path = os.path.abspath(os.path.join(out_dir_abs, folder_name))
            if (not self.downloader._is_inside(out_dir_abs, target_extract_path)
                    or os.path.normcase(target_extract_path) == os.path.normcase(out_dir_abs)):
                return arcpy.AddError(f"Niedozwolona ścieżka folderu rozpakowania: {folder_name}")

            already_extracted = False
            if os.path.exists(target_extract_path):
                with os.scandir(target_extract_path) as it:
                    already_extracted = any(it)
            if not already_extracted or overwrite:
                if overwrite and os.path.exists(target_extract_path):
                    shutil.rmtree(target_extract_path, ignore_errors=True)
                messages.addMessage(f"Wypakowywanie do: {target_extract_path}...")
                try:
                    self.downloader.safe_extract_all(zip_path, target_extract_path)
                except Exception as ext_err:
                    return arcpy.AddError(f"Nie udało się rozpakować archiwum ZIP: {ext_err}")
            else:
                messages.addMessage(f"Używam istniejącego folderu z danymi: {folder_name}")

            if out_ws and arcpy.Exists(out_ws):
                renamed_shp_list = self._rename_shp_for_run(target_extract_path, teryt, year)

                if layer_order_map:
                    renamed_shp_list.sort(key=lambda item: layer_order_map.get(str(item[1]).upper(), 9999))

                valid_shp_list = [item for item in renamed_shp_list if os.path.getsize(item[0]) > 104]
                total_valid = len(valid_shp_list)
                if total_valid == 0:
                    messages.addWarningMessage("Brak niepustych plików SHP do zaimportowania.")
                else:
                    total_pipeline_steps = total_valid + 1
                    current_step = 0
                    arcpy.SetProgressor(
                        "step",
                        f"{spec['progress_prefix']} (0/{total_valid})...",
                        0,
                        total_pipeline_steps,
                        1,
                    )

                    messages.addMessage(f"Importowanie {total_valid} plików SHP do geobazy: {out_ws}...")
                    imported_layers = []
                    group_name = None

                    for idx, (shp_full, class_code) in enumerate(valid_shp_list, 1):
                        if self.downloader.is_cancelled():
                            arcpy.AddWarning("Przerwano przez użytkownika.")
                            break

                        opis_klasy = bdot_dict_upper.get(str(class_code).upper(), "Obiekt topograficzny")
                        fc_raw, layer_display_name, group_name = self._layer_naming(
                            teryt, class_code, opis_klasy, pow_nazwa, year
                        )
                        fc_name = arcpy.ValidateTableName(fc_raw, out_ws)
                        out_fc_path = os.path.join(out_ws, fc_name)

                        arcpy.SetProgressorLabel(f"Import do GDB [{idx}/{total_valid}]: {fc_name}")

                        if not arcpy.Exists(out_fc_path) or overwrite:
                            try:
                                count = int(arcpy.management.GetCount(shp_full)[0])
                                if count > 0:
                                    arcpy.conversion.ExportFeatures(in_features=shp_full, out_features=out_fc_path)
                                    imported_layers.append((out_fc_path, layer_display_name))
                                    messages.addMessage(
                                        f"  [{idx}/{total_valid}] Zaimportowano: {fc_name} ({count} obiektów)"
                                    )
                            except Exception as imp_err:
                                messages.addWarningMessage(
                                    f"  [{idx}/{total_valid}] Pominięto warstwę {os.path.basename(shp_full)}: {imp_err}"
                                )
                        else:
                            imported_layers.append((out_fc_path, layer_display_name))
                            messages.addMessage(f"  [{idx}/{total_valid}] Istnieje w bazie: {fc_name}")

                        current_step += 1
                        arcpy.SetProgressorPosition(current_step)

                    messages.addMessage(
                        f"Zaimportowano łącznie {len(imported_layers)} {spec['imported_noun']} do geobazy."
                    )

                    if imported_layers and not self.downloader.is_cancelled() and group_name:
                        arcpy.SetProgressorLabel(
                            f"Dodawanie {len(imported_layers)} warstw BDOT10k do mapy..."
                        )
                        add_group_layers_to_map(group_name, imported_layers, messages=messages)
                        arcpy.SetProgressorPosition(total_pipeline_steps)
            else:
                messages.addWarningMessage("Nie wskazano poprawnej geobazy docelowej (.gdb) — pominięto import warstw SHP.")

            if len(p) > derived_idx:
                p[derived_idx].value = out_dir

            if not self.downloader.is_cancelled():
                messages.addMessage("Zakończono pomyślnie!")
        finally:
            arcpy.ResetProgressor()
