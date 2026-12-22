## <b>Toolbox do Arcgisa Pro pozwalający na pobieranie otwartych danych, udostępnianych przez instytucje publiczne</b>

### <b>Aktualizacja `v1.1.0` (2026-12-22)</b>

- **9. Geologia (+1 nowe narzędzie — łącznie 40 narzędzi w 9 kategoriach):**
  - *Osuwiska i tereny zagrożone ruchami masowymi (PIG-PIB SOPO)* — pobieranie granic osuwisk, terenów zagrożonych ruchami masowymi, stref aktywności i elementów morfologii (14 warstw z usługi `sopo_obszary/MapServer` z adaptacyjnym kafelkowaniem i tłumaczeniem kodów domenowych).
- **Metadane i dokumentacja:**
  - Uzupełniono opisy parametrów (`dialogReference`) oraz sekcję informacyjną i kontaktową w plikach `.pyt.xml` przybornika i narzędzi.
  - Zaktualizowano dokumentację w [docs/09-geologia.md](docs/09-geologia.md) oraz [README.md](README.md).

---

### <b>Aktualizacja `v1.0.0` (2026-12-07) — nowa nazwa przybornika: *Pobierz otwarte dane*</b>

> Numeracja wersji rozpoczyna się od nowa (`1.0.0`) w związku ze zmianą nazwy narzędzia z *Pobierz dane GUGiK* na *Pobierz otwarte dane*.

Nowe narzędzia dodane względem poprzedniego wydania:
- **4. Dane fotogrametryczne (+3):**
  - *Skorowidz ortofotomapy*
  - *Skorowidz chmur punktów LIDAR*
  - *Skorowidz NMT / NMPT*
- **5. Planowanie przestrzenne (nowa kategoria, +4):**
  - *Plany ogólne gmin - uchwalone (obowiązujące)*
  - *Plany ogólne gmin - projektowane (w opracowaniu)*
  - *Wczytaj plan ogólny z pliku (GML / ZIP)*
  - *Usługi WMS planowania przestrzennego*
- **6. Topografia (nowa kategoria, przeniesiono BDOT10k, Archiwalny BDOT10k i PRNG; +3 nowe):**
  - *Baza danych obiektów ogólnogeograficznych (BDOO)*
  - *Wizualizacja kartograficzna BDOT10k*
  - *Wizualizacja kartograficzna BDOT10k (skorowidze)*
- **7. Paczki danych (+1):**
  - *Czasowy zakaz przebywania (strefa buforowa)*
- **8. Dane innych instytucji (nowa kategoria, +3):**
  - *Stacje jakości powietrza (GIOŚ)*
  - *Stacje ładowania EV i paliw alternatywnych (UDT / EIPA)*
  - *Stacje hydrologiczne IMGW*
- **9. Geologia (nowa kategoria, +2):**
  - *Złoża kopalin (PIG-PIB MIDAS)*
  - *Obszary i tereny górnicze (PIG-PIB MIDAS)*

---

Przybornik zawiera zestaw 40 narzędzi podzielonych na 9 ponumerowanych kategorii, pozwalających na bezpośrednie pobieranie i przetwarzanie danych udostępnianych przez PZGiK / GUGiK oraz wybrane instytucje zewnętrzne wprost do projektów ArcGIS Pro (układ `EPSG:2180`).

### <b>Kategorie narzędzi (szczegółowe opisy w `docs/`)</b>

| Kategoria | Zakres | Dokumentacja |
| :--- | :--- | :--- |
| **1. Adresy i ulice - PRG** | Punkty adresowe KINA, osie ulic KINA, geokodowanie UUG | [01-adresy-i-ulice.md](docs/01-adresy-i-ulice.md) |
| **2. Jednostki terytorialne - PRG** | 9 narzędzi granic (Policja, PSP/OC, Sądy, KAS, Lasy, Wody, Archiwa, Obszary morskie, GUS) | [02-jednostki-terytorialne.md](docs/02-jednostki-terytorialne.md) |
| **3. Ewidencja Gruntów i Budynków** | Działki/obręby/gminy/powiaty (ULDK) oraz obrysy działek i budynków (WFS EGiB) | [03-ewidencja-gruntow-i-budynkow.md](docs/03-ewidencja-gruntow-i-budynkow.md) |
| **4. Dane fotogrametryczne** | Ortofotomapa, chmury punktów LIDAR, NMT/NMPT oraz 3 skorowidze arkuszy | [04-dane-fotogrametryczne.md](docs/04-dane-fotogrametryczne.md) |
| **5. Planowanie przestrzenne** | Plany ogólne gmin (uchwalone, projektowane, z pliku GML/ZIP) i usługi WMS | [05-planowanie-przestrzenne.md](docs/05-planowanie-przestrzenne.md) |
| **6. Topografia** | Paczki BDOT10k (aktualne i archiwalne), BDOO, PRNG oraz wizualizacja BDOT10k | [06-topografia.md](docs/06-topografia.md) |
| **7. Paczki danych** | RCN, strefy wyłączone turbin wiatrowych, przejazdy kolejowe, strefa buforowa KGSG | [07-paczki-danych.md](docs/07-paczki-danych.md) |
| **8. Dane innych instytucji** | Stacje jakości powietrza GIOŚ, stacje ładowania EV / paliw EIPA UDT, hydrologia IMGW | [08-dane-innych-instytucji.md](docs/08-dane-innych-instytucji.md) |
| **9. Geologia** | Złoża kopalin, obszary i tereny górnicze (MIDAS) oraz osuwiska i tereny zagrożone ruchami masowymi (SOPO PIG-PIB) | [09-geologia.md](docs/09-geologia.md) |

