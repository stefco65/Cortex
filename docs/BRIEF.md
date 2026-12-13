# AI Memory Hub — wizja produktu i wymagania biznesowe

> **Status:** dokument koncepcyjny / brief wejściowy dla agenta AI  
> **Wersja:** 1.0  
> **Nazwa robocza:** AI Memory Hub (Personal AI Knowledge & Context Layer)  
> **Przeznaczenie:** przekazanie kontekstu produktowego agentowi odpowiedzialnemu za analizę, projektowanie i dalszą implementację systemu.

## 1. Streszczenie koncepcji

Chcę stworzyć własne narzędzie, które będzie pełniło funkcję centralnej, trwałej i niezależnej od dostawców modeli AI pamięci o mnie, moich projektach, środowisku pracy, zasobach, preferencjach, doświadczeniach i podjętych decyzjach.

Korzystam z różnych providerów AI, modeli lokalnych i chmurowych, chatbotów oraz agentów programistycznych. Pracuję nad wieloma projektami, które mogą znajdować się w różnych repozytoriach, katalogach, środowiskach i usługach. Każde z tych narzędzi posiada jedynie fragment wiedzy, a często nie ma żadnego dostępu do kontekstu wypracowanego w innym miejscu.

Chcę zlikwidować tę fragmentację. Niezależnie od tego, z jakiego modelu, aplikacji, urządzenia lub środowiska korzystam, mój agent powinien móc odwołać się do jednego wspólnego źródła wiedzy i samodzielnie odnaleźć informacje potrzebne do wykonania aktualnego zadania.

Wizualnie i koncepcyjnie system powinien przypominać rozwijający się graf wiedzy, podobny do grafu powiązań w Obsidianie. Nie ma to jednak być kolejna aplikacja do ręcznego tworzenia notatek. Podstawowym odbiorcą danych będzie AI, dlatego sposób zapisu, łączenia, wyszukiwania i dostarczania informacji powinien być projektowany przede wszystkim pod potrzeby agentów oraz minimalizację zużycia kontekstu i kosztu przetwarzania.

Poszczególne informacje mają tworzyć sieć powiązanych faktów i encji. AI powinno móc tę sieć zarówno odczytywać, jak i rozwijać w toku codziennej pracy, przy zachowaniu kontroli użytkownika nad jej zawartością i dostępnością.

**Docelowym efektem jest prywatna, współdzielona warstwa pamięci i kontekstu, która istnieje niezależnie od konkretnego modelu AI i rozwija się wraz ze mną oraz moimi projektami.**

## 2. Problem biznesowy

### 2.1. Fragmentacja wiedzy pomiędzy narzędziami

Każdy provider AI i każde środowisko pracy posiada własną historię rozmów, mechanizmy pamięci, instrukcje, pliki konfiguracyjne lub lokalny kontekst. Informacja zapisana w jednym narzędziu nie jest automatycznie dostępna w pozostałych.

W praktyce prowadzi to do następujących problemów:

- wielokrotnego tłumaczenia tych samych potrzeb i preferencji różnym modelom;
- ponownego opisywania środowiska technicznego przy rozpoczynaniu kolejnego projektu;
- braku świadomości istniejących repozytoriów, usług, baz danych i infrastruktury;
- powtarzania analiz i decyzji, które zostały już wcześniej wykonane;
- utraty ciągłości pracy podczas zmiany modelu lub aplikacji;
- uzależnienia zgromadzonej wiedzy od konkretnego providera;
- trudności w przekazywaniu kontekstu pomiędzy agentami realizującymi różne zadania.

### 2.2. Brak trwałej i uporządkowanej wiedzy

Historia rozmowy nie jest tym samym co pamięć. Zawiera wiele informacji tymczasowych, powtórzeń, dygresji, hipotez oraz nieaktualnych ustaleń. Przekazywanie całej historii do modelu jest kosztowne i nie zawsze poprawia jakość odpowiedzi.

Potrzebuję systemu, który wyodrębnia wiedzę z interakcji i zapisuje ją w formie nadającej się do późniejszego, precyzyjnego wykorzystania. Ważne są nie tylko pojedyncze fakty, ale również ich wzajemne zależności, pochodzenie, aktualność i zakres zastosowania.

### 2.3. Brak świadomości posiadanych zasobów

Przy rozpoczynaniu nowego projektu AI często nie wie, że użytkownik posiada już określone środowisko developerskie, istniejące usługi, dostępne instancje baz danych, narzędzia, serwery lub rozwiązania, które można wykorzystać ponownie.

System powinien umożliwiać agentowi ustalenie, jakie zasoby istnieją, do czego służą, które są powiązane z aktualnym zadaniem, jakie mają ograniczenia i w jaki sposób można uzyskać autoryzowany dostęp. Sama wiedza o istnieniu zasobu nie powinna nadawać agentowi prawa do jego użycia.

### 2.4. Koszt i nieefektywność kontekstu

