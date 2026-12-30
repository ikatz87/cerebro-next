# Kako da zadržite kontakte pri prelasku sa šeme 9 na 10

[Korisnički priručnik](README.sr.md) · [Veze između kontakata](CONTACT_RELATIONS.sr.md)

Ovo poglavlje važi za izvorni kod `1.0.0a5` sa izmenom UX011. Provere su
rađene na probnim podacima. Ista oznaka verzije na instaliranom programu
ne garantuje da on već ima ovu komandu.

Ako status za Contacts prikazuje `migration_required`, cilj je da nastavite
rad u **istom prostoru**. Stara šema čuva tekst veze između dve osobe.
Nova razlikuje tip veze i ulogu svake osobe. Zato prvo pregledate veze i
odlučujete šta znače. Nemojte brisati podatke, otvarati zamenski prostor
ili menjati broj šeme u bazi.

## 1. Proverite program i prostor

Postupak vodi vlasnik u svom lokalnom terminalu. U primerima zamenite
`PROSTOR` punom putanjom postojećeg registrovanog prostora. Putanju koja
sadrži razmake stavite pod navodnike. Zadržite isti izbor u svim koracima.
Možete umesto `-d PROSTOR` koristiti `-w IME_ILI_UUID` ako je prostor upisan
u registar. Bez tih opcija morate biti u samom direktorijumu prostora.

```sh
cerebro workspace migrate --help
cerebro -d PROSTOR workspace status --json
cerebro -d PROSTOR workspace migrate --module contacts --preview
```

Ako komanda nedostaje, stanite i proverite izdanje programa. Komanda je
deo grupe `workspace`. Obavezno je `--module contacts`. Contacts mora biti
uključen i njegova instalacija ispravna. U statusu proverite `workspace.root`,
`workspace.profile_id` i `workspace.initialization.module_errors`.

- Ako piše `Schema: 9 to 10`, proverite prikazanu putanju i nastavite.
- Ako su obe verzije 10 i `changed` je `false`, nema šta da se menja.
  Ne trebaju vam predlog, potvrda ni novi snimak.
- Ako je verzija drugačija, podaci oštećeni ili prostor ne odgovara,
  stanite i sačuvajte poruku o grešci. Program neće popravljati bazu.

`cerebro init` i `modules enable` ne menjaju staru šemu Contacts.
Pojedinačnu instalaciju i uklanjanje ugrađenih modula program odbija
uz `builtin_module`. Ni zamena aplikacije sama po sebi ne menja podatke.

## 2. Pregledajte veze bez upisa

```sh
cerebro -d PROSTOR workspace migrate --module contacts --preview --details
cerebro -d PROSTOR workspace migrate --module contacts --preview --json
```

`Safe relationships` broji veze koje program može pouzdano da prepozna
i koje imaju istu ulogu na obe strane, bez sukoba sa drugim vezama.
`Needs decisions` broji veze o kojima morate odlučiti. `No changes made` znači da pregled nije
promenio podatke. Nema ni novog snimka, tipa veze ili dozvole.

`--details` prikazuje pune podatke. `--json` daje isti plan u obliku
pogodnom za tačno prepisivanje, čak i uz `--details`. Čuvajte ga privatno.
U delu `preview.unresolved` pogledajte broj veze `id`, dva broja kontakata
`endpoints`, razlog `reason` i stari naziv `legacy_label` kada postoji.

**Manji broj kontakta ne govori ko ima koju ulogu.** Na primer, podatak
da su dve osobe povezane ne govori ko je kome trener. Ako to ne znate,
zaustavite se dok ne razjasnite. Ne birajte tip samo zato što mu je naziv
sličan. Dve stare veze ne smeju se spojiti u jednu.

## 3. Pripremite privatan predlog

U privatnom uređivaču napravite običan tekstualni fajl u formatu UTF-8
JSON, **izvan radnog prostora**. Vi morate biti vlasnik. Podesite dozvole
na `0600`, tako da samo vi možete da ga čitate i menjate. Koristite
direktnu putanju bez `..` i simboličkih veza. Fajl ne sme imati dodatne
čvrste veze. Najveća veličina je 10 MiB (10.485.760 bajtova). Završite
čuvanje pre pregleda. Držite i kopije ispisa izvan prostora jer promena
njegovih fajlova može promeniti otisak izvora.

Unesite tačno pet polja. Prva tri prepišite iz **istog pregleda bez
`--mapping`**, dok je izvor nepromenjen.

