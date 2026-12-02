# Guide: robotstøvsugeren på Glow Floorplan

[English version](GUIDE.md)

![Robotten kører på Glow Floorplan og på støvsugerkortet i 2D og 3D](images/demo.gif)

Glow Vacuum Map viser, hvor robotstøvsugeren er lige nu, på den plantegning du har tegnet i [Glow Floorplan](https://github.com/DanielMikkelsen99/glow-floorplan-card). Du skal ikke måle noget op: de to kort lægges oven i hinanden ved at matche **rumnavnene** i robottens app med rumnavnene i Glow.

---

## Det skal du bruge

| | |
|---|---|
| Home Assistant | 2025.3 eller nyere |
| Glow Floorplan | 1.11.1 eller nyere |
| Robot | En Xiaomi-, Dreame- eller Roborock-robotstøvsuger (se [understøttede støvsugere](README.md#supported-vacuums)) |
| Rum | Mindst **2 rum**, der hedder det samme i robottens app og i Glow (flere er bedre) |

---

## Trin 1 – Installér Glow Vacuum Map

1. **Indstillinger → Marketplace** (HACS på ældre versioner) → ⋮ → **Brugerdefinerede repositories**.
2. Tilføj `DanielMikkelsen99/glow-vacuum-map` som type **Integration** → **Download**.
3. Genstart Home Assistant.

## Trin 2 – Tilføj robotten

**Indstillinger → Enheder og tjenester → Tilføj integration → Glow Vacuum Map**, og vælg, hvordan robotten er forbundet:

| Robotten ligger i … | Vælg | Bemærk |
|---|---|---|
| **Xiaomi Home**-appen (Xiaomi-, Dreame- og Roborock-robotter) | *Brugernavn og adgangskode* eller *QR-kode* | Første gang sender Xiaomi tit en kode på mail – skriv den ind |
| **Roborock**-appen | *Roborock-appen* | Sæt først Home Assistants indbyggede [Roborock](https://www.home-assistant.io/integrations/roborock/)-integration op |
| **Dreamehome**- eller **MOVAhome**-appen | *Dreamehome / MOVAhome* | Sæt først integrationen [Dreame Vacuum](https://github.com/Tasshack/dreame-vacuum) op |

Vælg støvsugeren. Nu har du to nye entiteter:

- `sensor.<robot>_kort_position` – det rum, robotten er i, med dens position.
- `image.<robot>_kort` – kortet som billede.

## Trin 3 – Robotten på Glow Floorplan

1. Åbn dit dashboard, og redigér Glow Floorplan-kortet.
2. Sørg for, at **støvsuger-entiteten** (`vacuum.…`) er placeret som enhed på plantegningen. Sæt den, hvor ladestationen står – der bliver den stående, når der ikke er nogen live-position.
3. Gem. **Det var det.** Når robotten kører, flytter ikonet sig rundt på plantegningen med et kort spor efter sig.

### Sådan lægges kortene oven i hinanden

Glow tager hvert rum i robottens kort, finder rummet med samme navn på din plantegning og lægger det ene kort oven på det andet (størrelse, drejning og spejling). Navnene matches på tværs af sprog:

| Robottens app siger | Matcher rummet i Glow |
|---|---|
| Living room | Stue, Dagligstue, Living, Lounge |
| Kitchen | Køkken |
| Bedroom | Soveværelse |
| Bathroom | Toilet, Badeværelse, Bad, WC |
| Hallway / Corridor / Entrance | Gang, Gangen, Entré, Hall |
| Dining room | Spisestue |
| Kids room / Nursery | Børneværelse |
| Office / Study | Kontor |
| Sunroom / Conservatory | Udestue, Vinterhave |
| Laundry / Utility room | Bryggers, Vaskerum |

Alle andre navne matcher, når de staves ens begge steder (store/små bogstaver er ligegyldige), fx *Elliot* og *Elliot*.

Et rum, der passer meget dårligere end de andre, bliver sorteret fra – fx når robotten ser stue og spisestue som ét rum. Så trækker ét skævt rum ikke robotten forkert.

### Når navnene ikke passer: `room_map`

Rum, du aldrig har navngivet i robottens app, hedder *Room 21* osv. Kobl dem til et rum på plantegningen i Glow-kortets YAML:

```yaml
- entity: vacuum.min_robot
  icon: mdi:robot-vacuum
  x: 230
  y: 645
  room_map:
    "Room 21": Spisestue
    "Room 31": Udestue
```

Eller giv bare rummene samme navne i robottens app.

### Flere indstillinger på støvsugeren i Glow

| Indstilling | Hvad den gør |
|---|---|
| `trail: false` | Intet spor efter robotten |
| `track: false` | Ikonet bliver, hvor du har sat det |
| `track: sensor.x` | Brug denne positions-sensor (findes ellers automatisk) |
| `calibration: {points: [[robot_x_mm, robot_y_mm, plan_x, plan_y], …]}` | Præcise punktpar i stedet for rumnavne (2 eller flere) |

### Flere etager

Robotten vises på den etage, hvis rum matcher robottens kort. På de andre etager står ikonet, hvor det er placeret.

---

## Trin 4 – Støvsugerkortet (valgfrit)

```yaml
type: custom:glow-vacuum-map-card
entity: sensor.min_robot_kort_position
view: 3d                         # eller 2d
glow_layout: dashboard-forside   # adressen på dashboardet med din Glow Floorplan
```

- Med `glow_layout` **drejes kortet, så det vender som din plantegning**, og lamper og maskiner fra Glow, der er tændt, vises på kortet.
- 3D: træk for at dreje og vippe, knib eller scroll for at zoome, dobbelttryk for at nulstille.
- **Rengør rum:** tryk på et eller flere rum, og tryk så **Støvsug**, **Mop** eller **Begge**. Rummene gøres rent i den rækkefølge, du trykkede. I Glow Floorplan holder du fingeren på et rum for de samme knapper.
- Det areal, robotten har gjort rent, males grønt, mens den kører; bagefter bliver sidste rengøring stående (blå) med tidspunkt, m² og minutter øverst.
- Forhindringer, kameraet har set (sokker, kabler, sko …), vises som orange ikoner; tryk på et for at se, hvad det er.
- Børster, filter og moppe vises som bjælker under kortet og som sensorer, du kan bruge i automatiseringer.
- Alle indstillinger står i [README](README.md#card).

---

## Tjek, at det virker

1. Start robotten.
2. Inden for ca. 10 sekunder flytter støvsuger-ikonet sig på Glow Floorplan med et grønt, prikket spor.
3. Åbn **Udviklerværktøjer → Tilstande** og find `sensor.<robot>_kort_position`: tilstanden er det rum, robotten er i, og attributten `rooms` viser robottens rumnavne – det er dem, Glow matcher med.

## Fejlsøgning

| Problem | Løsning |
|---|---|
| Ikonet flytter sig ikke | Er Glow Floorplan 1.11.1 eller nyere? Er enheden i Glow robottens **vacuum**-entitet? Ryd browserens cache efter opdatering. |
| Ikonet flytter sig, men forkert | Færre end 2–3 rum matcher, eller et navn matcher det forkerte rum. Sammenlign attributten `rooms` med rumnavnene i Glow, og tilføj `room_map`. |
| Ikonet er spejlet eller drejet | Typisk kun 2 rum, der matcher. Få et tredje med (omdøb et rum eller brug `room_map`). |
| "Venter på det første kort" | Robotten har ikke sendt et kort endnu: kør den én gang, eller åbn dens app. Se integrationens **Download diagnostik**. |
| Login fejler igen og igen | Xiaomi vil måske have en ny kode på mail: **Indstillinger → Enheder og tjenester → Glow Vacuum Map → Log ind igen**. |
