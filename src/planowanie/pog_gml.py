# -*- coding: utf-8 -*-
"""Strumieniowy parser GML dla Planów Ogólnych Gmin (APP / POG)."""

import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET

from src.planowanie.pog_geo import KOLORY_STREF_POG


class POGGmlMixin(object):
    """Sanityzacja nagłówków/BOM oraz strumieniowe parsowanie geometrii i atrybutów POG GML."""

    @classmethod
    def _strip_bom(cls, data):
        if data.startswith(b"\xef\xbb\xbf"):
            return data[3:]
        elif data.startswith(b"\xff\xfe"):
            text = data.decode("utf-16-le", errors="ignore")
            text = re.sub(r'(<\?xml[^>]*encoding=["\'])utf-16[^"\']*(["\'])', r'\1utf-8\2', text, count=1, flags=re.I)
            return text.encode("utf-8")
        elif data.startswith(b"\xfe\xff"):
            text = data.decode("utf-16-be", errors="ignore")
            text = re.sub(r'(<\?xml[^>]*encoding=["\'])utf-16[^"\']*(["\'])', r'\1utf-8\2', text, count=1, flags=re.I)
            return text.encode("utf-8")
        return data

    @classmethod
    def _is_valid_xml_content(cls, data):
        sample = data[:2000].lower()
        return (
            (b"<?xml" in sample or b"<gml:" in sample or b"<app:" in sample or b"<app-pog:" in sample)
            and b"<html" not in sample[:500]
        )

    @classmethod
    def _sanitize_gml_to_parse_path(cls, gml_path):
        """Jeśli plik wymaga usunięcia BOM/białych znaków lub konwersji UTF-16, zapisuje kopię tymczasową zamiast nadpisywać oryginał."""
        try:
            with open(gml_path, "rb") as f:
                head = f.read(4096)

            if not head:
                return gml_path, False

            if not head.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")) and head.startswith(b"<"):
                return gml_path, False

            if head.startswith((b"\xff\xfe", b"\xfe\xff")):
                with open(gml_path, "rb") as f:
                    raw = f.read()
                enc = "utf-16-le" if head.startswith(b"\xff\xfe") else "utf-16-be"
                text = raw.decode(enc, errors="ignore")
                text = re.sub(r'(<\?xml[^>]*encoding=["\'])utf-16[^"\']*(["\'])', r'\1utf-8\2', text, count=1, flags=re.I)
                raw = text.encode("utf-8")
                first_tag_pos = raw.find(b"<")
                if first_tag_pos > 0:
                    raw = raw[first_tag_pos:]
                fd, tmp_path = tempfile.mkstemp(prefix="pog_clean_", suffix=".gml")
                with os.fdopen(fd, "wb") as f_tmp:
                    f_tmp.write(raw)
                return tmp_path, True

            offset = 3 if head.startswith(b"\xef\xbb\xbf") else 0
            lt_pos = head[offset:].find(b"<")
            if lt_pos > 0:
                offset += lt_pos

            if offset == 0:
                return gml_path, False

            fd, tmp_path = tempfile.mkstemp(prefix="pog_clean_", suffix=".gml")
            with open(gml_path, "rb") as f_src, os.fdopen(fd, "wb") as f_tmp:
                f_src.seek(offset)
                shutil.copyfileobj(f_src, f_tmp, 1024 * 1024)
            return tmp_path, True
        except Exception:
            pass
        return gml_path, False

    @classmethod
    def parse_gml_stream(cls, gml_path, messages):
        """Strumieniowo parsuje obiekty przestrzenne z pliku GML planu ogólnego."""
        parse_path, is_temp = cls._sanitize_gml_to_parse_path(gml_path)

        results = {
            "Strefy_Planistyczne": [],
            "Obszary_Uzupelnienia_Zabudowy_OUZ": [],
            "Obszary_Zabudowy_Srodmiejskiej_OZS": [],
            "Obszary_Standardow_Dostepnosci_OSD": [],
            "Granica_Aktu_Planowania": []
        }

        detected_epsg = None
        detected_is_urn = True
        geom_srs_found = False

        try:
            root_el = None
            context = ET.iterparse(parse_path, events=("start", "end"))
            for event, elem in context:
                if event == "start":
                    if root_el is None:
                        root_el = elem
                    continue

                tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag

                if tag in ("Polygon", "MultiSurface", "Surface", "PolygonPatch", "LinearRing", "posList"):
                    for a_k, a_v in elem.attrib.items():
                        if "srsname" in a_k.lower():
                            codes = re.findall(r"(\d{4,5})", a_v)
                            if codes:
                                detected_epsg = int(codes[-1])
                                detected_is_urn = ("urn:ogc" in a_v.lower() or "opengis.net/def/crs" in a_v.lower())
                                geom_srs_found = True
                                break
                elif not geom_srs_found and not detected_epsg:
                    for a_k, a_v in elem.attrib.items():
                        if "srsname" in a_k.lower():
                            codes = re.findall(r"(\d{4,5})", a_v)
                            if codes:
                                detected_epsg = int(codes[-1])
                                detected_is_urn = ("urn:ogc" in a_v.lower() or "opengis.net/def/crs" in a_v.lower())
                                break

                if tag == "StrefaPlanistyczna":
                    props = cls._extract_strefa_props(elem)
                    polys = cls._extract_geometries(elem)
                    if polys:
                        results["Strefy_Planistyczne"].append({"props": props, "polys": polys})
                    elem.clear()

                elif tag in ("ObszarUzupelnieniaZabudowy", "ObszarUzupełnieniaZabudowy"):
                    props = cls._extract_generic_props(elem)
                    polys = cls._extract_geometries(elem)
                    if polys:
                        results["Obszary_Uzupelnienia_Zabudowy_OUZ"].append({"props": props, "polys": polys})
                    elem.clear()

                elif tag in ("ObszarZabudowySrodmiejskiej", "ObszarZabudowyŚródmiejskiej"):
                    props = cls._extract_generic_props(elem)
                    polys = cls._extract_geometries(elem)
                    if polys:
                        results["Obszary_Zabudowy_Srodmiejskiej_OZS"].append({"props": props, "polys": polys})
                    elem.clear()

                elif tag in ("ObszarStandardowDostepnosciInfrastrukturySpolecznej", "ObszarStandardowDostepnosci"):
                    props = cls._extract_generic_props(elem)
                    polys = cls._extract_geometries(elem)
                    if polys:
                        results["Obszary_Standardow_Dostepnosci_OSD"].append({"props": props, "polys": polys})
                    elem.clear()

                elif tag == "AktPlanowaniaPrzestrzennego":
                    props = cls._extract_akt_props(elem)
                    polys = cls._extract_geometries(elem)
                    if polys:
                        results["Granica_Aktu_Planowania"].append({"props": props, "polys": polys})
                    elem.clear()

                elif tag in ("featureMember", "member") and root_el is not None:
                    root_el.clear()

            del context
        except ET.ParseError as pe:
            messages.addWarningMessage(f"Uwaga: Wystąpił błąd parsowania pliku XML: {pe}.")
        finally:
            if is_temp and os.path.exists(parse_path):
                try:
                    os.remove(parse_path)
                except OSError:
                    pass

        if not detected_epsg:
            first_pt = None
            for g in results.values():
                if not isinstance(g, list):
                    continue
                for itm in g:
                    polys = itm.get("polys") or []
                    if polys and polys[0].get("exterior"):
                        first_pt = polys[0]["exterior"][0]
                        break
                if first_pt:
                    break
            if first_pt:
                c_max = max(abs(first_pt[0]), abs(first_pt[1]))
                if c_max > 1000000:
                    if 5000000 <= c_max < 6000000:
                        detected_epsg = 2176
                    elif 6000000 <= c_max < 7000000:
                        detected_epsg = 2177
                    elif 7000000 <= c_max < 8000000:
                        detected_epsg = 2178
                    elif 8000000 <= c_max < 9000000:
                        detected_epsg = 2179
                    else:
                        detected_epsg = 2177
                else:
                    detected_epsg = 2180
            else:
                detected_epsg = 2177

        results["epsg"] = detected_epsg
        messages.addMessage(f"Wykryty układ współrzędnych GML: EPSG:{detected_epsg}")

        for g_k, g_items in results.items():
            if g_k == "epsg":
                continue
            for itm in g_items:
                norm_polys = []
                flat_rings = []
                for poly in itm["polys"]:
                    ext = cls._normalize_ring(poly["exterior"], detected_epsg, detected_is_urn)
                    ints = [cls._normalize_ring(r, detected_epsg, detected_is_urn) for r in poly.get("interiors", [])]
                    ints = [r for r in ints if len(r) >= 3]
                    if len(ext) >= 3:
                        norm_polys.append({"exterior": ext, "interiors": ints})
                        flat_rings.append(ext)
                        flat_rings.extend(ints)
                itm["polys"] = norm_polys
                itm["rings"] = flat_rings

        return results

    @staticmethod
    def _elem_text_or_title(elem):
        """Zwraca tekst elementu XML lub wartość atrybutu xlink:title (schemat APP 2.0)."""
        txt = (elem.text or "").strip()
        if txt:
            return txt
        for k in ("{http://www.w3.org/1999/xlink}title", "xlink:title", "title"):
            val = elem.attrib.get(k)
            if val and val.strip():
                return val.strip()
        return ""

    @classmethod
    def _extract_strefa_props(cls, elem):
        props = {
            "symbol": "",
            "nazwa": "",
            "profilPodstawowy": "",
            "profilDodatkowy": "",
            "maksWysokosc": None,
            "maksIntensywnosc": None,
            "minUdzialBiologiczny": None,
            "gml_id": elem.attrib.get("{http://www.opengis.net/gml/3.2}id", elem.attrib.get("id", ""))
        }
        prof_pod_list = []
        prof_dod_list = []
        fallback_ozn = ""

        for child in elem.iter():
            ctag = child.tag.split("}")[-1]
            txt = cls._elem_text_or_title(child)
            if not txt:
                continue
            if ctag == "symbol":
                props["symbol"] = txt
            elif ctag in ("oznaczenie", "kod"):
                fallback_ozn = txt
            elif ctag in ("nazwa", "opis"):
                props["nazwa"] = txt
            elif ctag in ("profilPodstawowy", "przeznaczeniePodstawowe"):
                if txt not in prof_pod_list:
                    prof_pod_list.append(txt)
            elif ctag in ("profilDodatkowy", "przeznaczenieUzupelniajace"):
                if txt not in prof_dod_list:
                    prof_dod_list.append(txt)
            elif ctag in ("maksWysokoscZabudowy", "maksymalnaWysokoscZabudowy", "maksWysokosc", "wysokosc"):
                try:
                    props["maksWysokosc"] = float(txt.replace(",", "."))
                except Exception:
                    pass
            elif ctag in ("maksNadziemnaIntensywnoscZabudowy", "maksymalnaNadziemnaIntensywnoscZabudowy", "maksIntensywnosc", "intensywnosc"):
                try:
                    props["maksIntensywnosc"] = float(txt.replace(",", "."))
                except Exception:
                    pass
            elif ctag in ("minUdzialPowierzchniBiologicznieCzynnej", "minimalnyUdzialPowierzchniBiologicznieCzynnej", "minBiologiczna", "udzialBiologiczny"):
                try:
                    props["minUdzialBiologiczny"] = float(txt.replace(",", "."))
                except Exception:
                    pass

        if not props["symbol"] and fallback_ozn:
            m_sym = re.search(r"([A-Z]{2,3})(?:[-_\s\d]*)$", fallback_ozn.upper())
            props["symbol"] = m_sym.group(1) if m_sym else fallback_ozn

        if props["symbol"]:
            props["symbol"] = props["symbol"].strip().upper()

        if prof_pod_list:
            props["profilPodstawowy"] = ", ".join(prof_pod_list)
        if prof_dod_list:
            props["profilDodatkowy"] = ", ".join(prof_dod_list)

        if not props["nazwa"] and props["symbol"] in KOLORY_STREF_POG:
            props["nazwa"] = KOLORY_STREF_POG[props["symbol"]]["nazwa"]
        return props

    @classmethod
    def _extract_generic_props(cls, elem):
        props = {
            "oznaczenie": "",
            "nazwa": "",
            "gml_id": elem.attrib.get("{http://www.opengis.net/gml/3.2}id", elem.attrib.get("id", ""))
        }
        for child in elem.iter():
            ctag = child.tag.split("}")[-1]
            txt = cls._elem_text_or_title(child)
            if not txt:
                continue
            if ctag == "oznaczenie":
                props["oznaczenie"] = txt
            elif ctag in ("symbol", "kod", "id") and not props["oznaczenie"]:
                props["oznaczenie"] = txt
            elif ctag in ("nazwa", "opis", "rodzaj"):
                props["nazwa"] = txt
        return props

    @classmethod
    def _extract_akt_props(cls, elem):
        props = {
            "tytul": "",
            "status": "",
            "organWydajacy": "",
            "dataUchwalenia": "",
            "teryt": "",
            "gml_id": elem.attrib.get("{http://www.opengis.net/gml/3.2}id", elem.attrib.get("id", ""))
        }
        for child in elem.iter():
            ctag = child.tag.split("}")[-1]
            txt = cls._elem_text_or_title(child)
            if not txt:
                continue
            if ctag in ("tytul", "nazwaAktu", "nazwa") and not props["tytul"]:
                props["tytul"] = txt
            elif ctag in ("status", "etap"):
                props["status"] = txt
            elif ctag in ("organWydajacy", "organ"):
                props["organWydajacy"] = txt
            elif ctag in ("dataUchwalenia", "obowiazujeOd", "data"):
                if ctag == "dataUchwalenia" or not props["dataUchwalenia"]:
                    props["dataUchwalenia"] = txt
            elif ctag in ("kodTeryt", "teryt"):
                props["teryt"] = txt
            elif ctag in ("przestrzenNazw", "identyfikator") and not props["teryt"]:
                m_terc = re.search(r"(?:_|/)(\d{6})(?:-|_|$)", txt)
                if m_terc:
                    props["teryt"] = m_terc.group(1)
        return props

    @classmethod
    def _extract_ring_coords(cls, container):
        """Wyciąga współrzędne pierścienia z posList, coordinates lub sekwencji pos."""
        coords = []
        for node in container.iter():
            ntag = node.tag.split("}")[-1]
            dim = 2
            raw_dim = node.attrib.get("srsDimension")
            if raw_dim:
                try:
                    dim = max(2, int(raw_dim))
                except ValueError:
                    dim = 2
            if ntag == "posList":
                text = (node.text or "").strip()
                if text:
                    coords.extend(cls._parse_coord_string(text, dim=dim))
            elif ntag == "coordinates":
                text = (node.text or "").strip()
                if text:
                    coords.extend(cls._parse_coordinates_tag(text))
            elif ntag == "pos":
                text = (node.text or "").strip()
                if text:
                    coords.extend(cls._parse_coord_string(text, dim=dim))
        return coords

    @classmethod
    def _extract_geometries(cls, elem):
        polys = []
        poly_nodes = elem.findall(".//{*}Polygon") + elem.findall(".//{*}PolygonPatch")
        for pnode in poly_nodes:
            ext_el = pnode.find("./{*}exterior")
            if ext_el is None:
                ext_el = pnode.find("./{*}outerBoundaryIs")
            if ext_el is None:
                continue
            ext_coords = cls._extract_ring_coords(ext_el)
            if len(ext_coords) < 3:
                continue
            interiors = []
            for int_el in pnode.findall("./{*}interior") + pnode.findall("./{*}innerBoundaryIs"):
                int_coords = cls._extract_ring_coords(int_el)
                if len(int_coords) >= 3:
                    interiors.append(int_coords)
            polys.append({"exterior": ext_coords, "interiors": interiors})

        if polys:
            return polys

        interior_nodes = set()
        for int_el in elem.findall(".//{*}interior") + elem.findall(".//{*}innerBoundaryIs"):
            interior_nodes.update(int_el.iter())

        rings = []
        for node in elem.iter():
            if node in interior_nodes:
                continue
            ntag = node.tag.split("}")[-1]
            dim = 2
            raw_dim = node.attrib.get("srsDimension")
            if raw_dim:
                try:
                    dim = max(2, int(raw_dim))
                except ValueError:
                    dim = 2
            if ntag == "posList":
                text = (node.text or "").strip()
                if text:
                    coords = cls._parse_coord_string(text, dim=dim)
                    if len(coords) >= 3:
                        rings.append(coords)
            elif ntag == "coordinates":
                text = (node.text or "").strip()
                if text:
                    coords = cls._parse_coordinates_tag(text)
                    if len(coords) >= 3:
                        rings.append(coords)
        return [{"exterior": r, "interiors": []} for r in rings]

    @classmethod
    def _parse_coord_string(cls, text, dim=2):
        raw_vals = []
        for v in re.split(r"[\s,]+", text.strip()):
            if not v:
                continue
            try:
                raw_vals.append(float(v))
            except ValueError:
                continue
        step = max(2, int(dim or 2))
        coords = []
        for i in range(0, len(raw_vals) - step + 1, step):
            coords.append((raw_vals[i], raw_vals[i + 1]))
        return coords

    @classmethod
    def _parse_coordinates_tag(cls, text):
        coords = []
        for p in text.strip().split():
            parts = p.split(",")
            if len(parts) >= 2:
                try:
                    coords.append((float(parts[0]), float(parts[1])))
                except Exception:
                    pass
        return coords
