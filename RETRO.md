# Retro: kørsel 1 (v1)

Kørsel `20261219-2121-greenfield_start-s1-2390`, runde 1–10 (januar–oktober år 1). Stoppet efter runde 10 og brugt som lærekørsel. Pris: $24,61 for runderne plus $2,64 for priskataloget.

## Kort fortalt

- Teamet nåede at bestille udstyr til alle kampagnetrin før kampagne 2 (runde 20), men først efter seks runder med tøven og to runder, hvor controlleren blokerede.
- Det, der fik teamet i gang, var ikke flere regler, men fakta i briefingen: beregnede frister pr. trin og "kendte fakta", som teamet ikke skal diskutere igen.
- Prisen pr. fuld runde endte på ca. $2,30–3,10. Omkring 70 % går til research-kaldene.
- Ved stop: 20,0 mio. EUR tilbage af budgettet, 2,9 mio. i reserve, 16,2 mio. frit.

## Fejl, vi fandt og rettede

| Fejl | Hvad den kostede | Rettelse |
|---|---|---|
| Web-værktøjerne med dynamisk filtrering crashede i modellens egen kode | Søgninger uden resultat | Basisversionerne af værktøjerne (`diagnose-web`) |
| Budgetvagten talte PDF'er som base64-tegn | Runde 3 stoppede på et falsk worst case på $6,06 | PDF'er tælles pr. side |
| Kontoens forbrugsgrænse gav fejl midt i en runde | Runde 2–3 stod som gennemførte | Status `account_blocked`, genoptagelse fra sidste gode runde |
| Et genforsøg med færre web-værktøjer genbrugte tænkeblokken | 400-fejl; S-OT's research i runde 3 gik tabt | Samme værktøjer i genforsøget, ellers uden tænkning |
| Et fejlet genforsøg smed første svar væk | Samme | Første svar bruges |
| Et katalogudtræk, der blev skåret af, blev gemt tomt | En kompressorside blev markeret som læst | Skårne svar er en fejl; udtræk får 16.000 tokens og højst 12 produkter |
| Én ugyldig URL kasserede alle agentens forslag | Hele forslagssæt gik tabt | Kun tallet med URL'en fjernes; et forslag droppes kun, hvis en beslutning bruger URL'en |
| Priser blev researchet hver runde, uden held | Dyr og tom research | Priskatalog én gang; research kun for tekniske data |
| Fast rollerækkefølge og fælles reserve | S-OT nåede aldrig at researche forsyning i runde 4–5, og diskussionen blev skåret | Projektlederens prioriterede rækkefølge; reserver pr. trin (research → diskussion → afgørelse → review) |
| Controlleren glemte opstartstiden | Pilleringslinje 2 blev udskudt forbi den seneste bestillingsrunde | Frister beregnet af koden i briefingen og i reviewet |
| Controlleren på Haiku vurderede kilder, den ikke kunne se, og ignorerede kendte fakta | Fire bestillinger afvist i runde 7, to af dem på hentede kilder | Reviewet på Sonnet uden kildevurdering; eskalering til styregruppen ved luft ≤ 0 |
| Priskataloget på effort medium brugte 2 af 5 søgninger og hentede intet | Fem kategorier uden kilder | Effort high og et mål: søg i TED, og hent og læs mindst én kilde |

## Hvordan teamet opførte sig

