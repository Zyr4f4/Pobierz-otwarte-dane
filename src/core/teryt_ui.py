# -*- coding: utf-8 -*-
"""Wspólna obsługa TERYT i rozstrzygania geometrii obszaru (ULDK + warstwa użytkownika)."""

import re
import urllib.parse

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.utils import HttpClient, ToolCancelled, union_geometries
from src.core.gdb import default_gdb


def extract_teryt_code(val):
    """Wyciąga kod TERYT z formatu 'Nazwa (KOD)', zakotwiczony na końcu (bezpieczny dla '(miasto)')."""
    if not val:
        return None
    s = str(val).strip()
    if s.startswith("(") or s == "#":
        return None
    m = re.search(r"\(([^()]+)\)\s*$", s)
    if m:
        return m.group(1).strip()
    return s


def build_teryt_lookups(db):
    """Buduje słowniki (woj_lookup, pow_lookup, gmi_lookup) z załadowanego JSON TERYT."""
    woj_lookup = {}
    pow_lookup = {}
    gmi_lookup = {}
    if not db:
        return woj_lookup, pow_lookup, gmi_lookup

    for w_code, w_name in db.get("wojewodztwa", {}).items():
        woj_lookup[str(w_code).strip()] = w_name

    for _, pows in db.get("powiaty", {}).items():
        for p_code, p_name in pows.items():
            pow_lookup[str(p_code).strip()] = p_name

    for _, gmis in db.get("gminy", {}).items():
        for g_code, g_name in gmis.items():
            clean_g = str(g_code).strip()
            gmi_lookup[clean_g] = g_name
            if "_" in clean_g:
                gmi_lookup[clean_g.split("_")[0]] = g_name

    return woj_lookup, pow_lookup, gmi_lookup


def resolve_uldk_boundary(target_id, target_type, sr_2180, errors, timeout=30):
    """Pobiera obrys jednostki (Commune/County/Voivodeship) z usługi ULDK jako geometrię ArcPy."""
    url = f"https://uldk.gugik.gov.pl/?request=Get{target_type}ById&id={urllib.parse.quote(str(target_id))}&result=geom_wkt"
    try:
        resp = HttpClient.fetch_text(url, timeout=timeout)
        lines = [ln.strip() for ln in resp.split("\n") if ln.strip()]
        if lines and lines[0] == "0" and len(lines) >= 2:
            wkt = lines[1].split(";")[-1].strip()
            geom = arcpy.FromWKT(wkt, sr_2180)
            if geom and geom.area > 0:
                return geom
    except ToolCancelled:
        raise
    except Exception as e:
        errors.append(f"Błąd pobierania obrysu jednostki TERYT {target_id} z ULDK: {e}")
        return None

    errors.append(f"Nie udało się uzyskać geometrii dla jednostki TERYT {target_id}.")
    return None


class BaseAreaTERYTMixin(object):
    """Lekka klasa bazowa zapewniająca domyślną geobazę oraz rozstrzyganie geometrii obszaru."""

    @staticmethod
    def _default_gdb():
        return default_gdb()

    def _resolve_target_geometry(self, method, in_features, woj_id, pow_id, sr_2180, errors, gmi_id=None):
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

        target_id = gmi_id or pow_id or woj_id
        if not target_id:
            errors.append("Nie wybrano żadnej jednostki ze słownika TERYT.")
            return None

        target_type = "Commune" if gmi_id else ("County" if pow_id else "Voivodeship")
        return resolve_uldk_boundary(target_id, target_type, sr_2180, errors)
