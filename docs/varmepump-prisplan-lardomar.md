# Värmepumpens prisplan: lärdomar

Senast uppdaterad 2026-12-20.

Det här dokumentet samlar det vi har lärt oss om huset, värmepumpen och planeraren sedan prisplanen infördes 2026-11-20. Det är skrivet för att kunna läsas utan att ha följt arbetet.

- Hur planeraren är byggd och varför varje regel finns: `docs/superpowers/specs/2026-11-20-heat-pump-price-plan-design.md`.
- Den oberoende granskningen av modellen, med alla siffror och metoder: `docs/varmepump-prisplan-granskning-2026-11-26.md`.
- Koden: `python_scripts/heating_plan.py`, `packages/heating.yaml` och testerna i `tests/`.

## 1. Målet

Rickard, 2026-11-26:

> Vårt primära mål är inte att huset ska förbruka mindre energi utan att flytta effekt från dyra timmar till billiga timmar utan att tappa i komfort (alltför mycket).

Följden är att energi som aldrig köps tillbaka inte är en vinst att räkna hem. Den är komfort som går förlorad. Planen ska bedömas på hur mycket pris den flyttar per förlorad grad.

## 2. Vad som går att styra

| Del | Vad den gör |
|---|---|
| `switch.varmepumpen_a` (Shelly 1 på pumpens externingång) | På = värme och varmvatten spärrade. Pumpen är inställd så att elpatronen spärras samtidigt. |
| `switch.varmepumpen_b` | På = elpatronen spärrad. Styrs av två äldre automationer (pris över p75 eller hög last). Planeraren rör den inte. |
| Värmepumpen | IVT AirX 407 med AirModule E9, reglercentral HMC300 på EMS-buss. |

- **Pumpen går bara att stoppa, inte gasa.** De externa ingångarna I1–I4 kan enbart spärra (kompressor, värme, varmvatten, kyla, tillskott). Menyn har ingen Smart Grid-funktion.
- **Pumpen har ingen rumsgivare.** Den styr på utegivaren och värmekurvan och ser inte inomhustemperaturen. Den bromsar därför inte när solen värmer huset.
- **Vägar till riktig gas och broms**, ingen av dem gjord:
  1. EMS-ESP, ett ESP32-kort på EMS-bussen (BBQKees). Tillverkaren anger att anläggningar med HMC300 är kompatibla, men AirX 407 med AirModule står inte uttryckligen i någon lista. Rapporter om samma plattform säger att Tx mode ska stå på EMS+.
  2. Emulera utegivaren, till exempel med Ohmigo.

## 3. Hur huset och pumpen beter sig

Siffrorna kommer från timstatistiken i Home Assistant (sedan 2025-10-30), femminutersstatistik och brytarhistorik. Där inget annat sägs kommer de från granskningen 2026-11-26.

### Kompressorn

- Kompressorn ligger ensam på fas 3 (`sensor.shelly_3em_c45bbe55c55e_power_2`). Fas 1 och 2 bär cirka 45 W styrning plus elpatronen.
- Blockerad drar pumpen cirka 60 W. I drift drar kompressorn 0,7–2,1 kW beroende på utetemperatur.
- Vid −10 till −5 °C går den på 1,79 kW i median mot 2,17 kW som mest. Den har alltså bara 0,3–0,4 kW i reserv när det är kallt.
- Den följer ungefär de senaste sex timmarnas utetemperatur, inte den aktuella.

### Efter ett block

- **Ingen rusning.** Kompressorn tar inte igen underskottet med full effekt. Den går på ungefär normal nivå.
- **Starten dröjer ofta.** För de sju släppen 21–25/11 tog det 43, 1, 28, 27, 1, 34 och 1 minut innan effekten gick över 400 W.
- **Två lägen.** Antingen startar den inom fem minuter och når 2,4–2,8 kW första timmen, vilket är effektnivån för varmvatten (stämmer i tre fall av tre, inte bevisat). Eller så startar den efter cirka 25 minuter och klättrar stegvis i ungefär två timmar.
- **Varje block kostar 0,4–0,8 timmar extra stillestånd** utöver själva blocket.

### Vart den uteblivna energin tar vägen

- **Ungefär hälften köps aldrig tillbaka** (spann 40–75 % tillbaka inom tre dygn). Per blockerad timme kommer cirka +0,24 kWh tillbaka inom 12 h, +0,47 inom 24 h och +0,75 inom 72 h, mot 1,0–1,2 kWh utebliven.
- **Resten syns som ett svalare hus:** cirka 0,15–0,2 °C lägre dygnsmedel per blockerad timme och dygn, när det pågår dag efter dag. Lika i tvättstuga, kök, vardagsrum och kontor.
- Säkerheten är måttlig för att andelen ligger klart under ett, och låg för det exakta värdet. Återbetalning efter mer än 72 h, eller att braskaminen eldas mer när huset är svalt, går inte att utesluta.

### När huset blir som kallast

