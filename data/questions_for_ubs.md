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

### Q-003: Hvad er det reelle masseudbytte ved pillering, og hvilke udbytter gælder for de øvrige steps?

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: Pillering 3,0 (pillemasse pr. frømasse inkl. pilleringsmateriale), steeping og coating 1,0. Rensning/kalibrering og slibning har i stedet et iboende udbytte og et procestab (se Q-023 og Q-024).
- Påvirker: `sim_params.mass_yield.pelleting` (nu 3), `sim_params.mass_yield.steeping` (nu 1), `sim_params.mass_yield.coating` (nu 1), `sim_params.inherent_yield_by_stage.cleaning_calibration` (nu 0.49), `sim_params.inherent_yield_by_stage.grinding` (nu 0.55)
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
- Teamets estimat imens: Masse: rensning/kalibrering beholder højst 49 %, slibning højst 55 % (iboende), og i dag tabes desuden 18 % og 10 % af de gode frø (procestab), så ca. 20 % af den høstede råvare når pillering; steeping og coating 0 %; pillering tredobler massen. Affald i råvaren 8 % (spredning 3), som rensningen fjerner.
- Påvirker: `sim_params.inherent_yield_by_stage.cleaning_calibration` (nu 0.49), `sim_params.inherent_yield_by_stage.grinding` (nu 0.55), `sim_params.legacy_seed_loss_by_stage.cleaning_calibration` (nu 0.18), `sim_params.legacy_seed_loss_by_stage.grinding` (nu 0.1), `sim_params.raw_waste_share` (nu 0.08), `sim_params.waste_removal_by_stage.cleaning_calibration` (nu 1)
- Svar fra UBS:

### Q-021: Hvad koster de materialer, der lægges i et parti: pilleringsmasse pr. ton frø, bejdse (coating) og emballage pr. ton piller? Materialerne bogføres som driftsomkostning, når et parti sælges, og indgår dermed i prisen pr. unit. Et parti, der stoppes ved en spiretest, afskrives i stedet med de materialer, det har fået.

- Først stillet: retro efter kørsel `20261219-2121-greenfield_start-s1-2390` (v1)
- Teamets estimat imens: EUR pr. ton masse ind i trinnet: pilleringsmasse 327 pr. t frø (ca. 2 t materiale pr. t frø), bejdse 61 og emballage 15 pr. t piller, i alt ca. 0,74 EUR pr. unit. Omregnet fra det tidligere skøn (250, 140 og 35 EUR pr. t råvare). Energi, løn og vedligehold tælles ikke med, fordi de allerede bogføres som drift. Et skøn uden kilde.
- Påvirker: `sim_params.materials_eur_per_t.pelleting` (nu 327), `sim_params.materials_eur_per_t.coating` (nu 61), `sim_params.materials_eur_per_t.packing` (nu 15)
- Svar fra UBS:

### Q-022: Hvad dækker 1 mio. kr./t: høstet råvare eller brugbart (poleret) frø, og er det kostpris eller salgsværdi? Og hvad er indkøbsprisen pr. høstet ton pr. genetik (eller et typisk interval)?

- Først stillet: udbyttemodellen, aftalt med Mikkel 2026-12-20
- Teamets estimat imens: 1 mio. kr./t antages at være salgsværdien af et ton brugbart frø: et ton poleret frø giver ca. 750 units, altså ca. 1.333 kr. pr. unit. Var det indkøbsprisen for høstet råvare, ville råvaren alene koste ca. 6.700 kr. pr. unit ved 20 % udbytte. Indkøbsprisen er sat til 3.000 EUR (ca. 22.400 kr.) pr. høstet ton i gennemsnit med 20 % spredning mellem de genetiske linjer: 1.870 til 4.470 EUR. Et skøn uden kilde.
- Påvirker: `sim_params.raw_purchase_eur_per_t` (nu 3000), `sim_params.raw_purchase_sd_share` (nu 0.2), `sim_params.raw_purchase_eur_per_t_by_line.GL-01` (nu 3190), `sim_params.raw_purchase_eur_per_t_by_line.GL-02` (nu 1870), `sim_params.raw_purchase_eur_per_t_by_line.GL-03` (nu 3750), `sim_params.raw_purchase_eur_per_t_by_line.GL-04` (nu 2660), `sim_params.raw_purchase_eur_per_t_by_line.GL-05` (nu 2940), `sim_params.raw_purchase_eur_per_t_by_line.GL-06` (nu 4470), `sim_params.raw_purchase_eur_per_t_by_line.GL-07` (nu 2580), `sim_params.raw_purchase_eur_per_t_by_line.GL-08` (nu 2540); låst regel i SPEC.md#raw-material-value
- Svar fra UBS:

