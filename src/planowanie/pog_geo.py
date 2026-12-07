# -*- coding: utf-8 -*-
"""Narzędzia geodezyjne, transliteracja nazw oraz definicje profili POG."""

import math
import re

PL_CHARS = {
    ord('ą'): 'a', ord('ć'): 'c', ord('ę'): 'e', ord('ł'): 'l', ord('ń'): 'n',
    ord('ó'): 'o', ord('ś'): 's', ord('ź'): 'z', ord('ż'): 'z',
    ord('Ą'): 'A', ord('Ć'): 'C', ord('Ę'): 'E', ord('Ł'): 'L', ord('Ń'): 'N',
    ord('Ó'): 'O', ord('Ś'): 'S', ord('Ź'): 'Z', ord('Ż'): 'Z',
}

_GRS80_A = 6378137.0
_GRS80_F = 1.0 / 298.257222101
_GRS80_B = _GRS80_A * (1.0 - _GRS80_F)
_GRS80_E2 = (_GRS80_A * _GRS80_A - _GRS80_B * _GRS80_B) / (_GRS80_A * _GRS80_A)
_GRS80_EP2 = (_GRS80_A * _GRS80_A - _GRS80_B * _GRS80_B) / (_GRS80_B * _GRS80_B)
_GRS80_E1 = (1.0 - math.sqrt(1.0 - _GRS80_E2)) / (1.0 + math.sqrt(1.0 - _GRS80_E2))
_GRS80_MU_DIV = _GRS80_A * (1.0 - _GRS80_E2 / 4.0 - 3.0 * _GRS80_E2 ** 2 / 64.0 - 5.0 * _GRS80_E2 ** 3 / 256.0)

KOLORY_STREF_POG = {
    "SW": {"nazwa": "Strefa wielofunkcyjna z zabudową mieszkaniową wielorodzinną", "kolor": "#B89578", "rgb": [184, 149, 120]},
    "SJ": {"nazwa": "Strefa wielofunkcyjna z zabudową mieszkaniową jednorodzinną", "kolor": "#EEC97A", "rgb": [238, 201, 122]},
    "SZ": {"nazwa": "Strefa wielofunkcyjna z zabudową zagrodową", "kolor": "#FEE88B", "rgb": [254, 232, 139]},
    "SU": {"nazwa": "Strefa usługowa", "kolor": "#FFAA99", "rgb": [255, 170, 153]},
    "SH": {"nazwa": "Strefa handlu wielkopowierzchniowego", "kolor": "#FF93D3", "rgb": [255, 147, 211]},
    "SP": {"nazwa": "Strefa gospodarcza", "kolor": "#C590DE", "rgb": [197, 144, 222]},
    "SR": {"nazwa": "Strefa produkcji rolniczej", "kolor": "#FEEF64", "rgb": [254, 239, 100]},
    "SI": {"nazwa": "Strefa infrastrukturalna", "kolor": "#CCCCCC", "rgb": [204, 204, 204]},
    "SN": {"nazwa": "Strefa zieleni i rekreacji", "kolor": "#BBF58B", "rgb": [187, 245, 139]},
    "SC": {"nazwa": "Strefa cmentarzy", "kolor": "#94D4C4", "rgb": [148, 212, 196]},
    "SG": {"nazwa": "Strefa górnictwa", "kolor": "#FCD4FF", "rgb": [252, 212, 255]},
    "SO": {"nazwa": "Strefa otwarta", "kolor": "#F0FFCC", "rgb": [240, 255, 204]},
    "SK": {"nazwa": "Strefa komunikacyjna", "kolor": "#F2F2F2", "rgb": [242, 242, 242]},
    "INNA": {"nazwa": "Inna strefa planistyczna", "kolor": "#BEBEBE", "rgb": [190, 190, 190]},
}


def to_ascii_name(text):
    if not text:
        return ""
    trans = text.translate(PL_CHARS)
    return re.sub(r"[^a-zA-Z0-9_]", "_", trans).strip("_")