- **Svackan kommer efter blocket, inte under det.** Efter de långa blocken 22–24/11 nådde tvättstugan sitt minimum cirka 03:40, köket cirka 05:40 och vardagsrummet 06:30–07:25.
- **Ett dygns block slår hårdast nästa dygn**, tre till fyra gånger mer än samma dygn.
- Ett förmiddagsblock lägger svackan på eftermiddagen och kvällen. Ett eftermiddagsblock lägger den på natten.
- Huset tål långa block. Den 19/11 vid −2,1 °C blockerades cirka 11 timmar i sträck och rummen sjönk ungefär en grad.

### Förmiddag mot eftermiddag

- **Ingen påvisad termisk fördel för förmiddagsblock.** Rummen tappar lika mycket per blockerad timme (tvättstugan −3,4 mot −3,8 °C·h inom 24 h, och intervallen överlappar).
- En blockerad morgontimme förskjuter cirka 25 % mer energi än en eftermiddagstimme, eftersom pumpen går hårdare då.
- Om två block slår ett lika långt eftermiddagsblock i rumstemperatur går inte att avgöra ur befintlig data.

### Elpatronen

- Den syns som steg på 4,5, 8,8 och 13,2 A på `sensor.shelly_3em_c45bbe55c55e_current_1`. Första steget syns lika stort på `current_0`, vars grundnivå är cirka 0,4 A. IVT-integrationen visar inte själv när tillsatsvärmen går.
- Förra vintern gick den nästan bara under −10 °C, mest kl. 03–08: 78 % av timmarna vid −20 till −15 °C, 42 % vid −15 till −10 °C, 5,5 % vid −10 till −5 °C och i stort sett aldrig över −5 °C.
- Den har inte gått alls 14–25/11, inte heller efter de långa blocken.
- Rickard har aldrig sett den slå på på grund av ett block, bara när kompressorn inte räcker i kyla. Granskarens misstanke om ett samband vid −9 till −5 °C går inte att skilja från kylan själv och är struken.
- **Första gången den här vintern** var under köldperioden 11–14/12, två gånger och båda på första steget (cirka 4,5–5 A på fas 1 och 2):

  | När | Ute (`template_home_temp`) | Kompressorn | Energi | Senaste block |
  |---|---|---|---|---|
  | 13/12 04:26–06:24 | −11,3 till −12,1 °C | 8–9 A, full drift | cirka 4 kWh | 12/12 16:30–18:30 |
  | 14/12 02:54–03:40 | −9,1 till −9,9 °C | 8–9 A, full drift | cirka 1,5 kWh | 13/12 16:15–20:45 |

  Båda gångerna gick den på billig nattel, 8–10 timmar efter att blocket släppt. Natten mot 14/12 startade den vid en varmare temperatur än natten innan, men efter det längsta blocket (4,5 h). Rickard, 2026-12-14: "Jag tror inte blocket har något med saken att göra, bara att det varit kallt och VP:en tyckte att det inte räckte." Mönstret stämmer med förra vintern: kring −10 °C och kallare, mitt i natten.

### Sol och varmvatten

- **Sol:** den 21 och 22/11 nådde tvättstugan 24 °C mitt på dagen medan pumpen fortfarande drog 0,8–2,1 kW.
- **Varmvatten:** cirka 0,7 kWh per dygn, 4 % av kompressorns energi. Tre vuxna, och det har aldrig tagit slut.

### Köldperioden 11–14/12

Den första köldperioden med regeln om dygnet efter (se avsnitt 4). Uppmätt är snittet av de sex kallaste timmarna på `sensor.template_home_temp`.

| Dygn | Prognos `t` | Uppmätt | `n` | `c` | Gräns `b` | Block |
|---|---|---|---|---|---|---|
| 11/12 | −4,8 | −8,6 | −7,1 | 0,50 | 2,00 h | 16:45–18:45 |
| 12/12 | −6,6 | −10,3 | −6,6 | 1,00 | 4,50 h | 16:30–18:30 |
| 13/12 | −6,7 | −11,4 | −6,2 | 1,00 | 4,50 h | 16:15–20:45 |
| 14/12 | −9,0 | −9,0 (till kl. 21) | −0,7 | 1,00 | 4,00 h | 15:15–19:15 |

