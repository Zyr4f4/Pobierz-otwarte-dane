# -*- coding: utf-8 -*-
"""Wspólne narzędzia obsługi odpowiedzi i paginacji WFS (czysty Python)."""

import re


def check_wfs_exception(root):
    """Zwraca komunikat błędu, jeśli element główny XML to ExceptionReport/ServiceExceptionReport."""
    if root is None:
        return None
    root_tag = root.tag.split("}")[-1]
    if root_tag in ("ExceptionReport", "ServiceExceptionReport"):
        msg = " ".join(t.strip() for t in root.itertext() if t.strip())
        return msg[:300] or "Nieznany błąd serwera WFS"
    return None


def is_wfs_truncated(root_or_bytes, returned_count, cap_threshold=1000):
    """Wykrywa ucięcie odpowiedzi WFS po nagłówku numberMatched/numberReturned lub po typowym limicie liczby obiektów."""
    matched = None
    returned = None
    if isinstance(root_or_bytes, (bytes, bytearray)):
        head = root_or_bytes[:2048]
        m_matched = re.search(rb'\bnumberMatched=["\'](\d+)["\']', head)
        m_returned = re.search(rb'\bnumberReturned=["\'](\d+)["\']', head)
        if m_matched and m_returned:
            matched = int(m_matched.group(1))
            returned = int(m_returned.group(1))
    elif root_or_bytes is not None:
        raw_m = root_or_bytes.attrib.get("numberMatched")
        raw_r = root_or_bytes.attrib.get("numberReturned")
        if raw_m and str(raw_m).isdigit() and raw_r and str(raw_r).isdigit():
            matched = int(raw_m)
            returned = int(raw_r)

    if matched is not None and returned is not None:
        return matched > returned
    return returned_count >= cap_threshold and returned_count % 500 == 0


def feature_signature(elem):
    """Zwraca sygnaturę pierwszego obiektu strony WFS do wykrywania zapętlenia paginacji."""
    if elem is None:
        return ""
    fid = (
        elem.attrib.get("{http://www.opengis.net/gml/3.2}id")
        or elem.attrib.get("{http://www.opengis.net/gml}id")
        or elem.attrib.get("id")
    )
    if fid:
        return fid
    parts = []
    size = 0
    for txt in elem.itertext():
        if not txt:
            continue
        take = 120 - size
        parts.append(txt[:take])
        size += len(parts[-1])
        if size >= 120:
            break
    return "".join(parts)


def should_stop_wfs_pagination(root, batch_count, start_index_after, page_size):
    """Decyduje o zakończeniu paginacji WFS z uwzględnieniem numberMatched (bez ucinania gdy limit serwera < page_size)."""
    if batch_count <= 0:
        return True
    matched_total = None
    if root is not None:
        raw_matched = root.attrib.get("numberMatched")
        if raw_matched and str(raw_matched).isdigit():
            matched_total = int(raw_matched)
    if matched_total is not None:
        return start_index_after >= matched_total
    return batch_count < page_size