Im większa ilość wiedzy, tym mniej praktyczne staje się przekazywanie całego profilu użytkownika, dokumentacji i historii projektów przy każdym zadaniu. Długi kontekst zwiększa zużycie tokenów, opóźnienie i potencjalnie liczbę nieistotnych informacji rozpraszających model.

Chcę, aby AI miało dostęp do szerokiej wiedzy, ale otrzymywało tylko jej potrzebny fragment. System ma przenosić ciężar organizacji i wyszukiwania kontekstu z modelu wykonującego zadanie na dedykowaną warstwę pamięci.

## 3. Wizja produktu

AI Memory Hub ma stanowić osobistą infrastrukturę wiedzy, dostępną dla wielu niezależnych narzędzi AI. Jego podstawowym zadaniem jest zapewnienie ciągłości kontekstu i umożliwienie bardziej świadomego podejmowania decyzji przez agentów.

Wizja obejmuje następujące cechy:

- **Jedno logiczne źródło wiedzy** — wspólny punkt odniesienia dla wielu providerów i agentów, niezależnie od fizycznego sposobu przechowywania danych.
- **Pamięć długoterminowa** — wiedza pozostaje dostępna po zamknięciu rozmowy, zmianie modelu lub zakończeniu projektu.
- **Sieć powiązanych informacji** — wiedza o użytkowniku, projektach, zasobach i decyzjach tworzy relacje, a nie tylko listę oderwanych notatek.
- **Dostęp zoptymalizowany pod AI** — precyzyjne, szybkie i możliwie tanie pobieranie istotnego kontekstu.
- **Rozwój przez agentów** — możliwość automatycznego lub półautomatycznego pozyskiwania nowych faktów z wykonywanej pracy.
- **Kontrola użytkownika** — przejrzystość, edycja, korekta, usuwanie i zarządzanie uprawnieniami.
- **Niezależność dostawcy** — możliwość zmiany modelu, providera, interfejsu i sposobu hostowania bez utraty wiedzy.

System powinien działać zarówno jako narzędzie wykorzystywane przez człowieka, jak i jako usługa konsumowana przez inne aplikacje. Panel użytkownika jest środkiem kontroli nad pamięcią, a nie jej jedynym interfejsem.

## 4. Cele biznesowe i oczekiwane rezultaty

| Cel | Oczekiwany rezultat |
|---|---|
| Ciągłość kontekstu | Nowy agent może kontynuować pracę lub rozpocząć zadanie bez ponownego zbierania całej wiedzy o użytkowniku. |
| Personalizacja niezależna od providera | Różne modele korzystają z tych samych aktualnych preferencji i faktów. |
| Większa efektywność pracy | Mniej powtarzanych wyjaśnień, analiz, konfiguracji i poszukiwania informacji. |
| Ponowne wykorzystanie zasobów | Agenci potrafią odnajdywać istniejące projekty, komponenty i usługi zamiast niepotrzebnie tworzyć nowe. |
| Niższy koszt kontekstu | Do modelu trafia wybrany fragment wiedzy zamiast pełnej historii lub pełnego grafu. |
| Gromadzenie doświadczeń | Ustalenia, rozwiązane problemy i ważne decyzje mogą być wykorzystywane przy kolejnych zadaniach. |
| Niezależność technologiczna | Zmiana providera nie wymaga odtwarzania osobistej pamięci od zera. |
| Bezpieczne zarządzanie wiedzą | Użytkownik decyduje, które dane i zasoby są dostępne poszczególnym agentom. |
| Skalowalność wiedzy | Zwiększanie liczby informacji nie powoduje proporcjonalnego wzrostu kontekstu przekazywanego przy każdym zadaniu. |

Nie zakładam na tym etapie konkretnego modelu monetyzacji ani tworzenia wielodostępnej platformy komercyjnej. Pierwszym celem jest rozwiązanie rzeczywistego problemu osobistego użytkownika i sprawdzenie wartości produktu. Ewentualne udostępnienie rozwiązania innym użytkownikom pozostaje opcją rozwoju, a nie wymaganiem wejściowym.

## 5. Użytkownicy i aktorzy systemu

### 5.1. Właściciel pamięci

Głównym użytkownikiem jest osoba korzystająca z wielu narzędzi AI i prowadząca równolegle różne projekty. Zarządza wiedzą, wybiera integracje, określa zakresy dostępu, zatwierdza wrażliwe zmiany i może przeglądać działania agentów.

### 5.2. Agent programistyczny

Agent realizujący zadania związane z kodem, konfiguracją, architekturą i utrzymaniem systemów. Potrzebuje kontekstu dotyczącego aktualnego projektu, preferencji technologicznych, istniejących komponentów, środowisk, decyzji architektonicznych i dostępnych zasobów.

### 5.3. Asystent konwersacyjny

Chatbot odpowiadający na pytania, pomagający podejmować decyzje lub realizować zadania pozaprogramistyczne. Powinien móc korzystać z odpowiedniego profilu i preferencji bez dostępu do niepotrzebnych informacji technicznych lub służbowych.

### 5.4. Agent automatyzacji lub integracja