- **Rummen höll sig stabila** genom hela perioden: tvättstugan 23,5–24,7 °C, köket 22,4–24,1 °C och sovrummet 21,8–22,9 °C. Bara sovrummet dök efter kvällsblocken, ner till 21,8 °C.
- **Huset gick varmt in i kylan.** Den 10/12 blev det inget block alls (bästa blocket nådde inte minsta prisskillnad), och rummen steg hela dygnet medan det föll från +5 till −6 °C ute: tvättstugan 22,2 → 23,5 °C, köket 22,3 → 23,1 °C.
- **Regeln om dygnet efter verkade direkt.** För 11/12 sänkte `n=-7.1` gränsen från 3 h till 2 h (båda efter komfortvaktens halvering). Komfortvakten gav samtidigt `c=0.50`, eftersom rummen fortfarande bar svackan från 9/12. Alla planer 11–15/12 hade ett tal i `n`, så prognosen räckte fram varje dag.
- **Blocken hamnade på kvällstoppen.** Den 14/12 låg blocket 15:15–19:15, när spot låg på 3,6–4,0 kr.
- **Prognosen var 3–5 °C för varm** på de kallaste timmarna 11–13/12, mer än de cirka 1,4 °C som uppmättes tidigare. Den 14/12 stämde den. Felet kostade lite, eftersom gränsen planar ut vid 4 h under −7,5 °C: med uppmätt temperatur hade 12/12 och 13/12 fått 4,0 h i stället för 4,5 h.
- **Omslaget till mildare 15/12:** `t=-0.7` och `n=3.9`, alltså varmare dygnet efter. Gränsen räknas då på `t` och blir 8,5 h, och priset begränsar blocket till 06:15–10:00. Se nästa avsnitt för hur det gick.

### Omslaget och mildveckan 15–20/12

