# -*- coding: utf-8 -*-
"""
Bazowa klasa i moduł narzędziowy dla warstw Państwowego Rejestru Granic (PRG) WFS:
https://mapy.geoportal.gov.pl/wss/service/PZGIK/PRG/WFS/AdministrativeBoundaries

Zapewnia wspólną, kompletną obsługę:
- kaskadowego słownika TERYT (Województwo -> Powiat),
- pobierania geometrii obszaru (ULDK / warstwa / ołówek),
- bezpiecznego pobierania danych przez WFS z automatyczną paginacją (BATCH_SIZE),
- współbieżnego pobierania wielu warstw w tle (ThreadPoolExecutor),
- parsowania geometrii GML (Polygon, MultiPolygon, LineString, MultiLineString, Point),
- dynamicznego mapowania atrybutów XML do pól geobazy,
- nadpisywania tabel bez utraty referencji w oknie mapy ArcGIS Pro (TruncateTable),
- przycinania geometrii do obrysu za pomocą oficjalnego geoprocesingu arcpy.analysis.Clip,
- automatycznego dodawania pobranych warstw do aktywnego widoku mapy.
"""

import concurrent.futures
import os
import queue
import re
import threading
import urllib.parse
import xml.etree.ElementTree as ET

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.utils import HttpClient, ToolCancelled, add_fields_bulk, load_teryt_db, check_for_updates, union_geometries
from src.core.gdb import default_gdb, ensure_feature_class, truncate_existing_fc, add_layer_to_map
from src.core.gml import pts_from_poslist, pts_from_coordinates, parse_gml_geometry_wkt, clean_field_name
from src.core.wfs import check_wfs_exception, feature_signature, should_stop_wfs_pagination
from src.core.teryt_ui import BaseAreaTERYTMixin, extract_teryt_code, resolve_uldk_boundary

_clean_code = extract_teryt_code


