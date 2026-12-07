# -*- coding: utf-8 -*-
"""Fasada wspierająca pełną kompatybilność wsteczną dla modułów Planów Ogólnych Gmin (POG)."""

from src.planowanie.pog_api import POGApiMixin
from src.planowanie.pog_arcgis import POGArcGisMixin, WMS_SERVICES
from src.planowanie.pog_geo import KOLORY_STREF_POG, PL_CHARS, POGGeoMixin, to_ascii_name
from src.planowanie.pog_gml import POGGmlMixin
from src.planowanie.pog_html import POGHtmlMixin


class POGCore(POGApiMixin, POGGmlMixin, POGGeoMixin, POGArcGisMixin, POGHtmlMixin):
    """
    Wspólny silnik przetwarzania danych planów ogólnych gmin (POG):
    - pobieranie z repozytoriów WDU i Rejestru Urbanistycznego (pog_api),
    - strumieniowy parser GML z obsługą układów PUWG 2000 (2176-2179) i 1992 (2180) (pog_gml, pog_geo),
    - zapis do Geobazy (.gdb) z symbolizacją wg MRiT oraz WMS (pog_arcgis),
    - interaktywny podgląd HTML Leaflet (pog_html).
    """
    pass


__all__ = [
    "PL_CHARS",
    "to_ascii_name",
    "WMS_SERVICES",
    "KOLORY_STREF_POG",
    "POGCore",
]
