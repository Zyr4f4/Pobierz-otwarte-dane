# -*- coding: utf-8 -*-
from src.paczki.base_bdot import BaseBDOTTool


class PobierzBDOT10kImpl(BaseBDOTTool):
    HAS_YEAR = False
    URL_SHP = "https://opendata.geoportal.gov.pl/bdot10k/SHP/{woj_code}/{teryt}_SHP.zip"
    URL_GML = "https://opendata.geoportal.gov.pl/bdot10k/{woj_code}/{teryt}_GML.zip"

    def _sanitize_and_rename_shp(self, folder_path, teryt):
        return self._sanitize_shp_dir(folder_path, f"BDOT_{teryt}_")

    def _rename_shp_for_run(self, target_extract_path, teryt, year):
        return self._sanitize_and_rename_shp(target_extract_path, teryt)

    def _build_download_spec(self, year, fmt, woj_code, teryt, clean_pow_nazwa, pow_nazwa):
        url_template = self.URL_GML if fmt == "GML" else self.URL_SHP
        return {
            "url": url_template.format(woj_code=woj_code, teryt=teryt),
            "file_name": f"{teryt}_{clean_pow_nazwa}_{fmt}.zip",
            "folder_name": f"{teryt}_{clean_pow_nazwa}_BDOT10k_{fmt}",
            "progress_download": f"Pobieranie paczki BDOT10k ({fmt})...",
            "download_error_prefix": f"Nie udało się pobrać paczki dla powiatu {pow_nazwa} ({teryt})",
            "progress_prefix": "Przetwarzanie BDOT10k",
            "imported_noun": "niepustych warstw",
        }

    def _layer_naming(self, teryt, class_code, opis_klasy, pow_nazwa, year):
        return (
            f"BDOT_{teryt}_{class_code}",
            f"[{class_code}] {opis_klasy}",
            f"BDOT10k - {pow_nazwa} ({teryt})",
        )
