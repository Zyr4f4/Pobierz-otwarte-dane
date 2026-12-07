# -*- coding: utf-8 -*-
"""Wspólne narzędzia parsowania geometrii i pól GML (czysty Python)."""

import re

DEFAULT_RESERVED_FIELDS = ("FID", "SHAPE", "SHAPE_LENGTH", "SHAPE_AREA", "OBJECTID")
_FAST_POSLIST_RE = re.compile(r"^[\s0-9.+eE-]+$")


def pts_from_poslist(text, dim=2, swap_axes=True):
    """Konwertuje tekst gml:posList na listę ciągów 'X Y'."""
    step = max(2, int(dim or 2))
    coords = text.strip().split()
    pts = []
    for i in range(0, len(coords) - step + 1, step):
        try:
            c1, c2 = float(coords[i]), float(coords[i + 1])
        except ValueError:
            continue
        x, y = (c2, c1) if swap_axes else (c1, c2)
        pts.append(f"{x} {y}")
    return pts


def pts_from_coordinates(text, swap_axes=False):
    """Konwertuje tekst gml:coordinates na listę ciągów 'X Y'."""
    pts = []
    for pair in text.strip().split():
        parts = pair.split(",")
        if len(parts) >= 2:
            try:
                c1, c2 = float(parts[0]), float(parts[1])
            except ValueError:
                continue
            x, y = (c2, c1) if swap_axes else (c1, c2)
            pts.append(f"{x} {y}")
    return pts


def _ring_wkt_from_poslist(text, dim=2, swap_axes=True):
    """Szybko konwertuje gml:posList bezpośrednio do ciągu 'X1 Y1, X2 Y2, ...' bez konwersji float dla każdego punktu."""
    step = max(2, int(dim or 2))
    if _FAST_POSLIST_RE.match(text):
        coords = text.split()
        limit = len(coords) - (len(coords) % step)
        if limit < step:
            return ""
        c1s = coords[0:limit:step]
        c2s = coords[1:limit:step]
        pairs = zip(c2s, c1s) if swap_axes else zip(c1s, c2s)
        return ", ".join(f"{x} {y}" for x, y in pairs)
    return ", ".join(pts_from_poslist(text, dim=step, swap_axes=swap_axes))


def _extract_ring_wkt(container, default_swap_axes=True):
    pl = container.find(".//{*}posList")
    if pl is not None and pl.text:
        dim = 2
        raw_dim = pl.attrib.get("srsDimension")
        if raw_dim:
            try:
                dim = max(2, int(raw_dim))
            except ValueError:
                dim = 2
        return _ring_wkt_from_poslist(pl.text, dim=dim, swap_axes=default_swap_axes)

    coords_el = container.find(".//{*}coordinates")
    if coords_el is not None and coords_el.text:
        return ", ".join(pts_from_coordinates(coords_el.text, swap_axes=False))
    return ""


def parse_gml_geometry_wkt(elem, default_swap_axes=True):
    """Parsuje geometrię GML dowolnego typu (Polygon/PolygonPatch/MultiPolygon/LineString/MultiLineString/Point) do WKT."""
    poly_els = []
    line_els = []
    point_el = None

    for sub in elem.iter():
        tag = sub.tag.split("}")[-1]
        if tag in ("Polygon", "PolygonPatch"):
            poly_els.append(sub)
        elif tag in ("LineString", "Curve"):
            line_els.append(sub)
        elif tag == "Point" and point_el is None:
            point_el = sub

    polygons = []
    for poly_el in poly_els:
        ext_el = None
        int_els = []
        for child in poly_el:
            ctag = child.tag.split("}")[-1]
            if ctag in ("exterior", "outerBoundaryIs") and ext_el is None:
                ext_el = child
            elif ctag in ("interior", "innerBoundaryIs"):
                int_els.append(child)

        if ext_el is None:
            ext_el = poly_el.find(".//{*}exterior")
            if ext_el is None:
                ext_el = poly_el.find(".//{*}outerBoundaryIs")
            if not int_els:
                int_els = poly_el.findall(".//{*}interior") + poly_el.findall(".//{*}innerBoundaryIs")

        rings = []
        if ext_el is not None:
            ring_wkt = _extract_ring_wkt(ext_el, default_swap_axes=default_swap_axes)
            if ring_wkt:
                rings.append(f"({ring_wkt})")

        for int_el in int_els:
            ring_wkt = _extract_ring_wkt(int_el, default_swap_axes=default_swap_axes)
            if ring_wkt:
                rings.append(f"({ring_wkt})")

        if rings:
            polygons.append(f"({', '.join(rings)})")

    if len(polygons) == 1:
        return f"POLYGON {polygons[0]}"
    if len(polygons) > 1:
        return f"MULTIPOLYGON ({', '.join(polygons)})"

    lines = []
    for line_el in line_els:
        line_wkt = _extract_ring_wkt(line_el, default_swap_axes=default_swap_axes)
        if line_wkt:
            lines.append(f"({line_wkt})")

    if len(lines) == 1:
        return f"LINESTRING {lines[0]}"
    if len(lines) > 1:
        return f"MULTILINESTRING ({', '.join(lines)})"

    if point_el is not None:
        pos_el = point_el.find(".//{*}pos")
        if pos_el is None:
            pos_el = point_el.find(".//{*}posList")
        if pos_el is not None and pos_el.text:
            pts = pts_from_poslist(pos_el.text, swap_axes=default_swap_axes)
            if pts:
                return f"POINT ({pts[0]})"
        coords_el = point_el.find(".//{*}coordinates")
        if coords_el is not None and coords_el.text:
            pts = pts_from_coordinates(coords_el.text, swap_axes=False)
            if pts:
                return f"POINT ({pts[0]})"

    return None


def clean_field_name(tag, reserved=DEFAULT_RESERVED_FIELDS, max_len=31):
    """Normalizuje nazwę tagu XML/GML do bezpiecznej nazwy kolumny GDB/DBF."""
    clean_name = re.sub(r"[^A-Za-z0-9_]", "_", str(tag)).upper()
    if clean_name and clean_name[0].isdigit():
        clean_name = "F_" + clean_name
    if clean_name in set(reserved):
        clean_name = clean_name + "_WFS"
    return clean_name[:max_len]
