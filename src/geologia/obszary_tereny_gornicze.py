# -*- coding: utf-8 -*-
"""Narzędzie pobierania granic obszarów i terenów górniczych (MIDAS / ROG, PIG-PIB)."""

from src.geologia.base_midas import BaseMIDASTool


def _build_og_tg_fields(kind, is_archive=False):
    """Buduje schemat pól dla warstwy obszaru (OG) lub terenu (TG) górniczego."""
    name_field = "NAZWA_OG" if kind == "OG" else "NAZWA_TG"
    name_alias = "Nazwa obszaru górniczego" if kind == "OG" else "Nazwa terenu górniczego"
    area_alias = "Powierzchnia OG [m²]" if kind == "OG" else "Powierzchnia TG [m²]"

    fields = [
        ("ID_KONTURU", "LONG", "ID konturu", None),
        (name_field, "TEXT", name_alias, 255),
        ("NR_REJESTR", "TEXT", "Numer w rejestrze", 60),
        ("STATUS", "TEXT", "Status", 30),
        ("DATA_USTANOWIENIA", "TEXT", "Data ustanowienia", 20),
        ("DATA_WAZNOSCI", "TEXT", "Data ważności", 20),
        ("POWIERZCHNIA", "DOUBLE", area_alias, None),
        ("NAZWA_ZLOZA", "TEXT", "Nazwa złoża", 255),
        ("NUMER_ZLOZA", "DOUBLE", "Numer złoża", None),
        ("KOPALINA", "TEXT", "Kopalina", 4000),
        ("DEC_WYZN", "TEXT", "Decyzja wyznaczająca", 255),
        ("WYD_WYZN", "TEXT", "Wydawca decyzji wyznaczającej", 1000),
        ("NADZOR_OUG", "TEXT", "Nadzór OUG", 1000),
        ("UKLAD_WSP", "LONG", "Układ współrzędnych", None),
        ("ARK_MAP_50K_92", "TEXT", "Arkusz mapy 1:50 000 PL-1992", 400),
        ("KOMENTARZ", "TEXT", "Komentarz", 500),
    ]
    if is_archive:
        fields.extend(
            [
                ("DATA_LIKWIDACJI", "TEXT", f"Data zniesienia {kind}", 20),
                ("DEC_LIKWID", "TEXT", "Decyzja znosząca", 255),
                ("WYD_LIKWID", "TEXT", "Wydawca decyzji znoszącej", 1000),
            ]
        )
    return fields


class PobierzObszaryITerenyGorniczeImpl(BaseMIDASTool):
    """Pobiera granice obszarów i terenów górniczych z systemu MIDAS (PIG-PIB) do geobazy."""

    TOOL_LABEL = "Obszary i tereny górnicze"
    TOOL_DESCRIPTION = (
        "Pobiera granice obszarów górniczych i terenów górniczych (aktualnych oraz "
        "wyselekcjonowanych archiwalnych) z systemu MIDAS / Rejestru Obszarów Górniczych "
        "Państwowego Instytutu Geologicznego – PIB (PIG-PIB) do geobazy."
    )

    LAYERS_CONFIG = [
        {
            "layer_id": 1,
            "title": "Obszary górnicze",
            "default_selected": True,
            "fc_name": "Obszary_gornicze",
            "display_name": "Obszary górnicze",
            "fields": _build_og_tg_fields("OG", is_archive=False),
        },
        {
            "layer_id": 2,
            "title": "Tereny górnicze",
            "default_selected": True,
            "fc_name": "Tereny_gornicze",
            "display_name": "Tereny górnicze",
            "fields": _build_og_tg_fields("TG", is_archive=False),
        },
        {
            "layer_id": 4,
            "title": "Archiwalne obszary górnicze",
            "default_selected": False,
            "fc_name": "Obszary_gornicze_archiwalne",
            "display_name": "Archiwalne obszary górnicze",
            "fields": _build_og_tg_fields("OG", is_archive=True),
        },
        {
            "layer_id": 5,
            "title": "Archiwalne tereny górnicze",
            "default_selected": False,
            "fc_name": "Tereny_gornicze_archiwalne",
            "display_name": "Archiwalne tereny górnicze",
            "fields": _build_og_tg_fields("TG", is_archive=True),
        },
    ]
