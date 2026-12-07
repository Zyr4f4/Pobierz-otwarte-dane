# 9. Geologia

[← Powrót do strony głównej](../README.md)

Wszystkie narzędzia w kategorii **9. Geologia** korzystają z usług sieciowych GIS systemu **MIDAS** (System Gospodarki i Ochrony Bogactw Mineralnych Polski / Centralna Baza Danych Geologicznych) udostępnianych przez **Państwowy Instytut Geologiczny – Państwowy Instytut Badawczy (PIG-PIB)**: [baza.pgi.gov.pl/geoportal/uslugi/gis](https://baza.pgi.gov.pl/geoportal/uslugi/gis).

---

### <b>Złoża kopalin</b>

Pobiera poligonowe granice udokumentowanych złóż kopalin oraz (opcjonalnie) wyselekcjonowanych złóż wybilansowanych z systemu MIDAS (PIG-PIB) bezpośrednio do geobazy projektu w układzie `EPSG:2180`.

- **Zakres przestrzenny:** Kaskadowy wybór ze słownika TERYT (Województwo → Powiat → Gmina z granicą pobieraną z ULDK), wskazanie własnego obszaru na mapie (ołówek / warstwa poligonowa) albo pobranie danych dla całej Polski.
- **Dostępne warstwy:**
  - *Udokumentowane złoża kopalin* (domyślnie zaznaczona, zapisywana jako `Zloza_kopalin`),
  - *Złoża wybilansowane (archiwalne)* (opcjonalnie, zapisywana jako `Zloza_wybilansowane`).
- **Rodzaje kopalin:** Opcjonalna lista wyboru (checkboxy) z 62 rodzajami kopalin występującymi w systemie MIDAS (brak zaznaczenia pobiera wszystkie kopaliny).
- **Atrybuty i wizualizacja:** Pełny zestaw atrybutów z systemu MIDAS (m.in. kod i nazwa kopaliny, numer i nazwa złoża, pole złoża, numer dokumentu, nadzór górniczy, uwagi) z polskimi aliasami pól oraz automatycznym dodaniem warstw do aktywnej mapy.

---

### <b>Obszary i tereny górnicze</b>

Pobiera poligonowe granice obszarów górniczych (OG) i terenów górniczych (TG) – zarówno aktualnych, jak i wyselekcjonowanych archiwalnych – z systemu MIDAS / Rejestru Obszarów Górniczych (ROG) PIG-PIB w układzie `EPSG:2180`.

- **Zakres przestrzenny:** Kaskadowy wybór ze słownika TERYT (Województwo → Powiat → Gmina z granicą z ULDK), wskazanie obszaru na mapie (ołówek / warstwa poligonowa) albo pobranie danych dla całej Polski.
- **Dostępne warstwy:**
  - *Obszary górnicze* (domyślnie zaznaczona, zapisywana jako `Obszary_gornicze`),
  - *Tereny górnicze* (domyślnie zaznaczona, zapisywana jako `Tereny_gornicze`),
  - *Archiwalne obszary górnicze* (opcjonalnie, zapisywana jako `Obszary_gornicze_archiwalne`),
  - *Archiwalne tereny górnicze* (opcjonalnie, zapisywana jako `Tereny_gornicze_archiwalne`).
- **Rodzaje kopalin:** Opcjonalna lista wyboru (checkboxy) z 62 rodzajami kopalin występującymi w systemie MIDAS (brak zaznaczenia pobiera wszystkie kopaliny).
- **Atrybuty i wizualizacja:** Komplet metadanych z rejestru (nazwa OG/TG, numer w rejestrze, status, daty ustanowienia, ważności i ewentualnego zniesienia, powierzchnia, nazwa i numer złoża, kopalina, decyzja wyznaczająca/znosząca i organ wydający, nadzór OUG) z automatycznym dodaniem do aktywnej mapy.
