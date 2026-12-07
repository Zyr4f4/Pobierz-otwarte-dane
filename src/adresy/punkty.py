# -*- coding: utf-8 -*-
import re
import xml.etree.ElementTree as ET
from src.adresy.base_kina import BaseKINATool, extract_id, build_teryt_lookups
from src.utils import HttpClient, ToolCancelled


class PobierzPunktyAdresoweKINAImpl(BaseKINATool):
    DEFAULT_TILE_SIZE = 1500
    DEFAULT_OUT_NAME = "Pobrane_Punkty_Adresowe_KINA"
    GEOM_TYPE = "POINT"
    FALLBACK_TYPENAME = "A07_Punkty_adresowe"
    UNIT_LABEL = "pkt"
    ADDED_LABEL = "Dodano nowych punktów adresowych"
    SAVE_ERROR_LABEL = "Zapis punktu"

    # Pola w 100% zgodne ze strukturą A07_Punkty_adresowe (QGIS) oraz danymi administracyjnymi
    FIELDS_DEFINITION = [
        ["WOJEWODZTWO", "TEXT", "Województwo", 60],
        ["POWIAT", "TEXT", "Powiat", 60],
        ["NAZWA_GMINY", "TEXT", "Nazwa gminy", 60],
        ["ID_GMINY", "TEXT", "ID gminy", 20],
        ["NAZWA_MIEJSCOWOSCI", "TEXT", "Nazwa miejscowości", 80],
        ["ID_MIEJSCOWOSCI", "TEXT", "ID miejscowości", 20],
        ["NAZWA_ULICY", "TEXT", "Nazwa ulicy", 100],
        ["ID_ULICY", "TEXT", "ID ulicy", 20],
        ["NUMER_PORZADKOWY", "TEXT", "Numer porządkowy", 20],
        ["KOD_POCZTOWY", "TEXT", "Kod pocztowy", 10],
        ["ID_IIP", "TEXT", "ID IIP", 150],
    ]
    FIELD_MAX_LEN = {f[0]: f[3] for f in FIELDS_DEFINITION}
    ATTR_MAPPING = dict(
        BaseKINATool.ATTR_MAPPING,
        NAZWA_MIEJSCOWOSCI=["nazwa_miejscowosci", "miejscowosc", "czmiejscowosci", "nazwamiejscowosci"],
        NAZWA_ULICY=["nazwa_ulicy", "ulica", "nazwaulicy", "glownyczlonulicy", "glownyczonulicy", "nazwaglowa"],
    )

    def _resolve_typename(self, tiles):
        actual_typename = self.FALLBACK_TYPENAME
        try:
            cap_url = f"{self.WFS_URL}?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=1.1.0"
            cap_xml = HttpClient.fetch_text(cap_url, timeout=20)
            found_names = re.findall(r"<(?:\w+:)?Name>([^<]+)</(?:\w+:)?Name>", cap_xml, re.IGNORECASE)
            for name in found_names:
                clean_n = name.strip()
                local_part = clean_n.split(":")[-1].lower()
                if "punkt" in local_part and "adres" in local_part:
                    actual_typename = clean_n
                    break
        except ToolCancelled:
            raise
        except Exception:
            pass
        return actual_typename

    def _parse_features(self, xml_bytes, errors):
        return self._parse_gml_points(xml_bytes, errors)

    def _parse_gml_points(self, xml_bytes, errors):
        try:
            root = ET.fromstring(xml_bytes)
        except Exception as e:
            errors.append(f"Parsowanie GML punktów: {e}")
            return []

        root_tag = root.tag.split("}")[-1]
        if root_tag in ("ExceptionReport", "ServiceExceptionReport"):
            msg = " ".join(t.strip() for t in root.itertext() if t.strip())
            errors.append(f"Błąd usługi WFS: {msg[:300]}")
            return []

        features = []
        seen_nodes = set()
        num_re = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")

        for el in root.iter():
            local = el.tag.split("}")[-1]
            local_l = local.lower()
            is_direct_feature = "punkt" in local_l and "adres" in local_l
            if local in ("member", "featureMember") or is_direct_feature:
                feat_node = el if is_direct_feature else (list(el)[0] if len(list(el)) > 0 else None)
                if feat_node is None or id(feat_node) in seen_nodes:
                    continue
                seen_nodes.add(id(feat_node))

                attrs = {}
                for k, v in feat_node.attrib.items():
                    attr_name = k.split("}")[-1].lower()
                    if attr_name in ("id", "gml_id"):
                        attrs["gml_id"] = v.strip()

                wkt_geom = None
                for node in feat_node.iter():
                    tag = node.tag.split("}")[-1].lower()
                    if tag in ("boundedby", "envelope", "lowercorner", "uppercorner"):
                        continue
                    if tag in ("pos", "poslist", "coordinates") and node.text and wkt_geom is None:
                        coords = [float(c) for c in num_re.findall(node.text)]
                        if len(coords) >= 2:
                            x, y = coords[1], coords[0]  # Northing, Easting -> X, Y
                            wkt_geom = f"POINT ({x} {y})"

                    val = node.text.strip() if node.text else None
                    if val and len(list(node)) == 0:
                        attrs[tag] = val

                if wkt_geom:
                    features.append((wkt_geom, attrs))
        return features