- **Tøven.** I runde 1–3 planlagde teamet at vente på tilbud, men der kommer ingen tilbud i simuleringen. Fra runde 4 ventede det på datablade for en industriel pilleringslinje, som research allerede i runde 3 havde vist ikke findes, fordi de bygges af integratorer. Mønsteret var "bestil først, når databladet er der", også når databladet ikke kan skaffes.
- **Controller-blokering.** I runde 6 afviste controlleren pilleringslinje 2 med en forkert tidsberegning. I runde 7 afviste den alle fire bestillinger, delvis på kilder, der var hentet. Efter rettelserne godkendte den alle bestillinger i runde 8–10, og styregruppen blev aldrig spurgt.
- **Fristerne virkede.** Fra runde 7 begrundede projektlederen sine runder med fristerne ("slack 0, order by r7"). Steeping blev bestilt i den sidste mulige runde.
- **Godt.**
  - Notesbogen blev holdt nede.
  - Projektlederen tilføjede selv tre kendte fakta, fx at roefrø vejer ca. 0,25 t/m³, så kapaciteter opgivet for hvede skal ca. tredeles.
  - Procesingeniøren sammenlignede med de gamle linjer og fangede pilot- og labmaskiner.
  - Research bygger nu videre på kataloget fra runde til runde.

### Bestillinger

| Runde | Bestilt | Klar |
|---|---|---|
| 4 | Pilleringslinje 1 (3,5 mio.) | r17 |
| 6 | Transformerstation 1 | r16 |
| 8 | Pilleringslinje 2 (3,5 mio.); varme, trykluft og udsugning | r21; r12–14 |
| 9 | Steeping (1,1 mio.); rensningslinje 1 (0,72 mio.); transformerstation 2 | r19; r18; r19 |
| 10 | Slibning; coater | r17; r19 |

Ikke bestilt ved stop: pakning og palletering (frist runde 12), rensningslinje 2 (runde 14), mere udsugning og trykluft til pilleringslinje 2.

## Pris pr. runde

| Runde | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| USD | 1,09 | 2,16 | 3,04* | 2,51 | 2,38 | 2,41 | 2,93 | 2,75 | 2,27 | 3,08 |

\* Heraf $0,83 fra et afbrudt forsøg.

Hvad drev prisen i runde 4–10 (gennemsnit $2,62):
- Research-kaldene (Sonnet, effort high, op til 6 søgninger og 6 hentninger) står for ca. 70 %: S-PE $0,91, S-OT $0,63 og S-PM $0,29 pr. runde.
- Briefingen voksede til ca. 43.000 tokens og skrives til cachen i hvert kald. Forskningskataloget alene fylder 29.000 tokens.
- Genforsøg kostede ca. $0,30 pr. runde. Den største årsag var svar, der blev skåret af ved 16.000 output-tokens.
- Uddrag til kataloget, log og notesbog koster tilsammen under $0,05 pr. runde.

## Hvad katalogerne indeholder nu

- **Forskningskatalog** (`data/research_catalog/`): 55 sider, heraf 49 med tekniske tal: 1.210 tal i alt og 19 PDF'er.
  - Mest om rensning (15), forsyning (11), pillering (8) og automation (7).
  - Seed Processing Holland står for 14 sider; resten er Petkus, Cimbria, Nederman, Viessmann, Kaeser, Premier Tech og Concetti.
- **Priskatalog** (`prices.yaml`): 11 kategorier, 22 priser og én helhedsbenchmark (KWS Einbeck, 51 mio. EUR).
  - Næsten alt har lav sikkerhed. Kun lab-instrumenter og hal pr. m² har middel sikkerhed.
  - EU-udbud (TED) gav intet brugbart gennem web-søgning.
- **Spørgsmål til UBS**: Q-002–Q-017, heraf 16 åbne. De vigtigste uafklarede er masseudbytte (Q-003), steeping (Q-016) og pilleringsstøv/ATEX (Q-017).
- **Kendte fakta**: 4 (1 fra config, 3 tilføjet af projektlederen).

## Til v2

- Hold briefingen kort: forskningskataloget hører kun hjemme i research-kaldene.
- Giv research et større output-loft eller lavere effort, når kataloget dækker trinet.
- Fristerne og de kendte fakta skal med fra runde 1, så tøven ikke opstår.
- Flowet mangler kvalitet: spireevne, frasortering og salgskrav. Se planen for flow og kvalitet.
