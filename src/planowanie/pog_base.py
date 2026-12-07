# -*- coding: utf-8 -*-
import os
import re
from src.utils import check_for_updates, load_teryt_db, HttpClient, ToolCancelled
from src.planowanie.pog_common import POGCore, to_ascii_name

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None


class BasePobierzPOGImpl(object):
    """Wspólna klasa bazowa dla pobierania uchwalonych i projektowanych Planów Ogólnych Gmin."""

    IS_UCHWALONY = True
    SEARCH_TYPE_LABEL = "UCHWALONYCH"
    PROGRESSOR_LABEL = "Pobieranie planów ogólnych..."
    PROCESSING_PREFIX = "Przetwarzanie planu ogólnego"
    SUMMARY_TITLE = "PODSUMOWANIE OBSZARU"
    SUMMARY_FOUND_LABEL = "Znaleziono i pobrano plany"
    SUMMARY_MISSING_LABEL = "Gminy bez planu ogólnego"

    def getParameterInfo(self):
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
            displayName="Powiat (pozostaw puste dla całego województwa)",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_pow.filter.list = []

        param_gmi = arcpy.Parameter(
            displayName="Gmina (pozostaw puste dla całego powiatu)",
            name="gmina",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        param_gmi.filter.list = []

        param_out_ws = arcpy.Parameter(
            displayName="Docelowa geobaza dla warstw wektorowych (.gdb)",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input",
        )
        try:
            if arcpy and arcpy.env.workspace:
                param_out_ws.value = arcpy.env.workspace
        except Exception:
            pass

        param_out_dir = arcpy.Parameter(
            displayName="Folder wyjściowy (zapis pobranego GML i raportu HTML)",
            name="out_dir",
            datatype="DEFolder",
            parameterType="Required",
            direction="Input",
        )

        param_add_map = arcpy.Parameter(
            displayName="Dodaj utworzone warstwy do aktywnego okna mapy",
            name="add_to_map",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_add_map.value = True

        param_html = arcpy.Parameter(
            displayName="Utwórz interaktywną mapę podglądową HTML (Leaflet)",
            name="generuj_html",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_html.value = True

        param_overwrite = arcpy.Parameter(
            displayName="Nadpisuj istniejące klasy obiektów w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        param_overwrite.value = True

        return [
            param_woj,
            param_pow,
            param_gmi,
            param_out_ws,
            param_out_dir,
            param_add_map,
            param_html,
            param_overwrite,
        ]

    def updateParameters(self, parameters):
        db = load_teryt_db()
        if not db:
            return

        if parameters[0].valueAsText:
            woj_txt = parameters[0].valueAsText
            m_woj = re.search(r"\((\d{2})\)\s*$", woj_txt)
            if m_woj:
                woj_id = m_woj.group(1)
                powiaty_dict = db.get("powiaty", {}).get(woj_id, {})
                sorted_pow = sorted([f"{v} ({k})" for k, v in powiaty_dict.items()])
                full_pow_list = [POGCore.ALL_POW_TAG] + sorted_pow
                if parameters[1].filter.list != full_pow_list:
                    parameters[1].filter.list = full_pow_list
                if parameters[1].valueAsText and parameters[1].valueAsText not in full_pow_list:
                    parameters[1].value = None
        else:
            if parameters[1].filter.list:
                parameters[1].filter.list = []
            parameters[1].value = None

        if parameters[1].valueAsText and parameters[1].valueAsText != POGCore.ALL_POW_TAG:
            pow_txt = parameters[1].valueAsText
            m_pow = re.search(r"\((\d{4})\)\s*$", pow_txt)
            if m_pow:
                pow_id = m_pow.group(1)
                gminy_dict = db.get("gminy", {}).get(pow_id, {})
                sorted_gmi = sorted([f"{v} ({k})" for k, v in gminy_dict.items()])
                full_gmi_list = [POGCore.ALL_GMI_TAG] + sorted_gmi
                if parameters[2].filter.list != full_gmi_list:
                    parameters[2].filter.list = full_gmi_list
                if parameters[2].valueAsText and parameters[2].valueAsText not in full_gmi_list:
                    parameters[2].value = None
        else:
            if parameters[2].filter.list != []:
                parameters[2].filter.list = []
            parameters[2].value = None

    def updateMessages(self, parameters):
        pass

    def _build_output_names(self, nazwa, t6, out_dir):
        """Zwraca (clean_tag, toc_group_name, html_path, html_title) dla danej gminy."""
        ascii_name = to_ascii_name(nazwa)
        base_tag = f"{ascii_name}_{t6}" if t6 else ascii_name
        return (
            base_tag,
            nazwa,
            os.path.join(out_dir, f"{base_tag}_podglad_planu.html"),
            nazwa,
        )

    def _format_not_found_message(self, nazwa, teryt, status_ru):
        """Buduje komunikat dla pojedynczej gminy, gdy nie znaleziono planu."""
        msg = f"Dla gminy {nazwa} ({teryt}) nie znaleziono planu ogólnego."
        if status_ru:
            msg += f"\nStan w Rejestrze Urbanistycznym: {status_ru}."
        return msg

    def execute(self, parameters, messages):
        check_for_updates(messages)

        woj_txt = parameters[0].valueAsText or ""
        pow_txt = parameters[1].valueAsText or ""
        gmi_txt = parameters[2].valueAsText or ""
        out_ws = parameters[3].valueAsText or ""
        out_dir = parameters[4].valueAsText or ""
        add_to_map = parameters[5].value if parameters[5].value is not None else True
        generuj_html = parameters[6].value if parameters[6].value is not None else True
        overwrite = parameters[7].value if parameters[7].value is not None else True

        out_dir, out_ws = POGCore.resolve_outputs(out_dir, out_ws, messages)
        if not out_dir:
            messages.addErrorMessage("Musisz wskazać folder wyjściowy dla pobieranych plików.")
            return

        target_communes = POGCore.get_target_communes(woj_txt, pow_txt, gmi_txt)
        if not target_communes:
            messages.addErrorMessage("Nie wskazano poprawnego obszaru (województwa, powiatu ani gminy).")
            return

        is_batch = len(target_communes) > 1
        if not is_batch:
            obszar_nazwa = f"{target_communes[0][1]} ({target_communes[0][0]})"
        else:
            obszar_nazwa = pow_txt if pow_txt and pow_txt != POGCore.ALL_POW_TAG else woj_txt
        messages.addMessage(
            f"Szukanie {self.SEARCH_TYPE_LABEL} planów ogólnych dla {len(target_communes)} gmin w obszarze: {obszar_nazwa}..."
        )

        pobrane_gminy = []
        brak_gminy = []
        cancelled = False

        if arcpy and is_batch:
            try:
                arcpy.SetProgressor("step", self.PROGRESSOR_LABEL, 0, len(target_communes), 1)
            except Exception:
                pass

        try:
            for idx, (teryt, nazwa) in enumerate(target_communes, 1):
                if HttpClient.is_cancelled():
                    cancelled = True
                    messages.addWarningMessage("Przerwano przez użytkownika.")
                    break

                if arcpy and is_batch:
                    try:
                        arcpy.SetProgressorPosition(idx - 1)
                        arcpy.SetProgressorLabel(f"[{idx}/{len(target_communes)}] {nazwa} ({teryt})")
                    except Exception:
                        pass

                if is_batch and idx % 5 == 1:
                    messages.addMessage(f"Sprawdzanie: [{idx}/{len(target_communes)}] {nazwa} ({teryt})...")

                try:
                    gml_path = POGCore.fetch_pog_gml(
                        teryt,
                        nazwa,
                        is_uchwalony=self.IS_UCHWALONY,
                        out_dir=out_dir,
                        overwrite=overwrite,
                        messages=messages,
                    )

                    if not gml_path or not os.path.exists(gml_path):
                        brak_gminy.append((teryt, nazwa))
                        if not is_batch:
                            status_ru = POGCore.rejestr_status_summary(teryt)
                            messages.addMessage(self._format_not_found_message(nazwa, teryt, status_ru))
                        continue

                    file_size_mb = os.path.getsize(gml_path) / (1024 * 1024)
                    messages.addMessage(f"{self.PROCESSING_PREFIX}: {nazwa} ({file_size_mb:.2f} MB)...")

                    parsed_data = POGCore.parse_gml_stream(gml_path, messages)
                    total_features = sum(len(v) for k, v in parsed_data.items() if isinstance(v, list))

                    if total_features == 0:
                        messages.addWarningMessage(f"Gmina {nazwa}: plik GML nie zawiera obiektów planistycznych.")
                        brak_gminy.append((teryt, nazwa))
                        continue

                    messages.addMessage(f"Zidentyfikowano {total_features} obiektów dla gminy {nazwa}.")

                    t6 = POGCore.teryt6(teryt)
                    clean_tag, toc_group, html_path, html_title = self._build_output_names(nazwa, t6, out_dir)

                    if out_ws and arcpy and arcpy.Exists(out_ws):
                        created = POGCore.write_to_geodatabase(parsed_data, out_ws, clean_tag, overwrite, messages)
                        if add_to_map and created:
                            POGCore.add_layers_to_active_map(created, toc_group, messages)

                    if generuj_html and parsed_data:
                        try:
                            POGCore.generate_leaflet_html(parsed_data, html_path, html_title)
                            messages.addMessage(f"Wygenerowano podgląd HTML: {html_path}")
                        except Exception as eh:
                            messages.addWarningMessage(f"Nie udało się wygenerować podglądu HTML dla {nazwa}: {eh}")

                    pobrane_gminy.append((teryt, nazwa))
                except ToolCancelled:
                    cancelled = True
                    messages.addWarningMessage("Przerwano przez użytkownika.")
                    break
                except Exception as e_comm:
                    messages.addWarningMessage(f"Błąd przetwarzania gminy {nazwa} ({teryt}): {e_comm}")
                    brak_gminy.append((teryt, nazwa))
        finally:
            if arcpy and is_batch:
                try:
                    arcpy.ResetProgressor()
                except Exception:
                    pass

        if is_batch:
            messages.addMessage("=" * 60)
            messages.addMessage(f"{self.SUMMARY_TITLE}: {obszar_nazwa}")
            messages.addMessage(f"Sprawdzono łącznie gmin: {len(target_communes)}")
            messages.addMessage(f" - {self.SUMMARY_FOUND_LABEL} ({len(pobrane_gminy)}):")
            for t, n in pobrane_gminy:
                messages.addMessage(f"    * {n} ({t})")
            messages.addMessage(f" - {self.SUMMARY_MISSING_LABEL} ({len(brak_gminy)}):")
            for t, n in brak_gminy:
                st = POGCore.rejestr_status_summary(t)
                messages.addMessage(f"    * {n} ({t})" + (f" – {st}" if st else ""))
            messages.addMessage("=" * 60)

        if not cancelled:
            messages.addMessage("Zakończono pomyślnie!")
