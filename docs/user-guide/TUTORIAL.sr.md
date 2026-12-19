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

[Nazad na priručnik](README.sr.md)
