# Veze između kontakata

U razvojnoj verziji **1.0.0a5 sa izmenom UX009** novi, prazan radni prostor
dobija svoj rečnik sa 20 tipova veza. Primer važi za novu šemu Contacts v10.
Postojeće instalacije i stari podaci nisu obuhvaćeni. Ako program traži
pripremu starog prostora, stanite. Za nadogradnju i tumačenje starih veza
potrebna je posebna odluka.

Komande pokrenite iz izabranog, već inicijalizovanog probnog prostora sa
uključenim modulom Contacts i odgovarajućim pravima. Izostavite `--json`
za čitljiv prikaz. Na stvarnim podacima ove komande bi menjale postojeće
veze i pravila. Pratite stvarne brojeve iz odgovora.

## Prvo proverite rečnik i obe osobe

```sh
cerebro contacts relations types --json
cerebro contacts create --name Ari --surname Example --json
cerebro contacts create --name Morgan --surname Sample --json
cerebro contacts list
cerebro contacts relations list 1 --target-id 2 --json
cerebro contacts relations list 2 --target-id 1 --json
```

Prva komanda prikazuje tipove, nazive, smerove, dodatne nazive i pravila
isključivanja. Lista kontakata prikazuje kolone `ID`, `Name` i `Surname`.
Ako su ID-jevi osoba 1 i 2, za oba smera očekujte praznu listu veza.
Ako se razlikuju, svuda ih zamenite brojevima iz polja `contact.id`.
Isto ime ne dokazuje da su dve osobe isti kontakt.

## Dodajte nezavisne uloge

```sh
cerebro contacts relations add 1 2 "good friends" --json
cerebro contacts relations add 2 1 prijatelj --json
cerebro contacts relations add 1 2 colleague --json
cerebro contacts relations list 1 --target-id 2 --json
cerebro contacts relations list 2 --target-id 1 --json
```

Očekujte dve aktivne veze u oba smera. `friend`, `good friend`, `good friends`,
`prijatelj` i `dobri prijatelji` znače isto. Druga komanda zato ne otvara
novi period prijateljstva. Osobe mogu biti i kolege. Veza sa samim sobom
nije dozvoljena. Veze u Contacts ne stvaraju automatski veze u Graph-u.

## Promenite samo ono što se promenilo

Ako je jasno da su prijatelji sada u emotivnoj vezi, zamenite samo
prijateljstvo. Obično dodavanje `romantic_partner` ili `spouse` dok postoji
prijateljstvo biće odbijeno. Ako je neko rekao samo „partneri“, prvo
razjasnite da li je reč o poslu ili emotivnoj vezi. Asistentu je jasna
odluka dovoljna za traženu zamenu. Uputstvo ne garantuje ponašanje modela.

U prethodnom ispisu pronađite `id` u redu za `friend` u nizu `relationships`.
U primeru je to 1. **To je broj veze.** Proverite ga i kada je isti kao broj
nekog kontakta. Komanda odmah izvršava promenu ako očekivana veza još važi.

```sh
cerebro contacts relations replace 1 2 friend romantic_partner --expected-id 1 --json
cerebro contacts relations list 1 --target-id 2 --json
```

Uloge su sada `colleague` i `romantic_partner`. Datum početka emotivne veze
je nepoznat. Za isti par ne mogu istovremeno da važe `romantic_partner` i
`spouse`. Komanda `add` odbija dodavanje druge uloge i čuva postojeću vezu.
Ovo pravilo ne može da se ukine izmenom pravila isključivanja. Ako je korisnik
naveo datum sklapanja braka, unesite ga pri zameni. Ovde je ID emotivne veze 3.

```sh
cerebro contacts relations replace 1 2 romantic_partner spouse --expected-id 3 --event-date 2025-06-17 --json
cerebro contacts relations list 2 --target-id 1 --json
cerebro contacts find --relation 1 --relation-type romantic_partner --json
cerebro contacts relations history 1 --target-id 2 --json
```

Kolege su ostale kolege. Pretraga partnera nalazi i bračnog partnera,
samo jednom. Istorija čuva završene periode. `recorded_at` i `ended_at`
govore o vremenu upisa, a `event_date` i `end_event_date` o poznatim
datumima događaja. Nepoznat datum ostaje prazan. Nemojte računati trajanje
na osnovu vremena upisa. Posle sukoba zbog zastarelog ID-ja ponovo pročitajte
obe strane i proverite da li tražena promena i dalje ima smisla.