---

### <b>Instalacja</b>

1. Pobierz kod z oficjalnego repozytorium GitHub:
   **[https://github.com/Zyr4f4/Pobierz-otwarte-dane](https://github.com/Zyr4f4/Pobierz-otwarte-dane)**

<img width="410" height="392" alt="image" src="https://github.com/user-attachments/assets/9be618ba-4ecc-42c9-9e98-1ee64ea6af36" />

2. Wypakuj pobrane archiwum. Aby dodać toolboxa do projektu, w panelu **Catalog** kliknij PPM na **Toolboxes** i wybierz **Add Toolbox**, wskazując plik `Pobierz otwarte dane.pyt`.

<img width="723" height="467" alt="image" src="https://github.com/user-attachments/assets/7c0c1eb7-211c-4d40-83bd-2c0eaf2ab434" />

3. Następnie kliknij PPM na przyborniku → **Add to New Projects** (*Dodaj do nowych projektów*), aby nie dodawać go ponownie w kolejnych projektach.

<img width="404" height="501" alt="image" src="https://github.com/user-attachments/assets/5d2a8b58-4ff6-4218-9f61-23b9c84e9639" />

4. W przypadku problemów z uruchomieniem narzędzi przejdź do **Options → Geoprocessing** i odznacz opcję **Analyze script and model tools** (*Analizuj narzędzia skryptów i modeli*).

<img width="879" height="805" alt="image" src="https://github.com/user-attachments/assets/b3132193-2d7b-4b36-a3cf-f6fd420f9171" />

> [!NOTE]
> **Automatyczne pobieranie słowników i sprawdzanie aktualizacji:**
> - Listy rozwijane (kaskadowy wybór JST) korzystają z plików `slownik_teryt.json` i `slownik_bdot.json`. W razie ich braku w folderze przybornika narzędzia pobiorą je automatycznie w tle z GitHuba.
> - Narzędzia sprawdzają dostępność nowej wersji w repozytorium (z 24-godzinnym buforowaniem) i wyświetlają powiadomienie z linkiem do pobrania.

> [!TIP]
> **Wbudowana pomoc w ArcGIS Pro:**
> - Najechanie kursorem na ikonę `(i)` przy parametrze wyświetla jego opis, a ikona `?` lub PPM → *View Metadata* otwiera pełną instrukcję obsługi krok po kroku.
> - Narzędzia są indeksowane przez wyszukiwarkę **Geoprocessing** (np. `GUGiK`, `ULDK`, `BDOT10k`, `orto`, `LIDAR`, `RCN`, `PRNG`).

---

### <b>Autor, licencja i kontakt</b>

- **Autor:** Mateusz Lubański
- **Preferowany kontakt:** [Profil LinkedIn (Mateusz Lubański)](https://www.linkedin.com/in/mateusz-luba%C5%84ski/)
- **Repozytorium GitHub:** [https://github.com/Zyr4f4/Pobierz-otwarte-dane](https://github.com/Zyr4f4/Pobierz-otwarte-dane)
- **Licencja wtyczki:** [GNU General Public License v3.0 (GPL-3.0)](LICENSE)
- **Dane źródłowe:** Państwowy Zasób Geodezyjny i Kartograficzny (GUGiK / PZGiK) – udostępniane na zasadach otwartych danych zgodnie z ustawą *Prawo geodezyjne i kartograficzne*.

###### Nota: Projekt jest hobbystyczny — autor nie jest pracownikiem ESRI/GUGiK. Używasz narzędzia na własną odpowiedzialność.
