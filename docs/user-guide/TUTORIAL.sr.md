# Forge i Workflows

Krenite od rezultata koji želite da dobijete. Ako želite pregled otvorenog
duga, prvo proverite šta već možete da dobijete iz modula Bills.

1. Otvorite odgovarajući modul i proverite da li njegova postojeća operacija
   daje traženi rezultat.
2. Ako posao ima više koraka, proverite da li već postoji Workflow koji ih
   povezuje i da li njegova definicija odgovara vašem pravilu.
3. Ako neki korak zahteva dodatnu obradu, potražite postojeći odobren Forge
   alat i proverite njegovu verziju, ulaze i izlaze.
4. Napravite novi Forge alat tek kada nedostaje obrada koju postojeće
   operacije i alati ne pokrivaju.

**Modul** vodi podatke i operacije svoje oblasti, na primer račune i uplate.
**Forge alat** je korisnička skripta sa definisanim ulazima i izlazima, čija
se tačna verzija pregleda i odobrava. **Workflow** opisuje redosled koraka,
kako se podaci prenose između njih i gde ide rezultat. Budući **Builder** je
planirani interfejs za sastavljanje tih definicija.

## Šta je dostupno i šta je planirano

- **Isporučeni v1** podržava nacrte i nepromenljive verzije Forge skripti,
  proveru skripte na probnom ulazu, odobravanje tačne verzije, ručne okidače
  i linearne planove. Izvršavanje je lokalno. Za podržano okruženje i detalje
  pogledajte [Forge and Workflows v1](../modules/FORGE_WORKFLOWS.md).
- **Lokalni prototip** je specijalizovan za brojanje adresa e-pošte aktivnih
  kontakata i upis rezultata u Inbox posle pregleda i terminalske potvrde.
  To je lokalni razvojni rad, izvan isporučenog v1.
- **Dogovoreni generički v2** predviđa definicije sa postojećim operacijama
  modula i odobrenim Forge alatima. Primer ispod opisuje takvu definiciju.
  Sintaksa komandi i Builder pripadaju budućoj isporuci.

## Primer sa računima

Zamislite tok koji čita račune i prikazuje samo preostali dug potvrđenih
računa, odvojeno za svaku valutu. Ako potvrđeni račun od 100 EUR ima uplatu
od 40 EUR, u zbir ulazi 60 EUR. Potpuno plaćeni računi ne doprinose dugu.
Ako je preostalo još 2.000 RSD na potvrđenom računu, očekivani pregled
prikazuje 60 EUR i 2.000 RSD kao odvojene iznose. Nepotvrđeni račun od
30 EUR prikažite u posebnom pregledu nepotvrđenih iznosa.

Ovo je poslovno pravilo tog toka. U planiranom v2 korisnik ga menja u
definiciji ili konfiguraciji toka, odnosno izborom odgovarajućeg odobrenog
Forge alata, bez izmene izvornog koda Cerebra. Ako modulu nedostaje operacija
koju tok treba da pozove, može biti potreban razvoj adaptera.

## Pregled i potvrda u planiranom v2

Probno pokretanje (*dry run*) prikazuje očekivani rezultat i efekte bez
primene planiranih poslovnih izmena. Pre potvrde proverite koje podatke tok
koristi, šta bi promenio i gde bi upisao rezultat. Uspešna proba ne garantuje
uspešno izvršenje. Ako korak ne može bezbedno da se simulira, označite ga
kao blokiran ili neproveren, bez stvarnog efekta.

Svaka izmena definicije, uključujući izmenu naziva ili opisa, poništava
prethodno odobrenje. Ponovite probu, pregledajte efekat i odobrite novu
definiciju. Trajanje odobrenja nepromenjene definicije ostaje otvoreno.

Za prvu CLI isporuku dogovor je da korisnik lično izvrši dobijenu komandu
za potvrdu u terminalu, sa referencom ili ključem kada je potrebno. Agent
ne izvršava tu komandu umesto korisnika. Procesi pod istim OS nalogom dele
ovlašćenja tog naloga, pa ta potvrda sama po sebi ne izoluje vlasnika od
agenta. Budući Web UI zahteva izričit klik korisnika za zaštićene radnje,
uključujući pravljenje aplikacija.

## Kako da razlikujete kontakte

U razvojnom Next CLI `1.0.0a5` sa izmenom BTS-UX-006 izaberite registrovani
radni prostor sa kontaktima i pokrenite `cerebro contacts list`. Ako prostor
sadrži tri kontakta iz primera, ispod naslova vidite sledeću tabelu.

```text
ID  Name    Surname
1   Marija  Pavlovic
2   Vanja   Pavlovic
3   Ilija   Pavlović
```

