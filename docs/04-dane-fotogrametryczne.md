# 4. Dane fotogrametryczne

[← Powrót do strony głównej](../README.md)

### <b>15. Ortofotomapa</b>

Pozwala na pobieranie ortofotomapy wg następujących kryteriów:
- standardowa / true ortho
- aktualność (najnowsza / wybór roku wykonania)
- RGB / CIR / czarno-biała
- wielkość piksela
- stopień wypełnienia arkusza

Zaznaczenie wszystkich lat skorowidzów pozwala na pobranie wszystkich materiałów dla wybranego obszaru. Po pobraniu można automatycznie utworzyć mozaikę z pobranych materiałów i obliczyć jej statystyki.
  
<img width="694" height="569" alt="image" src="https://github.com/user-attachments/assets/4fad2edc-ce62-40cd-a818-8c4b4e5d5644" />

### <b>16. Chmury punktów LIDAR</b>

Pobiera chmury punktów z lotniczego skanowania laserowego (LAS/LAZ). Dane pobierane są po wyborze układu wysokościowego (**PL-EVRF2007-NH** lub **PL-KRON86-NH**). Możliwość pobrania wyłącznie najnowszych danych lub wszystkich dostępnych materiałów. Posiada moduł szacowania wielkości pobieranych danych oraz automatycznego tworzenia LAS Dataset.

<img width="769" height="387" alt="image" src="https://github.com/user-attachments/assets/9f301447-955a-4a9f-b8fe-5aaa75adfbad" />

### <b>17. NMT / NMPT</b>

Pozwala na pobieranie danych wysokościowych wg następujących kryteriów:
- NMT / NMPT
- wybrany układ wysokościowy (PL-EVRF2007-NH lub PL-KRON86-NH)
- aktualność
- format danych (ASCII XYZ Grid lub ARC/INFO ASCII GRID)
- rozdzielczość (1m, 100m)
- stopień wypełnienia arkusza
  
Opcjonalnie możemy automatycznie skonwertować pobrane dane do formatu .tif (EPSG:2180), zbudować mozaikę rastrową i dodać ją do okna mapy.

<img width="780" height="519" alt="image" src="https://github.com/user-attachments/assets/0bbca1a3-6e4e-47a5-99bd-1b1a04b7c91a" />

### <b>Skorowidze danych fotogrametrycznych (Ortofotomapa, Chmury punktów LIDAR, NMT / NMPT)</b>

Trzy dedykowane narzędzia wektorowe współdzielące filtry i logikę doboru arkuszy z powyższymi narzędziami produktowymi:
- **Skorowidz ortofotomapy** (Standardowa / True-Ortho, RGB / CIR / czarno-biała, piksel, pełne arkusze)
- **Skorowidz chmur punktów LIDAR** (PL-EVRF2007-NH / PL-KRON86-NH, pełne arkusze)
- **Skorowidz NMT / NMPT** (NMT / NMPT, układ wysokościowy, format ASC/TIFF, rozdzielczość, pełne arkusze)

Każde narzędzie oferuje trzy tryby wyboru roczników (**Najbardziej aktualne pokrycie**, **Wybrane lata**, **Wszystkie dostępne lata**), zapisuje wszystkie arkusze do jednej klasy poligonowej w geobazie i automatycznie tworzy na mapie grupę osobnych podwarstw według roku (`definitionQuery = "ROK = ..."`) z przezroczystym obrysem oraz etykietą zawierającą rok, spektrum/format i godło arkusza.