| Polje u fajlu | Šta unosite |
| --- | --- |
| `root` | Tačan tekst iz `preview.root` |
| `profile_id` | UUID prostora iz `preview.profile_id` |
| `source_fingerprint` | Ceo otisak iz `preview.fingerprint` |
| `new_types` | Samo nove tipove koje izričito predlažete i koristite |
| `relationships` | Po jednu odluku za svaki `id` iz `preview.unresolved` |

**Izmišljeni primer za čitanje.** Pretpostavimo da veza
901 spaja kontakte 701 i 802 i da je vlasnik utvrdio da je 802 trener
osobe 701. Primer prikazuje kako se beleži baš ta odluka. Tekst između
znakova `<` i `>` zamenite svojim vrednostima. Brojeve i značenja iz
primera nemojte prenositi na svoje kontakte.

```json
{
  "root": "<preview.root>",
  "profile_id": "<preview.profile_id>",
  "source_fingerprint": "<preview.fingerprint iz pregleda bez predloga>",
  "new_types": [
    {"type_id": "coach", "name": "Coach", "inverse": "Trainee"}
  ],
  "relationships": [
    {"id": 901, "type_id": "coach", "source_id": 802, "target_id": 701}
  ]
}
```

- `id` je broj veze. `source_id` je kontakt koji ima ulogu `name` prema
  kontaktu `target_id`. Druga osoba vidi ulogu `inverse`. Zadržite oba
  izvorna kontakta. Sva tri broja su pozitivni celi brojevi, bez navodnika.
  Navedite svaki nerešeni ID tačno jednom. Izostavite već prepoznate veze.
- Za postojeći tip upišite njegov tačan `type_id`. Ne upisujte nadimak,
  prikazani naziv ili `inverse:`. Za obrnut smer zamenite mesta osobama
  tek kada utvrdite njihove uloge. Kod simetrične veze redosled se uređuje
  prema brojevima. Ne spajajte nesaglasne uloge za isti par.
- Novi tip mora imati sva tri prikazana polja. `type_id` počinje malim
  engleskim slovom i ima najviše 64 znaka. Ostali znaci mogu biti samo
  `a–z`, `0–9` i `_`. Naziv i obrnuti naziv imaju od 1 do 100
  znakova, bez okolnih razmaka i kontrolnih znakova. Za istu ulogu u oba
  smera unesite `"inverse": null`. Nazivi ne smeju biti rezervisani ili
  se poklapati sa drugom ulogom. Stari naziv sam ne stvara tip.
- Ne dodajte druga polja, dodatne nazive, datume, komentare ili odobrenje.
  Ključevi se ne smeju ponavljati. Ako nema novih tipova, unesite
  `"new_types": []`. Ako je sve već prepoznato, za primenu je i dalje
  potreban fajl sa prva tri polja i **obe prazne liste**, čak i ako u
  pregledu piše `complete=true`.

### Koji tipovi već postoje

Za usmerene veze pronađite odgovarajući red i proverite obe osobe.

| `type_id` | Ko je `source_id` | Ko je `target_id` |
| --- | --- | --- |
| `parent` | Roditelj | Dete |
| `grandparent` | Baka ili deda | Unuče |
| `guardian` | Staratelj | Štićenik |
| `supervisor` | Nadređeni | Podređeni |
| `mentor` | Mentor | Osoba koju vodi |
| `teacher` | Nastavnik | Učenik |
| `service_provider` | Pružalac usluge | Klijent |

Istu ulogu na obe strane imaju `friend`, `acquaintance`, `romantic_partner`,
`spouse`, `former_romantic_partner`, `sibling`, `relative`, `colleague`,
`business_partner`, `neighbor`, `roommate`, `schoolmate` i `teammate`.

Za isti par `friend` se isključuje sa `romantic_partner` i `spouse`.
Ni poslednja dva tipa ne mogu važiti istovremeno. Ako ne možete da
sačuvate sve veze bez sukoba, zaustavite postupak.

## 4. Proverite predlog

Zamenite `PREDLOG` punom putanjom do privatnog fajla.

```sh
cerebro -d PROSTOR workspace migrate --module contacts --mapping PREDLOG --preview --details
cerebro -d PROSTOR workspace migrate --module contacts --mapping PREDLOG --preview --json
```

Uporedite prostor, `safe`, `mapped` i `new_types` sa svojim odlukama.
Proverite broj svake veze i obe uloge. Očekujte `complete=true`,
`unresolved_count=0` i `local_owner_confirmation_required=true`.
Predloženi tipovi još nisu upisani.