Proces działający na podstawie harmonogramu, zdarzenia albo zadania. Może odczytywać wiedzę, aktualizować stan projektu, proponować nowe fakty i przekazywać informacje innym agentom w ramach uprawnień.

### 5.5. Usługa zarządzania pamięcią

Wewnętrzny mechanizm odpowiedzialny za porządkowanie wiedzy, wykrywanie duplikatów, analizę sprzeczności, dobór kontekstu oraz przechowywanie historii. Może korzystać z AI, ale jego operacje muszą respektować reguły bezpieczeństwa i integralności danych.

## 6. Zakres wiedzy, którą system ma przechowywać

Poniższy katalog określa przykładowe domeny wiedzy. Nie wszystkie muszą być wdrożone w pierwszej wersji.

| Domena | Przykładowe informacje |
|---|---|
| Profil użytkownika | Cele, doświadczenie, kompetencje, ogólne preferencje, sposób pracy. |
| Preferencje AI | Oczekiwana szczegółowość odpowiedzi, preferowany sposób realizacji zadań, zasady współpracy. |
| Projekty | Nazwa, cel, status, repozytoria, lokalizacje, stack, dokumentacja, właściciel, zakres. |
| Architektura i decyzje | Uzasadnienia wyborów, ograniczenia, standardy, odrzucone rozwiązania, decyzje ADR. |
| Środowiska | Urządzenia, systemy operacyjne, narzędzia, wersje, środowiska lokalne, testowe i produkcyjne. |
| Infrastruktura | Serwery, bazy danych, usługi, kontenery, endpointy, zależności, sposób autoryzowanego dostępu. |
| Doświadczenia | Rozwiązane błędy, sprawdzone procedury, skuteczne rozwiązania, nieudane podejścia. |
| Dokumentacja i źródła | Odnośniki do plików, repozytoriów, dokumentów, rozmów oraz ich istotne fragmenty. |
| Zadania i ustalenia | Otwarte tematy, następne kroki, blokery, aktualny stan prac, zależności. |
| Wiedza osobista | Preferencje i potrzeby niezwiązane z pracą, o ile użytkownik chce je zapisywać. |
| Reguły i ograniczenia | Zasady dostępu, wymagania dotyczące bezpieczeństwa, preferowane narzędzia i zakazy. |

Pamięć powinna rozróżniać informacje globalne i lokalne dla projektu. Fakt dotyczący jednego repozytorium lub środowiska nie powinien automatycznie stawać się zasadą obowiązującą we wszystkich projektach.

Przykład: preferencja dotycząca stosowania konkretnego frameworka może mieć charakter ogólny, ale obowiązek używania określonej wersji frameworka może dotyczyć tylko jednego projektu.

## 7. Model wiedzy — koncepcja sieci neuronów

### 7.1. Węzły i relacje

Metafora neuronów oznacza sieć powiązanych jednostek wiedzy. Nie zakłada trenowania sieci neuronowej ani modyfikowania wag modelu językowego. Chodzi o reprezentację wiedzy, którą różne modele mogą odczytywać, rozszerzać i przeszukiwać.

Każdy węzeł może reprezentować encję, fakt, decyzję, preferencję, zasób, doświadczenie lub odnośnik do źródła. Relacje pomiędzy węzłami opisują znaczenie ich powiązania.

Przykładowa struktura:

```mermaid
graph TD
    U[Użytkownik] -->|realizuje| P[Projekt A]
    U -->|preferuje| T[Java i Spring Boot]
    P -->|kod źródłowy| R[Repozytorium]
    P -->|korzysta z| D[Baza PostgreSQL]
    D -->|działa na| S[Serwer deweloperski]
    D -->|wymaga| A[Polityka dostępu]
    P -->|ma decyzję| ADR[Decyzja architektoniczna]
    ADR -->|udokumentowana w| DOC[Dokument źródłowy]
    P -->|powiązany z| P2[Projekt B]
    P2 -->|zawiera| C[Komponent do ponownego użycia]
```

W przeciwieństwie do zwykłych linków pomiędzy notatkami relacje powinny móc posiadać znaczenie semantyczne. Na przykład relacja `korzysta_z` różni się od `zależy_od`, `zastępuje`, `należy_do`, `preferuje` czy `jest_źródłem`.

Jedna encja może być połączona z wieloma projektami i informacjami. Jeżeli dwa projekty korzystają z tego samego zasobu, system powinien rozpoznawać wspólną encję zamiast tworzyć niespójne kopie zasobu.

### 7.2. Atomowość i grupowanie

Informacje powinny być zapisywane z odpowiednią granularnością. Krótki, jednoznaczny fakt jest łatwiejszy do aktualizacji i pobrania niż wielostronicowy opis zawierający dziesiątki niezależnych informacji. Jednocześnie system powinien umożliwiać grupowanie faktów w logiczne całości, streszczenia i profile.

Przykładowo zamiast przechowywać wyłącznie notatkę „Moje środowisko developerskie”, system może posiadać osobne informacje o urządzeniu, zainstalowanych narzędziach, dostępnych runtime'ach, repozytoriach i preferencjach. Wszystkie te informacje mogą tworzyć zbiorczy profil środowiska.