### Q-023: Hvor stor en del af svindet er iboende (multigerm, forkert størrelse, skal, pinde, sten, snavs), og hvor meget er procestab af gode frø? Hvad er det højeste udbytte, råvaren kan give?

- Først stillet: udbyttemodellen, aftalt med Mikkel 2026-12-20
- Teamets estimat imens: Loftet er 27 % af den høstede masse (rensning/kalibrering beholder højst 49 %, slibning højst 55 %). I dag tabes ca. 26 % af de gode frø (18 % i rensning/kalibrering, 10 % i slibning), så ca. 20 % når pillering, som UBS har oplyst mundtligt. Nye linjer uden datablad taber 5 % og 3 %, så ca. 25 % når pillering. Et skøn uden kilde.
- Påvirker: `sim_params.inherent_yield_by_stage.cleaning_calibration` (nu 0.49), `sim_params.inherent_yield_by_stage.grinding` (nu 0.55), `sim_params.legacy_seed_loss_by_stage.cleaning_calibration` (nu 0.18), `sim_params.legacy_seed_loss_by_stage.grinding` (nu 0.1), `sim_params.seed_loss_by_stage.cleaning_calibration` (nu 0.05), `sim_params.seed_loss_by_stage.grinding` (nu 0.03)
- Svar fra UBS:

### Q-024: Hvordan fordeler svindet sig på rensning, kalibrering og slibning? (Uddyber Q-020.)

- Først stillet: udbyttemodellen, aftalt med Mikkel 2026-12-20
- Teamets estimat imens: Rensning og kalibrering (ét trin i modellen) fjerner pinde, sten, snavs, fremmede frø, multigerm og frø i forkert størrelse og beholder højst 49 % af massen; i dag tabes desuden 18 % af de gode frø ved upræcis sortering. Slibningen fjerner skallen og beholder højst 55 %; i dag knuses desuden 10 % af de gode frø. Et skøn uden kilde.
- Påvirker: `sim_params.inherent_yield_by_stage.cleaning_calibration` (nu 0.49), `sim_params.inherent_yield_by_stage.grinding` (nu 0.55), `sim_params.legacy_seed_loss_by_stage.cleaning_calibration` (nu 0.18), `sim_params.legacy_seed_loss_by_stage.grinding` (nu 0.1)
- Svar fra UBS:

### Q-025: Har frasorteret materiale en salgsværdi (fx multigerm, frø i forkert størrelse, skaller eller støv)?

- Først stillet: udbyttemodellen, aftalt med Mikkel 2026-12-20
- Teamets estimat imens: Nej: frasorteret materiale har ingen værdi i modellen.
- Påvirker: ingen tal i modellen
- Svar fra UBS:

### Q-029: Hvilke produkter dækker de 3.300 t råvare ved indtag?

- Først stillet: kontroltal fra UBS (Mikkel, 2026-12-20)
- Teamets estimat imens: Modellen regner alle 3.300 t som råvare til pillet, konventionelt monogerm sukkerroefrø. Hvis de også dækker foderroer, multigerm og cikorie, er monogerm-delen af råvaren mindre.
- Påvirker: `sim_params.raw_supply_t_by_campaign.1` (nu 3300), `sim_params.raw_supply_t_by_campaign.2` (nu 6600), `sim_params.raw_supply_t_by_campaign.3` (nu 6600), `process_steps[cleaning_calibration].legacy.capacity_t_per_campaign` (nu 4250); svaret kan kræve ny kalibrering
- Svar fra UBS:

