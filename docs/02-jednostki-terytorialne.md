# 2. Jednostki terytorialne - Państwowy Rejestr Granic

[← Powrót do strony głównej](../README.md)

Wszystkie narzędzia w tej kategorii korzystają z oficjalnej usługi WFS Państwowego Rejestru Granic (PRG) i oferują trzy elastyczne tryby pobierania danych:
1. **Cały kraj:** Błyskawiczne pobranie kompletu jednostek dla całej Polski (dzięki optymalizacji WFS trwa zaledwie kilka sekund).
2. **Kaskadowy wybór z listy TERYT (Województwo -> Powiat -> Gmina):** Pobranie oficjalnego obrysu ze słownika TERYT za pośrednictwem ULDK i precyzyjne odfiltrowanie przestrzenne jednostek obejmujących dany obszar.
3. **Wskaż obszar na mapie lub wybierz warstwę:** Filtrowanie przestrzenne oparte o narysowany obszar lub wskazaną warstwę poligonową.

Opcje zapisu obejmują zapis do osobnych klas obiektów dla każdej warstwy lub scalenie do jednej wspólnej warstwy w geobazie, z możliwością automatycznego docięcia geometrii do granic wybranego obszaru (narzędzie Clip).

### <b>4. Jednostki Policji i Straży Granicznej</b>

Pobiera granice właściwości terytorialnej jednostek Policji oraz Straży Granicznej z usługi WFS PRG:
- **Jednostki Policji:** Komendy wojewódzkie Policji (K01), Komendy powiatowe i miejskie Policji (K02), Komenda Stołeczna Policji (K03), Komendy rejonowe Policji w Warszawie (K04), Komisariaty Policji (K05).
- **Jednostki Straży Granicznej:** Oddziały Straży Granicznej (K08), Placówki Straży Granicznej (K09), Dywizjony Straży Granicznej (K10).

### <b>5. Jednostki Straży Pożarnej i Obrony Cywilnej</b>

Pobiera granice właściwości terytorialnej jednostek Państwowej Straży Pożarnej oraz struktur Obrony Cywilnej z usługi WFS PRG:
- **Państwowa Straż Pożarna:** Komendy wojewódzkie PSP (K06), Komendy powiatowe i miejskie PSP (K07).
- **Obrona Cywilna:** Wojewódzkie ośrodki dowodzenia OC (K11), Rejonowe ośrodki dowodzenia OC (K12), Gminne ośrodki dowodzenia OC (K13).

### <b>6. Jednostki prokuratur i sądów</b>

Pobiera granice właściwości terytorialnej jednostek prokuratur oraz sądów powszechnych i administracyjnych z usługi WFS PRG:
- **Prokuratury:** Prokuratury regionalne (P01), Prokuratury okręgowe (P02), Prokuratury rejonowe (P03).
- **Sądy:** Sądy apelacyjne (S01), Sądy okręgowe (S02), Sądy rejonowe (S03), Wojewódzkie sądy administracyjne (S04).

### <b>7. Jednostki Krajowej Administracji Skarbowej</b>

Pobiera granice właściwości terytorialnej jednostek Krajowej Administracji Skarbowej (KAS) z usługi WFS PRG:
- Izby administracji skarbowej (U02)
- Urzędy celno-skarbowe (U03)
- Wyspecjalizowane urzędy skarbowe (U04)
- Urzędy skarbowe (U05)

### <b>8. Jednostki Lasów Państwowych</b>

Pobiera granice właściwości terytorialnej państwowego gospodarstwa leśnego z usługi WFS PRG:
- Regionalne dyrekcje Lasów Państwowych (RDLP, U06)
- Nadleśnictwa (U07)

### <b>9. Jednostki gospodarki wodnej i żeglugi</b>

Pobiera granice właściwości terytorialnej jednostek gospodarki wodnej oraz urzędów morskich i żeglugi z usługi WFS PRG:
- Regionalne zarządy gospodarki wodnej (PGW Wody Polskie, U08)
- Zarządy zlewni (PGW Wody Polskie, U09)
- Urzędy morskie (U10)
- Urzędy żeglugi śródlądowej (U11)

### <b>10. Jednostki archiwów państwowych</b>

Pobiera granice właściwości terytorialnej jednostek archiwów państwowych (U01) z usługi WFS PRG. Umożliwia pobranie zasięgu dla całej Polski lub filtrowanie wg wybranego obszaru.

### <b>11. Obszary morskie i pas wybrzeża</b>

Pobiera oficjalne granice obszarów morskich RP, stref morskich, pasa wybrzeża oraz portów z usługi WFS PRG:
- Linia podstawowa morza terytorialnego (W01)
- Morze terytorialne RP (W02)
- Morskie wody wewnętrzne (W03)
- Strefa przyległa RP (W04)
- Wyłączna strefa ekonomiczna RP (W05)
- Pas techniczny (W06)
- Pas ochronny (W07)
- Granica pasa nadbrzeżnego (W08)
- Port morski (W09)
- Przystań morska (W10)
- Reda (W11)
- Granice redy (W12)

### <b>12. Rejony statystyczne i obwody spisowe GUS</b>

Pobiera oficjalne granice podziału statystycznego kraju z usługi WFS PRG:
- Rejony statystyczne (R01)
- Obwody spisowe (R02)

Narzędzie wykorzystuje bezpośrednie filtrowanie atrybutowe kodu TERYT w zapytaniach WFS GetFeature (filtr XML na poziomie województwa, powiatu lub gminy), pobierając dane szybko i precyzyjnie bez konieczności transferu zbędnych jednostek.
