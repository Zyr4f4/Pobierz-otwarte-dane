# -*- coding: utf-8 -*-
import os
import zipfile
from src.utils import DownloadError, FileDownloader, check_for_updates
from src.planowanie.pog_common import POGCore, to_ascii_name

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None


class WczytajPOGPlikImpl(object):
    """
    Narzędzie do bezpośredniego wczytywania, parsowania, konwersji do geobazy
    i automatycznej symbolizacji planu ogólnego gminy z pliku GML / XML lub archiwum ZIP.
    """

    def getParameterInfo(self):
        # 0. Plik wejściowy
        param_file = arcpy.Parameter(
            displayName="Plik planu ogólnego (.gml, .xml, .zip)",
            name="in_file",
            datatype="DEFile",
            parameterType="Required",
            direction="Input"
        )
        param_file.filter.list = ["gml", "xml", "zip"]

        # 1. Docelowa Geobaza (.gdb)
        param_out_ws = arcpy.Parameter(
            displayName="Docelowa geobaza dla warstw wektorowych (.gdb)",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input"
        )
        try:
            if arcpy and arcpy.env.workspace:
                param_out_ws.value = arcpy.env.workspace
        except Exception:
            pass

        # 2. Folder wyjściowy
        param_out_dir = arcpy.Parameter(
            displayName="Folder wyjściowy (raport HTML / rozpakowane pliki)",
            name="out_dir",
            datatype="DEFolder",
            parameterType="Required",
            direction="Input"
        )

        # 3. Dodaj do mapy
        param_add_map = arcpy.Parameter(
            displayName="Dodaj utworzone warstwy do aktywnego okna mapy",
            name="add_to_map",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_add_map.value = True

        # 4. Generuj HTML
        param_html = arcpy.Parameter(
            displayName="Utwórz interaktywną mapę podglądową HTML (Leaflet)",
            name="generuj_html",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_html.value = True

        # 5. Nadpisz
        param_overwrite = arcpy.Parameter(
            displayName="Nadpisuj istniejące klasy obiektów w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = True

        return [
            param_file,
            param_out_ws,
            param_out_dir,
            param_add_map,
            param_html,
            param_overwrite
        ]

    def updateParameters(self, parameters):
        pass

    def updateMessages(self, parameters):
        pass

    def execute(self, parameters, messages):
        check_for_updates(messages)

        in_file = parameters[0].valueAsText or ""
        out_ws = parameters[1].valueAsText or ""
        out_dir = parameters[2].valueAsText or ""
        add_to_map = parameters[3].value if parameters[3].value is not None else True
        generuj_html = parameters[4].value if parameters[4].value is not None else True
        overwrite = parameters[5].value if parameters[5].value is not None else True

        if not in_file or not os.path.isfile(in_file):
            messages.addErrorMessage(f"Wskazany plik nie istnieje: '{in_file}'.")
            return

        out_dir, out_ws = POGCore.resolve_outputs(out_dir, out_ws, messages)
        if not out_dir:
            messages.addErrorMessage("Musisz wskazać folder wyjściowy dla plików wynikowych.")
            return

        # Rozpakowanie ZIP jeśli wskazano archiwum
        if in_file.lower().endswith(".zip"):
            messages.addMessage(f"Rozpakowywanie archiwum ZIP: {os.path.basename(in_file)}...")
            extract_target = os.path.join(out_dir, os.path.splitext(os.path.basename(in_file))[0])
            os.makedirs(extract_target, exist_ok=True)
            try:
                FileDownloader().safe_extract_all(in_file, extract_target)
            except (zipfile.BadZipFile, DownloadError) as bz_err:
                messages.addErrorMessage(f"Nieprawidłowe lub niebezpieczne archiwum ZIP: {bz_err}")
                return
            found_gml = POGCore._find_gml_in_dir(extract_target)
            if not found_gml:
                messages.addErrorMessage("W archiwum ZIP nie odnaleziono żadnego pliku .gml ani .xml.")
                return
            gml_path = found_gml
        else:
            gml_path = in_file

        nazwa_pliku = os.path.splitext(os.path.basename(gml_path))[0]
        file_size_mb = os.path.getsize(gml_path) / (1024 * 1024)
        messages.addMessage(f"Wczytywanie i parsowanie pliku: {os.path.basename(gml_path)} ({file_size_mb:.2f} MB)...")

        parsed_data = POGCore.parse_gml_stream(gml_path, messages)
        total_features = sum(len(v) for k, v in parsed_data.items() if isinstance(v, list))

        if total_features == 0:
            messages.addWarningMessage("W pliku GML nie zidentyfikowano obsługiwanych obiektów planistycznych (StrefaPlanistyczna, OUZ, OZS, OSD, Granica).")
            return

        messages.addMessage(f"Zidentyfikowano łącznie {total_features} obiektów:")
        for warstwa, obiekty in parsed_data.items():
            if warstwa != "epsg" and obiekty:
                messages.addMessage(f" - {warstwa}: {len(obiekty)} obiektów")

        # Zapis do geobazy
        if out_ws and arcpy and arcpy.Exists(out_ws):
            clean_tag = to_ascii_name(nazwa_pliku)
            messages.addMessage(f"Tworzenie klas obiektów w geobazie: {out_ws}...")
            created = POGCore.write_to_geodatabase(parsed_data, out_ws, clean_tag, overwrite, messages)
            if add_to_map and created:
                POGCore.add_layers_to_active_map(created, nazwa_pliku, messages)
        else:
            messages.addWarningMessage("Nie wskazano poprawnej geobazy docelowej (.gdb). Warstwy wektorowe nie zostały zapisane do bazy.")

        # Generowanie podglądu HTML
        if generuj_html and parsed_data:
            clean_tag = to_ascii_name(nazwa_pliku)
            html_path = os.path.join(out_dir, f"{clean_tag}_podglad_planu.html")
            messages.addMessage(f"Generowanie interaktywnego podglądu HTML (Leaflet): {html_path}...")
            try:
                POGCore.generate_leaflet_html(parsed_data, html_path, nazwa_pliku)
                messages.addMessage(f"Podgląd HTML wygenerowany pomyślnie! Ścieżka: {html_path}")
            except Exception as e:
                messages.addWarningMessage(f"Nie udało się wygenerować podglądu HTML: {e}")

        messages.addMessage("Zakończono pomyślnie!")