### Q-030: Hvor mange af de 1.885.000 units sidste år var konventionelt monogerm?

- Først stillet: kontroltal fra UBS (Mikkel, 2026-12-20)
- Teamets estimat imens: Modellen giver ca. 149 units pr. høstet ton, altså ca. 0,5 mio. units af 3.300 t (20 % udbytte til pillering, pillen vejer 40 g pr. 1.000). Dækker de 3.300 t alle produkter, svarer salget til ca. 570 units pr. ton, og så er udbyttet eller pillevægten forkert.
- Påvirker: `sim_params.pellet_tkw_g` (nu 40), `sim_params.inherent_yield_by_stage.cleaning_calibration` (nu 0.49), `sim_params.inherent_yield_by_stage.grinding` (nu 0.55), `sim_params.legacy_seed_loss_by_stage.cleaning_calibration` (nu 0.18), `sim_params.legacy_seed_loss_by_stage.grinding` (nu 0.1); svaret kan kræve ny kalibrering
- Svar fra UBS:

### Q-031: Hvem leverede UBS' nuværende pilleringsudstyr inkl. tørrer (fabrikat, model og år), og hvad kan det: batchstørrelse, cyklustid, kg frø eller units pr. time, og tørrerens kapacitet og varmebehov? (Uddyber Q-006.)

- Først stillet: research af kataloget 21-12-2026 (Claude Code, uden for en kørsel)
- Teamets estimat imens: Der findes ingen offentlige data for industriel pillering af sukkerroefrø. Kataloget har piller pr. batch for SPH's pilleringsmaskiner (grøntsagsfrø), maksimal t/h for coating på hvede (Petkus CM, NoroGard R800) og en cyklustid på 5-10 min for pillering i en Centricoater (Cimbria). Den gamle linje regnes med en nettorate på ca. 0,99 høstede t/h (kalibreret, SPEC.md#calibration).
- Påvirker: `process_steps[pelleting].legacy.capacity_t_per_campaign` (nu 4250); valget af specifikation til nye pilleringslinjer og tørrere
- Svar fra UBS:

### Q-032: Hvem leverede UBS' nuværende udstyr til steeping (eller priming), og hvad kan det: metode (tromle, kar, osmotisk), batchstørrelse, cyklustid inkl. tørring, kg frø pr. time og forbrug af vand og varme? (Uddyber Q-016.)

- Først stillet: research af kataloget 21-12-2026 (Claude Code, uden for en kørsel)
- Teamets estimat imens: Offentlige data findes kun for laboratorie- og pilotudstyr: SPH VLM op til 60 kg frø pr. batch, SPH VDS 12 tromler à 42 l og Hoopman BioPrime 100 l pr. batch. Den gamle linje regnes med en nettorate på ca. 0,99 høstede t/h.
- Påvirker: `process_steps[steeping].legacy.capacity_t_per_campaign` (nu 4250); valget af specifikation til en ny steeping-linje
- Svar fra UBS:

### Q-033: Hvem leverede UBS' nuværende udstyr til slibning af frøet, og hvad kan det: maskintype, kg eller t pr. time og motoreffekt? (Hvor meget masse der slibes af, hører under Q-024.)

- Først stillet: research af kataloget 21-12-2026 (Claude Code, uden for en kørsel)
- Teamets estimat imens: Offentlige data findes for børste- og friktionspolerere (SPH CPM-4020: 20-500 kg/h; MMCTECH SPFT-0100: 6-7 t/h på bønner og majs), men ikke for slibning af sukkerroefrø. Den gamle linje regnes med en nettorate på ca. 0,99 høstede t/h.
- Påvirker: `process_steps[grinding].legacy.capacity_t_per_campaign` (nu 4250); valget af specifikation til nye slibelinjer
- Svar fra UBS:

