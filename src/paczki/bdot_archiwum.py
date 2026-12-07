# -*- coding: utf-8 -*-
from src.paczki.base_bdot import BaseBDOTTool


class PobierzArchiwalnyBDOT10kImpl(BaseBDOTTool):
    HAS_YEAR = True
    URL_TEMPLATE = "https://opendata.geoportal.gov.pl/Archiwum/bdot10k/{year}/{fmt}/{woj_code}/{teryt}_{fmt}_{year}.zip"

    def _sanitize_and_rename_shp(self, folder_path, teryt, year):
        return self._sanitize_shp_dir(folder_path, f"BDOT_{teryt}_{year}_")

    def _rename_shp_for_run(self, target_extract_path, teryt, year):
        return self._sanitize_and_rename_shp(target_extract_path, teryt, year)

    def _build_download_spec(self, year, fmt, woj_code, teryt, clean_pow_nazwa, pow_nazwa):
        return {
            "url": self.URL_TEMPLATE.format(year=year, fmt=fmt, woj_code=woj_code, teryt=teryt),
            "file_name": f"{teryt}_{clean_pow_nazwa}_{fmt}_{year}.zip",
            "folder_name": f"{teryt}_{clean_pow_nazwa}_BDOT10k_{fmt}_{year}",
            "progress_download": f"Pobieranie archiwalnej paczki BDOT10k ({year})...",
            "download_error_prefix": f"Nie udało się pobrać paczki archiwalnej za rok {year} dla powiatu {pow_nazwa} ({teryt})",
            "progress_prefix": f"Przetwarzanie BDOT10k {year}",
            "imported_noun": "warstw",
        }

    def _layer_naming(self, teryt, class_code, opis_klasy, pow_nazwa, year):
        return (
            f"BDOT_{teryt}_{year}_{class_code}",
            f"[{class_code}] {opis_klasy} ({year})",
            f"BDOT10k {year} - {pow_nazwa} ({teryt})",
        )