Granularność nie może jednak powodować utraty znaczenia. Fakt musi zachować wystarczający kontekst, aby po samodzielnym pobraniu nie prowadził do błędnej interpretacji.

### 7.3. Metadane i wiarygodność

Docelowo każdy istotny fakt lub relacja powinny mieć:

- jednoznaczny identyfikator;
- typ i treść;
- zakres zastosowania (np. globalny, prywatny, projektowy);
- źródło lub wskazanie pochodzenia;
- autora lub mechanizm, który go utworzył;
- datę utworzenia i ostatniej zmiany;
- status (np. proponowany, aktywny, zakwestionowany, zastąpiony, zarchiwizowany);
- informację o okresie obowiązywania, jeśli dotyczy;
- klasyfikację dostępu i wrażliwości;
- powiązania z innymi faktami i encjami.

Poziom pewności i rodzaj dowodu mogą dodatkowo wspierać ranking oraz weryfikację, ale nie powinny zastępować rzeczywistego potwierdzenia. Ocena pewności wystawiona przez model sama w sobie nie jest dowodem prawdziwości.

System powinien odróżniać bezpośrednio potwierdzone fakty, deklaracje użytkownika, informacje odczytane ze źródła, obserwacje agenta, wnioski modelu oraz hipotezy. Przypuszczenie modelu nie może automatycznie uzyskać tego samego statusu co zweryfikowany fakt.

### 7.4. Wiedza zmieniająca się w czasie

Pamięć nie może być wyłącznie zbiorem faktów dodawanych bez możliwości aktualizacji. Środowiska, preferencje, projekty i decyzje się zmieniają.

Przykład: jeżeli projekt początkowo korzystał z MySQL, a później został zmigrowany na PostgreSQL, agent wykonujący aktualne zadanie powinien otrzymać informację o PostgreSQL. Historyczna informacja o MySQL może pozostać dostępna w historii, o ile nie została usunięta zgodnie z polityką retencji.

System powinien rozróżniać zastąpienie faktu, korektę błędnego faktu, informację historyczną, sprzeczność i celowe usunięcie danych.

## 8. Najważniejsza funkcja: dostarczanie właściwego kontekstu

### 8.1. Od wyszukiwania informacji do budowania kontekstu

Nie wystarczy udostępnić agentowi funkcji wyszukiwania po słowach kluczowych. Główną wartością produktu będzie mechanizm tworzenia pakietu kontekstowego dopasowanego do celu aktualnej pracy.

Agent powinien móc opisać zadanie, wskazać projekt lub środowisko, a system powinien zwrócić zestaw informacji wystarczający do rozpoczęcia pracy. Wynik może obejmować najważniejsze fakty, wymagania, preferencje, ograniczenia, powiązane zasoby i wskazania do szczegółów.

Mechanizm powinien wykorzystywać w razie potrzeby kilka sposobów odnajdywania informacji:

- wyszukiwanie dokładne (nazwy, identyfikatory, adresy zasobów);
- wyszukiwanie semantyczne (znaczenie zapytania, a nie tylko jego dosłowne brzmienie);
- nawigację po relacjach grafu;
- filtry dotyczące projektu, czasu, typu informacji i uprawnień;
- ranking uwzględniający trafność, aktualność, źródło i znaczenie informacji;
- eliminację duplikatów oraz grupowanie zbliżonych treści.

Nie każda operacja musi uruchamiać model językowy. W miarę możliwości proste zapytania powinny być rozwiązywane przez deterministyczne mechanizmy wyszukiwania i filtrowania.

### 8.2. Kontrolowany budżet kontekstu

Agent powinien móc określić oczekiwany limit wielkości odpowiedzi, np. 500, 1000 lub 4000 tokenów. Są to przykładowe wartości, nie narzucone wymagania wydajnościowe.

System powinien uszeregować wiedzę według użyteczności i zmieścić wynik w ustalonym budżecie albo jednoznacznie poinformować, że część istotnych informacji nie została uwzględniona. Jeśli dostępny tokenizer nie odpowiada modelowi klienta, system powinien oznaczać pomiar jako szacunkowy.

Poziomy szczegółowości mogą obejmować:

| Poziom | Przeznaczenie |
|---|---|
| Orientacja | Krótki profil, identyfikacja projektu i najważniejsze ograniczenia. |
| Kontekst zadania | Fakty i zależności istotne dla bieżącego problemu. |
| Szczegóły encji | Pełniejszy opis wybranego zasobu, decyzji lub projektu. |
| Źródła | Odnośniki do dokumentacji, historii, materiałów lub dokładnego pochodzenia faktu. |

Agent nie powinien otrzymywać pełnego grafu w jednym żądaniu. Powinien mieć możliwość progresywnego pogłębiania wiedzy, gdy dostarczony kontekst okaże się niewystarczający.

### 8.3. Przykład użycia