Iste tri kolone vidite i za jedan kontakt. Crta `—` označava da prezime
nije uneto. Na uskom ekranu nastavak imena ili prezimena ostaje u istoj
koloni. Za izbor kontakta proverite njegov lokalni `ID` u tom prostoru.

Za veze iz kratkog odgovora pokrenite `cerebro contacts list --details`.
Za telefone, adrese e-pošte i beleške koristite `cerebro contacts list full --details`.
Skripte mogu da dobiju isti skup podataka komandom `cerebro contacts list full --json`.
Ovi pregledi samo čitaju podatke i ne zamenjuju potvrdu za kasniju izmenu.

## Priprema za sastanak

U razvojnom Next CLI sa izmenom BTS-UX-005 (`1.0.0a5`) želite da proverite
termin sastanka i pročitate dosadašnje odluke. Izaberite registrovani prostor
koji već sadrži događaj i projekat. Sledeće komande samo čitaju podatke.

```sh
cerebro calendar list --from 2026-12-17 --to 2026-12-17 --timezone Europe/Belgrade
cerebro projects search --query "Radionica"
```

Ako je sastanak zakazan za 07:30 UTC, tog dana u Beogradu videćete 08:30.
Ako se završava posle lokalne ponoći, uz kraj stoji datum sledećeg dana.
Za celodnevni događaj krajnji datum je prvi dan van događaja. Dodajte
`--details` za pune identifikatore i izvorna vremena ili `--json` za obradu
u skripti. Izbor prikaza ne pomera događaje.

U rezultatima pretrage izaberite pravi projekat i zamenite `PROJECT_UUID`
njegovim punim ID-jem.

```sh
cerebro projects context PROJECT_UUID --type decision
cerebro projects context PROJECT_UUID --type decision --view full --details
```

Ako postoje dve kratke odluke koje staju u rezultat, očekujte oba naslova,
tekst i vrednost 2 uz `Matching count` i `Returned count`. Proverite
`Omitted by limit`, `Omitted by budget` i `Previews truncated`. Vrednost
veća od nule znači da nedostaju zapisi ili deo teksta. Sužite izbor pomoću
`--query` ili prilagodite `--limit` i `--max-chars`. Samo `--details` ne
proširuje izbor. Za hronološki pregled ostaje Timeline. Veze sa drugim
zapisima vidljive su samo ako su uspostavljene i dostupne. Ove provere ne
zahtevaju odobrenje izmene i ne zamenjuju potvrdu za kasniju radnju.

## Korisnički moduli iz terminala

**Razvojni izvorni kod na grani `feature/bts-schema-core`.** U ovom odeljku
`cerebro` označava CLI iz tog izvora. Primeri ne podrazumevaju instalirano
izdanje. U pripremljenom razvojnom okruženju iz korena izvora možete proveriti
dostupnost komandom `python -m cerebro definitions records --help`. Očekujte
`create`, `read`, `update`, `delete`, `list` i `search`.

Pratite primere samostalno, kao lokalni vlasnik u registrovanom probnom prostoru
sa izmišljenim podacima. Za izbor drugog prostora stavite
`-d /putanja/do/prostora` ili `--workspace IME` ispred
`definitions`. Relativna imena fajlova odnose se na direktorijum terminala.
Dodajte `--json` na kraj komande za strukturisan odgovor. U BTS-UX-004 pitanje
stiže na terminal, greške na izlaz za greške, a rezultat na standardni izlaz.

Za rad sa nacrtom dovoljna je registracija. Za `diff`, aktivaciju i rad sa
aktivnim definicijama prvo pripremite Recovery za korisničke module u tom
prostoru. Priprema se obavlja jednom za ceo prostor. Prava se zasebno
odobravaju za svaki modul.