class POGGeoMixin(object):
    """Normalizacja osi, orientacji pierścieni oraz transformacja układów PL do WGS84."""

    @classmethod
    def _normalize_ring(cls, ring, epsg=None, is_urn=True):
        """Konwertuje punkty pierścienia do standardu GIS (X=Easting, Y=Northing)."""
        if not ring:
            return []
        c1, c2 = ring[0]
        if epsg in (4326, 4258):
            if 45.0 <= c1 <= 56.0 and 12.0 <= c2 <= 26.0:
                return [(pt[1], pt[0]) for pt in ring]
            return list(ring)
        if epsg == 2176:
            if c1 > 5680000 and c2 < 5680000:
                return [(pt[1], pt[0]) for pt in ring]
            if c2 > 5680000 and c1 < 5680000:
                return list(ring)
        if epsg in (2177, 2178, 2179) or (c1 > 6000000 or c2 > 6000000):
            if c2 >= 6000000 and c1 < 6200000:
                return [(pt[1], pt[0]) for pt in ring]
            elif c1 >= 6000000 and c2 < 6200000:
                return list(ring)
        if is_urn:
            return [(pt[1], pt[0]) for pt in ring]
        return list(ring)

    @staticmethod
    def _orient_ring(ring, clockwise=True):
        if len(ring) < 3:
            return ring
        pts = list(ring)
        if pts[0] != pts[-1]:
            pts.append(pts[0])
        area2 = 0.0
        for (x1, y1), (x2, y2) in zip(pts[:-1], pts[1:]):
            area2 += (x1 * y2 - x2 * y1)
        is_cw = area2 < 0
        if clockwise != is_cw:
            pts.reverse()
        return pts

    @classmethod
    def _coord_to_wgs84(cls, easting, northing, epsg=2177):
        if epsg in (4326, 4258):
            return round(float(easting), 6), round(float(northing), 6)
        if epsg == 3857:
            lon_rad = easting / _GRS80_A
            lat_rad = 2.0 * math.atan(math.exp(northing / _GRS80_A)) - math.pi / 2.0
            return round(math.degrees(lon_rad), 6), round(math.degrees(lat_rad), 6)

        if epsg == 2180:
            L0 = math.radians(19.0)
            m0 = 0.9993
            x = (northing + 5300000.0) / m0
            y = (easting - 500000.0) / m0
        else:
            zone = epsg - 2171 if 2176 <= epsg <= 2179 else 6
            L0 = math.radians(zone * 3.0)
            m0 = 0.999923
            x = northing / m0
            y = (easting - (zone * 1000000.0 + 500000.0)) / m0

        M = x
        mu = M / _GRS80_MU_DIV
        phi1 = (
            mu
            + (3.0 * _GRS80_E1 / 2.0 - 27.0 * _GRS80_E1 ** 3 / 32.0) * math.sin(2.0 * mu)
            + (21.0 * _GRS80_E1 ** 2 / 16.0 - 55.0 * _GRS80_E1 ** 4 / 32.0) * math.sin(4.0 * mu)
            + (151.0 * _GRS80_E1 ** 3 / 96.0) * math.sin(6.0 * mu)
        )

        sin_phi1 = math.sin(phi1)
        tan_phi1 = math.tan(phi1)
        cos_phi1 = math.cos(phi1)
        N1 = _GRS80_A / math.sqrt(1.0 - _GRS80_E2 * sin_phi1 ** 2)
        T1 = tan_phi1 ** 2
        C1 = _GRS80_EP2 * cos_phi1 ** 2
        R1 = _GRS80_A * (1.0 - _GRS80_E2) / ((1.0 - _GRS80_E2 * sin_phi1 ** 2) ** 1.5)
        D = y / N1

        lat = phi1 - (N1 * tan_phi1 / R1) * (
            D * D / 2.0
            - (5.0 + 3.0 * T1 + 10.0 * C1 - 4.0 * C1 * C1 - 9.0 * _GRS80_EP2) * D ** 4 / 24.0
            + (61.0 + 90.0 * T1 + 298.0 * C1 + 45.0 * T1 * T1 - 252.0 * _GRS80_EP2 - 3.0 * C1 * C1) * D ** 6 / 720.0
        )
        lon = L0 + (
            D
            - (1.0 + 2.0 * T1 + C1) * D ** 3 / 6.0
            + (5.0 - 2.0 * C1 + 28.0 * T1 - 3.0 * C1 * C1 + 8.0 * _GRS80_EP2 + 24.0 * T1 * T1) * D ** 5 / 120.0
        ) / cos_phi1

        return round(math.degrees(lon), 6), round(math.degrees(lat), 6)
