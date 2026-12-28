# Kako asistent proverava ceo zahtev

UX008 je razvojna izmena za verziju 1.0.0a5. Nezavisna provera na VM-u
tek predstoji. Komanda `cerebro skill` prikazuje uputstvo na engleskom. Asistent
koji ga koristi treba da proveri svaku traženu stavku. CLI ne upravlja
razgovorom, ne pokreće asistenta i ne vodi posebnu evidenciju zahteva.

## Primer sa dva kontakta i beleškom

U izabranom probnom prostoru zadajte sledeći zahtev sa izmišljenim podacima.

> Sačuvaj kontakte Ari Primer i Mina Uzorak. Poveži ih kao kolege.
> Sačuvaj belešku „Proba“ sa tačnim tekstom „Rok je 7. maj.“
> Upiši poslovnu adresu e-pošte za Minu. Mina je rođena u Nišu.

Kada kanal to omogućava, pre rada očekujte kratak numerisani plan za
kontakte, vezu, belešku i adresu. U odgovoru ostaju isti brojevi. Ako kanal
dozvoljava samo završni odgovor, u njemu dobijate spisak sa ishodima.
Za jednostavno pitanje dovoljan je kratak odgovor.

U praznom prostoru sa potrebnim pravima očekivan je ovakav ishod.

1. **Provereno** — Ari i Mina imaju po jedan zapis. Asistent je pročitao
   oba zapisa po ID-ju i proverio imena i prezimena.
2. **Provereno** — u oba kontakta vidi se veza `colleague` sa ID-jem
   druge osobe. Ime u tekstu beleške samo po sebi ne pravi vezu.
3. **Provereno** — sačuvana je jedna beleška „Proba“. Proveren je ceo
   tekst, uključujući tačku. Nisu dodati zadatak ni događaj u kalendar.
4. **Čeka podatak** — koju poslovnu adresu treba upisati za Minu?

Mesto rođenja je ovde samo kontekst. Ne određuje grad stanovanja i ne
odobrava dodatni upis. Lična adresa ne popunjava polje za poslovnu adresu.
Ako ste samo pitali da li postoji poslovna adresa, potvrđeno odsustvo je
potpun odgovor. Ako ste tražili upis, stavka 4 ostaje otvorena.

Odgovorite „Za stavku 4 upiši mina@primer.invalid“. Asistent ponovo proverava
tačan kontakt i postojeću vrednost, menja samo poslovnu adresu i čita rezultat.
Ako se cilj promenio, traži razjašnjenje. Kada ponovite ceo zahtev, već
ispunjene stavke ne prave nove kontakte, veze ili beleške. Ako asistent već
vodi odobrenu evidenciju slučaja, ishod povezuje sa stavkom 4 bez ponovnog
kopiranja privatnih podataka. Bez prethodnog razgovora može da zatraži
samo podatke potrebne da prepozna otvorenu stavku.

Kod dve osobe istog imena navedite ID ili jedan podatak koji ih razlikuje.
Ako je modul nedostupan ili nedostaje dozvola, pogođena stavka je
**blokirana**. Ostale nezavisne i odobrene stavke mogu da se završe.
Odbijena radnja je **otkazana**. Posle prekida asistent prvo proverava šta
je sačuvano. Bez dokaza o rezultatu ne bi smeo da prijavi potpun uspeh.

## Kako proveriti podatke i sintaksu

Za detalje o jednom modulu koristite sledeće komande po potrebi.

```sh
cerebro capabilities --module contacts --schema --json
cerebro capabilities --module notes --schema --json
```

U inicijalizovanom prostoru potražite `modules[0].commands`. Stavka
`command` sadrži delove komande posle `cerebro`. Polje `usage` pokazuje
redosled, a `parameters` argumente i opcije. `required` označava obavezni
unos u komandnoj liniji. `choices` navodi ponuđene vrednosti kada postoje.
Pročitajte i `prerequisites` ili `request_schema` ako su prisutni. Za novu
belešku potreban je naslov i tačno jedan od načina unosa teksta,
`--content` ili `--content-stdin`. U modulima Forge i Workflows oznaka
`required_for_request` znači da `--request` mora da sadrži obavezna JSON
polja za tu operaciju. Polje `json` označava podršku za `--json`.
Za tačno čitanje koristite odgovarajući unos iz `retrieval` ako postoji.

U primeru zamenite broj 15 stvarnim ID-jem kontakta, a UUID punim
identifikatorom beleške iz tog prostora.

```sh
cerebro contacts get 15 --json
cerebro notes get UUID --view full --json
```

Proverite `contact.business_email`, `contact.relations` i `data.content`.
Kratak spisak ili pregled teksta može da izostavi polja. Za traženu Graph
vezu proverite oba kraja, tip, smer i aktivnost pomoću
`cerebro graph relations get RELATIONSHIP_UID --json`. Veza između kolega
iz primera pripada modulu Contacts.

## Granice i odobrenja

- U poznatom privatnom lokalnom prostoru asistent jednom na početku
  razgovora proverava `cerebro user`. Ako veza nedostaje i bitna je za
  zahtev, može da vam ponudi [lično podešavanje](USER.sr.md). Komandu
  `cerebro user setup` i potvrdu obavljate sami. Veza ne potvrđuje ko piše
  i ne daje veća prava.
- Bez `--schema` ostaje dosadašnji prikaz. `--details` menja prikaz za
  ljude. Za detaljnu šemu lokalnog CLI-ja potrebni su `--module` i `--json`.
  MCP ima svoje šeme i dozvole. Korisnički moduli prikazuju samo trenutno
  dozvoljene komande. Isključeni modul ne nudi rad sa zapisima.
  `calendar now` je dostupan i bez inicijalizovanog kalendara.
- Prikaz proverava metapodatke. Ne čita lične zapise niti proverava
  ispravnost sadržaja baze. Dodatna pravila i potvrde važe pri izvršenju.
  Za promene dostupnosti i potrebne odluke u terminalu obratite se vlasniku.
- Lokalno prilagođena uputstva modula ostaju sačuvana. Novi primeri su u
  početnim uputstvima za sveže prostore. Nacrti u modulu Learning ne postaju
  aktivna uputstva bez posebnog odobrenja.
