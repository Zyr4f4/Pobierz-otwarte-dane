# -*- coding: utf-8 -*-
"""Matematyczny model podziału sekcyjnego PL-1992 (EPSG:2180) oraz obsługa godeł map."""

import math
import re

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

try:
    from src.core.godla_data import PL1992_SHEETS_100K
except ImportError:
    PL1992_SHEETS_100K = {}


# Parametry elipsoidy GRS80 i odwzorowania EPSG:2180 (PUWG 1992)
_GRS80_A = 6378137.0
_GRS80_F = 1.0 / 298.257222101
_GRS80_E2 = 2.0 * _GRS80_F - _GRS80_F * _GRS80_F
_GRS80_EP2 = _GRS80_E2 / (1.0 - _GRS80_E2)
_GRS80_E4 = _GRS80_E2 * _GRS80_E2
_GRS80_E6 = _GRS80_E4 * _GRS80_E2
_GRS80_E1 = (1.0 - math.sqrt(1.0 - _GRS80_E2)) / (1.0 + math.sqrt(1.0 - _GRS80_E2))

_TM_K0 = 0.9993
_TM_LON0 = math.radians(19.0)
_TM_FE = 500000.0
_TM_FN = -5300000.0

_M_C0 = 1.0 - _GRS80_E2 / 4.0 - 3.0 * _GRS80_E4 / 64.0 - 5.0 * _GRS80_E6 / 256.0
_M_C2 = 3.0 * _GRS80_E2 / 8.0 + 3.0 * _GRS80_E4 / 32.0 + 45.0 * _GRS80_E6 / 1024.0
_M_C4 = 15.0 * _GRS80_E4 / 256.0 + 45.0 * _GRS80_E6 / 1024.0
_M_C6 = 35.0 * _GRS80_E6 / 3072.0


def lonlat_to_epsg2180(lon_deg, lat_deg):
    """Przelicza współrzędne geograficzne GRS80/WGS84 (lon, lat) w stopniach na EPSG:2180 (E, N)."""
    phi = math.radians(float(lat_deg))
    lam = math.radians(float(lon_deg))
    sinp = math.sin(phi)
    cosp = math.cos(phi)
    tanp = math.tan(phi)

    n_val = _GRS80_A / math.sqrt(1.0 - _GRS80_E2 * sinp * sinp)
    t_val = tanp * tanp
    c_val = _GRS80_EP2 * cosp * cosp
    a_val = cosp * (lam - _TM_LON0)

    m_val = _GRS80_A * (
        _M_C0 * phi
        - _M_C2 * math.sin(2.0 * phi)
        + _M_C4 * math.sin(4.0 * phi)
        - _M_C6 * math.sin(6.0 * phi)
    )

    e_coord = _TM_FE + _TM_K0 * n_val * (
        a_val
        + (1.0 - t_val + c_val) * (a_val ** 3) / 6.0
        + (5.0 - 18.0 * t_val + t_val * t_val + 72.0 * c_val - 58.0 * _GRS80_EP2) * (a_val ** 5) / 120.0
    )
    n_coord = _TM_FN + _TM_K0 * (
        m_val
        + n_val * tanp * (
            (a_val ** 2) / 2.0
            + (5.0 - t_val + 9.0 * c_val + 4.0 * c_val * c_val) * (a_val ** 4) / 24.0
            + (61.0 - 58.0 * t_val + t_val * t_val + 600.0 * c_val - 330.0 * _GRS80_EP2) * (a_val ** 6) / 720.0
        )
    )
    return e_coord, n_coord


