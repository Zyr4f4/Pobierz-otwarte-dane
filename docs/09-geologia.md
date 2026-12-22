# 9. Geologia

[← Powrót do strony głównej](../README.md)

Wszystkie narzędzia w kategorii **9. Geologia** korzystają z usług sieciowych GIS udostępnianych przez **Państwowy Instytut Geologiczny – Państwowy Instytut Badawczy (PIG-PIB)**: systemu **MIDAS** (System Gospodarki i Ochrony Bogactw Mineralnych Polski / Centralna Baza Danych Geologicznych: [baza.pgi.gov.pl/geoportal/uslugi/gis](https://baza.pgi.gov.pl/geoportal/uslugi/gis)) oraz systemu **SOPO** (System Osłony Przeciwosuwiskowej: [osuwiska.pgi.gov.pl](https://osuwiska.pgi.gov.pl), usługa [sopo_obszary/MapServer](https://geologia.pgi.gov.pl/srv/rest/services/geozagrozenia/sopo_obszary/MapServer)).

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

---

### <b>Osuwiska i tereny zagrożone ruchami masowymi</b>

Pobiera granice osuwisk, terenów zagrożonych ruchami masowymi oraz opcjonalnie szczegółowe elementy morfologii i strefy aktywności z Systemu Osłony Przeciwosuwiskowej (**SOPO**) PIG-PIB ([geologia.pgi.gov.pl/srv/rest/services/geozagrozenia/sopo_obszary/MapServer](https://geologia.pgi.gov.pl/srv/rest/services/geozagrozenia/sopo_obszary/MapServer)) w układzie `EPSG:2180`.

- **Zakres przestrzenny:** Kaskadowy wybór ze słownika TERYT (Województwo → Powiat → Gmina z granicą pobieraną z ULDK), wskazanie obszaru na mapie (ołówek / warstwa poligonowa) albo pobranie danych dla całej Polski.
- **Sposób pobierania:** Usługa `sopo_obszary/MapServer` obsługuje operację `POST /identify` z limitem 1000 obiektów na odpowiedź — narzędzie automatycznie dzieli obszar na mniejsze kafle (adaptacyjne kafelkowanie quadtree) w miejscach o dużej gęstości obiektów i usuwa duplikaty po `OBJECTID`.
- **Dostępne warstwy (14 warstw):**
  - *Osuwiska* (domyślnie zaznaczona, poligony, `SOPO_osuwiska`),
  - *Tereny zagrożone ruchami masowymi* (domyślnie zaznaczona, poligony, `SOPO_tereny_zagrozone`),
  - *Strefy aktywności osuwisk* (poligony, `SOPO_strefy_aktywnosci`),
  - *Granice osuwisk* (linie, `SOPO_granice_osuwisk`),
  - *Skarpy główne* (linie, `SOPO_skarpy_glowne`),
  - *Skarpy wtórne* (linie, `SOPO_skarpy_wtorne`),
  - *Rowy osuwiskowe* (linie, `SOPO_rowy_osuwiskowe`),
  - *Progi akumulacyjne* (linie, `SOPO_progi_akumulacyjne`),
  - *Czoła osuwisk* (linie, `SOPO_czola`),
  - *Szczeliny* (linie, `SOPO_szczeliny`),
  - *Rumosze i blokowiska* (poligony, `SOPO_rumosze_blokowiska`),
  - *Zagłębienia wewnątrzosuwiskowe* (poligony, `SOPO_zaglebienia`),
  - *Zbiorniki i podmokłości* (poligony, `SOPO_zbiorniki_podmoklosci`),
  - *Źródła i wysięki* (punkty, `SOPO_zrodla_wysieki`).
- **Atrybuty i wizualizacja:** Kody domenowe są tłumaczone na czytelne opisy po polsku (m.in. wersja karty, stopień aktywności, stan zachowania i wysokość formy, rodzaj granicy), daty formatowane do `YYYY-MM-DD`, a zapisane warstwy są automatycznie dodawane do aktywnej mapy.