**Pažnja pri zameni cele liste.** `contacts update ID --relations` zamenjuje
sve veze kontakta. Izostavljene veze prestaju da važe na obe strane.
`contacts remove-relation A B` završava sve veze tog para. Za jednu ulogu
upotrebite `relations add`, `replace` ili `end`.

## Smer veze

```sh
cerebro contacts create --name Sky --surname Sample --json
cerebro contacts create --name Robin --surname Sample --json
cerebro contacts relations add 4 3 parent --json
cerebro contacts relations list 4 --target-id 3 --json
cerebro contacts relations list 3 --target-id 4 --json
cerebro contacts find --relation 3 --relation-type parent --json
```

Robin (4) je roditelj, a Sky (3) dete. Prvi ID opisuje čiju ulogu unosite.
Proverite `display_name` i `direction`. Obrnuti smer istog tipa označava se
sa `inverse:parent`. Pretraga vraća Robina jer filter opisuje ulogu pronađene
osobe. Ako želite da zabeležite ulogu učenika, izaberite `inverse:teacher`
ili `inverse:mentor` prema stvarnom odnosu. Sama reč „učenik“ nije dovoljna.
Iz imena se ne izvode pol, srodstvo ni druge veze.

## Dopunite rečnik

Nepoznat tip se odbija. Najpre proverite da li tip već postoji pod drugim
nazivom. Za novi tip tražite odluku korisnika. Ako je odobrena nova uloga
za članove čitalačkog kluba, možete je uneti ovako.

```sh
cerebro contacts relations register book_club "Book club member" --json
cerebro contacts relations alias book_club "Reading companion" --json
cerebro contacts relations add 1 3 "Reading companion" --json
cerebro contacts relations rename book_club "Čitalački klub" --json
cerebro contacts relations retire book_club --json
cerebro contacts relations list 1 --target-id 3 --json
cerebro contacts relations types --json
```

ID `book_club` ostaje isti. Za ID koristite malo englesko slovo na početku,
zatim mala engleska slova, cifre i donju crtu, ukupno do 64 znaka.
Naziv može sadržati domaća slova. Pri registraciji dodajte `--inverse NAZIV`
ako uloge imaju različite nazive po smerovima. Za dodatni naziv obrnutog
smera koristite `alias` sa `--inverse`. Razlike u veličini slova i razmacima
ne omogućavaju da istim nazivom označite dve uloge. Povučen tip ostaje
vidljiv uz postojeće veze i u istoriji, ali se ne može dodeliti novoj vezi.

## Proverite novo pravilo pre uključivanja

Sledeći primer služi samo za probu. Predlažemo da se uloge kolega i bračnih
partnera međusobno isključuju. To nije početno pravilo.

```sh
cerebro contacts relations propose colleague spouse --json
cerebro contacts relations preview 1 --json
```

Ovde je `proposal_id` jednak 1. Pregled prikazuje sukob za kontakte 1 i 2.
Prethodna pravila ostaju na snazi. Pregled ne daje ovlašćenje za menjanje
veza. Ako korisnik izričito odluči da je odnos kolega završen, proverite
njegov ID (u primeru 2) i završite samo tu ulogu.

```sh
cerebro contacts relations list 1 --target-id 2 --json
cerebro contacts relations end 1 2 colleague --expected-id 2 --json
cerebro contacts relations preview 1 --json
```

Kada je niz `conflicts` prazan i korisnik je odobrio uključivanje pravila,
zamenite `REVISION` brojem `revision` iz poslednjeg pregleda.

```sh
cerebro contacts relations activate 1 --revision REVISION --json
cerebro contacts relations types --json
```

Sada među pravilima očekujte i novi par. Ako se stanje promenilo, ponovite
pregled i procenite posledice pre aktivacije. Za predlog ukidanja pravila
koristite `propose` sa `--allow`, pa isti postupak pregleda i aktivacije.

## Šta se prenosi u drugi prostor

CSV i JSON služe za prenos aktivnih kontakata i veza među njima. Odredište
mora da poznaje odgovarajuće aktivne tipove i smerove. Proverite ih pre
uvoza. Neuspešan uvoz ne upisuje deo grupe kontakata. Rečnik, istorija i
datumi događaja se ne prenose. Izvoz ne zamenjuje zaštićenu kopiju prostora.