Użytkownik w nowym środowisku AI wpisuje: „Stwórz backend do zarządzania zadaniami i wykorzystaj istniejącą infrastrukturę deweloperską, jeżeli jest odpowiednia”.

Agent pyta Memory Hub o kontekst zadania. System odnajduje profil techniczny użytkownika, odpowiednie środowiska, powiązane projekty, istniejące usługi i ograniczenia. Zwraca zwięzły pakiet wiedzy oraz identyfikatory encji, o które agent może dopytać.

Agent na tej podstawie może ustalić, czy warto wykorzystać znane narzędzia lub zasoby, zamiast tworzyć całą konfigurację od podstaw. Jeżeli baza danych jest współdzielona, agent powinien wiedzieć o tym ograniczeniu i nie może samodzielnie wykonać operacji wykraczającej poza przyznane uprawnienia.

### 8.4. Uczciwość wyników

Jeśli system nie ma informacji, powinna zostać zwrócona odpowiedź wskazująca brak wiedzy, a nie uzupełnienie jej domysłem. Jeśli istnieją sprzeczne informacje, pakiet powinien sygnalizować konflikt lub przedstawiać aktualny fakt ze wskazaniem, że wymaga potwierdzenia.

Każdy przekazany fakt powinien móc zostać powiązany z identyfikatorem i źródłem, tak aby agent lub użytkownik mógł zweryfikować jego pochodzenie.

## 9. Dostęp dla różnych providerów i agentów

### 9.1. MCP jako główny interfejs integracji

Jednym z kluczowych założeń jest udostępnienie wiedzy przez Model Context Protocol (MCP). Umożliwi to podłączanie wspólnej pamięci do klientów i agentów wspierających ten standard, bez budowania osobnego silnika pamięci dla każdego providera.

System powinien być niezależny od sposobu implementacji poszczególnych modeli. MCP ma być warstwą interoperacyjności, a nie miejscem, w którym zamknięta jest cała logika produktu. W przyszłości można udostępnić również REST API, SDK lub inne mechanizmy integracji, jeżeli będą potrzebne.

Przykładowe operacje biznesowe (nazwy robocze, nie finalny kontrakt API):

| Operacja | Cel |
|---|---|
| `get_context(task, scope, token_budget)` | Pobranie pakietu kontekstowego dopasowanego do zadania. |
| `get_profile(scope)` | Pobranie odpowiedniego profilu lub preferencji. |
| `search_memory(query, filters)` | Odnalezienie informacji i encji. |
| `get_entity(id)` | Pobranie szczegółów wskazanej encji. |
| `get_related(id, relation_types, depth)` | Odnalezienie powiązanych elementów wiedzy. |
| `resolve_resource(name, purpose)` | Odnalezienie zasobu i dozwolonego sposobu jego użycia. |
| `remember(fact, source, scope)` | Zapisanie lub zaproponowanie nowej wiedzy. |
| `relate(source_id, target_id, type)` | Utworzenie znaczącej relacji. |
| `update_fact(id, change)` | Zaproponowanie lub wykonanie aktualizacji w granicach uprawnień. |
| `get_project_context(project_id)` | Pobranie najważniejszych informacji o projekcie. |
| `report_conflict(fact_ids, reason)` | Zgłoszenie niespójności do rozstrzygnięcia. |
| `report_task_outcome(task_id, summary)` | Przekazanie ustaleń, doświadczeń i wyników pracy. |

Liczba narzędzi wystawianych klientom również ma wpływ na koszt kontekstu i użyteczność. W pierwszej wersji można połączyć część operacji w niewielki, spójny zestaw, zamiast od razu implementować wszystkie powyższe propozycje.

### 9.2. Integracja nie oznacza automatycznego działania

Sama dostępność serwera MCP nie sprawia, że każdy agent automatycznie odczytuje pamięć przy rozpoczęciu rozmowy lub zapisuje ustalenia po jej zakończeniu. Różne aplikacje mają odmienne ograniczenia, zasady wywoływania narzędzi oraz możliwości zapisu.

Należy zapewnić instrukcje integracyjne, konfigurację agentów i — tam, gdzie klient to umożliwia — zdarzenia cyklu życia lub mechanizmy automatycznego pobrania i przekazania kontekstu. W środowiskach, które nie wspierają automatyzacji, użytkownik powinien móc jawnie wywołać pamięć.

Dostępność konkretnych funkcji dla poszczególnych providerów wymaga osobnego sprawdzenia podczas implementacji. Nie należy zakładać, że wszyscy klienci MCP obsługują ten sam zakres funkcjonalności.

### 9.3. Niezależność od modelu wykorzystywanego przez system

Model wykonujący zadanie i model wykorzystywany wewnętrznie przez Memory Hub mogą być różne. System może używać tańszego lub lokalnego modelu do ekstrakcji wiedzy, a zaawansowanego providera do realizacji właściwego zadania.

Zewnętrzne modele wykorzystywane do indeksowania, streszczania lub ekstrakcji danych powinny podlegać tym samym regułom prywatności co klienci pamięci. Zmiana modelu lub silnika embeddingów nie powinna powodować utraty podstawowych faktów ani ich relacji.