def epsg2180_to_lonlat(e_coord, n_coord):
    """Przelicza współrzędne EPSG:2180 (E, N) w metrach na (lon, lat) w stopniach."""
    x = float(e_coord) - _TM_FE
    y = float(n_coord) - _TM_FN

    m_val = y / _TM_K0
    mu = m_val / (_GRS80_A * _M_C0)

    e1_2 = _GRS80_E1 * _GRS80_E1
    e1_3 = e1_2 * _GRS80_E1
    e1_4 = e1_2 * e1_2

    phi1 = (
        mu
        + (3.0 * _GRS80_E1 / 2.0 - 27.0 * e1_3 / 32.0) * math.sin(2.0 * mu)
        + (21.0 * e1_2 / 16.0 - 55.0 * e1_4 / 32.0) * math.sin(4.0 * mu)
        + (151.0 * e1_3 / 96.0) * math.sin(6.0 * mu)
        + (1097.0 * e1_4 / 512.0) * math.sin(8.0 * mu)
    )

    sin1 = math.sin(phi1)
    cos1 = math.cos(phi1)
    tan1 = math.tan(phi1)

    c1 = _GRS80_EP2 * cos1 * cos1
    t1 = tan1 * tan1
    n1 = _GRS80_A / math.sqrt(1.0 - _GRS80_E2 * sin1 * sin1)
    r1 = _GRS80_A * (1.0 - _GRS80_E2) / ((1.0 - _GRS80_E2 * sin1 * sin1) ** 1.5)
    d = x / (n1 * _TM_K0)

    d2 = d * d
    d3 = d2 * d
    d4 = d2 * d2
    d5 = d4 * d
    d6 = d4 * d2

    lat = phi1 - (n1 * tan1 / r1) * (
        d2 / 2.0
        - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * c1 * c1 - 9.0 * _GRS80_EP2) * d4 / 24.0
        + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * t1 * t1 - 252.0 * _GRS80_EP2 - 3.0 * c1 * c1) * d6 / 720.0
    )
    lon = _TM_LON0 + (
        d
        - (1.0 + 2.0 * t1 + c1) * d3 / 6.0
        + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * c1 * c1 + 8.0 * _GRS80_EP2 + 24.0 * t1 * t1) * d5 / 120.0
    ) / cos1

    lon_deg = math.degrees(lon)
    lat_deg = math.degrees(lat)

    # Jedna iteracja korekty względem projekcji wprost zapewnia dokładność < 0.1 mm na skrajach kraju
    e_chk, n_chk = lonlat_to_epsg2180(lon_deg, lat_deg)
    lat_deg += math.degrees((float(n_coord) - n_chk) / (_TM_K0 * r1))
    lon_deg += math.degrees((float(e_coord) - e_chk) / (_TM_K0 * n1 * cos1))
    return lon_deg, lat_deg


