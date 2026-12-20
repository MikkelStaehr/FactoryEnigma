# Spørgsmål til UBS

Spørgsmål, som simuleringen skal have svar på fra UBS. Filen er fælles for alle kørsler:
teamet tilføjer nye spørgsmål med sit estimat, og briefingen viser dem i næste runde,
så de ikke stilles igen.

**Sådan svarer du:** skriv svaret efter `Svar fra UBS:` under spørgsmålet, gerne med tal
og enhed. Kør derefter:

    uv run --project agents ubs-agents apply-answers

Kommandoen viser, hvilke værdier i scenariet og SPEC.md svarene vil ændre, uden at
ændre noget. Med `--apply` gennemføres præcis de viste ændringer. Indtil da arbejder
teamet med sit estimat og får svaret i briefingen.

## Åbne

### Q-002: Tæller 3.300 t-baselinen råvare, der færdigpilleres i kampagnevinduet? Hvad måles præcis?

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: Ja: teamet og simulatoren regner de 3.300 t som råvare, der er færdigpilleret i kampagnevinduet (SPEC.md#campaign). Den gamle linje er kalibreret til 4.250 t pr. kampagne ud fra det.
- Påvirker: `process_steps[cleaning_calibration].legacy.capacity_t_per_campaign` (nu 4250); samme YAML-anker for slibning, steeping og pillering; svaret kan kræve ny kalibrering
- Svar fra UBS:

### Q-003: Hvad er det reelle masseudbytte ved pillering, og hvilke udbytter gælder for de øvrige steps?

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: Scenariets pladsholdere: pillering 3,0 (pillemasse pr. frømasse inkl. pilleringsmateriale), rensning/kalibrering 0,85, slibning 0,90, steeping og coating 1,0.
- Påvirker: `sim_params.mass_yield.pelleting` (nu 3), `sim_params.mass_yield.cleaning_calibration` (nu 0.85), `sim_params.mass_yield.grinding` (nu 0.9), `sim_params.mass_yield.steeping` (nu 1), `sim_params.mass_yield.coating` (nu 1)
- Svar fra UBS:

### Q-004: Hvilke zoner (Z-PROD eller andre) ligger de gamle linjer i pr. step? Alle står nu i Z-PROD.

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: Alle gamle linjer står i produktionshallen Z-PROD (4.800 m²); lageret Z-WH (2.400 m²) er frit til nye linjer.
- Påvirker: ingen tal i modellen (de gamle linjers zone, nu Z-PROD for alle)
- Svar fra UBS:

### Q-005: Hvor mange operatører pr. skift bruger hver gammel linje pr. step?

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: Scenariets pladsholdere: rensning/kalibrering 2, slibning 1, steeping 1, pillering 2, coating 2, pakning 2, palletering 1.
- Påvirker: `process_steps[cleaning_calibration].legacy.operators_per_shift` (nu 2), `process_steps[grinding].legacy.operators_per_shift` (nu 1), `process_steps[steeping].legacy.operators_per_shift` (nu 1), `process_steps[pelleting].legacy.operators_per_shift` (nu 2), `process_steps[coating].legacy.operators_per_shift` (nu 2), `process_steps[packing].legacy.operators_per_shift` (nu 2), `process_steps[palletizing].legacy.operators_per_shift` (nu 1)
- Svar fra UBS:

### Q-006: Har UBS præferencerede leverandører eller datablade for de nuværende rense- og pilleringslinjer, og hvad er deres kapacitet, energiforbrug og vedligeholdelse?

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: Ingen leverandørdata endnu: teamet søger selv efter datablade (fx Petkus, Cimbria, Westrup) og estimerer priser og leveringstider med interval og sikkerhed. Dagens energi og vedligehold: scenariets 60 kWh/t og 15 EUR/t.
- Påvirker: `sim_params.legacy_energy_kwh_per_t` (nu 60), `sim_params.legacy_maintenance_eur_per_t` (nu 15)
- Svar fra UBS:

### Q-007: Hvilken el- og varmepris (EUR/kWh) og hvilke fast-/variable afgifter gælder for anlægget, inkl. moms eller ej?

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: Scenariet: el 0,15 EUR/kWh inkl. nettarif og varme 0,06 EUR/kWh. Research R6 fandt ca. 0,12 EUR/kWh for erhverv i 2024 inkl. afgifter (Enerdata); ingen varmepris fundet.
- Påvirker: `sim_params.electricity_eur_per_kwh` (nu 0.15), `sim_params.heat_eur_per_kwh` (nu 0.06)
- Svar fra UBS:

### Q-008: Bekræft kontrakteret råvarevolumen pr. kampagne (3.300 / 6.600 / 6.600 t) og andelen fra Frankrig/Italien.

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: 3.300 t i kampagne 1, 6.600 t i kampagne 2 og 3; halvdelen fra Frankrig og halvdelen fra Italien.
- Påvirker: `sim_params.raw_supply_t_by_campaign.1` (nu 3300), `sim_params.raw_supply_t_by_campaign.2` (nu 6600), `sim_params.raw_supply_t_by_campaign.3` (nu 6600), `sim_params.origin_fr_share` (nu 0.5)
- Svar fra UBS:

### Q-009: Findes der eksisterende silo- eller bin-kapacitet, der kan bruges til spiretest-hold?

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: Nej: modellen har ingen buffere. Teamet regner med at købe buffere på ca. 1.100–1.200 t før pillering (eget skøn fra research R5, ikke kildebelagt).
- Påvirker: ingen tal i modellen (nye buffere besluttes af teamet)
- Svar fra UBS:

### Q-010: Har UBS et eksisterende ERP- eller MES-system, som produktionsordrer og lotdata skal forbindes til? I bekræftende fald, hvilket produkt og hvilke grænseflader (OPC UA, REST, filer)?

- Først stillet: kørsel `20261219-1236-greenfield_start-s1-cc23`, runde 1
- Teamets estimat imens: Intet eksisterende MES. Der findes et standard-ERP. Teamet køber et MES som maskinkategori 'other' og bruger en standardgrænseflade (OPC UA / REST). Grundlag: typiske frøfabrikker af denne størrelse.
- Påvirker: ingen tal i modellen
- Svar fra UBS:

### Q-011: Hvilket størrelsesspektrum (diameter i mm) og hvilken TKW skal pillen have, for at passe i kundernes såmaskiner?

- Først stillet: kørsel `20261219-1236-greenfield_start-s1-cc23`, runde 1
- Teamets estimat imens: Pillediameter ca. 3,5–4,75 mm, TKW 40 g (scenarioværdi). Grundlag: almindelige standardstørrelser for sukkerroefrø-piller. Ikke verificeret.
- Påvirker: `sim_params.pellet_tkw_g` (nu 40)
- Svar fra UBS:

### Q-012: Måles de 14 dages spiretest-hold og bufferkapaciteten i råvareækvivalent-tons eller i aktuel masse (pillet masse er ca. 3x råvaremassen)?

- Først stillet: kørsel `20261219-2110-greenfield_start-s1-684f`, runde 1
- Teamets estimat imens: Aktuel masse i bufferen (fysisk tonnage); pillet masse ca. 3x råvaren. Buffere dimensioneres derefter. Grundlag: fysisk lagerplads afhænger af faktisk masse.
- Påvirker: `sim_params.mass_yield.pelleting` (nu 3), `sim_params.storage_eur_per_t_month` (nu 2)
- Svar fra UBS:

### Q-013: Hvilket pakkeformat modtager landmanden pr. enhed på 100.000 frø (kg pr. sæk, antal frø, sækketype, pallestørrelse)?

- Først stillet: kørsel `20261219-2110-greenfield_start-s1-684f`, runde 1
- Teamets estimat imens: En sæk = 1 enhed = 100.000 piller, ca. 4 kg ved TKW 40 g, 40 sække pr. palle. Grundlag: almindelig praksis for sukkerroefrø; ikke verificeret.
- Påvirker: `sim_params.pellet_tkw_g` (nu 40)
- Svar fra UBS:

### Q-014: Har UBS referencepriser eller tilbud på pilleringslinjer, halbyggeri (EUR/m2) eller forsyningsanlæg (kedel, transformer, kompressor, udsugning), der kan erstatte teamets estimater?

- Først stillet: kørsel `20261219-2110-greenfield_start-s1-684f`, runde 1
- Teamets estimat imens: Ingen referencepriser; teamet estimerer med interval og lav/mellem sikkerhed og reserverer 15-30 %. Hal ca. 1.000-1.500 EUR/m2 (eget skøn).
- Påvirker: ingen tal i modellen
- Svar fra UBS:

### Q-015: Er der ledig netkapacitet på grunden (MVA og spændingsniveau), eller skal der bygges en ny forsyning? Findes fjernvarme eller gas på grunden, og hvad koster og tager tilslutningerne?

- Først stillet: kørsel `20261219-2121-greenfield_start-s1-2390`, runde 2
- Teamets estimat imens: Ingen ledig kapacitet antages, så en ny MS/LS-station købes (ca. 0,4 mio. EUR, leveringstid 9 mdr., interval 4–18). Varme leveres af egen kedel, da der ikke er dokumenteret fjernvarme eller gas. Grundlag: teamets ingeniørskøn, ikke kildebelagt.
- Påvirker: ingen tal i modellen
- Svar fra UBS:

### Q-016: Steeper UBS lots med vand i timer eller primer de i dage, og hvor stor en andel af partierne (og hvilken opholdstid) har behov for steeping?

- Først stillet: kørsel `20261219-2121-greenfield_start-s1-2390`, runde 6
- Teamets estimat imens: Teamet regner med 30 % af partierne, én linje, opholdstid i dage (SPH VLM-4560: sukkerroer 5-7 dages priming), kapacitet 1,0 raa-t/h. Grundlag: leverandørsider, ikke verificeret mod UBS.
- Påvirker: ingen tal i modellen
- Svar fra UBS:

### Q-017: Hvilke pulvere og fyldstoffer bruger UBS til pillering (Kst, St-klasse, minimum antændelsesenergi), og er Z-WH et støveksplosionsområde (zone 22)?

- Først stillet: kørsel `20261219-2121-greenfield_start-s1-2390`, runde 7
- Teamets estimat imens: Teamet antager St1-støv og ingen klassificeret zone i Z-WH; udsugningsfiltre købes med eksplosionsbeskyttelse og placeres udendørs. Grundlag: typisk pilleringspulver; ikke verificeret.
- Påvirker: ingen tal i modellen
- Svar fra UBS:

### Q-018: Hvad er den typiske spireevne (%) på råvaren ved modtagelse, og hvor meget svinger den mellem batches (spredning eller interval)?

- Først stillet: retro efter kørsel `20261219-2121-greenfield_start-s1-2390` (v1)
- Teamets estimat imens: Gennemsnit 90 % med en spredning (standardafvigelse) på 4 procentpoint mellem batches. Et skøn uden kilde.
- Påvirker: `sim_params.raw_germination_pct` (nu 90), `sim_params.raw_germination_sd_pct` (nu 4)
- Svar fra UBS:

### Q-019: Hvad er den laveste spireevne (%), et parti må sælges med (salgsgrænsen), og måles den efter coating?

- Først stillet: retro efter kørsel `20261219-2121-greenfield_start-s1-2390` (v1)
- Teamets estimat imens: 80 %, som teamet husker EU-minimummet for monogerm sukkerroefrø, uden at have slået det op. Tjekket sker ved testen efter coating.
- Påvirker: `sim_params.min_sales_germination_pct` (nu 80)
- Svar fra UBS:

### Q-020: Hvad er det typiske svind pr. trin: hvor stor en del af massen og hvor stor en del af frøene går tabt i rensning, slibning, steeping, pillering og coating, og hvor meget affald har råvaren?

- Først stillet: retro efter kørsel `20261219-2121-greenfield_start-s1-2390` (v1)
- Teamets estimat imens: Masse: rensning 15 %, slibning 10 %, steeping og coating 0 %; pillering tredobler massen. Frø: intet frasorteret i dag. Affald i råvaren 8 % (spredning 3), som rensningen fjerner.
- Påvirker: `sim_params.mass_yield.cleaning_calibration` (nu 0.85), `sim_params.mass_yield.grinding` (nu 0.9), `sim_params.raw_waste_share` (nu 0.08), `sim_params.waste_removal_by_stage.cleaning_calibration` (nu 1)
- Svar fra UBS:

### Q-021: Hvad koster de materialer, der lægges i et parti pr. ton råvare: pilleringsmasse, bejdse (coating) og emballage? Materialerne bogføres som driftsomkostning, når et parti sælges, og indgår dermed i prisen pr. unit. Et parti, der stoppes ved en spiretest, afskrives i stedet med råvareværdien plus de materialer, det har fået.

- Først stillet: retro efter kørsel `20261219-2121-greenfield_start-s1-2390` (v1)
- Teamets estimat imens: EUR pr. ton råvare: pilleringsmasse 250 (ca. 2 t pr. ton råvare), bejdse 140, emballage 35. Energi, løn og vedligehold tælles ikke med, fordi de allerede bogføres som drift. Et skøn uden kilde.
- Påvirker: `sim_params.materials_eur_per_raw_t.pelleting` (nu 250), `sim_params.materials_eur_per_raw_t.coating` (nu 140), `sim_params.materials_eur_per_raw_t.packing` (nu 35)
- Svar fra UBS:

## Besvaret

### Q-001: Hvad er råvarens værdi pr. ton?

- Først stillet: før kørslerne (Mikkel)
- Teamets estimat imens: 4.000 EUR/t (pladsholder)
- Påvirker: låst regel i SPEC.md#raw-material-value, ikke i scenariet
- Svar fra UBS: 1.000.000 DKK/t (≈ 134.048 EUR/t ved 7,46 DKK/EUR). Kilde: UBS, bekræftet af Mikkel.
- Anvendt: 2026-12-19: ny sektion SPEC.md#raw-material-value med 1.000.000 DKK/t