Sada `source_fingerprint` mora biti prvobitni otisak izvora. Novi
`fingerprint` označava tačan plan sa predloženim izmenama. **Sačuvajte
ga za poređenje sa pitanjem na terminalu.** Ne prepisujte ga preko
`source_fingerprint` u fajlu. Ako se promeni izvor, predlog ili identitet
prostora, stanite, proverite izbor i ponovite oba pregleda. Nemojte samo
zameniti otisak da bi provera prošla.

## 5. Samo vlasnik potvrđuje primenu

Tek posle provere, u lokalnom terminalu pokrenite sledeću komandu jednom.

```sh
cerebro -d PROSTOR workspace migrate --module contacts --mapping PREDLOG --details
```

Proverite apsolutnu putanju, UUID, prelazak sa 9 na 10, najavljeni snimak,
broj veza, odluka i novih tipova. `Plan SHA-256` mora odgovarati otisku
**pregledanog predloga**. Ako sve odgovara i želite primenu, lično
otkucajte `yes` malim slovima i pritisnite Enter. Prazan odgovor,
`no`, `YES`, drugi nevažeći unos ili kraj unosa otkazuju radnju.
`cancelled` može imati izlazni kod 0. To ne znači da je prelazak završen.

Nema opcije `--yes` ni prinudne primene. Cev sa odgovorom, JSON, asistent
i MCP ne daju saglasnost. Program ponovo proverava identitet, izvor i plan.
Pre prvog upisa potrebna je uključena automatska zaštita i proveren
Recovery snimak originalne šeme 9. Lokalni snimak može biti na istom disku.
Ovim nije proveren oporavak posle kvara diska.

## 6. Proverite ishod u novim pozivima

Sačuvajte predlog i rezultat privatno. Ako želite JSON rezultat, pri
samoj primeni izaberite `--json` umesto `--details`. Ne ponavljajte
primenu radi drugog prikaza. U uspešnom rezultatu proverite
`migration`, identifikator izvornog snimka `backup.generation_id`, njegov
otisak `backup.archive_sha256` i potvrdu nove zaštite u `recovery`.
U narednim komandama zamenite `A` i `B` stvarnim brojevima kontakata
iz pregledane veze. Ako nema veza, za `A` izaberite postojeći kontakt
sa spiska i preskočite čitanje para. Ako je spisak prazan, tu stanite.

```sh
cerebro -d PROSTOR workspace status --json
cerebro -d PROSTOR workspace migrate --module contacts --preview --json
cerebro -d PROSTOR contacts list full --json
cerebro -d PROSTOR contacts get A --json
cerebro -d PROSTOR contacts relations list A --target-id B --json
cerebro -d PROSTOR contacts relations list B --target-id A --json
```

Očekujte istu putanju i UUID. Pregled sada pokazuje 10 za obe verzije
i `changed=false`. Proverite `workspace.initialization.ready` i eventualne
greške drugih modula ili Graph-a. Ako prostor još nije spreman, prvo
razjasnite prepreku. Ne ponavljajte migraciju Contacts.

Uporedite polja kontakata, njihove brojeve, grupe i vremena izmene.
Proverite isti broj veze i dogovorene uloge u oba smera. Nepoznat datum
događaja ostaje `event_date: null`. `recorded_at` označava kada je veza
zabeležena u novoj šemi. Postojeće veze u Graph-u ostaju zasebne.
Čuvaju se i članstva u grupama, istorija brisanja i vraćanja,
evidencija zahteva i red za slanje izmena u Graph. Prelazak ne ponavlja
stare zahteve niti šalje izmene koje čekaju.

## Ako nešto pođe po zlu

- `backup_required` znači da zaštita izvora nije potvrđena. Nema prelaska
  na novu šemu. Ako se greška desi u transakciji pre potvrde upisa, izmene
  se poništavaju, a proveren izvorni snimak može ostati sačuvan.
- Kod `recovery_publication_failed` uz `domain_changes_may_be_committed=true`
  promena može već biti upisana. U stanju `source_committed` još se čeka
  objava nove zaštite. Čak ni prikaz šeme 10 ne dokazuje da je zaštita
  dovršena. Zaustavite upise i kada vidite `recovery_pending` ili ako se
  odgovor izgubio.

Proverite `cerebro -d PROSTOR workspace status --json` i
`cerebro recovery status --workspace-id UUID --json`. Umesto `UUID`
upišite tačan ranije proveren identifikator prostora. Sačuvajte poruku
i stanje `pending` za vlasnika i zatražite pomoć oko zaštite podataka.
Ne ponavljajte upis, ne pokrećite automatsku popravku, vraćanje snimka
ili slanje veza koje čekaju i ne brišite evidenciju o prekidu.