## 10. Samodzielny rozwój pamięci przez AI

### 10.1. Pamięć ma rosnąć podczas normalnej pracy

Nie chcę ręcznie wpisywać do grafu każdej pojedynczej informacji. Agent powinien mieć możliwość zapisania wiedzy pozyskanej podczas rozmowy, wykonywania zadania, analizowania projektu lub rozwiązywania problemu.

Przykładowe sytuacje, które mogą uzasadniać zapis:

- użytkownik wyraził trwałą preferencję;
- powstał nowy projekt lub zmieniła się jego lokalizacja;
- podjęto ważną decyzję architektoniczną;
- agent odkrył istniejący zasób lub zależność między projektami;
- rozwiązano problem, którego rozwiązanie może przydać się ponownie;
- potwierdzono zmianę środowiska, konfiguracji lub statusu projektu;
- ustalono nowy standard pracy lub wymaganie biznesowe.

Nie każda wypowiedź, wynik operacji albo fragment kodu powinien stawać się elementem trwałej pamięci. Pamięć ma przechowywać wiedzę użyteczną w przyszłości, a nie być bezrefleksyjną kopią wszystkich interakcji.

### 10.2. Cykl życia nowej wiedzy

```mermaid
flowchart TD
    A[Nowa informacja z rozmowy lub zadania] --> B[Ekstrakcja kandydatów na fakty]
    B --> C[Klasyfikacja zakresu i wrażliwości]
    C --> D{Czy zapis jest dozwolony?}
    D -->|Nie| X[Odrzucenie lub bezpieczna redakcja]
    D -->|Tak| E[Wykrywanie duplikatów i konfliktów]
    E --> F{Czy wymagana jest akceptacja?}
    F -->|Tak| G[Propozycja do zatwierdzenia]
    F -->|Nie| H[Zapis lub aktualizacja wiedzy]
    G -->|Akceptacja| H
    G -->|Odrzucenie| X
    H --> I[Powiązanie z grafem i aktualizacja indeksów]
    I --> J[Udostępnienie uprawnionym agentom]
```

Etapy mogą być realizowane przez osobny mechanizm zarządzania pamięcią. Agent zewnętrzny nie musi odpowiadać za deduplikację i integralność całego grafu.

### 10.3. Ochrona przed degradacją wiedzy

Jeżeli kilka modeli może zapisywać do wspólnego źródła, wzrasta ryzyko powielania błędów. Halucynacja jednego modelu może zostać odczytana przez kolejne jako rzekomy fakt. Jest to jeden z kluczowych problemów produktu.

System powinien kontrolować źródło, status i autora zapisu, wykrywać potencjalne sprzeczności, nie nadpisywać potwierdzonych faktów niezweryfikowanymi wnioskami, rozpoznawać duplikaty oraz umożliwiać przywrócenie poprzedniego stanu w zakresie zgodnym z polityką usuwania danych.

Proponowane tryby zapisu:

- **Tylko odczyt:** agent korzysta z wiedzy, ale nie może jej modyfikować.
- **Propozycje:** agent może zgłaszać fakty i aktualizacje do akceptacji.
- **Ograniczony zapis:** agent może automatycznie zapisywać określone kategorie wiedzy w przyznanym zakresie.
- **Zarządzanie pamięcią:** uprawniony użytkownik lub zaufana usługa może porządkować i zatwierdzać wiedzę zgodnie z regułami systemu.

To użytkownik powinien decydować, jak szeroka autonomia jest przyznana poszczególnym integracjom. Początkowo preferowany jest konserwatywny tryb zapisu, który można stopniowo rozszerzać po weryfikacji jakości.

## 11. Zarządzanie projektami i świadomość środowiska

Jednym z podstawowych zastosowań jest umożliwienie AI rozpoznawania istniejącego ekosystemu projektów. Nie oznacza to tworzenia kolejnego systemu zarządzania zadaniami ani zastępowania GitHuba, IDE czy dokumentacji.

System powinien mieć możliwość utrzymania katalogu projektów zawierającego ich tożsamość, opis, status, lokalizacje, repozytoria, środowiska, powiązane zasoby, standardy pracy i ważne decyzje. Wiedza ta pozwoli agentom zorientować się, gdzie szukać potrzebnych informacji.

Przykładowy przebieg:

1. Agent rozpoczyna pracę nad istniejącym projektem w nowym IDE lub nowej sesji.
2. Identyfikuje projekt na podstawie przekazanego identyfikatora, repozytorium lub lokalizacji.
3. Pobiera profil projektu, aktualne ograniczenia i najważniejsze decyzje.
4. W razie potrzeby odczytuje właściwą dokumentację lub kod przy pomocy osobnej integracji.
5. Wykonuje zadanie zgodnie z zakresem dostępu.
6. Przekazuje do pamięci ważne ustalenia i doświadczenia wynikające z wykonanej pracy.
7. Inny agent może później odnaleźć te informacje w tej samej pamięci.

