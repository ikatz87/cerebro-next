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

## Korisnički moduli iz terminala

**D2d.1 je razvojna verzija koja čeka proveru na VM-u.** Primer možete da
pratite bez AI asistenta. Radite kao lokalni vlasnik u tekućem registrovanom
prostoru. Za izbor drugog prostora stavite `-d /putanja/do/prostora` ispred
`definitions`. Relativna imena fajlova odnose se na direktorijum terminala.
Za pomoć koristite `cerebro definitions --help`. Dodajte `--json` na kraj
komande za strukturisan odgovor.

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

### Pregledajte razliku i aktivirajte definiciju

Potreban je prostor sa već pripremljenom zaštitom deklarativnih modula
u okviru Recovery sistema. Lokalni vlasnik mora prethodno da odobri prava
za tačan ID, čak i pre prve aktivacije. D2d.1 ne nudi javnu dodelu prava.
Bez odobrenja očekujte `operation_unavailable`. Ista poruka može da znači
da je modul nedostupan. Za drugi ID potrebna su posebna prava.

```sh
cerebro definitions diff predlog.json
cerebro definitions activate predlog.json
```

Za pregled su potrebna prava `definition.read`, `definition.edit` i
`effect.read`. Aktiviranje zahteva i `definition.activate` i `effect.write`.
Prvi pregled prikazuje celu novu definiciju. Pri aktiviranju proverite
prostor, ID, reviziju, razliku i SHA-256. Prepišite tačan odgovor prikazan
uz zahtev za potvrdu u istom terminalu. Prazan unos, prekid ulaza ili
drugi odgovor otkazuju radnju. U JSON režimu zahtev stiže na standardni
izlaz za greške, a rezultat na standardni izlaz. Posle izmene predloga,
prava ili zaštićenog stanja ponovite pregled i potvrdu. Uspeh znači da
je revizija 1 aktivirana uz zaštitu Recovery sistema.

### Dodajte opciono polje i izvezite reviziju

```sh
cerebro definitions export user.vozila aktivna.json
cerebro definitions edit aktivna.json sledeca.json --next --add-field kilometraza:integer
cerebro definitions validate sledeca.json
cerebro definitions diff sledeca.json
cerebro definitions activate sledeca.json
cerebro definitions history user.vozila --json
cerebro definitions export user.vozila prva.json --revision 1
```

Izvoz aktivne definicije zahteva `definition.read` i `effect.read`.
Opcija `--next` uvećava broj revizije za jedan. Pregled poredi predlog sa
aktivnom revizijom. Zadržite postojeća polja i operacije. Novo polje mora
imati `"required": false`. Ako je revizija zastarela, izvezite aktivnu
definiciju u novi fajl i ponovite izmenu. Posle potvrde istorija prikazuje
`[1, 2]`, a stari zapisi i veze ostaju sačuvani. Istorija i izvoz sa
`--revision` dodatno zahtevaju `definition.history`. Fajl `prva.json`
sadrži samo prvu definiciju, bez zapisa, prava i internih potvrda.
U definiciju i njene napomene nemojte unositi tajne jer se izvoze u celini.

### Privremeno isključite poznatu reviziju

```sh
cerebro definitions disable user.vozila 2
cerebro definitions enable user.vozila 2
```

Potrebna su prava `module.lifecycle` i `effect.write`. Sačuvajte ID i broj
revizije pre isključivanja. Svaku promenu dostupnosti potvrdite posebno.
Dok je modul isključen, sadržaj, istorija i raniji rezultati su nedostupni.
Ponovno uključivanje zahteva isti ID i tačan broj revizije. Podaci, veze i
prava se čuvaju. Ove komande ne nude trajno brisanje ni rad sa zapisima.

[Nazad na priručnik](README.sr.md)