### Q-034: Hvor mange uplanlagte stop havde hver linje sidste kampagne (rensning, kalibrering, slibning, steeping, pillering inkl. tørrer, coating, pakning, palletering), og hvor mange timer stod den stille i alt? Og hvor lang tid tager omstilling og rengøring mellem to partier?

- Først stillet: Mikkel, 2026-12-21 (nedbrudsmodellen)
- Teamets estimat imens: Ingen offentlige data for frøanlæg. Driftstimer mellem uplanlagte stop pr. maskine: rensning og kalibrering 400, slibning 250, steeping 500, pillering inkl. tørring 250, coating 300, pakning 150, palletering 1.000. Reparationstid i snit 4 timer (1-12). Resten af maskinens tilgængelighed (omstilling og rengøring mellem partier) bremser linjen som en fast faktor (SPEC.md#random-events). Gerne tal fra vedligeholdssystemet eller logbogen, og de største årsager.
- Påvirker: `sim_params.default_mtbf_h_by_stage.cleaning_calibration` (nu 400), `sim_params.default_mtbf_h_by_stage.grinding` (nu 250), `sim_params.default_mtbf_h_by_stage.steeping` (nu 500), `sim_params.default_mtbf_h_by_stage.pelleting` (nu 250), `sim_params.default_mtbf_h_by_stage.coating` (nu 300), `sim_params.default_mtbf_h_by_stage.packing` (nu 150), `sim_params.default_mtbf_h_by_stage.palletizing` (nu 1000), `sim_params.default_mttr_h` (nu 4)
- Svar fra UBS:

### Q-035: Hvor meget råvare kan modtagelsen rumme i dag (råvarelager og gård), i tons eller antal partier, og hvad koster det at opbevare den der?

- Først stillet: Mikkel, 2026-12-21
- Teamets estimat imens: Modtagelsen har ingen grænse, og råvare koster intet at opbevare der. Et ekstra råvarelager giver derfor kun lageromkostning i modellen (SPEC.md#raw-material-arrivals). Med en grænse ville et råvarelager kunne udjævne indtaget.
- Påvirker: ingen tal i modellen endnu (en grænse for modtagelsen)
- Svar fra UBS:

### Q-036: Hvilken rumvægt (t/m3) har renset roefrø og færdige piller i UBS' siloer og bins?

- Først stillet: kørsel `20261221-1402-greenfield_start-s1-ca78`, runde 10
- Teamets estimat imens: Renset frø ca. 0,3 t/m3, piller ca. 0,65 t/m3 (eget skøn, ikke kildebelagt); det dimensionerer kun bin-volumen.
- Påvirker: ingen tal i modellen
- Svar fra UBS:

### Q-037: Ejer UBS allerede røntgen- eller multispektralinstrumenter til frø, og hvor mange spireskabe og m² laboratorium bruger I i dag?

- Først stillet: kørsel `20261221-1402-greenfield_start-s1-ca78`, runde 13
- Teamets estimat imens: Ingen eksisterende instrumenter; nyt lab på 40-60 m² med røntgen (40.000 EUR), multispektral (75.000 EUR) og ca. 6 spireskabe, i alt 450.000 EUR (priskatalog, lav sikkerhed).
- Påvirker: ingen tal i modellen
- Svar fra UBS:

### Q-038: Tillader UBS' IT-politik cloudbaseret tilstandsovervågning (fx Schaeffler OPTIME IoT-hub), eller skal maskindata blive on-premise (OPC UA til MES)?

- Først stillet: kørsel `20261221-1402-greenfield_start-s1-ca78`, runde 17
- Teamets estimat imens: Edge-analyse med OPC UA til MES er acceptabelt; sky antages ikke. Grundlag: holdets faglige skøn, ikke kildebelagt.
- Påvirker: ingen tal i modellen
- Svar fra UBS:

### Q-039: Hvilke parametre betragter UBS som nøgleparametre for inline-kvalitet ved rensning og slibning: størrelse, renhed, fugt eller farve?

- Først stillet: kørsel `20261221-1402-greenfield_start-s1-ca78`, runde 17
- Teamets estimat imens: Størrelse og renhed ved rensning, fugt ved slibning; den nuværende NIR-sensor dækker kun fugt. Grundlag: holdets skøn, ikke kildebelagt.
- Påvirker: `sim_params.industry45_effects.inline_quality_loss_cut` (nu 0.1)
- Svar fra UBS:

## Besvaret

### Q-001: Hvad er råvarens værdi pr. ton?

- Først stillet: før kørslerne (Mikkel)
- Teamets estimat imens: 4.000 EUR/t (pladsholder)
- Påvirker: låst regel i SPEC.md#raw-material-value, ikke i scenariet
- Svar fra UBS: 1.000.000 DKK/t (≈ 134.048 EUR/t ved 7,46 DKK/EUR). Kilde: UBS, bekræftet af Mikkel.
- Anvendt: 2026-12-19: ny sektion SPEC.md#raw-material-value med 1.000.000 DKK/t

### Q-002: Tæller 3.300 t-baselinen råvare, der færdigpilleres i kampagnevinduet? Hvad måles præcis?

- Først stillet: kørsel `20261219-1155-greenfield_start-s1-e071`, runde 1
- Teamets estimat imens: Ja: teamet og simulatoren regner de 3.300 t som råvare, der er færdigpilleret i kampagnevinduet (SPEC.md#campaign). Den gamle linje er kalibreret til 4.250 t pr. kampagne ud fra det.
- Påvirker: `process_steps[cleaning_calibration].legacy.capacity_t_per_campaign` (nu 4250); samme YAML-anker for slibning, steeping og pillering; svaret kan kræve ny kalibrering
- Svar fra UBS: Råvare ved indtag, inkl. pinde, sten, fremmede frø og multigerm. Kilde: UBS (Mikkel, 2026-12-20).
- Anvendt: 2026-12-20: kampagnemålet tæller høstede rå-t (`intake_raw_t`) for de partier, der færdigpilleres i vinduet (SPEC.md#campaign). Den gamle linjes kapacitet (4.250 t) gælder høstede rå-t og er uændret; kalibreringen holder.

### Q-026: Kører de fire spiretest parallelt, og står partiet stille imens?

- Først stillet: Mikkel, 2026-12-20
- Teamets estimat imens: Ja: testene kører parallelt, så 14-dagestestene giver 14 dages hold.
- Påvirker: `germination_holds[cleaning_calibration].hold_days` (nu 14) og de øvrige hold
- Svar fra UBS: Ja, testene kører parallelt, og partiet står stille imens. Kilde: UBS (Mikkel, 2026-12-20).
- Anvendt: 2026-12-20: `hold_days` har nu kilden SPEC.md#answers-from-ubs i stedet for et estimat. Hvilke overgange der testes, er stadig et estimat (LAB).

### Q-027: Afhænger råvarens indkøbspris af genetikken?

- Først stillet: Mikkel, 2026-12-20
- Teamets estimat imens: Én pris for al råvare.
- Påvirker: `sim_params.raw_purchase_eur_per_t_by_line` (en pris pr. genetisk linje)
- Svar fra UBS: Ja, prisen afhænger af genetikken. Kilde: UBS (Mikkel, 2026-12-20).
- Anvendt: 2026-12-20: hver genetisk linje har sin egen indkøbspris pr. høstet ton, trukket omkring 3.000 EUR (SPEC.md#raw-material-purchases). Selve priserne er estimater (Q-022).

### Q-028: Hvor mange units solgte UBS sidste år?

- Først stillet: Mikkel, 2026-12-20
- Teamets estimat imens: Ikke spurgt før: modellen giver ca. 0,5 mio. units af 3.300 t råvare.
- Påvirker: ingen tal i modellen (kontroltal for SPEC.md#calibration)
- Svar fra UBS: 1.885.000 units, fordelt på foderroer, multigerm, cikorie og konventionelt monogerm. Kilde: UBS (Mikkel, 2026-12-20).
- Anvendt: 2026-12-20: noteret som kontroltal i SPEC.md#calibration. Ingen tal er ændret: modellen kalibreres ikke om, før Q-029 og Q-030 er besvaret.
