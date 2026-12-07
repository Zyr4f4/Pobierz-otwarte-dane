# -*- coding: utf-8 -*-
import re
import urllib.parse
import xml.etree.ElementTree as ET
from src.adresy.base_kina import BaseKINATool, extract_id, build_teryt_lookups
from src.utils import HttpClient, ToolCancelled


class PobierzUliceKINAImpl(BaseKINATool):
    DEFAULT_TILE_SIZE = 2500
    DEFAULT_OUT_NAME = "Pobrane_Ulice_KINA"
    GEOM_TYPE = "POLYLINE"
    FALLBACK_TYPENAME = "A08_Ulice"
    UNIT_LABEL = "odc."
    ADDED_LABEL = "Dodano nowych ulic"
    SAVE_ERROR_LABEL = "Zapis ulicy"

    # Pola w 100% zgodne z atrybutami warstwy A08_Ulice oraz nazwami powiatu i województwa
    FIELDS_DEFINITION = [
        ["WOJEWODZTWO", "TEXT", "Województwo", 60],
        ["POWIAT", "TEXT", "Powiat", 60],
        ["NAZWA_GMINY", "TEXT", "Nazwa gminy", 60],
        ["ID_GMINY", "TEXT", "ID gminy", 20],
        ["NAZWA_MIEJSCOWOSCI", "TEXT", "Nazwa miejscowości", 80],
        ["ID_MIEJSCOWOSCI", "TEXT", "ID miejscowości", 20],
        ["NAZWA_ULICY", "TEXT", "Nazwa ulicy", 100],
        ["ID_ULICY", "TEXT", "ID ulicy", 20],
        ["ID_IIP", "TEXT", "ID IIP", 150],
    ]
    FIELD_MAX_LEN = {f[0]: f[3] for f in FIELDS_DEFINITION}
    ATTR_MAPPING = dict(
        BaseKINATool.ATTR_MAPPING,
        NAZWA_MIEJSCOWOSCI=["nazwa_miejscowosci", "miejscowosc", "czmiejscowosci"],
        NAZWA_ULICY=[
            "nazwa_ulicy", "nazwaulicy", "nazwaglownyczlon",
            "nazwaglowyczon", "nazwaglowa", "ulica", "nazwa",
        ],
    )

    def _resolve_typename(self, tiles):
        candidate_typenames = [self.FALLBACK_TYPENAME]
        try:
            cap_url = f"{self.WFS_URL}?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=1.1.0"
            cap_xml = HttpClient.fetch_text(cap_url, timeout=20)
            found_names = re.findall(r"<(?:\w+:)?Name>([^<]+)</(?:\w+:)?Name>", cap_xml, re.IGNORECASE)
            for n in found_names:
                clean_n = n.strip()
                local_part = clean_n.split(":")[-1].lower()
                if "ulic" in local_part and "punkt" not in local_part and local_part != "adresyulice":
                    if clean_n not in candidate_typenames:
                        candidate_typenames.insert(0, clean_n)
        except ToolCancelled:
            raise
        except Exception:
            pass

        actual_typename = self.FALLBACK_TYPENAME
        if tiles:
            probe_x1, probe_y1, probe_x2, probe_y2 = tiles[0]
            probe_bbox = f"{probe_y1},{probe_x1},{probe_y2},{probe_x2},urn:ogc:def:crs:EPSG::2180"
            for candidate in candidate_typenames:
                probe_params = {
                    "SERVICE": "WFS",
                    "REQUEST": "GetFeature",
                    "VERSION": "1.1.0",
                    "TYPENAME": candidate,
                    "SRSNAME": "urn:ogc:def:crs:EPSG::2180",
                    "BBOX": probe_bbox,
                    "MAXFEATURES": "1",
                }
                probe_url = f"{self.WFS_URL}?{urllib.parse.urlencode(probe_params)}"
                try:
                    probe_resp = HttpClient.fetch_text(probe_url, timeout=25)
                    if (
                        "FeatureCollection" in probe_resp
                        and "ExceptionReport" not in probe_resp
                        and "ServiceException" not in probe_resp
                    ):
                        actual_typename = candidate
                        break
                except ToolCancelled:
                    raise
                except Exception:
                    continue
        return actual_typename

    def _parse_features(self, xml_bytes, errors):
        return self._parse_gml_lines(xml_bytes, errors)

    def _parse_gml_lines(self, xml_bytes, errors):
        try:
            root = ET.fromstring(xml_bytes)
        except Exception as e:
            errors.append(f"Parsowanie GML linii ulic: {e}")
            return []

        root_tag = root.tag.split("}")[-1]
        if root_tag in ("ExceptionReport", "ServiceExceptionReport"):
            msg = " ".join(t.strip() for t in root.itertext() if t.strip())
            errors.append(f"Błąd usługi WFS: {msg[:300]}")
            return []

        features = []
        seen_nodes = set()
        num_re = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")

        members = root.findall(".//{*}member") + root.findall(".//{*}featureMember")
        if members:
            cand_nodes = [list(m)[0] for m in members if len(list(m)) > 0]
        else:
            cand_nodes = [el for el in root.iter() if el.tag.split("}")[-1].lower().endswith("ulice")]

        for feat_node in cand_nodes:
            if id(feat_node) in seen_nodes:
                continue
            seen_nodes.add(id(feat_node))

            attrs = {}
            for k, v in feat_node.attrib.items():
                attr_name = k.split("}")[-1].lower()
                if attr_name in ("id", "gml_id"):
                    attrs["gml_id"] = v.strip()

            parts = []
            for node in feat_node.iter():
                tag = node.tag.split("}")[-1].lower()
                if tag in ("boundedby", "envelope", "lowercorner", "uppercorner"):
                    continue
                if tag in ("poslist", "coordinates") and node.text:
                    dim = 2
                    raw_dim = node.attrib.get("srsDimension")
                    if raw_dim:
                        try:
                            dim = max(2, int(raw_dim))
                        except ValueError:
                            dim = 2
                    coords = [float(c) for c in num_re.findall(node.text)]
                    if len(coords) >= dim * 2:
                        pts = []
                        for idx in range(0, len(coords) - dim + 1, dim):
                            x, y = coords[idx + 1], coords[idx]  # Northing, Easting -> X, Y
                            pts.append(f"{x} {y}")
                        if len(pts) >= 2:
                            parts.append("(" + ", ".join(pts) + ")")

                val = node.text.strip() if node.text else None
                if val and len(list(node)) == 0:
                    attrs[tag] = val

            if len(parts) == 1:
                features.append(("LINESTRING " + parts[0], attrs))
            elif len(parts) > 1:
                features.append(("MULTILINESTRING (" + ", ".join(parts) + ")", attrs))
        return features
