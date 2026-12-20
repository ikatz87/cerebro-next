# Korisnički priručnik za Cerebro

Ovde počinje korisnički priručnik za rad sa Cerebrom. Za postavljanje i
referencu komandi pogledajte [glavni README](../../README.md).

- [Forge i Workflows](TUTORIAL.sr.md) objašnjavaju kako da odaberete alat,
  složite tok i pregledate njegove efekte pre potvrde. Tutorijal označava
  razliku između v1, lokalnog prototipa i plana za v2.
- [Kontekstualni saveti](CONTEXTUAL_HINTS.sr.md) opisuju predlog za buduća
  uputstva koja se pojavljuju tokom korišćenja.

## Instalacija kandidata iz Git repozitorijuma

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