Primeri su nezavisni. Pratite `user.vozila` za životni ciklus definicije,
[`demo.apiary`](#čitanje-i-pretraga-zapisa) za upite nad postojećim zapisima ili
[`user.garaza`](#unos-izmena-i-premeštanje-u-korpu) za rad od nacrta do korpe.

| Šta proveravate | Gde vidite broj uz `--json` | Kada ga koristite |
| --- | --- | --- |
| Reviziju prava | `rights show` → `data.rights_revision` | Iza ID-a u `rights replace` i `rights revoke` |
| Aktivnu reviziju definicije | `activate` ili `records read` → `data.revision` | `--revision` pri upisu zapisa i broj iza ID-a u `disable` i `enable` |
| Verziju zapisa | `records read` → `data.record.version` | `--version` pri izmeni i premeštanju u korpu |

### Prva priprema i prvi zapis

**Koristite zaseban, prazan probni direktorijum.** Posle pripreme zaštite
korisničkih modula automatska zaštita je obavezna za redovne izmene.
Ako je isključena, upis u Notes biće odbijen i pre prve aktivacije.
Ručni snimak ne zamenjuje automatsku zaštitu. Priprema je jednokratna
i nema opciju za poništavanje. Beleške i korisnički zapisi dele isti snimak.

Kao lokalni vlasnik uđite u probni direktorijum i ostanite u njemu tokom
celog primera. Pokrenite komande jednu po jednu. Za `init` proverite putanju
pre izvršavanja. Nov prazan privatan prostor ne traži dodatno pitanje.
Inicijalizacija ne priprema zaštitu korisničkih modula.

```sh
cerebro init
cerebro notes create --title "Proba" --content "Pre pripreme" --json
cerebro recovery snapshot --workspace "$PWD"
```

Iz odgovora za belešku kopirajte `data.id`. Pokrenite `read -r note`,
nalepite ID bez navodnika i pritisnite Enter. Sačuvajte i `generation_id`
iz odgovora za snimak. Zatim napravite nacrt.

```sh
cerebro definitions draft user.proba proba.json
cerebro definitions activate proba.json
```

Poslednja komanda je provera zabrane. Očekujte `operation_unavailable`.
Nacrt postoji, ali modul nije aktivan. Sada pokrenite prvu pripremu.

```sh
cerebro definitions prepare-recovery
```

Pre komande proverite putanju i ID registrovanog prostora. Prva priprema
zaštite je neposredna. Zahteva lokalni terminal i ne prihvata `--yes`.
Za pravila potvrde pogledajte [korisnički priručnik](README.sr.md#kada-komanda-traži-potvrdu).

Očekujte `Recovery prepared: yes` ili `data.recovery_prepared` sa vrednošću
`true` uz `--json`. Priprema ne menja prava, definicije ni zapise. Ako se
cilj promeni tokom pripreme, zaustavite se i ponovo proverite izbor prostora.
Komanda odbija započetu ili završenu pripremu, nedovršenu Recovery operaciju
i postojeće skladište zapisa bez potvrđene veze sa prostorom. Ne popravlja,
ne preuzima i ne briše podatke. Ako je stanje nejasno, sačuvajte ga za
pregled i ne menjajte interne fajlove.

Dok još nema aktivnog korisničkog modula, promenite istu belešku i napravite
nov snimak. Očekujte isti ID, sadržaj `Posle pripreme` i nov `generation_id`.

```sh
cerebro notes update "$note" --content "Posle pripreme" --json
cerebro recovery snapshot --workspace "$PWD"
cerebro definitions rights show user.proba --json
cerebro definitions activate proba.json
```

Očekujte reviziju prava 0, prazan niz prava i opet `operation_unavailable`.
Da biste kasnije mogli da menjate zapis, u uređivaču teksta dodajte
`{"id": "record.update", "contract_version": 1}` kao poslednji element
niza `operations` u `proba.json`. Odvojite ga zarezom od prethodnog elementa.
Sada odobrite aktivaciju, pregledajte i potvrdite definiciju, pa zamenite
prava za aktivaciju pravima za unos, čitanje i izmenu. Svaka od te tri komande
traži novu potvrdu. Proverite prostor, ID modula i predloženu promenu.

```sh
cerebro definitions rights replace user.proba 0 definition.read definition.edit definition.activate effect.read effect.write
cerebro definitions activate proba.json
cerebro definitions rights replace user.proba 1 definition.read definition.use effect.read effect.write record.read record.create record.update
```

Aktivna definicija je sada na reviziji 1, a prava na reviziji 2. Sačuvajte
ID zahteva `proba-01` i tačnu komandu pre slanja.

```sh
cerebro definitions records create user.proba --revision 1 --request-id proba-01 --fields '{"label":"Prvi zapis"}' --json
```

Pokrenite `read -r ref` u ljusci, nalepite celu vrednost
`data.record.reference` iz odgovora bez navodnika i pritisnite Enter.

```sh
cerebro definitions records read "$ref" --json
```

Proverite da je `data.record` isti kao pri unosu, sa istom referencom,
verzijom 1 i vrednošću `Prvi zapis` u polju `label`. Sada naizmenično
promenite belešku i zapis. Za ovu izmenu zapisa sačuvajte novi ID `proba-02`.

```sh
cerebro notes update "$note" --content "Uz zapis" --json
cerebro definitions records update "$ref" --revision 1 --version 1 --request-id proba-02 --fields '{"label":"Drugi unos"}' --json
cerebro recovery snapshot --workspace "$PWD"
cerebro notes get "$note" --json
cerebro definitions records read "$ref" --json
```

Očekujte novi `generation_id`, istu belešku sa tekstom `Uz zapis` i istu
referencu zapisa sa verzijom 2 i vrednošću `Drugi unos`. Snimak obuhvata
ceo prostor. Prava se i dalje proveravaju zasebno. Za sledeće primere
u istom prostoru preskočite inicijalizaciju i pripremu.

### Pripremite nacrt

```sh
cerebro definitions draft user.vozila vozila.json --name Vozila
cerebro definitions edit vozila.json predlog.json --add-field boja:string
cerebro definitions validate predlog.json
```

Prvi fajl sadrži reviziju 1 sa obaveznim tekstualnim poljem `label`.
Drugi zadržava tu reviziju i dodaje opciono polje `boja`. Možete i ručno
da izmenite JSON u uređivaču teksta. Koristite ID oblika `user.vozila`
ili `demo.vozila`. Provera prihvata do 65.536 bajtova UTF-8 JSON-a i proverava
format, ID i podržane operacije. Pri uspehu prikazuje ID, reviziju i SHA-256.
Ove komande ne aktiviraju modul i ne menjaju prava. Za svaki izlaz izaberite
novi `.json` fajl izvan privatnog skladišta Cerebra. Postojeći fajl se čuva.

### Odobrite samo pregled razlike

```sh
cerebro definitions rights list
cerebro definitions rights show user.vozila --json
```

Komanda `rights list` prikazuje podržana imena prava. U spisku su i
`record.history`, `graph.sync` i `graph.link` za interne operacije. Dostupne
komande proverite pomoću `cerebro definitions --help`.

Komanda `rights show` čita prava samo za tačan
ID u izabranom prostoru. Na primer, `user.voz` i `user.vozila` su različiti
ID-evi. Za novi ID očekujte `0` u `data.rights_revision` i `[]` u
`data.rights`. Čitanje ne upisuje prava. Revizija prava je
nezavisna od revizije definicije. Brojevi u primeru važe ako krećete od nule
i potvrđujete promene redom. Ako već postoje prava, prvo ih pregledajte.

Za `diff` su dovoljna sledeća tri prava. Komanda `replace` svaki put zamenjuje
**ceo skup**. Posle ID-a unesite trenutnu reviziju prava, zatim svako željeno
pravo tačno jednom. Izostavljena prava se uklanjaju. Skraćenice, zvezdice,
nepoznata i ponovljena prava se odbijaju. Prava za drugi ID ili prostor
odobravaju se posebno.

```sh
cerebro definitions rights replace user.vozila 0 definition.read definition.edit effect.read
cerebro definitions rights show user.vozila
cerebro definitions diff predlog.json
```

Pre svake promene proverite postojeća prava pomoću `rights show`.
Terminal prikazuje prostor, ID, reviziju prava, šta dodajete i šta uklanjate.
Za potvrdu unesite `yes`. Sam Enter otkazuje promenu. Ako dobijete
`declarative_policy_conflict`, ponovo pokrenite `rights show` i odlučite
koja prava želite da zadržite.

Posle potvrde očekujte reviziju prava 1 i tri navedena prava. Prvi `diff`
prikazuje celu novu definiciju. Modul još nije aktivan. Pokušaj aktivacije
sa ovim pravima daje `operation_unavailable`. Ista poruka može da znači
da je modul nedostupan.

### Aktivirajte definiciju

Za aktivaciju zadržite sva tri prava za pregled i dodajte samo
`definition.activate` i `effect.write`.

```sh
cerebro definitions rights replace user.vozila 1 definition.read definition.edit effect.read definition.activate effect.write
cerebro definitions activate predlog.json
cerebro definitions rights show user.vozila --json
```

Aktivacija traži zasebnu potvrdu. Proverite prostor, ID, reviziju definicije,
razliku i SHA-256 pomoću `diff` pre aktivacije. Posle izmene predloga, prava ili zaštićenog stanja ponovite
pregled i potvrdu. Po uspehu je aktivna definicija 1, a revizija prava je 2
sa pet prava. Nijedno pravo za rad sa zapisima nije potrebno za ovaj postupak.

### Suzite prava, pa ih opozovite

```sh
cerebro definitions rights replace user.vozila 2 definition.read effect.read
cerebro definitions export user.vozila aktivna.json
cerebro definitions rights revoke user.vozila 3
cerebro definitions rights show user.vozila --json
```

Prvom potvrdom ostaju samo dva prava potrebna za izvoz aktivne definicije.
Revizija prava je 3. Fajl `aktivna.json` treba da odgovara fajlu `predlog.json`.
Prazan spisak uz `replace` je greška. Za opoziv svih prava posebno potvrdite
`revoke`. Očekujte reviziju prava 4 i prazan niz. Novi izvoz u drugi fajl
sada daje `operation_unavailable`. Ponovni opoziv praznog skupa daje
`rights_already_empty` i ne menja reviziju. Definicije, zapisi i veze ostaju
sačuvani. Promena prava ne uključuje isključen modul. Ove komande ne služe
za rad sa zapisima.

### Dodajte opciono polje i izvezite reviziju

Ako nastavljate posle opoziva, koristite već izvezeni fajl `aktivna.json`.
Za novu aktivaciju ponovo odobrite pet prava. Posle aktivacije zadržite
samo prava potrebna za istoriju i izvoz stare revizije.

```sh
cerebro definitions edit aktivna.json sledeca.json --next --add-field kilometraza:integer
cerebro definitions validate sledeca.json
cerebro definitions rights replace user.vozila 4 definition.read definition.edit effect.read definition.activate effect.write
cerebro definitions diff sledeca.json
cerebro definitions activate sledeca.json
cerebro definitions rights replace user.vozila 5 definition.read effect.read definition.history
cerebro definitions history user.vozila --json
cerebro definitions export user.vozila prva.json --revision 1
```

Izvoz aktivne definicije zahteva `definition.read` i `effect.read`.
Opcija `--next` uvećava broj revizije za jedan. Pregled poredi predlog sa
aktivnom revizijom. Zadržite postojeća polja i operacije. Novo polje mora
imati `"required": false`. Ako je revizija zastarela, izvezite aktivnu
definiciju u novi fajl i ponovite izmenu. Posle potvrde istorija prikazuje
`[1, 2]` u `data.revisions`, a stari zapisi i veze ostaju sačuvani.
`definitions history` prikazuje samo revizije definicije. Istorija i izvoz sa
`--revision` dodatno zahtevaju `definition.history`. Fajl `prva.json`
sadrži samo prvu definiciju, bez zapisa, prava i internih potvrda.
U definiciju i njene napomene nemojte unositi tajne jer se izvoze u celini.

### Privremeno isključite poznatu reviziju

Posle prethodnog koraka revizija prava je 6, a revizija definicije je 2.
Za upravljanje dostupnošću dovoljna su dva prava. Na kraju ih opozovite.

```sh
cerebro definitions rights replace user.vozila 6 module.lifecycle effect.write
cerebro definitions disable user.vozila 2
cerebro definitions enable user.vozila 2
cerebro definitions rights revoke user.vozila 7
```

Potrebna su prava `module.lifecycle` i `effect.write`. Sačuvajte ID i broj
revizije pre isključivanja. Svaku promenu dostupnosti potvrdite posebno.
Dok je modul isključen, sadržaj, istorija i raniji rezultati su nedostupni.
Ponovno uključivanje zahteva isti ID i tačan broj revizije. Isključivanje i
uključivanje čuvaju podatke, veze i prava. Posle poslednjeg opoziva
`rights show user.vozila` prikazuje reviziju prava 8 i prazan skup.

### Čitanje i pretraga zapisa

Koristite prostor u kojem ste [pripremili Recovery](#prva-priprema-i-prvi-zapis).
Modul mora već biti aktivan i uključen. Za sve pozive
koristite isti prostor i pun ID modula.

Svaka komanda zahteva da aktivna definicija deklariše odgovarajuću operaciju
i da za taj modul imate sva prava iz njenog reda.

| Komanda | Operacija | Najmanji skup prava |
| --- | --- | --- |
| `list` | `record.list` | `definition.read`, `definition.use`, `effect.read`, `record.list` |
| `search` | `record.search` | `definition.read`, `definition.use`, `effect.read`, `record.search` |
| `read` | `record.read` | `definition.read`, `definition.use`, `effect.read`, `record.read` |

Za otvaranje rezultata potrebno je i pravo za `read`. Proverite dodeljena
prava komandom `cerebro definitions rights show demo.apiary`. Čitanje ne
traži potvrdu, ne dodeljuje prava, ne aktivira modul i ne menja podatke.
Promene prava zahtevaju posebnu potvrdu vlasnika. Samo odobrenje prava
`record.search` ne dodaje pretragu u definiciju. Podrazumevani nacrt iz
`definitions draft` deklariše listanje i čitanje, ali izostavlja pretragu.

U primeru modul `demo.apiary` na reviziji 1 deklariše sve tri operacije.
Zapisi imaju naziv `label`, datum pregleda `inspection`, logičko polje
`occupied` i opcioni broj `honey_kg` koji dopušta `null`. „Košnica A“ ima
0 kg, „Košnica B“ 2,5 kg, „Košnica C“ 5 kg, a „Rezerva“ 5 kg.

```sh
cerebro definitions records list demo.apiary --limit 1
cerebro definitions records list demo.apiary --filter 'occupied:eq:true'
cerebro definitions records list demo.apiary --filter 'label:eq:"Košnica B"'
cerebro definitions records search demo.apiary 'Košnica'
cerebro definitions records search demo.apiary 'Košnica' --filter 'honey_kg:gte:2.5' --limit 1 --json
```

Pretraga traži doslovan tekst dužine 1–256 znakova u tekstualnim vrednostima
polja na prvom nivou i razlikuje velika i mala slova. Poslednja komanda
primenjuje oba uslova pre podele na stranice.
Prikazuje jednu od košnica B i C, a vrednost `data.next_offset` je 1.
„Rezerva“ nema traženi tekst, a A ima premalo meda. Redosled zavisi od
ID-eva zapisa. Za drugu stranicu zadržite iste uslove i prenesite pomak.
Opcijom `--revision` možete zahtevati da i dalje važi ista revizija definicije
iz `data.revision`.

```sh
cerebro definitions records search demo.apiary 'Košnica' --filter 'honey_kg:gte:2.5' --limit 1 --offset 1 --revision 1 --json
```

Druga stranica sadrži preostalu košnicu i `"next_offset": null` za kraj.
U običnom prikazu pratite `Next offset` ili poruku `End of results.` Podrazumevano
je `--limit 25` (1–100) i `--offset 0` (0–1.000.000). Svaki poziv ponovo
proverava pristup i čita trenutno stanje. Ako se zapisi promene između
stranica, krenite od početka.

Za otvaranje kopirajte celu vrednost `Reference` iz liste ili pretrage.
U JSON odgovoru uzmite `data.items[0].reference`. Pokrenite sledeću naredbu
ljuske, nalepite tu vrednost u terminal i pritisnite Enter.

```sh
read -r ref
```

Zatim otvorite zapis.

```sh
cerebro definitions records read "$ref" --json
```

Referenca ima oblik `MODUL:ID_ZAPISA`. Ne koristite Graph polje `entity_ref`.
U `data.record` dobijate trenutni zapis sa istom referencom i poljima.
Bez `--revision` važi trenutno aktivna definicija. Revizija definicije pod
kojom je zapis sačuvan (`definition_revision`) može biti starija.

Za `list` i `search` možete zadati samo jedan `--filter 'POLJE:OP:JSON'`
za polje na prvom nivou.
`eq` prihvata tekst, datum, ceo ili drugi broj, logičku vrednost i `null`
gde ga definicija dozvoljava. Uslov `'honey_kg:eq:null'` pronalazi samo
izričito upisan `null`. Zapisi bez tog polja se izostavljaju. Za datum koristite npr.
`'inspection:eq:"2026-01-02"'`. Poređenja `lt`, `lte`, `gt` i `gte` znače
manje, manje ili jednako, veće i veće ili jednako i važe samo za brojeve.
JSON vrednosti `"5"`, `5` i `true` imaju različite tipove. Spoljašnji
jednostruki navodnici čuvaju unutrašnje dvostruke navodnike u terminalu.

Prazan rezultat je uspeh (`No results.`, izlazni kod 0, `data.items` je
`[]`). Greška ima nenulti izlazni kod i uz `--json` daje `"status": "error"`
na standardnom izlazu za greške. Za `operation_unavailable` proverite prostor,
ID, dostupnost, deklaraciju i prava. Za `record_not_found` ponovo pronađite
zapis u istom prostoru. Za `invalid_arguments` proverite referencu, tip i
naziv polja, ponavljanje filtera i granice. Posle
`definition_revision_conflict` proverite aktivnu definiciju i ponovite upit
od prve stranice.

### Unos, izmena i premeštanje u korpu

Primer pratite kao lokalni vlasnik u istom registrovanom prostoru. Za novi
prostor prvo [pripremite Recovery](#prva-priprema-i-prvi-zapis). Po potrebi stavite
`--workspace IME` ili `-d /putanja/do/prostora` ispred `definitions` u svakoj
komandi. Upis ne uključuje isključen modul i ne dodeljuje prava.

#### Pripremite novi primer

Izaberite slobodan ID. Primer pretpostavlja da za `user.garaza` nema
definicije ni ranijih odobrenja i da još ne postoji fajl `garaza.json`.

```sh
cerebro definitions rights show user.garaza --json
cerebro definitions draft user.garaza garaza.json
```

Očekujte `rights_revision` 0 i prazan skup prava. Početni nacrt deklariše
`record.create`, `record.read` i `record.list`. U uređivaču teksta zamenite
samo vrednosti ključeva `fields` i `operations` u nacrtu kao u ovom odlomku.
Sačuvajte ostale ključeve i reviziju 1.

```json
{
  "fields": {
    "label": {"type": "string"},
    "boja": {"type": "string", "required": false, "nullable": true}
  },
  "operations": [
    {"id": "record.create", "contract_version": 1},
    {"id": "record.read", "contract_version": 1},
    {"id": "record.list", "contract_version": 1},
    {"id": "record.update", "contract_version": 1},
    {"id": "record.delete", "contract_version": 1}
  ]
}
```

Proverite nacrt, odobrite prava za aktivaciju i posebno potvrdite definiciju
posle pregleda. Zatim zamenite prava za aktivaciju pravima za unos, čitanje
i izmenu. Svaki `replace` zamenjuje ceo skup i traži novu potvrdu. Broj iza
ID-a modula je trenutna revizija prava iz `rights show`.

```sh
cerebro definitions validate garaza.json
cerebro definitions rights replace user.garaza 0 definition.read definition.edit definition.activate effect.read effect.write
cerebro definitions activate garaza.json
cerebro definitions rights replace user.garaza 1 definition.read definition.use effect.read effect.write record.read record.create record.update
```

Sada je revizija prava 2, a aktivna revizija definicije 1. Svaki upis zahteva
da je odgovarajuća operacija deklarisana u aktivnoj definiciji i da su za
taj modul odobrena sva prava iz njenog reda.

| Komanda | Operacija | Najmanji skup prava |
| --- | --- | --- |
| `create` | `record.create` | `definition.read`, `definition.use`, `effect.write`, `record.create`, `effect.read`, `record.read` |
| `update` | `record.update` | `definition.read`, `definition.use`, `effect.write`, `record.update`, `effect.read`, `record.read` |
| `delete` | `record.delete` | `definition.read`, `definition.use`, `effect.write`, `record.delete` i lična komanda u terminalu |

Unos i izmena vraćaju sadržaj zapisa i zato zahtevaju i prava čitanja.
Za samostalnu komandu `read` potrebna je i deklaracija `record.read`.

#### Sačuvajte zahtev i napravite zapis

**Pre slanja** odaberite nov `--request-id` za svaku nameravanu promenu.
Koristite 1–128 znakova iz skupa `A-Z`, `a-z`, `0-9`, `_` i `-`. Sačuvajte
ID, izabrani prostor i tačnu komandu na privatnom mestu. Ako se odgovor
izgubi, proverite stanje prema uputstvu za prekid ispod. Ne unosite tajne u argumente
komande jer mogu ostati u istoriji terminala.

```sh
cerebro definitions records create user.garaza --revision 1 --request-id garaza-01 --fields '{"label":"Kombi","boja":"bela"}'
```

Očekujte `Reference` oblika `user.garaza:ID_ZAPISA`, verziju 1 i oba polja.
Uz `--json` koristite `data.record.reference`, `data.record.version` i
`data.request_id`. Pokrenite `read -r ref` u ljusci, nalepite celu vrednost
`Reference` bez naziva polja i pritisnite Enter. Zatim proverite zapis.

```sh
cerebro definitions records read "$ref" --json
```

Za `--revision` uzmite aktivnu reviziju iz `data.revision`. Za `--version`
uzmite verziju zapisa iz `data.record.version`. Polje
`data.record.definition_revision` označava reviziju pri poslednjem upisu
i može biti starije od aktivne revizije.

#### Izmenite samo boju

```sh
cerebro definitions records update "$ref" --revision 1 --version 1 --request-id garaza-02 --fields '{"boja":null}' --json
cerebro definitions records read "$ref"
```

Očekujte istu referencu, verziju 2, `label` i dalje „Kombi“ i `boja` sa
vrednošću `null`. Uz `--fields` navedite jedan JSON objekat bez ponovljenih
ključeva. Za unos navedite sva obavezna polja. Za izmenu navedite bar jedno
polje. Izostavljena polja ostaju kakva su bila. Ako menjate ugnježdeni
objekat, šaljete celu novu vrednost tog polja. Opciono polje može da se
izostavi, a eksplicitni `null` je dozvoljen samo ako ga tip prihvata.
Poštujte tipove iz definicije. Na primer, `5`, `"5"` i `true` su različite
vrednosti. Celi brojevi moraju da stanu u 64 bita sa znakom. Decimalni
broj mora da zadrži istu vrednost kada se ponovo ispiše kao JSON.
Datum unesite kao `"2026-12-21"`. Nepoznata polja, pogrešni
tipovi i ponovljene opcije upisa daju `invalid_arguments`.

#### Premestite verziju 2 u korpu

Najpre proverite sadržaj i verziju. U ovom primeru sledećom promenom prava
ostavljate samo prava za premeštanje u korpu, bez čitanja sadržaja.

```sh
cerebro definitions rights replace user.garaza 2 definition.read definition.use effect.write record.delete
cerebro definitions records delete "$ref" --revision 1 --version 2 --request-id garaza-03 --json
```

Promenu prava potvrdite sa `yes`. Pre komande za korpu proverite prostor,
referencu, reviziju modula, verziju zapisa i ID zahteva. Tačna lična komanda
odmah premešta jedan zapis u korpu. Nema dodatnog pitanja ni opcije `--yes`.
Promena prava ili zaštićenog stanja tokom provere može da izazove
`confirmation_required`. Prvo ponovo proverite cilj. Za ponavljanje istog
zahteva koristite isti ID i iste argumente.

Pri uspehu očekujte `data.deleted` jednako `true`, `data.destination`
jednako `Trash` i `data.expected_version` 2. Zapis se više ne prikazuje u
listi ni pretrazi. Komanda ga ne briše trajno i ne služi za vraćanje iz
korpe. Da biste proverili ishod, zamenite prava za korpu pravima za čitanje.

```sh
cerebro definitions rights replace user.garaza 3 definition.read definition.use effect.read record.read
cerebro definitions records read "$ref"
```

Očekujte `record_not_found`. Ako ste završili sa primerom, možete zasebno
potvrditi `cerebro definitions rights revoke user.garaza 4`.

#### Ako odgovor izostane ili se stanje promeni

- Ako izostane odgovor, upis je možda već sačuvan. **Ne ponavljajte upis
  naslepo.** Zaustavite druge izmene i sačuvajte komandu, ID zahteva i
  poruku o grešci. Proverite sadržaj pomoću `notes get` ili `definitions records read`.
  Za pregled snimaka pokrenite `cerebro recovery list --workspace-id UUID`. Umesto `UUID`
  unesite ID prostora iz inicijalizacije.
- Ako je zaštita prekinuta, proverite uzrok i iz korena istog prostora
  pokrenite `cerebro recovery reprotect --workspace "$PWD"`. Komanda štiti
  zatečeno stanje bez ponavljanja upisa. Sačuvajte vraćeni `generation_id`.
  Vrednost `source_unchanged` znači da je sadržaj ostao isti, a
  `source_changed` da se promenio. `publication_pending` označava završetak
  ranije započetog objavljivanja snimka. Proverite konkretan rezultat upisa
  čitanjem. Ako provera ne uspe ili dokazi nedostaju, sačuvajte prostor
  i Recovery katalog za stručni pregled. Ne menjajte interne fajlove.
- Tek posle provere zaštite, za potvrdu ishoda zahteva za korisnički zapis
  koristite istu komandu sa istim ID-em, modulom, revizijom, poljima i
  prvobitnom verzijom. Za korpu ponovo proverite cilj pre izvršavanja. Ovo pravilo ne važi
  za pravljenje beleške. Prvo proverite da li ona već postoji.
  Posle vraćanja starije generacije, ID-evi zahteva iz odbačenih promena
  ostaju blokirani. Za `request_conflict` proverite raniji zahtev i sadašnje
  stanje. Isti ID se ne može koristiti za drugi sadržaj u istom modulu.
- Za `definition_revision_conflict` proverite novu aktivnu definiciju. Za
  `record_revision_conflict` ponovo pročitajte zapis. Tek posle pregleda
  odlučite o novoj promeni sa novim ID-em. Stari zahtev ne vraća zastareli
  sadržaj. Ako je zapis već u korpi, čitanje daje `record_not_found`.
- Posle opoziva potrebnih prava ili isključenja modula ni ponavljanje
  ne otkriva raniji sadržaj. Za `operation_unavailable` proverite prostor,
  tačan ID, dostupnost, deklaraciju i trenutna prava.

#### Granice komandne linije

`definitions export` čuva samo definiciju. Recovery štiti zapise u sklopu
celog prostora. Provera potpunosti generacija, vraćanje deklarativnih
podataka, pregled verzija pojedinačnog zapisa i provera njegovih veza u
Graph sistemu obavljaju se interno. Grupa `definitions` nema komande za te
postupke.

Interno vraćanje zahteva zasebno odobrenje vlasnika i zaustavljene procese
prostora. Moguće je samo na izvornoj putanji ako prostor tamo više ne postoji.
Podržana je jedna linija oporavka. Može se ponoviti samo isti potvrđeni
zahtev za vraćanje. Ne uklanjajte postojeći prostor radi vraćanja.

[Nazad na priručnik](README.sr.md)
