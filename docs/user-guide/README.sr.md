# Korisnički priručnik za Cerebro

Ovde počinje korisnički priručnik za rad sa Cerebrom. Za postavljanje i
referencu komandi pogledajte [glavni README](../../README.md).

- [Forge i Workflows](TUTORIAL.sr.md) objašnjavaju kako da odaberete alat,
  složite tok i pregledate njegove efekte pre potvrde. Tutorijal označava
  razliku između v1, lokalnog prototipa i plana za v2.
- [Kontekstualni saveti](CONTEXTUAL_HINTS.sr.md) opisuju predlog za buduća
  uputstva koja se pojavljuju tokom korišćenja.
- [Korisnički moduli iz terminala](TUTORIAL.sr.md#korisnički-moduli-iz-terminala)
  obuhvataju pripremu zaštite, JSON nacrte, prava, aktivaciju, istoriju definicija i rad sa zapisima.

**Workflows i moduli u verziji 1.0.0a5.** Postojeće tokove sa Forge alatima
koristite kao i do sada. Interna provera E1 može da proveri, na primer, da li
rezultat proračuna za izabrani materijal pokriva sva obavezna polja novog
zapisa o topljenju. Dobija se samo predlog. Provera ne čita zapise, ne pokreće
alate, ne upisuje podatke i ne daje odobrenja.

**E2 je interna razvojna podrška bez javne komande.** Podrazumevana je provera
bez izvršavanja. Za ručno izvršavanje potrebni su važeća prava i odobrenje
za tačan profil, radni prostor, reviziju i otisak plana. Svaki Forge alat
mora biti posebno odobren. Isti tok može ponovo da pročita masu izabranog
materijala i kroz tri alata vrati novi trošak posle promene mase. Tok koji
predlaže upis, uključujući čuvanje topljenja, odbija se pre čitanja.

Tok može i bez skripte da prebroji zauzete košnice po filteru korisničkog
modula ili sve aktivne kontakte. Prazna lista daje nulu. Uskraćen pristup,
prekoračenje ograničenja i otkrivena nedoslednost prekidaju izvršavanje bez
rezultata. Stranice se čitaju redom od početka. Istovremene izmene mogu
uticati na zbir jer sve stranice nemaju zajednički snimak podataka.
E2 ne čuva tokove, odobrenja, istoriju ni rezultate.

**E3.1 je interna proba u privatnom sintetičkom radnom prostoru, bez javne
komande.** Podrazumevano se proverava samo plan. Prvo odobrite tačan
plan. Priprema tada čita izabrani zapis iz modula Materijali i pokreće tri
zasebno odobrena Forge alata. Pregled prikazuje odredište Topljenja i tačna
polja, na primer trošak 57. Tek drugom potvrdom, za taj konkretan predlog,
nastaje jedan novi zapis bez ponovnog računanja ili ručnog unosa rezultata.

Ako odgovor izostane, ponovite isti potvrđeni zahtev sa istim ključem.
Uz važeća prava dobijate isti zapis. Ako ishod nije poznat ili je pristup
uskraćen, izostanak odgovora ne znači da upisa nije bilo. Novi obračun sa
istim vrednostima zahteva novi pregled, ključ i potvrdu. Posle promene izvora,
plana, alata ili revizije odredišta ponovo pregledajte i potvrdite predlog.
Podržan je samo jedan završni upis u drugi omogućeni korisnički modul.
Registrovani radni prostori i puna integracija sa oporavkom nisu deo E3.1.

**E3.2 je interna podrška u izvornom kodu 1.0.0a5, bez nove komande.**
Radni prostor mora biti registrovan, sa pripremljenom zajedničkom zaštitom
Recovery. U razvojnoj proveri pouzdani lokalni domaćin proverava odobrenje
tačne revizije i otiska plana. Za izabrani zapis iz modula Materijali tri
zasebno odobrena alata mogu da izračunaju trošak 57. Pregled pokazuje polja
i odredište, a broj zapisa u modulu Topljenja ostaje isti. Tek posebna
potvrda tog predloga omogućava upis jednog zapisa sa novim identifikatorom.
Ako je modul bio prazan, sada sadrži tačno jedan zapis. Za drugi obračun
potrebni su novi pregled, ključ i potvrda, čak i kada je trošak isti.

Ako se rad prekine ili odgovor izostane, sačuvajte isti ključ zahteva i
referencu na izabrani zapis. Domaćin može uz izvorni plan i njegove veze
da proveri ishod bez ponovnog računanja, unošenja rezultata ili čuvanja
kopije predloga u istoriji. Ako je priprema upisa prekinuta pre objave,
samo isti potvrđeni zahtev može da nastavi započeti upis. Ako je zapis već
upisan, a zaštita još nije potvrđena, istorija prikazuje zapis i označava
da se zaštita čeka. Recovery može da dovrši zaštitu iste operacije. Tek
posle potvrde zaštite rezultat je označen kao zaštićen. Nedostupan ishod
ne dokazuje da upisa nije bilo. Ne pokrećite novi obračun dok se to ne razjasni.

Istorija se proverava po jednom poznatom ključu. Prikazuje prvobitnu
verziju rezultata čak i ako je trošak kasnije izmenjen. Potrebna su važeća
prava za tok i alate i za oba omogućena modula, uključujući pravo na istoriju
oba modula. Opoziv prava sprečava i pregled starog obračuna i ponavljanje
zahteva. Vraćanje snimka ne vraća opozvana prava. Posle izmene izvora
stari obračun možete proveriti u istoriji, ali stara potvrda ne važi za
izmenjeni izvor. Promena zaštićenog stanja pre upisa zahteva novi pregled.
Ako izvorni plan, odgovarajuće definicije, alati ili dokazi nisu dostupni
za proveru, nema prikaza rezultata. Podržan je jedan završni upis u drugi
korisnički modul. Nema spiska svih pokušaja ni servisa za odobravanje.

## Čista instalacija internog BTS paketa

Interni kandidat `1.0.0a5` je u fazi pregleda izvornog koda. Priprema
paketa i provera instalacije na VM tek predstoje. Ilija zasebno odobrava
izvorni kod, paket i probu na VM. Hermes obavlja proveru i instalaciju.
Predviđena je samo jedna verzija na čistom Linux x86_64 sistemu sa glibc
2.34 ili novijim. Ako Cerebro već postoji, stanite i sačuvajte instalaciju
i podatke. Ova proba ne uključuje nadogradnju ni paralelnu instalaciju.

Koristite raspakovani paket iz odobrene isporuke. Od Ilije nezavisnim,
pouzdanim kanalom pribavite očekivani SHA-256 fajla `SHA256SUMS`.
Pre pokretanja skripte proverite ceo paket, uključujući `cerebro-install`,
alatom iz pregledanog izvornog koda prema
[uputstvu za proveru](../testing/NEXT_TESTER_README.md).
Ako bilo šta nedostaje ili se ne poklapa, stanite.

U obrascu zamenite putanju stvarnom apsolutnom putanjom do skripte,
a `OCEKIVANI_SHA256` dobijenom vrednošću od 64 heksadecimalna znaka
malim slovima. Pokrenite jednu komandu kao običan korisnik iz bilo kog
direktorijuma.

```sh
/putanja/do/linux-x86_64/cerebro-install --sha256 OCEKIVANI_SHA256 --human
```

Skripta proverava SHA-256 fajla `SHA256SUMS` pre učitavanja programa iz
paketa i instalira Cerebro bez mreže u `~/.cerebro/app`. Ako korisničke
prečice nisu dostupne na PATH-u, za sistemske prečice preko `sudo` potrebno
je zasebno odobrenje administratora. Ako odobrenje izostane, komande su u
sukobu ili dođe do greške, stanite. Sačuvajte dijagnostiku i privatnu
instalaciju koja može ostati posle neuspešne aktivacije.

Posle uspešne instalacije očekujte da `cerebro --version` prikaže
`1.0.0a5`, a `cerebro-manage status --human` poruku `Application installed.`

### Zasebna inicijalizacija prostora

Tek po odobrenju, u izabranom privatnom probnom direktorijumu pokrenite
`cerebro init`. Proverite apsolutnu putanju i potvrdite sa `Y` samo ako
ceo sadržaj sme da uđe u Recovery. Očekujte ID prostora i pripremljene
ugrađene module. Zaštitu korisničkih modula pripremate posebno.
Pogledajte [uputstvo za inicijalizaciju](../WORKSPACE_INIT.md).

## Drugi način isporuke van interne probe

Instalacija iz Git repozitorijuma je zaseban postupak za drugu granu.
Nemojte je koristiti za probu `1.0.0a5` niti za dodavanje druge verzije.

BTS kandidat čeka nezavisnu proveru. Potrebni su Linux x86_64 sa glibc 2.34
ili novijim, Git, Python 3.12 sa venv podrškom, internet i čist checkout
grane `delivery/bts-installer-001`. Koristite običan `git clone -b
delivery/bts-installer-001` bez ograničavanja istorije ili grana.
Proverite da novi terminali imaju `~/.local/bin` u PATH
pre instalacije. Iz direktorijuma repozitorijuma pokrenite:

```sh
sh ./install.sh --from-git --human
```

Skripta prvo preuzima i proverava tačno određene pakete i privatni Python.
Zatim instalira bez mreže u `~/.cerebro/app`. U novom terminalu sa istim
PATH, `cerebro --version` treba da prikaže instaliranu verziju. Instalacija
ne menja podešavanja terminala ili sistemski Python. Za privatnu instalaciju
koristite navedeni korisnički PATH. Objavljivanje komandnih prečica na nivou
sistema zaseban je korak i zahteva odobrenje administratora. Ako ste već
dobili provereni paket, pogledajte
[uputstvo za instalaciju bez mreže](../INSTALLATION_A5.md).

## Moduli

### Korisnički moduli

**Interni izvorni kod `1.0.0a5` na grani `feature/bts-schema-core`.** Primeri koriste
`cerebro` kao oznaku za CLI iz tog izvora. Dostupnost u instaliranim izdanjima
nije potvrđena. Počnite od `cerebro definitions --help` i
`cerebro definitions records --help`. Lokalni vlasnik u registrovanom
prostoru može da napravi nacrt komandom `cerebro definitions draft user.vozila vozila.json`.
Dobija nov fajl za reviziju 1, bez aktivacije i automatske dodele prava.
Za ID bez ranijih odobrenja `cerebro definitions rights show user.vozila --json`
prikazuje `rights_revision` 0 i prazan niz `rights`.

Komanda `rights list` prikazuje podržana prava. Uz `rights replace` navedite ceo
željeni skup, a uz `rights revoke` opozovite sva prava za taj ID. Svaka promena
traži zasebnu potvrdu. Opoziv čuva podatke.

U zasebnom probnom prostoru posle `cerebro init` pokrenite
`cerebro definitions prepare-recovery` pre pregleda razlike i aktivacije.
Proverite putanju i ID prostora i lično potvrdite prvu pripremu. Recovery
će štititi korisničke module bez dodele prava ili aktivacije. Za svaku
promenu prava i za aktivaciju definicije potrebna je nova potvrda vlasnika.
Posle pripreme automatska zaštita je obavezna za redovne izmene, čak i pre
prve aktivacije. Ako je isključena, izmene u Notes biće odbijene.

Na primer, izmenite belešku u Notes i ovlašćeni zapis u modulu `user.proba`.
Iz korena prostora pokrenite `cerebro recovery snapshot --workspace "$PWD"`. Očekujte
`generation_id` za ceo prostor, uključujući aktivirane definicije, zapise
i veze. Pripremu ne ponavljajte. Ako izostane potvrda upisa, sačuvajte
ID zahteva i proverite stanje pre bilo kakve nove izmene.
Pogledajte [primer od inicijalizacije do prvog zapisa](TUTORIAL.sr.md#prva-priprema-i-prvi-zapis)
i [postupak posle prekida](TUTORIAL.sr.md#ako-odgovor-izostane-ili-se-stanje-promeni).

Vraćanje zajedničkog snimka je interni postupak uz posebno odobrenje
vlasnika i zaustavljene procese. Izvorna putanja mora biti slobodna.
Podržana je jedna linija oporavka po prostoru i ponavljanje samo istog
potvrđenog zahteva. Ne uklanjajte postojeći prostor radi vraćanja.

Lokalni vlasnik može da pregleda postojeće zapise uključenog modula u
registrovanom, zaštićenom prostoru. Na primer, ako `demo.apiary` već postoji
i imate prava za listanje, `cerebro definitions records list demo.apiary --limit 1`
prikazuje najviše jedan zapis, njegovu referencu i sledeći pomak ili kraj liste.
Kopirajte vrednost `Reference` iza `cerebro definitions records read` u istom
prostoru. Za otvaranje je potrebno i pravo `record.read`. Početni nacrt
deklariše samo `record.create`, `record.read` i `record.list`. Za pretragu,
izmenu i korpu dodajte odgovarajuće operacije u definiciju i posebno odobrite
prava. Pogledajte [prava, filtere i rad sa stranicama](TUTORIAL.sr.md#čitanje-i-pretraga-zapisa).

Lokalni vlasnik može da napravi zapis, izmeni odabrana polja i premesti tačnu verziju u
korpu (Trash). Na primer, u pripremljenom modulu iz vodiča pokrenite
`cerebro definitions records create user.garaza --revision 1 --request-id garaza-01 --fields '{"label":"Kombi","boja":"bela"}'`.
Očekujte `Reference` i verziju 1. Pre slanja sačuvajte ID zahteva za slučaj
prekida. Izmena i premeštanje zahtevaju i verziju zapisa. Za korpu posebno
odobrite pravo i potvrdite cilj u terminalu. Pogledajte
[deklaracije, prava i primer od unosa do korpe](TUTORIAL.sr.md#unos-izmena-i-premeštanje-u-korpu).

#### Direktne komande korisničkih modula (E4.1)

U izvornom kodu `1.0.0a5` komanda `cerebro modules list` pri svakom pozivu
prikazuje i dostupne korisničke module u izabranom prostoru. Koristite pun ID
modula, čak i kada dva modula imaju isti naziv za prikaz. U JSON izlazu
`command` je ID za pozivanje, `record_commands` sadrži trenutno dozvoljene
komande za zapise, a `management_command` vodi do pomoći za upravljanje
definicijama. Nacrt i unapred dodeljena prava sami ne aktiviraju modul.
Posle aktivacije nije potrebna ponovna instalacija.

Na primer, u registrovanom prostoru sa pripremljenom zaštitom neka je aktivna
revizija 2 modula Materijali (`user.materials`). U ovom primeru modul ima
tekstualno polje `label` i uz početne operacije deklariše i `record.update`.
Lokalni vlasnik je posebno odobrio `definition.read`, `definition.use`,
`effect.read`, `effect.write`, `record.create`, `record.read`, `record.list`
i `record.update`. Iz korena tog prostora pokrenite

```sh
cerebro modules list
cerebro modules list --json
cerebro capabilities --module user.materials --json
cerebro user.materials --help
cerebro user.materials create --help
```

Očekujte `create`, `list`, `read` i `update`. Za drugi prostor navedite
`-d PUTANJA` ili `-w IME` pre komande. Pre svakog novog upisa sačuvajte
jedinstven ID zahteva. Primer koristi `mat-01` i `mat-02` u novom modulu.

```sh
cerebro user.materials create --revision 2 --request-id mat-01 --fields '{"label":"Hrast"}' --json
```

Očekujte verziju 1. Kopirajte `data.record.ref.record_id` u promenljivu
`ID` umesto teksta između navodnika. To je deo posle dvotačke u vrednosti
`Reference`. Proverite verziju pre izmene.

```sh
ID='ovde-unesite-ID-zapisa'
cerebro user.materials read "$ID"
cerebro user.materials update "$ID" --revision 2 --version 1 --request-id mat-02 --fields '{"label":"Bor"}'
cerebro definitions records read "user.materials:$ID"
```

Poslednja komanda treba da prikaže isti zapis sa vrednošću `Bor` i verzijom 2.
Direktna komanda prima lokalni ID, a postojeća putanja kroz `definitions records`
prima celu referencu. Obe koriste iste provere i Recovery zaštitu. Ako odgovor
izostane, prvo proverite Recovery. Za ponavljanje istog zahteva zadržite njegov ID.

Ako komanda nedostaje, proverite prostor, aktivnu reviziju i
`cerebro definitions rights show user.materials --json`. Potrebni su i deklaracija
operacije i odgovarajuća prava. Za `create` i `update` potrebna su i prava
`record.read` i `effect.read` jer rezultat sadrži zapis. Opoziv `record.create`
odmah uklanja `create` iz ponude i sprečava upis starom komandom. Pomoć ne
odobrava izvršavanje. Ako je dostupan `delete`, premeštanje u korpu zahteva
novu potvrdu tačnog zapisa i verzije. Bez potvrde zapis ostaje nepromenjen.

Isključen modul ili modul bez dozvoljenih komandi za zapise izostaje iz pregleda.
Za upravljanje koristite `cerebro definitions --help`. Ovlašćeni vlasnik može
ponovo da uključi poznatu isključenu reviziju komandom
`cerebro definitions enable user.materials 2`. Potrebni su `module.lifecycle`,
`effect.write` i nova potvrda. Podaci i postojeća prava ostaju sačuvani.
Uklanjanje korisničkog modula nije podržano.

### Ugrađeni moduli

Pregled prati ugrađene module iz registra i kataloga ovog izdanja izvornog koda.
Dostupnost u vašem prostoru zavisi od verzije i uključenih modula.

| Modul | Namena | Poglavlje |
| --- | --- | --- |
| Assets | Imovina i njena svojstva | Još nije napisano |
| Bills | Računi i uplate | Još nije napisano |
| Calendar | Događaji u kalendaru | Još nije napisano |
| Organizations | Evidencija organizacija | Još nije napisano |
| Contacts | Kontakti, grupe i veze | Još nije napisano |
| Forge | Korisnički alati sa verzijama | [Forge i Workflows](TUTORIAL.sr.md) |
| Learning | Oblasti, pojmovi i sesije učenja | Još nije napisano |
| Links | Sačuvane veb veze | Još nije napisano |
| Notes | Beleške | Još nije napisano |
| Places | Mesta | Još nije napisano |
| Projects | Projekti i njihovi zapisi | Još nije napisano |
| Shopping | Spiskovi za kupovinu | Još nije napisano |
| Tasks | Zadaci | Još nije napisano |
| Timeline | Hronološki pregled aktivnosti | Još nije napisano |
| Workflows | Ponovljivi tokovi rada | [Forge i Workflows](TUTORIAL.sr.md) |

[Tehnička dokumentacija i uputstva za agente](../README.md) imaju sopstveni indeks.