PRG_SCHEMA_FIELDS = {
    "K01_Komenda_wojewodzka_policji": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K02_Komenda_powiatowa_policji": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K03_Komenda_stoleczna_policji": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K04_Komenda_rejonowa_policji": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K05_Komisariat_policji": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_LE_1', 'SHAPE_AREA'],
    "K06_Komenda_wojewodzka_strazy_pozarnej": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K07_Komenda_powiatowa_strazy_pozarnej": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K08_Oddzial_strazy_granicznej": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K09_Placowka_strazy_granicznej": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K10_Dywizjon_strazy_granicznej": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K11_Obszar_dzialania_szefa_obrony_cywilnej_wojewodztwa": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K12_Obszar_dzialania_szefa_obrony_cywilnej_powiatu": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "K13_Obszar_dzialania_szefa_obrony_cywilnej_gminy": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "P01_Prokuratura_regionalna": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "P02_Prokuratura_okregowa": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "P03_Prokuratura_rejonowa": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "R01_Granice_rejonow_statystycznych": ['WW', 'WOJEWODZTWO', 'PP', 'POWIAT', 'GG', 'GMINA', 'R', 'REJ', 'TERYT', 'SHAPE_LENG', 'SHAPE_AREA'],
    "R02_Granice_obwodow_spisowych": ['WW', 'WOJEWODZTWO', 'PP', 'POWIAT', 'GG', 'GMINA', 'R', 'OBWOD', 'REJ', 'OBW', 'TERYT', 'SHAPE_LENG', 'SHAPE_AREA'],
    "S01_Sad_apelacyjny": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "S02_Sad_okregowy": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "S03_Sad_rejonowy": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "S04_Wojewodzki_sad_administracyjny": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "U01_Archiwum_panstwowe": ['JPT_NAZWA_', 'JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON', 'JPT_POWIER'],
    "U02_Urzad_skarbowy": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "U03_Wyspecjalizowany_urzad_skarbowy": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "U04_Urzad_celno-skarbowy": ['LP', 'NAZWA', 'KIERUJACY', 'ZASIEG', 'REGON'],
    "U05_Izba_administracji_skarbowej": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "U06_Nadlesnictwo": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "U07_Regionalna_dyrekcja_lasow_panstwowych": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_POWIER', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA', 'REGON'],
    "U08_Zarzad_zlewni_PGWWP": ['ZZ_MIASTO', 'RZGW_KOD', 'RZGW', 'REGON'],
    "U09_Regionalny_zarzad_gospodarki_wodnej_PGWWP": ['RZGW_KOD', 'RZGW', 'REGON'],
    "U10_Urzad_morski": ['DOCUMENT_I', 'MARITIME_O', 'OFFICE_ID', 'FULL_NAME', 'SHORT_NAME', 'COMMENTS', 'NOTES', 'SYS_NODE_C', 'SYS_VERSIO', 'SYS_VERS_1', 'SYS_DATE_A', 'SYS_DATA_A', 'SYS_DATA_E', 'SYS_UUID', 'LEGAL_STAT', 'IIP_PRZEST'],
    "U11_Urzad_zeglugi_srodladowej": ['MIASTO', 'RODZAJ', 'URZAD', 'REGON'],
    "W01_Linia_podstawowa_morza_terytorialnego": ['WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'GRA_SGT_KO', 'GRA_SGP_KO', 'GRA_SPS_KO', 'GRA_SGA_SB', 'GRA_WAZNY_', 'GRA_DOK_SB', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'GRA_GRA_ID', 'ID_BUFOR_1', 'GRA_ID', 'GRA_GEOMET', 'SHAPE_LENG'],
    "W02_Morze_terytorialne_RP": ['JPT_SJR_KO', 'JPT_POWIER', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_POWI_1', 'JPT_KJ_I_3', 'JPT_GEOMET', 'JPT_GEOM_1', 'SHAPE_LENG', 'SHAPE_AREA'],
    "W03_Morskie_wody_wewnetrzne": ['FID', 'ID', 'SHORT_NAME', 'AREA', 'WERSJA_OD', 'IIP_PRZEST'],
    "W04_Wylaczna_strefa_ekonomiczna": ['JPT_SJR_KO', 'JPT_KOD_JE', 'JPT_NAZWA_', 'JPT_ORGAN_', 'JPT_JOR_ID', 'WERSJA_OD', 'WERSJA_DO', 'WAZNY_OD', 'WAZNY_DO', 'JPT_KOD__1', 'JPT_NAZWA1', 'JPT_ORGAN1', 'JPT_WAZNA_', 'ID_BUFORA_', 'ID_BUFORA1', 'ID_TECHNIC', 'IIP_PRZEST', 'IIP_IDENTY', 'IIP_WERSJA', 'JPT_KJ_IIP', 'JPT_KJ_I_1', 'JPT_KJ_I_2', 'JPT_OPIS', 'JPT_SPS_KO', 'ID_BUFOR_1', 'JPT_ID', 'JPT_KJ_I_3', 'SHAPE_LENG', 'SHAPE_AREA'],
    "W05_Strefa_przylegla": ['CONTIGUOUS', 'FULL_NAME', 'SHORT_NAME', 'DESCRIPTIO', 'COMMENTS', 'NOTES', 'SYS_NODE_C', 'SYS_VERSIO', 'SYS_VERSI0', 'SYS_DATE_A', 'SYS_DATA_A', 'SYS_DATA_E', 'SYS_UUID'],
    "W06_Morskie_linie_brzegowe": ['DOCUMENT_I', 'COASTLINE_', 'COASTLINE0', 'FULL_NAME', 'SHORT_NAME', 'DESCRIPTIO', 'COMMENTS', 'NOTES', 'SYS_NODE_C', 'SYS_VERSIO', 'SYS_VERSI0', 'SYS_DATE_A', 'SYS_DATA_A', 'SYS_DATA_E', 'SYS_UUID', 'LEGAL_STAT', 'IIP_PRZEST'],
    "W07_Pas_nadbrzezny": ['FID', 'DOCUMENT_I', 'COASTAL_ZO', 'TERYT_NO', 'COASTAL__1', 'FULL_NAME', 'SHORT_NAME', 'COMMENTS', 'NOTES', 'SYS_NODE_C', 'SYS_VERSIO', 'SYS_VERS_1', 'SYS_DATE_A', 'SYS_DATA_A', 'SYS_DATA_E', 'SYS_UUID', 'IIP_PRZEST'],
    "W08_Pas_ochronny": ['DOCUMENT_I', 'COASTAL_ZO', 'TERYT_NO', 'COASTAL_Z0', 'FULL_NAME', 'SHORT_NAME', 'DESCRIPTIO', 'COMMENTS', 'NOTES', 'SYS_NODE_C', 'SYS_VERSIO', 'SYS_VERSI0', 'SYS_DATE_A', 'SYS_DATA_A', 'SYS_DATA_E', 'SYS_UUID', 'IIP_PRZEST'],
    "W09_Pas_techniczny": ['DOCUMENT_I', 'COASTAL_ZO', 'TERYT_NO', 'COASTAL_Z0', 'FULL_NAME', 'SHORT_NAME', 'DESCRIPTIO', 'COMMENTS', 'NOTES', 'SYS_NODE_C', 'SYS_VERSIO', 'SYS_VERSI0', 'SYS_DATE_A', 'SYS_DATA_A', 'SYS_DATA_E', 'SYS_UUID', 'IIP_PRZEST'],
    "W10_Reda": ['DESCRIPTIO', 'DOCUMENT_I', 'PORT_ID', 'ROADSTEAD_', 'FULL_NAME', 'SHORT_NAME', 'COMMENTS', 'NOTES', 'SYS_NODE_C', 'SYS_VERSIO', 'SYS_VERS_1', 'SYS_DATE_A', 'SYS_DATA_A', 'SYS_DATA_E', 'SYS_UUID', 'LEGAL_STAT', 'IIP_PRZEST'],
    "W11_Port_morski": ['DOCUMENT_I', 'PORT_ID', 'PORT_TYPE_', 'FULL_NAME', 'SHORT_NAME', 'COMMENTS', 'NOTES', 'SYS_NODE_C', 'SYS_VERSIO', 'SYS_VERS_1', 'SYS_DATE_A', 'SYS_DATA_A', 'SYS_DATA_E', 'LEGAL_STAT', 'IIP_PRZEST'],
    "W12_Przystan_morska": ['DOCUMENT_I', 'MARINA_ID', 'MARINA_TYP', 'FULL_NAME', 'SHORT_NAME', 'COMMENTS', 'NOTES', 'SYS_NODE_C', 'SYS_VERSIO', 'SYS_VERS_1', 'SYS_DATE_A', 'SYS_DATA_A', 'SYS_DATA_E', 'SYS_UUID', 'LEGAL_STAT', 'IIP_PRZEST'],
    "M1_UrzedoweNazwyMiejscowosci": ['IDIIP', 'IDENTYFIKATORPRNG', 'IDENTYFIKATORSIMC', 'NAZWAGLOWNA', 'STATUSNAZWY', 'RODZAJOBIEKTU', 'NAZWAMIEJSCOWOSCINADR', 'DOPELNIACZ', 'PRZYMIOTNIK', 'GMINA', 'POWIAT', 'WOJEWODZTWO', 'IDENTYFIKATORGMINY', 'NAZWYOBOCZNE', 'NAZWYDODATKOWE', 'NAZWYHISTORYCZNE', 'SKALA_WYSWIETLANIA'],
    "M2_PozostaleNazwyMiejscowosci": ['IDIIP', 'IDENTYFIKATORPRNG', 'IDENTYFIKATORSIMC', 'NAZWAGLOWNA', 'STATUSNAZWY', 'RODZAJOBIEKTU', 'NAZWAMIEJSCOWOSCINADR', 'DOPELNIACZ', 'PRZYMIOTNIK', 'GMINA', 'POWIAT', 'WOJEWODZTWO', 'IDENTYFIKATORGMINY', 'NAZWYOBOCZNE', 'NAZWYDODATKOWE', 'NAZWYHISTORYCZNE', 'SKALA_WYSWIETLANIA'],
    "O1_UrzedoweNazwyObiektowFizjograficznych": ['IDIIP', 'IDENTYFIKATORPRNG', 'IDENTYFIKATORZEWNETRZNY', 'NAZWAGLOWNA', 'STATUSNAZWY', 'RODZAJOBIEKTU', 'KATEGORIAOBIEKTU', 'DOPELNIACZ', 'NAZWYOBOCZNE', 'NAZWYHISTORYCZNE', 'SKALA_WYSWIETLANIA'],
    "O2_ZestandaryzowaneNazwyObiektowFizjograficznych": ['IDIIP', 'IDENTYFIKATORPRNG', 'IDENTYFIKATORZEWNETRZNY', 'NAZWAGLOWNA', 'STATUSNAZWY', 'RODZAJOBIEKTU', 'KATEGORIAOBIEKTU', 'DOPELNIACZ', 'NAZWYOBOCZNE', 'NAZWYHISTORYCZNE', 'SKALA_WYSWIETLANIA'],
    "O3_PozostaleNazwyObiektowFizjograficznych": ['IDIIP', 'IDENTYFIKATORPRNG', 'IDENTYFIKATORZEWNETRZNY', 'NAZWAGLOWNA', 'STATUSNAZWY', 'RODZAJOBIEKTU', 'KATEGORIAOBIEKTU', 'DOPELNIACZ', 'NAZWYOBOCZNE', 'NAZWYHISTORYCZNE', 'SKALA_WYSWIETLANIA'],
}


class BasePRGTool(BaseAreaTERYTMixin):
    """Bazowa klasa dla narzędzi pobierających dane z usługi WFS PRG."""

    WFS_URL = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/PRG/WFS/AdministrativeBoundaries"
    BATCH_SIZE = 500

    TOOL_LABEL = "Narzędzie PRG"
    TOOL_DESCRIPTION = "Pobiera dane z PRG WFS."
    LAYERS_CONFIG = []
    SUPPORTS_TERYT_ATTR_FILTER = False

    def __init__(self):
        self._teryt_dict = None

    @staticmethod
    def _default_gdb():
        return default_gdb()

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
            "Cały kraj",
            "Kaskadowy wybór z listy TERYT (Województwo -> Powiat)",
            "Wskaż obszar na mapie lub wybierz warstwę"
        ]
        param_method.value = "Cały kraj"

        # 1. Wskaż obszar (ołówek) lub warstwa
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

        # 2. Województwo (TERYT)
        param_woj = arcpy.Parameter(
            displayName="Województwo",
            name="wojewodztwo",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_woj.filter.list = ["(Ładowanie słownika...)"]
        param_woj.enabled = False

        # 3. Powiat (TERYT)
        param_pow = arcpy.Parameter(
            displayName="Powiat",
            name="powiat",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        param_pow.filter.list = ["(Ładowanie słownika...)"]
        param_pow.enabled = False

        # 4. Wybór warstw
        param_layers = arcpy.Parameter(
            displayName="Warstwy do pobrania",
            name="wybrane_warstwy",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            multiValue=True
        )
        all_titles = [cfg["title"] for cfg in self.LAYERS_CONFIG]
        param_layers.filter.list = all_titles
        param_layers.value = all_titles

        # 5. Docinanie granic (narzędziem Clip)
        param_clip = arcpy.Parameter(
            displayName="Docinaj geometrie obiektów do granic wybranego obszaru",
            name="clip_geoms",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_clip.value = False
        param_clip.enabled = False

        # 6. Geobaza docelowa
        param_out_ws = arcpy.Parameter(
            displayName="Geobaza docelowa",
            name="out_ws",
            datatype="DEWorkspace",
            parameterType="Required",
            direction="Input"
        )
        param_out_ws.filter.list = ["Local Database"]
        def_gdb = self._default_gdb()
        if def_gdb:
            param_out_ws.value = def_gdb

        # 7. Nadpisywanie
        param_overwrite = arcpy.Parameter(
            displayName="Nadpisz istniejące warstwy w geobazie",
            name="overwrite",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input"
        )
        param_overwrite.value = True

        # 8. Warstwy wynikowe (wyjście)
        param_out = arcpy.Parameter(
            displayName="Pobrane warstwy",
            name="out_layers",
            datatype="GPFeatureLayer",
            parameterType="Derived",
            direction="Output",
            multiValue=True
        )

        return [
            param_method,     # 0
            param_geom,       # 1
            param_woj,        # 2
            param_pow,        # 3
            param_layers,     # 4
            param_clip,       # 5
            param_out_ws,     # 6
            param_overwrite,  # 7
            param_out         # 8
        ]

    def updateParameters(self, parameters):
        if arcpy is None or not parameters:
            return

        method = parameters[0].valueAsText or "Cały kraj"

        if method == "Cały kraj":
            parameters[1].enabled = False
            parameters[2].enabled = False
            parameters[3].enabled = False
            parameters[5].enabled = False
            parameters[5].value = False
        elif method == "Wskaż obszar na mapie lub wybierz warstwę":
            parameters[1].enabled = True
            parameters[2].enabled = False
            parameters[3].enabled = False
            parameters[5].enabled = True
        else:  # Kaskadowy wybór z listy TERYT (Województwo -> Powiat)
            parameters[1].enabled = False
            parameters[2].enabled = True
            parameters[3].enabled = True
            parameters[5].enabled = True

            db = load_teryt_db()
            if not db:
                return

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

    def updateMessages(self, parameters):
        if arcpy is None or not parameters:
            return

        method = parameters[0].valueAsText or "Cały kraj"

        if method == "Wskaż obszar na mapie lub wybierz warstwę":
            if not parameters[1].value:
                parameters[1].setErrorMessage("Wskaż obszar poligonowy rysując go na mapie lub wybierz istniejącą warstwę.")
        elif "Kaskadowy wybór z listy TERYT" in method:
            if not load_teryt_db():
                parameters[2].setErrorMessage("Błąd: Plik 'slownik_teryt.json' nie został odnaleziony!")
            elif not parameters[2].value or (parameters[2].valueAsText or "").startswith("("):
                parameters[2].setErrorMessage("Wybierz co najmniej województwo ze słownika TERYT.")

        val = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
        if not val:
            parameters[4].setErrorMessage("Wybierz co najmniej jedną warstwę do pobrania.")

        self._check_large_volume_warning(parameters)

    def _check_large_volume_warning(self, parameters):
        pass

    # ------------------------------------------------------------------
    # Parsowanie geometrii i GML (Czysty Python)
    # ------------------------------------------------------------------
    @staticmethod
    def _pts_from_poslist(text):
        return pts_from_poslist(text)

    @staticmethod
    def _pts_from_coordinates(text):
        return pts_from_coordinates(text)

    def _parse_geometry_wkt(self, elem):
        """Parsuje geometrię GML dowolnego typu do ciągu WKT."""
        return parse_gml_geometry_wkt(elem)

    @staticmethod
    def _clean_field_name(tag):
        return clean_field_name(tag)

    @staticmethod
    def _clean_text(val):
        if not val or "�" not in val:
            return val
        replacements = {
            "Dziwn�w": "Dziwnów",
            "Elbl�g": "Elbląg",
            "Gda�sk": "Gdańsk",
            "Kamie�": "Kamień",
            "Mi�dzyzdroje": "Międzyzdroje",
            "Dw�r": "Dwór",
            "Gda�ski": "Gdański",
            "Smo�dzino": "Smołdzino",
            "W�adys�awowo": "Władysławowo",
            "�eba": "Łeba",
            "�winouj�cie": "Świnoujście",
            "Ko�obrzeg": "Kołobrzeg",
            "Sian�w": "Sianów",
            "Dar�owo": "Darłowo",
            "Trzebiat�w": "Trzebiatów",
            "B�dzino": "Będzino",
            "gmina Ko�obrzeg": "gmina Kołobrzeg",
            "Gminie Elbl�g": "Gminie Elbląg",
        }
        for bad, good in replacements.items():
            val = val.replace(bad, good)
        return val

    def _extract_feature_attributes(self, feat_el, cfg):
        attrs = {}
        for child in feat_el:
            tag = child.tag.split("}")[-1]
            if tag in ("msGeometry", "boundedBy", "the_geom", "geometry"):
                continue
            clean_name = self._clean_field_name(tag)
            val = self._clean_text((child.text or "").strip())
            attrs[clean_name] = val
        return attrs

    # ------------------------------------------------------------------
    # Pobieranie danych WFS pojedynczej i wielu warstw
    # ------------------------------------------------------------------
    def _iter_layer_wkt_pages(self, cfg, bbox_str, target_teryt_code):
        """Generator stron WFS: zwraca (page_features, page_field_names, error_msg, use_attr_filter)."""
        typename = cfg["typename"]
        url_params = {
            "SERVICE": "WFS",
            "REQUEST": "GetFeature",
            "VERSION": "1.1.0",
            "TYPENAME": typename
        }

        use_attr_filter = self.SUPPORTS_TERYT_ATTR_FILTER and bool(target_teryt_code)
        if use_attr_filter:
            safe_teryt = re.sub(r"[^0-9A-Za-z_.-]", "", str(target_teryt_code))
            ogc_filter = f'<Filter xmlns="http://www.opengis.net/ogc"><PropertyIsLike wildCard="*" singleChar="#" escapeChar="!"><PropertyName>TERYT</PropertyName><Literal>{safe_teryt}*</Literal></PropertyIsLike></Filter>'
            url_params["FILTER"] = ogc_filter
        elif bbox_str:
            url_params["BBOX"] = bbox_str

        raw_name = typename.split(":")[-1]
        schema_raw = PRG_SCHEMA_FIELDS.get(raw_name, [])
        base_field_names = [self._clean_field_name(f) for f in schema_raw]
        start_index = 0
        last_first_sig = None
        max_pages = 1000

        for _page in range(max_pages):
            if HttpClient.is_cancelled():
                raise ToolCancelled("Operacja anulowana przez użytkownika.")

            batch_params = dict(url_params)
            batch_params["STARTINDEX"] = str(start_index)
            batch_params["MAXFEATURES"] = str(self.BATCH_SIZE)

            query_url = f"{self.WFS_URL}?{urllib.parse.urlencode(batch_params)}"

            try:
                raw_xml = HttpClient.fetch_bytes(query_url, timeout=120)
            except ToolCancelled:
                raise
            except Exception as e:
                yield [], base_field_names, f"Błąd zapytania WFS (indeks {start_index}): {e}", use_attr_filter
                return

            try:
                root = ET.fromstring(raw_xml)
            except Exception as e:
                yield [], base_field_names, f"Błąd parsowania XML: {e}", use_attr_filter
                return

            wfs_err = check_wfs_exception(root)
            if wfs_err:
                yield [], base_field_names, f"Serwer WFS zwrócił błąd: {wfs_err}", use_attr_filter
                return

            raw_name = typename.split(":")[-1]
            feat_elems = root.findall(f".//{{*}}{raw_name}")
            if not feat_elems:
                feat_elems = root.findall(".//{*}FeatureMember/*")
            if not feat_elems:
                feat_elems = root.findall(".//{*}featureMember/*")

            batch_count = len(feat_elems)
            if batch_count == 0:
                break

            first_sig = feature_signature(feat_elems[0])
            if start_index > 0 and first_sig and first_sig == last_first_sig:
                break
            last_first_sig = first_sig

            page_features = []
            page_fields = list(base_field_names) if start_index == 0 else []
            page_fields_set = set(page_fields)

            for feat_el in feat_elems:
                wkt = self._parse_geometry_wkt(feat_el)
                if not wkt:
                    continue
                attrs = self._extract_feature_attributes(feat_el, cfg)
                for k in attrs.keys():
                    if k not in page_fields_set:
                        page_fields_set.add(k)
                        page_fields.append(k)
                page_features.append((wkt, attrs))

            yield page_features, page_fields, None, use_attr_filter

            start_index += batch_count
            if should_stop_wfs_pagination(root, batch_count, start_index, self.BATCH_SIZE):
                break

    def _fetch_layer_wkt_features(self, cfg, bbox_str, target_teryt_code):
        """Pobiera wszystkie obiekty warstwy z WFS do struktur (WKT, attrs) bez wywołań ArcPy."""
        wkt_features = []
        all_field_names = []
        seen_fields = set()
        error_msg = None
        use_attr_filter = False

        for page_feats, page_fields, err_msg, attr_f in self._iter_layer_wkt_pages(cfg, bbox_str, target_teryt_code):
            use_attr_filter = attr_f
            for fn in page_fields:
                if fn not in seen_fields:
                    seen_fields.add(fn)
                    all_field_names.append(fn)
            wkt_features.extend(page_feats)
            if err_msg:
                error_msg = err_msg
                break

        return cfg, wkt_features, all_field_names, error_msg, use_attr_filter

    # ------------------------------------------------------------------
    # Obszar i geometria maski
    # ------------------------------------------------------------------
    def _resolve_target_geometry(self, method, in_features, woj_id, pow_id, sr_2180, errors):
        if method == "Cały kraj":
            return None

        if method == "Wskaż obszar na mapie lub wybierz warstwę":
            if not in_features:
                errors.append("Brak geometrii lub warstwy wejściowej.")
                return None
            geoms = []
            with arcpy.da.SearchCursor(in_features, ["SHAPE@"]) as cur:
                for row in cur:
                    g = row[0]
                    if not g or g.area <= 0:
                        continue
                    sr_g = getattr(g, "spatialReference", None)
                    if sr_g and getattr(sr_g, "name", "Unknown") != "Unknown" and getattr(sr_g, "factoryCode", 0) != 2180:
                        try:
                            g = g.projectAs(sr_2180)
                        except Exception as proj_err:
                            errors.append(f"Nie można przeliczyć układu współrzędnych geometrii do EPSG:2180: {proj_err}")
                            return None
                    geoms.append(g)
            if not geoms:
                errors.append("Wskazany obszar nie zawiera prawidłowej geometrii poligonowej.")
                return None
            return union_geometries(geoms)

        target_id = pow_id or woj_id
        if not target_id:
            errors.append("Nie wybrano żadnej jednostki ze słownika TERYT.")
            return None

        target_type = "County" if pow_id else "Voivodeship"
        return resolve_uldk_boundary(target_id, target_type, sr_2180, errors)

    # ------------------------------------------------------------------
    # Zarządzanie klasami obiektów (TruncateTable)
    # ------------------------------------------------------------------
    def _ensure_fc(self, out_ws, fc_base_name, geom_type, overwrite, sr_2180):
        return ensure_feature_class(out_ws, fc_base_name, geom_type, overwrite, sr_2180)

    def _ensure_fields(self, out_fc, field_names):
        existing = {f.name.upper(): f.name for f in arcpy.ListFields(out_fc)}
        pending_specs = []
        pending_upper = set()
        for fname in field_names:
            f_up = fname.upper()
            if f_up not in existing and f_up not in pending_upper:
                pending_upper.add(f_up)
                pending_specs.append([fname, "TEXT", fname, 500])

        if pending_specs:
            try:
                add_fields_bulk(out_fc, pending_specs)
            except Exception:
                pass
            existing = {f.name.upper(): f.name for f in arcpy.ListFields(out_fc)}

        valid_cols = []
        seen = set()
        for fname in field_names:
            f_up = fname.upper()
            if f_up in seen or f_up not in existing:
                continue
            valid_cols.append(existing[f_up])
            seen.add(f_up)
        return valid_cols

    def _append_page_to_fc(self, state, page_feats, page_fields, use_attr_filter, target_geom, out_ws, overwrite, sr_2180):
        """Przetwarza jedną stronę WFS (parsowanie WKT, filtr przestrzenny, utworzenie/pola FC i InsertCursor) na wątku głównym."""
        for fn in page_fields:
            if fn not in state["known_fields_set"]:
                state["known_fields_set"].add(fn)
                state["known_fields"].append(fn)

        state["total_fetched"] += len(page_feats)
        page_to_save = []
        for wkt, attrs in page_feats:
            try:
                geom = arcpy.FromWKT(wkt, sr_2180)
            except Exception:
                continue
            if not geom:
                continue
            if target_geom and not use_attr_filter:
                try:
                    if target_geom.disjoint(geom):
                        continue
                except Exception:
                    continue
            page_to_save.append((geom, attrs))

        if not page_to_save:
            return

        cfg = state["cfg"]
        if state["out_fc"] is None:
            out_fc = self._ensure_fc(out_ws, cfg["fc_name"], cfg.get("geom_type", "POLYGON"), overwrite, sr_2180)
            valid_fields = self._ensure_fields(out_fc, state["known_fields"])
            field_lengths = {f.name.upper(): f.length for f in arcpy.ListFields(out_fc) if f.type == "String"}
            state["out_fc"] = out_fc
            state["valid_fields"] = valid_fields
            state["field_lengths"] = field_lengths
            state["cursor_cols"] = ["SHAPE@"] + valid_fields
        else:
            existing_upper = {vf.upper() for vf in state["valid_fields"]}
            missing_in_fc = [fn for fn in state["known_fields"] if fn.upper() not in existing_upper]
            if missing_in_fc:
                valid_fields = self._ensure_fields(state["out_fc"], state["known_fields"])
                state["valid_fields"] = valid_fields
                state["field_lengths"] = {
                    f.name.upper(): f.length for f in arcpy.ListFields(state["out_fc"]) if f.type == "String"
                }
                state["cursor_cols"] = ["SHAPE@"] + valid_fields

        valid_fields = state["valid_fields"]
        field_lengths = state["field_lengths"]
        with arcpy.da.InsertCursor(state["out_fc"], state["cursor_cols"]) as icur:
            for geom, attrs in page_to_save:
                row_vals = [geom]
                for k in valid_fields:
                    ku = k.upper()
                    val = attrs.get(ku, "")
                    max_l = field_lengths.get(ku)
                    if isinstance(val, str) and max_l and len(val) > max_l:
                        val = val[:max_l]
                    row_vals.append(val)
                icur.insertRow(row_vals)
                state["total_saved"] += 1

    def _stream_layer_to_fc(self, cfg, bbox_str, target_teryt_code, target_geom, out_ws, overwrite, sr_2180, messages):
        """Pobiera strony WFS i na bieżąco zapisuje je do geobazy bez buforowania całości w RAM."""
        title = cfg["title"]
        typename = cfg["typename"]
        fc_name = cfg["fc_name"]

        messages.addMessage("-" * 50)
        messages.addMessage(f"Pobieranie warstwy: {title} ({typename})")

        state = {
            "cfg": cfg,
            "out_fc": None,
            "known_fields": [],
            "known_fields_set": set(),
            "valid_fields": [],
            "field_lengths": {},
            "cursor_cols": ["SHAPE@"],
            "total_fetched": 0,
            "total_saved": 0,
        }

        for page_feats, page_fields, err_msg, use_attr_filter in self._iter_layer_wkt_pages(cfg, bbox_str, target_teryt_code):
            if err_msg:
                messages.addErrorMessage(f"Błąd podczas pobierania {title}: {err_msg}")
                return None
            self._append_page_to_fc(
                state, page_feats, page_fields, use_attr_filter, target_geom, out_ws, overwrite, sr_2180
            )

        messages.addMessage(f" - Pobrano {state['total_fetched']} obiektów z serwera, zapisano: {state['total_saved']}.")
        out_fc = state["out_fc"]
        if out_fc is None:
            if overwrite:
                fc_safe = arcpy.ValidateTableName(fc_name, out_ws)
                existing_fc = os.path.join(out_ws, fc_safe)
                if truncate_existing_fc(existing_fc):
                    messages.addMessage(f" - Wyczyszczono istniejącą warstwę (brak obiektów w obszarze): {fc_safe}")
            messages.addWarningMessage(f"Brak obiektów do zapisania dla warstwy: {title}")
            return None

        self._add_to_map(out_fc)
        return out_fc

    def _stream_layers_parallel_to_fc(self, target_configs, bbox_str, target_teryt_code, target_geom, out_ws, overwrite, sr_2180, messages):
        """Równolegle pobiera wiele warstw WFS w wątkach i na bieżąco zapisuje strony w geobazie na wątku głównym."""
        num_layers = len(target_configs)
        max_workers = min(4, num_layers)
        messages.addMessage("=" * 60)
        messages.addMessage(f"Pobieranie równoległe {num_layers} warstw WFS (wątki: {max_workers})...")

        states = [
            {
                "cfg": cfg,
                "out_fc": None,
                "known_fields": [],
                "known_fields_set": set(),
                "valid_fields": [],
                "field_lengths": {},
                "cursor_cols": ["SHAPE@"],
                "total_fetched": 0,
                "total_saved": 0,
                "error": None,
                "done": False,
            }
            for cfg in target_configs
        ]

        q = queue.Queue()
        page_sem = threading.Semaphore(max_workers * 2)

        def _producer(idx, cfg):
            try:
                for page_feats, page_fields, err_msg, use_attr_filter in self._iter_layer_wkt_pages(
                    cfg, bbox_str, target_teryt_code
                ):
                    if err_msg:
                        q.put(("error", idx, err_msg))
                        return
                    while not page_sem.acquire(timeout=0.5):
                        if HttpClient.is_cancelled():
                            raise ToolCancelled("Operacja anulowana przez użytkownika.")
                    try:
                        q.put(("page", idx, page_feats, page_fields, use_attr_filter))
                    except Exception:
                        page_sem.release()
                        raise
            except ToolCancelled:
                pass
            except Exception as ex:
                q.put(("error", idx, f"Błąd wątku pobierania: {ex}"))
            finally:
                q.put(("done", idx))

        cancelled = False
        with HttpClient.worker_scope(messages):
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
            try:
                for idx, cfg in enumerate(target_configs):
                    executor.submit(_producer, idx, cfg)

                remaining = num_layers
                while remaining > 0:
                    if HttpClient.is_cancelled():
                        cancelled = True
                        HttpClient.request_cancel()
                        raise ToolCancelled("Operacja anulowana przez użytkownika.")
                    try:
                        msg = q.get(timeout=0.5)
                    except queue.Empty:
                        continue

                    kind = msg[0]
                    idx = msg[1]
                    if kind == "page":
                        try:
                            _, _, page_feats, page_fields, use_attr_filter = msg
                        finally:
                            page_sem.release()
                        if states[idx]["error"] is None:
                            self._append_page_to_fc(
                                states[idx],
                                page_feats,
                                page_fields,
                                use_attr_filter,
                                target_geom,
                                out_ws,
                                overwrite,
                                sr_2180,
                            )
                    elif kind == "error":
                        states[idx]["error"] = msg[2]
                    elif kind == "done":
                        states[idx]["done"] = True
                        remaining -= 1
            except ToolCancelled:
                cancelled = True
                HttpClient.request_cancel()
                executor.shutdown(wait=False, cancel_futures=True)
                raise
            finally:
                if cancelled:
                    executor.shutdown(wait=False, cancel_futures=True)
                else:
                    executor.shutdown(wait=True)

        created_fcs = []
        for st in states:
            cfg = st["cfg"]
            title = cfg["title"]
            typename = cfg["typename"]
            fc_name = cfg["fc_name"]

            messages.addMessage("-" * 50)
            messages.addMessage(f"Pobieranie warstwy: {title} ({typename})")

            if st["error"]:
                messages.addErrorMessage(f"Błąd podczas pobierania {title}: {st['error']}")
                continue

            messages.addMessage(f" - Pobrano {st['total_fetched']} obiektów z serwera, zapisano: {st['total_saved']}.")
            out_fc = st["out_fc"]
            if out_fc is None:
                if overwrite:
                    fc_safe = arcpy.ValidateTableName(fc_name, out_ws)
                    existing_fc = os.path.join(out_ws, fc_safe)
                    if truncate_existing_fc(existing_fc):
                        messages.addMessage(f" - Wyczyszczono istniejącą warstwę (brak obiektów w obszarze): {fc_safe}")
                messages.addWarningMessage(f"Brak obiektów do zapisania dla warstwy: {title}")
                continue

            self._add_to_map(out_fc)
            created_fcs.append(out_fc)

        return created_fcs

    # ------------------------------------------------------------------
    # Dodawanie warstw do mapy
    # ------------------------------------------------------------------
    def _add_to_map(self, fc_path):
        add_layer_to_map(fc_path)

    # ------------------------------------------------------------------
    # Główna pętla wykonawcza execute (Pobieranie równoległe + Zapis ArcPy)
    # ------------------------------------------------------------------
    def execute(self, parameters, messages):
        if arcpy is None:
            messages.addErrorMessage("Biblioteka ArcPy nie jest dostępna.")
            return

        check_for_updates(messages)
        sr_2180 = arcpy.SpatialReference(2180)

        # 1. Odczyt parametrów (9 parametrów)
        method = parameters[0].valueAsText or "Cały kraj"
        in_features = parameters[1].value
        raw_woj = parameters[2].valueAsText
        raw_pow = parameters[3].valueAsText
        sel_layer_titles = parameters[4].values if hasattr(parameters[4], "values") else parameters[4].valueAsText
        clip_geoms = bool(parameters[5].value) if method != "Cały kraj" else False
        out_ws = parameters[6].valueAsText
        overwrite = bool(parameters[7].value)

        if not out_ws or not arcpy.Exists(out_ws):
            messages.addErrorMessage(f"Wskazana geobaza docelowa nie istnieje: '{out_ws}'.")
            return

        if sel_layer_titles is None:
            sel_layer_titles = []
        elif isinstance(sel_layer_titles, str):
            sel_layer_titles = [s.strip("'\" ") for s in sel_layer_titles.split(";")]

        target_configs = [cfg for cfg in self.LAYERS_CONFIG if cfg["title"] in sel_layer_titles]
        if not target_configs:
            messages.addErrorMessage("Nie wybrano żadnej prawidłowej warstwy z listy.")
            return

        woj_id = _clean_code(raw_woj)
        pow_id = _clean_code(raw_pow)

        # 2. Ustalenie obszaru i geometrii filtra
        errors = []
        target_geom = None
        target_teryt_code = None

        if "Kaskadowy wybór z listy TERYT" in method:
            target_teryt_code = pow_id or woj_id
            messages.addMessage(f"Obszar TERYT: Woj={woj_id}, Pow={pow_id} (Kod filtru: {target_teryt_code})")

        need_spatial_geom = (method != "Cały kraj") and (clip_geoms or not (self.SUPPORTS_TERYT_ATTR_FILTER and target_teryt_code))
        if need_spatial_geom:
            try:
                target_geom = self._resolve_target_geometry(method, in_features, woj_id, pow_id, sr_2180, errors)
            except ToolCancelled:
                messages.addWarningMessage("Przerwano przez użytkownika.")
                return
            if errors:
                for err in errors:
                    messages.addErrorMessage(err)
                return

        bbox_str = None
        if target_geom:
            ext = target_geom.extent
            # W usłudze WFS 1.1.0 PRG dla EPSG:2180 kolejność osi to Northing (Y), Easting (X)
            bbox_str = f"{ext.YMin:.3f},{ext.XMin:.3f},{ext.YMax:.3f},{ext.XMax:.3f},urn:ogc:def:crs:EPSG::2180"

        messages.addMessage(f"Metoda określenia obszaru: {method}")
        messages.addMessage(f"Liczba warstw do pobrania: {len(target_configs)}")

        # 3. Pobieranie danych z serwera WFS (bezpośrednio przy not clip_geoms, wątkowo przed Clip przy docinaniu)
        num_layers = len(target_configs)
        created_fcs = []

        if not clip_geoms:
            try:
                if num_layers == 1:
                    out_fc = self._stream_layer_to_fc(
                        target_configs[0], bbox_str, target_teryt_code, target_geom, out_ws, overwrite, sr_2180, messages
                    )
                    if out_fc:
                        created_fcs.append(out_fc)
                else:
                    created_fcs = self._stream_layers_parallel_to_fc(
                        target_configs, bbox_str, target_teryt_code, target_geom, out_ws, overwrite, sr_2180, messages
                    )
            except ToolCancelled:
                messages.addWarningMessage("Operacja przerwana przez użytkownika.")
                return
            messages.addMessage("=" * 60)
            messages.addMessage(f"Zakończono pobieranie. Utworzono / zaktualizowano {len(created_fcs)} warstw w geobazie.")
            parameters[8].value = created_fcs
            return

        max_workers = min(4, num_layers)

        messages.addMessage("=" * 60)
        if num_layers > 1:
            messages.addMessage(f"Pobieranie równoległe danych WFS dla {num_layers} warstw (wątki: {max_workers})...")
        else:
            messages.addMessage(f"Pobieranie danych WFS dla warstwy: {target_configs[0]['title']}...")

        layer_results = []
        cancelled = False
        try:
            if num_layers > 1:
                with HttpClient.worker_scope(messages):
                    executor = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
                    try:
                        future_to_cfg = {
                            executor.submit(self._fetch_layer_wkt_features, cfg, bbox_str, target_teryt_code): cfg
                            for cfg in target_configs
                        }
                        for future in HttpClient.iter_completed_cancellable(future_to_cfg):
                            cfg = future_to_cfg[future]
                            try:
                                layer_results.append(future.result())
                            except ToolCancelled:
                                cancelled = True
                                HttpClient.request_cancel()
                                executor.shutdown(wait=False, cancel_futures=True)
                                break
                            except Exception as ex:
                                layer_results.append((cfg, [], [], f"Błąd wątku pobierania: {ex}", False))
                    except ToolCancelled:
                        cancelled = True
                        HttpClient.request_cancel()
                        executor.shutdown(wait=False, cancel_futures=True)
                    finally:
                        executor.shutdown(wait=True)
            else:
                layer_results.append(self._fetch_layer_wkt_features(target_configs[0], bbox_str, target_teryt_code))
        except ToolCancelled:
            cancelled = True

        if cancelled:
            messages.addWarningMessage("Operacja przerwana przez użytkownika.")
            return

        # Sortowanie wyników wg pierwotnej kolejności warstw
        cfg_order = {cfg["typename"]: i for i, cfg in enumerate(target_configs)}
        layer_results.sort(key=lambda r: cfg_order.get(r[0]["typename"], 0))

        created_fcs = []

        # 4. Bezpieczny zapis pobranych danych do geobazy (na wątku głównym)
        for cfg, wkt_features, all_field_names, err_msg, use_attr_filter in layer_results:
            typename = cfg["typename"]
            title = cfg["title"]
            fc_name = cfg["fc_name"]
            geom_type = cfg.get("geom_type", "POLYGON")

            messages.addMessage("-" * 50)
            messages.addMessage(f"Przetwarzanie warstwy: {title} ({typename})")

            if err_msg:
                messages.addErrorMessage(f"Błąd podczas pobierania {title}: {err_msg}")
                continue

            features_to_save = []
            for wkt, attrs in wkt_features:
                try:
                    geom = arcpy.FromWKT(wkt, sr_2180)
                except Exception:
                    continue
                if not geom:
                    continue
                if target_geom and not use_attr_filter:
                    try:
                        if target_geom.disjoint(geom):
                            continue
                    except Exception:
                        continue
                features_to_save.append((geom, attrs))

            messages.addMessage(f" - Pobrano {len(wkt_features)} obiektów z serwera, pasujących przestrzennie: {len(features_to_save)}.")

            if not features_to_save:
                if overwrite:
                    fc_safe = arcpy.ValidateTableName(fc_name, out_ws)
                    existing_fc = os.path.join(out_ws, fc_safe)
                    if truncate_existing_fc(existing_fc):
                        messages.addMessage(f" - Wyczyszczono istniejącą warstwę (brak obiektów w obszarze): {fc_safe}")
                messages.addWarningMessage(f"Brak obiektów do zapisania dla warstwy: {title}")
                continue

            # Przygotowanie klasy obiektów
            out_fc = self._ensure_fc(out_ws, fc_name, geom_type, overwrite, sr_2180)
            valid_fields = self._ensure_fields(out_fc, all_field_names)
            field_lengths = {f.name.upper(): f.length for f in arcpy.ListFields(out_fc) if f.type == "String"}
            cursor_cols = ["SHAPE@"] + valid_fields

            # Docinanie Clip do obszaru przed dopisaniem do docelowej warstwy (nie kasuje istniejących rekordów przy overwrite=False)
            if clip_geoms and target_geom:
                messages.addMessage(f" - Przycinanie warstwy {fc_name} narzędziem Clip do granic wskazanego obszaru...")
                mask_fc = None
                src_temp_fc = None
                clipped_fc = None
                clipped_ok = False
                try:
                    mask_fc = arcpy.CreateUniqueName("mask_boundary", "memory")
                    arcpy.management.CreateFeatureclass("memory", os.path.basename(mask_fc), "POLYGON", spatial_reference=sr_2180)
                    with arcpy.da.InsertCursor(mask_fc, ["SHAPE@"]) as mcur:
                        mcur.insertRow([target_geom])

                    src_temp_fc = arcpy.CreateUniqueName("src_temp", "memory")
                    arcpy.management.CreateFeatureclass("memory", os.path.basename(src_temp_fc), geom_type, spatial_reference=sr_2180)
                    self._ensure_fields(src_temp_fc, valid_fields)
                    with arcpy.da.InsertCursor(src_temp_fc, cursor_cols) as tcur:
                        for geom, attrs in features_to_save:
                            row_vals = [geom]
                            for k in valid_fields:
                                val = attrs.get(k.upper(), "")
                                max_l = field_lengths.get(k.upper())
                                if isinstance(val, str) and max_l and len(val) > max_l:
                                    val = val[:max_l]
                                row_vals.append(val)
                            tcur.insertRow(row_vals)

                    clipped_fc = arcpy.CreateUniqueName("clipped_temp", "memory")
                    arcpy.analysis.Clip(src_temp_fc, mask_fc, clipped_fc)

                    messages.addMessage(f" - Zapisywanie przyciętych obiektów do: {fc_name}...")
                    with arcpy.da.SearchCursor(clipped_fc, cursor_cols) as scur:
                        with arcpy.da.InsertCursor(out_fc, cursor_cols) as icur:
                            for row in scur:
                                icur.insertRow(row)
                    clipped_ok = True
                    messages.addMessage(" - Przycinanie zakończone pomyślnie.")
                except Exception as e:
                    messages.addWarningMessage(f"Nie udało się przyciąć obiektów narzędziem Clip: {e}. Zapisuję pełne obrysy.")
                finally:
                    for tmp_fc in (mask_fc, src_temp_fc, clipped_fc):
                        if tmp_fc and arcpy.Exists(tmp_fc):
                            try:
                                arcpy.management.Delete(tmp_fc)
                            except Exception:
                                pass
                if clipped_ok:
                    self._add_to_map(out_fc)
                    created_fcs.append(out_fc)
                    continue

            messages.addMessage(f" - Zapisywanie obiektów do: {fc_name}...")
            with arcpy.da.InsertCursor(out_fc, cursor_cols) as icur:
                for geom, attrs in features_to_save:
                    row_vals = [geom]
                    for k in valid_fields:
                        val = attrs.get(k.upper(), "")
                        max_l = field_lengths.get(k.upper())
                        if isinstance(val, str) and max_l and len(val) > max_l:
                            val = val[:max_l]
                        row_vals.append(val)
                    icur.insertRow(row_vals)

            self._add_to_map(out_fc)
            created_fcs.append(out_fc)

        # 5. Podsumowanie
        messages.addMessage("=" * 60)
        messages.addMessage(f"Zakończono pobieranie. Utworzono / zaktualizowano {len(created_fcs)} warstw w geobazie.")
        parameters[8].value = created_fcs