class PL1992SheetGrid(object):
    """Podział sekcyjny map w układzie PL-1992 (od skali 1:100 000 do 1:2 500)."""

    BDOT_SCALES = ("1:100 000", "1:50 000", "1:25 000", "1:10 000")
    ALL_SCALES = ("1:100 000", "1:50 000", "1:25 000", "1:10 000", "1:5 000", "1:2 500")
    SCALE_DENOM = {
        "1:100 000": 100000,
        "1:50 000": 50000,
        "1:25 000": 25000,
        "1:10 000": 10000,
        "1:5 000": 5000,
        "1:2 500": 2500,
    }
    DENOM_TO_SCALE = {v: k for k, v in SCALE_DENOM.items()}

    Q50 = ("A", "B", "C", "D")
    Q25 = ("a", "b", "c", "d")
    Q10 = ("1", "2", "3", "4")
    Q5 = ("1", "2", "3", "4")
    Q2500 = ("1", "2", "3", "4")

    _GODLO_RE = re.compile(
        r"^\s*([A-Za-z])-(\d{1,2})-(\d{1,3})"
        r"(?:-([A-Da-d])"
        r"(?:-([A-Da-d])"
        r"(?:-([1-4])"
        r"(?:-([1-4])"
        r"(?:-([1-4]))?)?)?)?)?\s*$"
    )
    _SPLIT_RE = re.compile(r"[\s,;]+")

    @classmethod
    def _ensure_scale(cls, scale):
        if scale in cls.SCALE_DENOM:
            return scale
        s_txt = str(scale or "").strip().replace(" ", "")
        for k, d in cls.SCALE_DENOM.items():
            if s_txt == str(d) or s_txt == k.replace(" ", ""):
                return k
        raise ValueError(f"Nieznana skala opracowania: {scale}")

    @classmethod
    def parse_godlo(cls, text):
        """Parsuje godło PL-1992 (od 1:100 000 do 1:2 500) i zwraca słownik znormalizowanych składników."""
        raw = str(text or "").strip()
        m = cls._GODLO_RE.match(raw)
        if not m:
            raise ValueError(f"Nieprawidłowe godło arkusza PL-1992: '{text}'")

        band = m.group(1).upper()
        zone = int(m.group(2))
        num_100k = int(m.group(3))
        if not ("A" <= band <= "Z"):
            raise ValueError(f"Nieprawidłowy pas arkusza: '{band}'")
        if zone < 1 or zone > 60:
            raise ValueError(f"Nieprawidłowy słup (strefa): '{zone}'")
        if num_100k < 1 or num_100k > 144:
            raise ValueError(f"Numer arkusza 1:100 000 poza zakresem 1..144: '{num_100k}'")

        q50 = m.group(4).upper() if m.group(4) else None
        q25 = m.group(5).lower() if m.group(5) else None
        q10 = m.group(6) if m.group(6) else None
        q5 = m.group(7) if m.group(7) else None
        q2500 = m.group(8) if m.group(8) else None

        parent_100k = f"{band}-{zone:02d}-{num_100k:03d}"
        parent_100k_unpadded = f"{band}-{zone}-{num_100k}"

        parts = [parent_100k]
        parts_unpadded = [parent_100k_unpadded]
        scale = "1:100 000"

        if q50 is not None:
            parts.append(q50)
            parts_unpadded.append(q50)
            scale = "1:50 000"
        if q25 is not None:
            parts.append(q25)
            parts_unpadded.append(q25)
            scale = "1:25 000"
        if q10 is not None:
            parts.append(q10)
            parts_unpadded.append(q10)
            scale = "1:10 000"
        if q5 is not None:
            parts.append(q5)
            parts_unpadded.append(q5)
            scale = "1:5 000"
        if q2500 is not None:
            parts.append(q2500)
            parts_unpadded.append(q2500)
            scale = "1:2 500"

        return {
            "godlo": "-".join(parts),
            "godlo_raw": "-".join(parts_unpadded),
            "scale": scale,
            "denom": cls.SCALE_DENOM[scale],
            "band": band,
            "zone": zone,
            "num_100k": num_100k,
            "parent_100k": parent_100k,
            "q50": q50,
            "q25": q25,
            "q10": q10,
            "q5": q5,
            "q2500": q2500,
        }

    @classmethod
    def normalize_godlo(cls, text, zero_pad=True):
        """Zwraca znormalizowane godło (z 3-cyfrowym numerem 1:100k lub bez zer wiodących)."""
        info = cls.parse_godlo(text)
        return info["godlo"] if zero_pad else info["godlo_raw"]

    @staticmethod
    def _subdivide_bbox(lon_w, lat_s, lon_e, lat_n, idx):
        mid_lon = 0.5 * (lon_w + lon_e)
        mid_lat = 0.5 * (lat_s + lat_n)
        if idx == 0:
            return lon_w, mid_lat, mid_lon, lat_n
        if idx == 1:
            return mid_lon, mid_lat, lon_e, lat_n
        if idx == 2:
            return lon_w, lat_s, mid_lon, mid_lat
        return mid_lon, lat_s, lon_e, mid_lat

    @classmethod
    def sheet_lonlat_bounds(cls, godlo):
        """Zwraca (lon_w, lat_s, lon_e, lat_n) w stopniach dla podanego godła."""
        info = cls.parse_godlo(godlo)
        band_idx = ord(info["band"]) - ord("A")
        lat_s_band = band_idx * 4.0
        lat_n_band = lat_s_band + 4.0
        lon_w_zone = (info["zone"] - 31) * 6.0

        row = (info["num_100k"] - 1) // 12
        col = (info["num_100k"] - 1) % 12
        d_lat = 4.0 / 12.0
        d_lon = 6.0 / 12.0

        lat_n = lat_n_band - row * d_lat
        lat_s = lat_n - d_lat
        lon_w = lon_w_zone + col * d_lon
        lon_e = lon_w + d_lon

        if info["q50"] is not None:
            lon_w, lat_s, lon_e, lat_n = cls._subdivide_bbox(
                lon_w, lat_s, lon_e, lat_n, cls.Q50.index(info["q50"])
            )
        if info["q25"] is not None:
            lon_w, lat_s, lon_e, lat_n = cls._subdivide_bbox(
                lon_w, lat_s, lon_e, lat_n, cls.Q25.index(info["q25"])
            )
        if info["q10"] is not None:
            lon_w, lat_s, lon_e, lat_n = cls._subdivide_bbox(
                lon_w, lat_s, lon_e, lat_n, cls.Q10.index(info["q10"])
            )
        if info["q5"] is not None:
            lon_w, lat_s, lon_e, lat_n = cls._subdivide_bbox(
                lon_w, lat_s, lon_e, lat_n, cls.Q5.index(info["q5"])
            )
        if info["q2500"] is not None:
            lon_w, lat_s, lon_e, lat_n = cls._subdivide_bbox(
                lon_w, lat_s, lon_e, lat_n, cls.Q2500.index(info["q2500"])
            )
        return lon_w, lat_s, lon_e, lat_n

    @classmethod
    def sheet_ring_2180(cls, godlo, steps_per_edge=4):
        """Zwraca zamknięty pierścień wierzchołków (E, N) w EPSG:2180 dla trapezu arkusza."""
        lon_w, lat_s, lon_e, lat_n = cls.sheet_lonlat_bounds(godlo)
        n_steps = max(1, int(steps_per_edge))
        pts = []

        # Kolejno: dół (W->E), prawa (S->N), góra (E->W), lewa (N->S)
        for i in range(n_steps):
            t = i / float(n_steps)
            pts.append(lonlat_to_epsg2180(lon_w + t * (lon_e - lon_w), lat_s))
        for i in range(n_steps):
            t = i / float(n_steps)
            pts.append(lonlat_to_epsg2180(lon_e, lat_s + t * (lat_n - lat_s)))
        for i in range(n_steps):
            t = i / float(n_steps)
            pts.append(lonlat_to_epsg2180(lon_e - t * (lon_e - lon_w), lat_n))
        for i in range(n_steps):
            t = i / float(n_steps)
            pts.append(lonlat_to_epsg2180(lon_w, lat_n - t * (lat_n - lat_s)))

        pts.append(pts[0])
        return pts

    @classmethod
    def sheet_wkt_2180(cls, godlo, steps_per_edge=4):
        """Zwraca WKT POLYGON arkusza w EPSG:2180."""
        ring = cls.sheet_ring_2180(godlo, steps_per_edge=steps_per_edge)
        coords = ", ".join(f"{x:.3f} {y:.3f}" for x, y in ring)
        return f"POLYGON (({coords}))"

    @classmethod
    def sheet_bbox_2180(cls, godlo, steps_per_edge=4):
        """Zwraca (xmin, ymin, xmax, ymax) arkusza w EPSG:2180."""
        ring = cls.sheet_ring_2180(godlo, steps_per_edge=steps_per_edge)
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        return min(xs), min(ys), max(xs), max(ys)

    @classmethod
    def sheet_center_2180(cls, godlo):
        """Zwraca środek geograficzny arkusza przeliczony na EPSG:2180."""
        lon_w, lat_s, lon_e, lat_n = cls.sheet_lonlat_bounds(godlo)
        return lonlat_to_epsg2180(0.5 * (lon_w + lon_e), 0.5 * (lat_s + lat_n))

    @classmethod
    def point_lonlat_to_godlo(cls, lon_deg, lat_deg, scale="1:10 000"):
        """Wyznacza godło PL-1992 zawierające wskazany punkt (lon, lat) w stopniach."""
        scale = cls._ensure_scale(scale)
        lon = float(lon_deg)
        lat = float(lat_deg)

        band_idx = int(math.floor(lat / 4.0))
        band = chr(ord("A") + band_idx)
        lat_n_band = (band_idx + 1) * 4.0

        zone = int(math.floor(lon / 6.0)) + 31
        lon_w_zone = (zone - 31) * 6.0

        d_lat = 4.0 / 12.0
        d_lon = 6.0 / 12.0
        row = min(11, max(0, int(math.floor((lat_n_band - lat) / d_lat))))
        col = min(11, max(0, int(math.floor((lon - lon_w_zone) / d_lon))))
        num_100k = row * 12 + col + 1

        lat_n = lat_n_band - row * d_lat
        lat_s = lat_n - d_lat
        lon_w = lon_w_zone + col * d_lon
        lon_e = lon_w + d_lon

        parts = [f"{band}-{zone:02d}-{num_100k:03d}"]
        denom = cls.SCALE_DENOM[scale]
        sub_levels = (
            (50000, cls.Q50),
            (25000, cls.Q25),
            (10000, cls.Q10),
            (5000, cls.Q5),
            (2500, cls.Q2500),
        )
        for level_denom, labels in sub_levels:
            if denom > level_denom:
                break
            mid_lon = 0.5 * (lon_w + lon_e)
            mid_lat = 0.5 * (lat_s + lat_n)
            is_east = 1 if lon >= mid_lon else 0
            is_south = 2 if lat < mid_lat else 0
            idx = is_south + is_east
            parts.append(labels[idx])
            lon_w, lat_s, lon_e, lat_n = cls._subdivide_bbox(lon_w, lat_s, lon_e, lat_n, idx)

        return "-".join(parts)

    @classmethod
    def point_2180_to_godlo(cls, e_coord, n_coord, scale="1:10 000"):
        """Wyznacza godło PL-1992 zawierające punkt (E, N) w EPSG:2180."""
        lon, lat = epsg2180_to_lonlat(e_coord, n_coord)
        return cls.point_lonlat_to_godlo(lon, lat, scale=scale)

    @classmethod
    def get_name_100k(cls, godlo):
        """Zwraca nazwę arkusza 1:100 000 ze słownika pokrycia Polski (lub pusty ciąg)."""
        try:
            info = cls.parse_godlo(godlo)
        except ValueError:
            return ""
        entry = PL1992_SHEETS_100K.get(info["parent_100k"])
        return entry[0] if entry else ""

    @classmethod
    def is_in_poland(cls, godlo):
        """Sprawdza na podstawie 64-bitowej maski, czy arkusz leży w pokryciu Polski."""
        if not PL1992_SHEETS_100K:
            return True
        info = cls.parse_godlo(godlo)
        entry = PL1992_SHEETS_100K.get(info["parent_100k"])
        if not entry:
            return False
        mask = entry[1]
        if mask == 0:
            return False

        if info["q50"] is None:
            return True
        i50 = cls.Q50.index(info["q50"])
        if info["q25"] is None:
            return bool((mask >> (i50 * 16)) & 0xFFFF)
        i25 = cls.Q25.index(info["q25"])
        if info["q10"] is None:
            return bool((mask >> (i50 * 16 + i25 * 4)) & 0xF)
        i10 = cls.Q10.index(info["q10"])
        return bool((mask >> (i50 * 16 + i25 * 4 + i10)) & 1)

    @classmethod
    def _expand_100k_from_mask(cls, g100, mask, scale):
        """Rozwija arkusz 1:100 000 na listę istniejących godeł w docelowej skali wg maski."""
        if scale == "1:100 000":
            return [g100] if mask else []

        out = []
        if scale == "1:50 000":
            for i50, l50 in enumerate(cls.Q50):
                if (mask >> (i50 * 16)) & 0xFFFF:
                    out.append(f"{g100}-{l50}")
            return out

        if scale == "1:25 000":
            for i50, l50 in enumerate(cls.Q50):
                if not ((mask >> (i50 * 16)) & 0xFFFF):
                    continue
                for i25, l25 in enumerate(cls.Q25):
                    if (mask >> (i50 * 16 + i25 * 4)) & 0xF:
                        out.append(f"{g100}-{l50}-{l25}")
            return out

        # 1:10 000 oraz mniejsze (1:5 000, 1:2 500)
        sheets_10k = []
        for i50, l50 in enumerate(cls.Q50):
            if not ((mask >> (i50 * 16)) & 0xFFFF):
                continue
            for i25, l25 in enumerate(cls.Q25):
                if not ((mask >> (i50 * 16 + i25 * 4)) & 0xF):
                    continue
                for i10, l10 in enumerate(cls.Q10):
                    if (mask >> (i50 * 16 + i25 * 4 + i10)) & 1:
                        sheets_10k.append(f"{g100}-{l50}-{l25}-{l10}")

        if scale == "1:10 000":
            return sheets_10k
        if scale == "1:5 000":
            return [f"{g10}-{l5}" for g10 in sheets_10k for l5 in cls.Q5]
        if scale == "1:2 500":
            return [f"{g10}-{l5}-{l25}" for g10 in sheets_10k for l5 in cls.Q5 for l25 in cls.Q2500]
        return sheets_10k

    @classmethod
    def list_poland_sheets(cls, scale="1:10 000", parent_100k=None):
        """Zwraca posortowaną listę godeł Polski dla wskazanej skali (opcjonalnie w ramach 1:100k)."""
        scale = cls._ensure_scale(scale)
        if parent_100k is not None:
            norm_p = cls.parse_godlo(parent_100k)["parent_100k"]
            entry = PL1992_SHEETS_100K.get(norm_p)
            if not entry:
                return []
            return cls._expand_100k_from_mask(norm_p, entry[1], scale)

        result = []
        for g100 in sorted(PL1992_SHEETS_100K.keys()):
            _, mask = PL1992_SHEETS_100K[g100]
            result.extend(cls._expand_100k_from_mask(g100, mask, scale))
        return result

    @classmethod
    def _expand_single_to_scale(cls, info, target_scale, only_poland=True):
        """Przekształca sparsowane godło dowolnej skali na listę godeł w target_scale."""
        target_denom = cls.SCALE_DENOM[target_scale]
        src_denom = info["denom"]

        # Przycinanie w górę (szczegółowe -> ogólniejsze)
        if src_denom <= target_denom:
            parts = [info["parent_100k"]]
            if target_denom <= 50000 and info["q50"]:
                parts.append(info["q50"])
            if target_denom <= 25000 and info["q25"]:
                parts.append(info["q25"])
            if target_denom <= 10000 and info["q10"]:
                parts.append(info["q10"])
            if target_denom <= 5000 and info["q5"]:
                parts.append(info["q5"])
            if target_denom <= 2500 and info["q2500"]:
                parts.append(info["q2500"])
            cand = "-".join(parts)
            if only_poland and not cls.is_in_poland(cand):
                return []
            return [cand]

        # Rozwijanie w dół (ogólniejsze -> szczegółowe)
        current = [info["godlo"]]
        if info["q50"] is None and target_denom <= 50000:
            current = [f"{g}-{q}" for g in current for q in cls.Q50]
        if info["q25"] is None and target_denom <= 25000:
            current = [f"{g}-{q}" for g in current for q in cls.Q25]
        if info["q10"] is None and target_denom <= 10000:
            current = [f"{g}-{q}" for g in current for q in cls.Q10]
        if info["q5"] is None and target_denom <= 5000:
            current = [f"{g}-{q}" for g in current for q in cls.Q5]
        if info["q2500"] is None and target_denom <= 2500:
            current = [f"{g}-{q}" for g in current for q in cls.Q2500]

        if only_poland:
            current = [g for g in current if cls.is_in_poland(g)]
        return current

    @classmethod
    def expand_godlo_input(cls, raw_text, target_scale, only_poland=True):
        """Parsuje tekst z jednym lub wieloma godłami i rozwija/przycina je do target_scale."""
        target_scale = cls._ensure_scale(target_scale)
        tokens = [t.strip() for t in cls._SPLIT_RE.split(str(raw_text or "")) if t.strip()]
        valid = []
        seen = set()
        invalid = []

        for tok in tokens:
            try:
                info = cls.parse_godlo(tok)
            except ValueError:
                invalid.append(tok)
                continue
            for g in cls._expand_single_to_scale(info, target_scale, only_poland=only_poland):
                if g not in seen:
                    seen.add(g)
                    valid.append(g)

        return valid, invalid

    @classmethod
    def _lonlat_range_for_bbox_2180(cls, bbox_2180):
        xmin, ymin, xmax, ymax = [float(v) for v in bbox_2180]
        xmid = 0.5 * (xmin + xmax)
        ymid = 0.5 * (ymin + ymax)
        sample_pts = (
            (xmin, ymin), (xmid, ymin), (xmax, ymin),
            (xmax, ymid), (xmax, ymax), (xmid, ymax),
            (xmin, ymax), (xmin, ymid),
        )
        lons = []
        lats = []
        for x, y in sample_pts:
            lo, la = epsg2180_to_lonlat(x, y)
            lons.append(lo)
            lats.append(la)
        margin = 0.02
        return min(lons) - margin, min(lats) - margin, max(lons) + margin, max(lats) + margin

    @staticmethod
    def _bboxes_overlap(a, b):
        return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])

    @classmethod
    def sheets_in_bbox_2180(cls, bbox_2180, scale="1:10 000", only_poland=True):
        """Zwraca posortowaną listę godeł w zadanej skali, których zasięg przecina bbox_2180."""
        scale = cls._ensure_scale(scale)
        xmin, ymin, xmax, ymax = [float(v) for v in bbox_2180]
        target_bbox = (min(xmin, xmax), min(ymin, ymax), max(xmin, xmax), max(ymin, ymax))
        lon_w, lat_s, lon_e, lat_n = cls._lonlat_range_for_bbox_2180(target_bbox)
        geo_range = (lon_w, lat_s, lon_e, lat_n)

        candidates_100k = []
        if only_poland and PL1992_SHEETS_100K:
            for g100, (_, mask) in PL1992_SHEETS_100K.items():
                if not mask:
                    continue
                if cls._bboxes_overlap(cls.sheet_lonlat_bounds(g100), geo_range):
                    candidates_100k.append((g100, mask))
        else:
            band_min = max(0, int(math.floor(lat_s / 4.0)))
            band_max = min(25, int(math.floor(lat_n / 4.0)))
            zone_min = max(1, int(math.floor(lon_w / 6.0)) + 31)
            zone_max = min(60, int(math.floor(lon_e / 6.0)) + 31)
            for b_idx in range(band_min, band_max + 1):
                band = chr(ord("A") + b_idx)
                for zone in range(zone_min, zone_max + 1):
                    for num in range(1, 145):
                        g100 = f"{band}-{zone:02d}-{num:03d}"
                        if cls._bboxes_overlap(cls.sheet_lonlat_bounds(g100), geo_range):
                            candidates_100k.append((g100, 0xFFFFFFFFFFFFFFFF))

        result = []
        for g100, mask in sorted(candidates_100k, key=lambda item: item[0]):
            for g in cls._expand_100k_from_mask(g100, mask, scale):
                if not cls._bboxes_overlap(cls.sheet_lonlat_bounds(g), geo_range):
                    continue
                if cls._bboxes_overlap(cls.sheet_bbox_2180(g, steps_per_edge=2), target_bbox):
                    result.append(g)
        return result

    @classmethod
    def sheets_intersecting_geometry(cls, aoi_geom, scale="1:10 000", sr_2180=None, only_poland=True):
        """Zwraca listę krotek (godlo, wkt_2180) arkuszy przecinających geometrię AOI (lub całą Polskę gdy None)."""
        scale = cls._ensure_scale(scale)
        if aoi_geom is None:
            sheets = cls.list_poland_sheets(scale)
            return [(g, cls.sheet_wkt_2180(g)) for g in sheets]

        ext = aoi_geom.extent
        bbox = (ext.XMin, ext.YMin, ext.XMax, ext.YMax)
        candidates = cls.sheets_in_bbox_2180(bbox, scale=scale, only_poland=only_poland)

        out = []
        can_test_disjoint = arcpy is not None and callable(getattr(aoi_geom, "disjoint", None))
        for g in candidates:
            wkt = cls.sheet_wkt_2180(g)
            if can_test_disjoint:
                try:
                    tile_geom = arcpy.FromWKT(wkt, sr_2180)
                    if callable(getattr(tile_geom, "disjoint", None)) and tile_geom.disjoint(aoi_geom):
                        continue
                except Exception:
                    pass
            out.append((g, wkt))
        return out