Den första veckan med stegregeln från 2026-12-15 (issue #9). Planen för 16/12 räknades om 15/12 kl. 18:04 efter driftsättningen. Utetemperaturen låg på 2–8 °C. Blockpriset är spot jämfört med dygnets snitt.

| Dygn | Block | Timmar | `b` | Blockpris / dygnssnitt |
|---|---|---|---|---|
| 15/12 (gamla värderingen) | 06:15–10:00 | 3,75 | 8,50 | 1,79 / 1,49 |
| 16/12 | 08:15–10:45, 15:30–19:45 | 6,75 | 10,00 | 1,55 / 1,34 |
| 17/12 | 08:15–10:15, 13:45–21:15 | 9,50 | 9,50 | 2,23 / 1,84 |
| 18/12 | 07:15–11:00, 15:00–17:30 | 6,25 | 10,00 | 1,56 / 1,37 |
| 19/12 | 15:30–23:30 | 8,00 | 10,00 | 1,33 / 1,01 |
| 20/12 | 15:15–19:45 | 4,50 | 9,75 | – |
| 21/12 | 10:15–19:15 | 9,00 | 9,75 | – |

| Dygn | Ute, medel | Tvättstugan, min / medel | Köket, min / medel | Sovrummet, min |
|---|---|---|---|---|
| 15/12 | 2,3 | 23,7 / 24,0 | 22,9 / 23,2 | 21,9 |
| 16/12 | 7,1 | 23,6 / 24,1 | 23,5 / 23,7 | 22,1 |
| 17/12 | 4,2 | 22,9 / 23,3 | 22,6 / 23,0 | 21,2 |
| 18/12 | 4,0 | 22,9 / 23,1 | 22,4 / 22,6 | 21,8 |
| 19/12 | 5,4 | 23,0 / 23,5 | 22,6 / 23,0 | 21,5 |
| 20/12 (till kl. 13) | 3,8 | 22,7 / 22,8 | 22,1 / 22,3 | 21,7 |

- **Blocken tog de dyraste kvartarna.** Varje dag låg blockets snittpris inom 0,02 kr från de lika många dyraste kvartarna under dygnet. Blocken följde planen exakt (`switch.varmepumpen_a`).
- **Stegregeln valde två block bara när det betalade sig.** Tvåblocksplanerna 16/12 och 18/12 landade på +0,20 mot dygnets snitt, precis på minsta prisskillnad. Bara 17/12 begränsades av gränsen. De övriga dagarna var det priset som satte gränsen.
- **Omslaget gick bra.** Rummen steg 16/12, eftersom plattan släppte ut lagret från köldperioden, precis som fällan om väderomslag beskriver (avsnitt 9).
- **Därefter sjönk huset ungefär 1,3 °C på fyra dygn**, i både tvättstugan och köket. Den lägsta nivån kom natten mot 20/12, dygnet efter 8 h-blocket 19/12. Det stämmer med att svackan kommer dygnet efter. Hur mycket av nedgången som beror på blocken och hur mycket som är plattan som sjunker mot mildvädrets nivå går inte att skilja åt. Komfortvakten gav `c=1.00` hela veckan (tvättstugans kvantil 10 var 22,72 den 20/12).
- **Sovrummet dök till 21,2 °C** kl. 21 den 17/12, i slutet av 7,5 h-blocket.
- **Elpatronen gick inte alls.**
- **Okända nattpriser kostade 19/12.** Blocket gick till 23:30, och kl. 21–23 kostade cirka 1,22–1,31 kr. Natten efter (20/12 kl. 00–06) blev dyrare, 1,35–1,43 kr, men räknades vid planeringen som dygnets snitt, 1,01. De sista timmarna flyttade alltså troligen värme till ett högre pris. Det är den kända svagheten med priser efter midnatt (se Priserna), inget fel i koden.
- **24-timmarsfönstret överskred dygnsgränsen.** Från 17/12 13:45 blockerades 11,25 h inom 24 timmar, och från 19/12 15:30 blev det 12,25 h (se Öppna frågor).

### Rummen och givarna

Undervåningen har ingjuten golvvärme i betongplattan. Ingen givare är helt ostörd.

| Rum | Givare | Värmekälla | Stör och egenheter |
|---|---|---|---|
| Tvättstugan | `sensor.felix_rum_temperature` (felnamngiven) | Golvvärme | Ett av husets varmaste rum. Tvättmaskin, brödrost och kaffebryggare. Den 2/12 föll givaren jämnt 2,7 °C mellan 20:09 och 21:14 när en kall konservburk ställts intill den. Rummet blev inte kallt, men tvättstugans kvantil 10 sjönk till 21,24 °C och komfortvakten sänkte gränsen för 4/12 till 2 h. En enda givare räcker alltså inte för vakten. |
| Köket | `sensor.xiaomi_lys3_temperatur` | Golvvärme | Bra värdemätare och ingår i komfortvakten. Matlagning lyfter det 0,5 °C eller mer. |
| Vardagsrummet | `sensor.vardagsrummet_temperature` | Golvvärme | Kaminen står här och kan ta rummet till närmare 30 °C. |
| Felix rum | `sensor.xiaomi_lys2_temperatur` | Golvvärme, misstänkt dålig cirkulation i rören | Alltid cirka 1,5 °C kallare än tvättstugan, och sjönk mest efter blocken 22–25/11. Ingen referens, eftersom övriga rum då blir för varma. |
| Övervåningen | `sensor.xiaomi_lys1_temperatur` | Ingen egen; värme via öppen trappa och skorstenen | Reagerar mest på kaminen. |
| Sovrummet, övervåningen | `sensor.215_temperature` | Element | Svarar inom en timme när pumpen börjar värma efter ett block. Påverkas troligen av kaminen. Den 9/12 föll det från 22,75 °C kl. 05 till 20,4 °C kl. 18 under ett 8 h-block (08–16) vid cirka −6 till 0 °C ute, och tre timmar efter blocket hade det knappt vänt. Det kändes kallt i huset. |
| Kontoret | `sensor.kontoret_temperature` | Element | Datorn och den som sitter där lyfter rummet, till exempel +1,4 °C på 45 minuter den 3/12. |
| Badrummet | `sensor.xiaomi_lys4_temperatur` | Egen elektrisk golvvärme, frikopplad från pumpen | Reagerar inte på block. Ingen referens. Termostaten syns på `sensor.chargenode_sma_current_l1` som steg på cirka 7,5 A (1,7 kW): på 1–1,5 min, av cirka 8 min, i snitt 0,2–0,25 kW. Natten 2–3/12 gick den 00:55–06:42 (cirka 1,5 kWh) och höll rummet på 23,5–23,7 °C. |

- **Kaminen** den 3/12 kväll: vardagsrummet +0,8 °C, övervåningen +0,9 °C, köket +0,3 °C, Felix rum ±0. Sovrummet steg +1,4 °C, men pumpen började värma samtidigt efter blocket, så elementen förklarar troligen det mesta.
- **Elementrummen är snabba, golvvärmerummen tröga.** Sovrummet och kontoret visar när pumpen faktiskt värmer, inom en timme efter att blocket släpper. Golvvärmerummen visar effekten först dygnet efter.
- **Bästa referenser för komfortvakten** är köket och tvättstugan: golvvärme, ingen kaminpåverkan och ingen känd svaghet. Båda har vardagsstörningar. Ett medelvärde över flera rum behöver hoppa över kaminrummen de kvällar det eldas, eller använda median.

### Priserna

- Den typiska kurvan har en topp på morgonen, en på sen eftermiddag eller kväll och sedan en billig natt. Mönstret går igen även när nivån är extrem.
- Prisnivån varierar lika mycket från dag till dag som inom dygnet. Snittet för de två följande dygnen ligger på 0,48–2,16 gånger den planerade dagens snitt (10:e till 90:e percentilen).
- Eftersom återbetalningen tar ett till tre dygn förlorar planen pengar ungefär en dag av fem i granskarens modell. Det går inte att lösa med morgondagens priser.

## 4. Hur modellen har ändrats

### Värderingen av ett block

| Datum | Blocket jämförs med | Varför det ersattes |
|---|---|---|
| 2026-11-20 | Dygnets snittpris | Tog ingen hänsyn till vad det kostar efteråt. Första planen blockerade 16–17 vid 1,30 kr och tog igen värmen 17–18 vid 1,28 kr. |
| 2026-11-20 | Priset i pausen efter blocket (1–1,5 h) | Byggde på antagandet att pumpen tar igen allt med full effekt direkt. Gav för 22/11 block 01–04 och 20:45–23:45 och lät pumpen gå genom hela kvällsplatån. |
| 2026-11-21 | Snittet för de kommande 12 timmarna | Efter ett morgonblock är de kommande 12 timmarna den dyra dagen, och den billiga natten hamnar utanför. Planen för 27/11 blev 12:15–18:30 och släppte igenom dygnets dyraste timme, 08–09 (616 öre med allt). |
| 2026-11-26 | Snittet för de kommande 24 timmarna | Räknade planens senare block som tid att köpa tillbaka värmen. Den 16/12 blev planen 15:30–19:30 fast morgontoppen var dyrare (0,191 mot 0,20 i marginal): kvällsblocket fick morgonblocket att missa minsta prisskillnad. |
| 2026-12-15 | Snittet för de kommande 24 timmarna, utan planens senare block | Gäller nu (issue #9). Ett tidigare block får ett tillägg på sina kvartar × summan av (pris − dygnets snitt) över de senare blockens kvartar / 96. |

Kvartar efter midnatt, där priserna är okända, räknas med dygnets snitt. Granskaren provade ett annat antagande och det blev något sämre.

### Reglerna

| Datum | Ändring | Varför |
|---|---|---|
| 2026-11-20 | Max block per temperatur, budget = 2 × max block, paus max(1 h, halva blocket) | Första versionen. |
| 2026-11-21 | En gräns per dygn (ankarna), ett block får använda allt, paus som hjälpare på 2 h | De gamla reglerna tvingade in en timmes paus mitt i pristoppen, och en så kort paus ger nästan ingen värme. |
| 2026-11-26 | Minsta prisskillnad som hjälpare, 0,20 kr/kWh (var fast 0,10) | Ett block ska flytta tillräckligt mycket pris för att vara värt graderna. |
| 2026-11-26 | Minsta block 2 h (var 1 h) | 24-timmarsfönstret ger annars ensamma entimmesblock. |
| 2026-12-09 | Gränsen räknas på det kallaste av det planerade dygnet och dygnet efter (dygnet efter bara när prognosen har minst 18 timmar av det) | Ett blocks svacka kommer mest dygnet efter. Den 7/12 gav ett milt dygn 9,25 h block inför kylan 8/12 (issue #5). |
| 2026-12-15 | Ett block till väljs bara om steget ger minst minsta prisskillnad i snitt över de nya kvarteren, jämfört med planen som är vald hittills | Rickard: "Finns ingen anledning att införa ett block till, som orsakar en stopp/start till av kompressorn, för att spara mindre än 20 öre". Ett block som ändå saknar minsta prisskillnad på egen hand loggas som varning (`heating_plan: block … clears … over its reference, below …`, issue #9). |

## 5. Nuvarande inställning

Läget 2026-12-15. Hjälparna ändras i kortet "Värmeplan, inställningar".

| Inställning | Värde |
|---|---|
| Värdering | Blockets pris minus snittet för de kommande 24 timmarna utan planens senare block, minus minsta prisskillnad. Ett block till väljs bara om de nya kvarteren i snitt ger minsta prisskillnad |
| Minsta prisskillnad (`input_number.heating_min_excess`) | 0,20 kr/kWh spot |
| Max blockering per dygn (`input_number.heating_block_cold`, `_chilly`, `_mild`, `_warm`) | 4 / 8 / 10 / 12 h vid −7,5 / −2,5 / +2,5 / +7,5 °C, interpolerat på snittet av prognosens sex kallaste timmar för det kallaste av det planerade dygnet och dygnet efter |
| Minsta paus mellan block (`input_number.heating_min_pause`) | 2 h, gäller även över midnatt |
| Minsta block | 2 h (konstant i koden) |
| Komfortvakt, tvättstugan | Kvantil 10 över ett dygn: full gräns vid 22,0 °C, minus 10 % per 0,1 °C under |
| Komfortvakt, köket | Kvantil 10 över ett dygn under 21,0 °C ger gräns 0 |

Planeraren körs när morgondagens priser finns, i praktiken cirka 13:12, och skriver planen till `input_text.heating_plan_a` eller `_b`. `binary_sensor.varmepump_blockerad_enligt_plan` följer planen för dagens datum.

Planen skrivs som `2026-12-14 15:15-19:15|t=-9.0;n=-0.7;l=23.60;k=22.46;c=1.00;b=4.00;p=2.00;e=0.20`. Inga tider före `|` betyder att inget block planerades.

| Fält | Innehåll |
|---|---|
| `t` | Prognosens sex kallaste timmar för det planerade dygnet, °C |
| `n` | Samma sak för dygnet efter, eller `na` när prognosen har färre än 18 timmar av det |
| `l`, `k` | Kvantil 10 för tvättstugan och köket |
| `c` | Komfortvaktens faktor (1,00 = full gräns) |
| `b` | Dygnets gräns i timmar |
| `p` | Minsta paus mellan block i timmar, inte planerade timmar |
| `e` | Minsta prisskillnad, kr/kWh |

## 6. Beslut och fasta ramar

- **Inga korta block, och minst 2 h paus mellan block.** Rickard, 2026-11-26: båda är säkra förbättringar och ska inte ändras tillbaka. Mätningen stöder dem.
- **Felix rum är ingen komfortreferens.** Köket är det.
- **Elpatronen är ingen fråga för planeraren.** Inga blockgränser för dess skull.
- **Ingen broms än.** Frågan tas upp till våren om det blir för varmt. En broms ska bygga på ett medelvärde över flera rum, aldrig ett enskilt rum, så att matlagning, tvättmaskin eller braskamin inte utlöser den.
- **Ingen regel som tvingar fram två block eller gynnar förmiddagar.** Planeraren delar upp när priserna säger det.
- **Ett block till måste betala minsta prisskillnad** (2026-12-15). Rickard: "Finns ingen anledning att införa ett block till, som orsakar en stopp/start till av kompressorn, för att spara mindre än 20 öre".
- **Den energi som inte köps tillbaka räknas inte som vinst i värderingen.** Det är ett temperaturbeslut och hör hemma i dygnsgränsen.
- **Inga notiser** i funktionen.
- **Ingen snabb givare i komfortvakten** (2026-12-09). Planen räknas en gång per dygn kl. 13:12. Ett elementrum som sovrummet visar om ett block pågår just nu, inte hur laddad plattan är, och läses av i sin svacka när kl. 13:12 ligger mitt i ett block. Bara prognosen ligger före vädret, så fördröjningen löses med prognosen (issue #5). Sovrummet kan användas i analysen, till exempel för att sätta ankarna för kalla dagar.
- **Ingen nödbroms som avbryter ett block när ett rum blir kallt** (2026-12-09). Rickard: "Risken med en nödbroms är ju då att den nästan alltid kommer slå till när det är som dyrast, och det är precis det vi vill undvika." Ett block som behöver bromsas var för långt från början, och det ska planen förhindra.

## 7. Misstag och vad de lärde oss

1. **Antaganden om pumpens dynamik utan mätning.** Påståendet att pumpen tar igen allt med full effekt direkt styrde värderingen i ett dygn och var fel. Kontrollera sådana påståenden mot timstatistiken innan en modell byggs på dem.
2. **Råa jämförelser före och efter.** Både "huset är en grad varmare med nya planen" och motsatsen byggde på dagar med olika utetemperatur och sol. Ingen av dem höll.
3. **Fel framgångsmått.** Kvoten mellan betalt pris och dygnets snitt blir cirka 0,90 bara av att blockerade timmar tas bort. Den säger inget om vad som köps tillbaka senare.
4. **Mätfel av block som följde på varandra.** Siffran 30–90 minuters startfördröjning kom från korta block som låg tätt, där nästa block hann börja före kompressorn.
5. **Korta block drunknar i brus.** Ett tretimmarsblock missar 2–4 kWh, och lika mycket svänger förbrukningen ändå. Den gamla automationen blockerade nästan varje dag, så det finns få rena jämförelsedagar.
6. **En inställning utan verkan.** Hjälparen för minsta prisskillnad ändrade ingenting vid veckans prisnivå, eftersom dygnsgränsen var det som begränsade. Räkna om verkliga dagar innan en ny ratt införs.
7. **Tyst omplanering.** Planeraren avbryter om ett fält redan har morgondagens datum. För att planera om måste fältet tömmas först.
8. **En död givare stoppar planen.** När köksgivarens batteri tog slut 2026-11-21 skrevs ingen plan. Batterinivån hade inte varnat, så larmet går nu även när en temperaturgivare blir otillgänglig. Samma sak hände framsidans utegivare 2026-12-07: den slutade svara medan den visade 52–59 %. Efter batteribyte och omparning visar Home Assistant det gamla värdet tills givaren själv rapporterar nästa gång, i det fallet knappt två timmar senare.
9. **En oberoende granskare gav mest.** Den fick fakta, mätningar och tre påståenden att försöka motbevisa, och hittade det viktigaste utanför de påståendena.
10. **Mildväder lästes som stöd utan kontroll av störningar.** Den 2/12 tolkades de två första milda blocken (30/11 och 1/12) som att ett block kostar ungefär hälften så många grader per timme i mildväder. Båda låg mitt i ett väderomslag och strax efter en kväll med kamin, så de bevisar ingenting åt något håll. Kontrollera alltid utetemperaturens förlopp, kaminen och aktivitet i huset innan rumsdata får tala för eller emot en hypotes.
11. **Spiken för issue #5 svarade på fel fråga.** Den 7/12 testades om ett väderomslag ändrar vad en blockerad timme kostar. Det Rickard ville veta var hur rumstemperaturen rör sig kring ett omslag, och hur blocken ska ändras för att möta det. Stäm av frågan med Rickard innan en analys byggs, inte bara metoden.
12. **Snabbanalyser utan att läsa dokumentet först.** Under köldperioden 11–14/12 lästes `p` i planen som planerade timmar (det är minsta paus), och utetemperaturen togs från `framsidan` ensam i stället för `template_home_temp`. Elpatronens start blev då 1–2 °C för varm. Läs fältlistan i avsnitt 5 och entitetstabellen i avsnitt 9 innan siffror rapporteras.

## 8. Öppna frågor

- **Dygnsgränsen nollställs vid midnatt.** Planerna har blockerat 11,25 h inom samma 24 timmar med gränser på 6,5 och 8 h. Huset summerar över dygn, inte kalenderdagar. Samma sak hände i mildveckan: 11,25 h från 17/12 13:45 och 12,25 h från 19/12 15:30, med gränser på 9,5–10 h.
- **Komfortvakten reagerar ett till två dygn för sent,** eftersom svackan kommer dygnet efter och kvantilen läses kl. 13. En enkel modell antyder att gränsen kan svänga mellan 3 och 7 h per dygn när kvantilen ligger mellan 21 och 22 °C. Observerat 7–10/12 vid ett omslag till kallare (issue #5): efter ett milt dygn (upp till +6,7 °C) föll det till −5,5 °C på kvällen 8/12 och −6,6 °C natten mot 9/12. Planerna gav block 7/12 09:15–18:30, 8/12 13:15–21:15 och 9/12 08:00–16:00, och vakten gav full gräns (`c=1.00`) båda gångerna, eftersom plattan fortfarande bar de milda dygnen. Planen för 10/12 skrevs mitt i blocket den 9/12, när tvättstugan låg på 22,45 och köket på 21,70. Rummen föll först efteråt, till 21,82 och 21,51 kl. 19. Bara priset höll 10/12 fritt: bästa blocket låg 0,19 kr/kWh över snittet för dygnet efter, mot gränsen 0,20. Planeraren ligger alltså ungefär två dygn efter vid ett omslag. Gränsen för omslagsdygnet och dygnet efter behöver styras av prognosens förändring. Delvis åtgärdat 2026-12-09: gränsen följer nu det kallaste av det planerade dygnet och dygnet efter. Effekten begränsas av prognosen: med SMHI:s prognos hade 7/12 fått cirka 8 h i stället för 9,25 h, eftersom prognosen missade det mesta av kylan 8/12. Den första köldperioden efter ändringen (11–14/12) gick bra: rummen höll sig stabila och blocken låg på 2–4,5 h per dygn (se Köldperioden 11–14/12 i avsnitt 3). Omslaget till mildare 15/12 gick också bra: rummen steg dygnet efter och sjönk sedan långsamt (se Omslaget och mildveckan 15–20/12 i avsnitt 3).
- **Hur många timmar per dygn är värda graderna?** Granskarens modell på förra vinterns priser (snitt spot 0,91 kr), där bara prisflytten räknas:

  | Tak för dygnsgränsen | Blockerat per dygn | Prisflytt, kr per dygn |
  |---|---|---|
  | 2 h | 1,9 h | 1,19 |
  | 4 h | 3,8 h | 2,07 |
  | 6 h | 5,2 h | 2,50 |
  | 8 h | 6,1 h | 2,72 |
  | Ankarna som de var | 6,3 h | 2,77 |

  Timmar utöver fyra flyttar under 0,3 kr vardera men kostar samma 0,15–0,2 °C. Kronorna är osäkra, formen på kurvan höll för fyra olika antaganden. Åtta timmar per dygn motsvarar ett hus som är cirka 1,2–1,6 °C svalare när det har ställt in sig.
- **Två block mot ett långt.** Den 27/11 ger nu `08:00-10:15,12:15-14:15,16:15-18:15` (ett block 08:00–14:15 → två block ger 0,19 och räcker inte → tre block ger 0,29 mot ett och väljs). Rickard valde det 2026-12-15 (issue #9).
- **Kostar ett block färre grader i mildväder?** Ankarna tillåter 10–12 h per dygn över +2,5 °C och bygger på att svaret är ja. Det är inte testat. Vid kyla (22–24/11, −2 till +1 °C) sjönk rummen 0,11–0,18 °C per blockerad timme. De milda blocken 30/11 och 1/12 är störda av väderomslaget och kaminen (se Fällor i datan). Det första användbara testet är ett långt block i jämnt väder, minst tre dygn efter ett omslag.
- **Gör väderomslag ett block billigare eller dyrare? Testat 2026-12-07, inget mätbart (issue #5).** Granskarens dygnsmodell med omslaget bakåt (dygnet mot de tre före) och framåt (nästa dygn mot detta) som extra termer, på timstatistik 2025-12 till 2026-12. Modellen återskapar granskningen (−0,11 till −0,15 °C dagen efter per blockerad timme), men omslagstermerna för dagen efter ligger nära noll med intervall som innehåller noll: ett varmt omslag på 5 °C gör blocket cirka 0,01 °C billigare per timme, under 10 % av kostnaden. Underlaget med varma omslag är tunt (4–5 dagar med block på minst 4 h före ett omslag på +3 °C), så en måttlig effekt är inte utesluten. Planeraren ändras inte. Verktyget ligger i `tools/heat_pump_spike/` och ska köras om efter nästa tydliga varma omslag. Fälla: Nordpools statistik saknar priser för kl. 14–23 från 2025-10-30 till 2026-01-11, så de dygnen går inte att klassa med granskarens prisregel.
- **Frysskydd för utedelen under block.** Servicemanualen (2014/06) beskriver det inte. Pumpen drar cirka 60 W under block, vilket tyder på att cirkulationen går, och ingenting gick sönder förra vintern. Frågan till IVT eller installatören är inte ställd.
- **Broms vid solöverskott**, till våren.
- **EMS-ESP** för att kunna gasa.

Experiment som skulle ge säkra svar:

| Fråga | Experiment |
|---|---|
| Hur stor andel köps tillbaka, och hur fort | Två oblockerade dagar i veckan, valda efter kalender och inte efter pris, i sex till åtta kalla veckor |
| Verkningsgrad och varför hälften inte köps tillbaka | Temperaturgivare på golvvärmens fram- och returledning |
| Två block mot ett | Varannan dag av varje form med lika många timmar, cirka 25 dagar per form |

## 9. Data och verktyg

### Entiteter

| Entitet | Innehåll |
|---|---|
| `sensor.template_heatpump_ivt_power` | Pumpens effekt, summan av tre faser |
| `sensor.shelly_3em_c45bbe55c55e_power_2` | Kompressorns fas |
| `sensor.shelly_3em_c45bbe55c55e_current_0`, `_current_1` | Rör sig bara när elpatronen går (grundnivå cirka 0,4 och 0 A) |
| `sensor.template_home_temp` | Utetemperatur: det lägsta av två termometrar på var sin sida av huset (`sensor.framsidan_temperature` och `sensor.231_temperature`), så en av dem är alltid i skugga. Använd inte en av dem ensam, eftersom den kan stå i sol: `framsidan` visade 10,6 °C mitt på dagen den 3/12 när luften var cirka 5 °C. |
| `sensor.felix_rum_temperature` | Tvättstugan |
| `sensor.xiaomi_lys3_temperatur` | Köket |
| `sensor.template_elpris_kr` | Pris med avgifter och moms |
| `sensor.nordpool_kwh_se3_sek_3_095_0` | Spotpris, kvartspriser i `raw_today` och `raw_tomorrow` |

### Hämta data

- **Timstatistik** finns sedan 2025-10-30 via websocket-anropet `recorder/statistics_during_period` med `period: hour`. Femminutersstatistik fanns från 2026-11-10 vid granskningen.
- **Rå historik** via REST (`/api/history/period/...`) räcker ett par veckor bakåt. Ange alltid `end_time`: utan den returneras bara 24 timmar från starten, och det ser ut som att givarna har fastnat på sitt sista värde. `switch.varmepumpen_a` ger exakta blocktider, och fanns från 2026-11-10 vid granskningen.

### Fällor i datan

- En timme med låg effekt kan vara naturlig tomgång. Den förekommer bara över cirka +4 °C ute. Säkrast är att räkna en timme som blockerad när kompressorfasens timmaximum är under 30 W.
- Sol mitt på dagen stör allt som mäts på förmiddagsblock. Solcellsproduktionen fungerar som mått på solen.
- Före 2026-11-20 blockerade den gamla automationen på pris, så blockens tidpunkt hänger ihop med priskurva och tid på dygnet.
- Utetemperaturens variation från dag till dag är större än de effekter som söks.
- **Ett väderomslag stör mätningen i flera dygn.** Pumpen styr bara på värmekurvan, så under kalla dygn laddas betongplattan med varmare framledning. När det slår om till mildväder släpper plattan ut lagret, och block ser då billiga ut eftersom rummen knappt sjunker. Därefter sjunker huset långsamt mot det läge kurvan ger vid mildväder, vilket ser ut som en nedgång orsakad av block. Mät inte blockdippar inom cirka tre dygn efter att dygnsmedlet ute har ändrats flera grader. Exempel: 29/11–1/12 gick dygnsmedlet från cirka −3 till +5 °C.
- **Kamin och aktivitet i huset.** Den 28/11 julpyntade familjen hela eftermiddagen och eldade i kaminen, och huset var riktigt varmt på kvällen. Rumstemperaturerna från kvällen den 28/11 till minst den 30/11 är därför för höga. Fråga Rickard om kamin, fest och liknande innan rumsdata från ett kort fönster tolkas.

### Tester och driftsättning

- `tests/` kör planeraren i en kopia av Home Assistants `python_script`-sandlåda (`tests/ha_sandbox.py`). De förväntade planerna räknas fram med en separat referensimplementation, inte med planeraren själv.
- Varje gång modellen har ändrats har den dag som avslöjade felet sparats som prisfixtur i `tests/fixtures/` och låsts med ett test.
- Sandlådan har egenheter: `isinstance(x, list)` fungerar inte, `d[k] += x` är inte tillåtet, och tider jämförs säkrast via `dt_util.as_timestamp`.
- Driftsättning: slå ihop till master, pusha, `git pull --ff-only` på Pi:n, kontrollera konfigurationen, ladda om `python_script` (och `input_number` om hjälpare har ändrats). Dashboarden sparas via websocket efter att live-versionen har jämförts med filen.