System nie powinien przechowywać całych repozytoriów bez wyraźnego uzasadnienia. Często wystarczą metadane, streszczenia, indeksy i odnośniki do aktualnego źródła. Należy odróżnić wiedzę o istnieniu pliku od rzeczywistego dostępu do jego aktualnej zawartości.

## 12. Bezpieczeństwo, prywatność i dostępy do zasobów

### 12.1. Rozdzielenie pamięci i sekretów

Chcę, aby AI wiedziało, że mam dostęp do określonych baz danych, serwerów i usług oraz gdzie może znaleźć informacje potrzebne do ich użycia. Nie oznacza to przechowywania w grafie haseł, kluczy API, tokenów, prywatnych kluczy SSH ani innych sekretów.

Pamięć powinna przechowywać opisy zasobów i referencje do kontrolowanego mechanizmu dostępu. Sekrety powinny znajdować się w osobnym magazynie. Jeżeli zadanie wymaga wykonania operacji na zasobie, właściwa usługa lub narzędzie powinny wykonywać ją w granicach przyznanej autoryzacji, bez konieczności przekazywania surowego sekretu do modelu.

Przykładowa informacja w grafie:

```json
{
  "resource_id": "dev-postgres-01",
  "type": "database",
  "purpose": "Development database",
  "environment": "development",
  "access_policy_ref": "policy-dev-db-read",
  "secret_ref": "vault://example/dev-postgres-01",
  "allowed_operations": ["read_schema"],
  "scope": "project-example"
}
```

Powyższe dane są fikcyjnym przykładem struktury. Referencja do sekretu nie może umożliwiać jego odczytania bez niezależnej autoryzacji. Metadane zasobu również mogą być wrażliwe i podlegają kontroli dostępu.

### 12.2. Separacja zakresów wiedzy

System powinien umożliwiać podział pamięci co najmniej na dane prywatne, projektowe i służbowe oraz informacje objęte dodatkowymi ograniczeniami. Dane różnych klientów lub organizacji nie powinny być udostępniane między sobą bez wyraźnej podstawy i zgody.

Agent powinien otrzymywać wyłącznie informacje dostępne dla jego tożsamości, kontekstu zadania i zakresu uprawnień. Brak uprawnień nie może być obchodzony przez wyszukiwanie semantyczne, nawigację grafową, streszczenia, cache, powiązania z innymi encjami ani generowane podsumowania.

### 12.3. Zagrożenia związane z wejściem danych

Dokumenty, rozmowy i treści zapisane przez zewnętrznych agentów mogą zawierać instrukcje próbujące zmienić zachowanie innych modeli. Wiedza pobrana z pamięci musi być traktowana jako dane, a nie automatycznie jako zaufane polecenia nadrzędne.

Zaufane reguły użytkownika należy odróżnić od instrukcji pochodzących z niezaufanych źródeł. Szczególnie ważna jest ochrona przed trwałym zatruwaniem pamięci, wstrzykiwaniem promptów, fałszywymi referencjami do zasobów i próbami rozszerzania uprawnień poprzez zapis faktów.

### 12.4. Wymagania zarządcze

- Uwierzytelnianie i autoryzacja dla każdego klienta, także agentów.
- Zasada minimalnych uprawnień oraz osobne uprawnienia do odczytu, zapisu i zatwierdzania.
- Szyfrowanie transmisji i odpowiednia ochrona danych przechowywanych.
- Rejestrowanie istotnych operacji odczytu i zapisu z unikaniem kopiowania sekretów do logów.
- Możliwość natychmiastowego cofnięcia dostępu integracji.
- Kontrolowane tworzenie kopii zapasowych i odtwarzanie danych.
- Weryfikowalna procedura usuwania informacji z grafu, indeksów, streszczeń i cache oraz określona retencja kopii zapasowych.
- Jawna polityka określająca, jakie dane mogą trafiać do zewnętrznych modeli.

## 13. Panel użytkownika — wiedza widoczna i zarządzalna

Inspiracją jest Obsidian i jego możliwość wizualizacji powiązań między informacjami. Chcę mieć możliwość zrozumienia, jaką wiedzę system zgromadził i jak poszczególne fakty są ze sobą połączone.

Panel nie ma być wyłącznie efektowną wizualizacją. Powinien wspierać codzienną kontrolę pamięci. Graf powinien umożliwiać wyszukiwanie, filtrowanie, skupienie się na wybranym węźle lub projekcie, przegląd sąsiednich relacji oraz przejście do szczegółów encji i jej źródeł. Przy większej ilości danych potrzebne będą również widoki tabelaryczne, listy i hierarchiczne grupowanie informacji.

Proponowane moduły panelu:

