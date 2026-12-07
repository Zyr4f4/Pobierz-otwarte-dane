# -*- coding: utf-8 -*-
"""Narzędzie pobierania granic udokumentowanych i wybilansowanych złóż kopalin (MIDAS, PIG-PIB)."""

from src.geologia.base_midas import BaseMIDASTool

_COMMON_ZLOZA_PREFIX = [
    ("SYMBOL_KOPALINY", "TEXT", "Kod kopaliny", 16),
    ("NR_ZLOZA", "LONG", "Numer złoża", None),
    ("NAZWA_ZL", "TEXT", "Nazwa złoża", 255),
    ("KOPALINA", "TEXT", "Kopalina główna", 120),
]

_COMMON_ZLOZA_MID = [
    ("COMMODITY", "TEXT", "Commodity", 120),
    ("POLE_ZLOZA", "TEXT", "Pole złoża", 255),
    ("NR_DOK", "TEXT", "Numer dokumentu", 120),
    ("AKTUALIZACJA", "TEXT", "Informacja o aktualizacji granic", 255),
]

_COMMON_ZLOZA_SUFFIX = [
    ("UWAGI", "TEXT", "Uwagi", 255),
    ("NAKLADANIE", "TEXT", "Dokumentowanie w granicach innego złoża", 255),
    ("LOKACJA", "TEXT", "Lokalizacja", 255),
    ("LOKACJA_ZAL", "TEXT", "Lokalizacja - załącznik/tabela", 255),
    ("UKL_WSP", "TEXT", "Układ współrzędnych", 60),
    ("NADZ_GOR", "TEXT", "Nadzór górniczy", 1000),
]


class PobierzZlozaKopalinImpl(BaseMIDASTool):
    """Pobiera granice złóż kopalin z systemu MIDAS (PIG-PIB) do geobazy."""

    TOOL_LABEL = "Złoża kopalin"
    TOOL_DESCRIPTION = (
        "Pobiera granice udokumentowanych złóż kopalin oraz wyselekcjonowanych złóż "
        "wybilansowanych (archiwalnych) z systemu MIDAS Państwowego Instytutu "
        "Geologicznego – PIB (PIG-PIB) do geobazy."
    )

    LAYERS_CONFIG = [
        {
            "layer_id": 0,
            "title": "Udokumentowane złoża kopalin",
            "default_selected": True,
            "fc_name": "Zloza_kopalin",
            "display_name": "Udokumentowane złoża kopalin",
            "fields": (
                _COMMON_ZLOZA_PREFIX
                + [("KOPALINA_ALL", "TEXT", "Wszystkie kopaliny w złożu", 4000)]
                + _COMMON_ZLOZA_MID
                + _COMMON_ZLOZA_SUFFIX
            ),
        },
        {
            "layer_id": 3,
            "title": "Złoża wybilansowane (archiwalne)",
            "default_selected": False,
            "fc_name": "Zloza_wybilansowane",
            "display_name": "Złoża wybilansowane (archiwalne)",
            "fields": (
                _COMMON_ZLOZA_PREFIX
                + _COMMON_ZLOZA_MID
                + [("USUNIECIE", "TEXT", "Wykreślenie z bilansu / zmiana granic", 255)]
                + _COMMON_ZLOZA_SUFFIX
            ),
        },
    ]