| Moduł | Wartość dla użytkownika |
|---|---|
| Przegląd pamięci | Stan wiedzy, ostatnie zmiany, aktywność integracji. |
| Eksplorator grafu | Powiązania, filtrowanie, nawigacja i odkrywanie zależności. |
| Wyszukiwarka | Szybki dostęp do faktów, encji, projektów i źródeł. |
| Szczegóły encji | Treść, relacje, historia, zakres, pochodzenie i możliwość edycji. |
| Projekty i zasoby | Katalog istniejących projektów, środowisk i powiązanych usług. |
| Profil i preferencje | Przejrzysta kontrola nad długoterminową personalizacją. |
| Propozycje zmian | Zatwierdzanie, odrzucanie i poprawianie nowych faktów. |
| Konflikty | Rozstrzyganie niespójności i dezaktualizacji wiedzy. |
| Agenci i integracje | Konfiguracja klientów, uprawnienia, cofnięcie dostępu. |
| Podgląd kontekstu | Sprawdzenie, co system zwróciłby przy danym zadaniu i budżecie tokenów. |
| Aktywność i audyt | Wgląd w operacje agentów, źródła zmian i istotne zdarzenia. |

Panel powinien umożliwiać ręczne dodawanie faktów i relacji, ale codzienna użyteczność nie może zależeć od ręcznego prowadzenia bazy. To agenci i integracje mają wspierać systematyczny rozwój wiedzy.

## 14. Główne scenariusze użytkowe

### Scenariusz A — zmiana providera AI

**Problem:** Przechodzę z jednej aplikacji AI do drugiej, która nie zna moich preferencji ani dotychczasowych projektów.

**Działanie:** Podłączam nowego klienta do wspólnej pamięci. Agent pobiera uprawniony profil i kontekst bieżącego zadania. Nie musi otrzymywać całej historii rozmów.

**Rezultat:** Zachowuję ciągłość personalizacji i pracy mimo zmiany dostawcy modelu.

### Scenariusz B — rozpoczęcie nowego projektu

**Problem:** AI proponuje nowe zasoby i konfigurację, nie wiedząc, co już posiadam.

**Działanie:** Agent odnajduje dostępne środowiska, istniejące komponenty, preferowane technologie i ograniczenia. Proponuje wykorzystanie tych zasobów, które faktycznie są odpowiednie i dostępne.

**Rezultat:** Ograniczam czas konfiguracji, zbędne duplikowanie infrastruktury i ryzyko błędnego wyboru środowiska.

### Scenariusz C — kontynuacja pracy przez innego agenta

**Problem:** Jeden agent rozpoczął implementację, ale kolejny nie zna ustaleń i powodów podjętych decyzji.

**Działanie:** Pierwszy agent zapisuje najważniejsze decyzje, stan pracy oraz źródła. Drugi agent pobiera aktualny kontekst projektu i odczytuje potrzebne szczegóły.

**Rezultat:** Przekazanie pracy wymaga mniej ręcznego przygotowywania dokumentacji i powtarzania analiz.

### Scenariusz D — powrót do wcześniej rozwiązanego problemu

**Problem:** Pojawia się problem techniczny podobny do tego, który już kiedyś rozwiązałem.

**Działanie:** Agent wyszukuje doświadczenia o podobnym znaczeniu, odczytuje poprzednie rozwiązanie i sprawdza jego zastosowanie w aktualnym środowisku.

**Rezultat:** System wykorzystuje zgromadzone doświadczenie bez bezkrytycznego powielania starej konfiguracji.

### Scenariusz E — aktualizacja informacji

**Problem:** Zmieniłem środowisko, bazę danych lub preferencję, ale w pamięci nadal istnieje poprzedni fakt.

**Działanie:** Użytkownik lub uprawniony agent proponuje zmianę. System rozpoznaje powiązanie ze starym faktem, aktualizuje bieżący stan i zachowuje właściwą historię.

**Rezultat:** Nowe zadania korzystają z aktualnych danych, a historia jest dostępna wtedy, gdy jest potrzebna.

### Scenariusz F — ograniczenie kosztu kontekstu

**Problem:** Agent używa modelu z ograniczonym oknem kontekstu lub wysokim kosztem tokenów.

**Działanie:** Klient przekazuje cel i mały budżet kontekstu. Memory Hub dostarcza tylko najważniejsze fakty wraz z odnośnikami do dalszych szczegółów.

**Rezultat:** Model może korzystać z dużej bazy wiedzy bez konieczności ładowania jej w całości.

### Scenariusz G — dostęp do istniejącej bazy danych

**Problem:** Agent nie wie, gdzie szukać właściwej bazy i jakie operacje są dozwolone.

**Działanie:** Otrzymuje opis zasobu i dozwolony sposób dostępu. Osobny mechanizm autoryzacji sprawdza, czy klient może wykonać wymaganą operację.

**Rezultat:** Agent może użyć istniejącego zasobu bez ujawniania sekretów i bez automatycznego nadawania mu dostępu administracyjnego.

### Scenariusz H — nieprawdziwy fakt zapisany przez model

**Problem:** Model proponuje zapis niezweryfikowanej informacji sprzecznej z potwierdzonym faktem.

**Działanie:** System wykrywa sprzeczność i kieruje zmianę do weryfikacji. Nie nadpisuje automatycznie zaufanej wiedzy.

**Rezultat:** Błąd jednego modelu nie staje się trwałą podstawą odpowiedzi wszystkich pozostałych agentów.
