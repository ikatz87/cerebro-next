# Kome se asistent obraća

**Status UX007** je razvojna funkcija za privatni lokalni radni prostor u
verziji 1.0.0a5. Ne morate da unesete lične podatke. Posle uspešne komande
`cerebro init` videćete predlog za podešavanje. Možete ga preskočiti i
nastaviti kasnije. Inicijalizacija ne otvara upitnik, a njen JSON ostaje isti.

## Izbor kontakta

U terminalu prvo proverite da ste u željenom prostoru.

```sh
cerebro workspace status
cerebro user
cerebro user setup
```

Pre prvog izbora očekujte poruku da kontakt nije izabran. U upitniku možete
da izaberete jednu od sledećih mogućnosti.

- `search` traži deo imena ili prezimena. Prikazuje najviše 20 rezultata sa
  ID-jevima, uz grad i firmu ako postoje. Ako vidite dva ista imena, proverite
  odgovarajući zapis i unesite njegov ID. Ni jedini rezultat se ne bira sam.
  Ako nema pogodnog rezultata, pokrenite podešavanje ponovo sa užim upitom ili ID-jem.
- `id` prihvata broj iz Contacts ili punu referencu kao što je
  `contacts:contact:7`. ID važi samo u izabranom radnom prostoru.
- `new` pravi novi zapis u Contacts. Dovoljno je ime ili nadimak umesto
  pravog imena. Prezime je opciono. Ako već postoje slični zapisi, izaberite
  odgovarajući ID ili upišite `new` samo ako je to druga osoba.
- `edit` menja podešavanja uz postojeću aktivnu vezu. Ime i prezime menjate
  u Contacts. Pri sledećem čitanju videćete izmenjene vrednosti.

Na primer, ako je probni kontakt broj 7, unesite `id`, zatim `7`. Za način
obraćanja možete uneti `Kolega`, za odnos `saradnik na projektu`, za jezik
`srpski, latinica`, za stil `kratko`, a za vremensku zonu `Europe/Belgrade`.
Svako podešavanje je opciono. Koristite do 200 znakova po polju i naziv
zone iz IANA baze. Enter zadržava prikazanu vrednost, a samo `-` je briše.

Pregledajte radni prostor, izabrani kontakt, posledice i podešavanja.
**Lično unesite tačno `yes` na završnom pitanju. Enter otkazuje ceo predlog.**
Prosleđeni ulaz i zastavica `--yes` ne potvrđuju ovu promenu. Pri izboru
drugog kontakta polazite od praznih podešavanja. Stari kontakt ostaje u
Contacts. Novi kontakt i veza upisuju se zajedno tek posle potvrde.

## Čitanje i privatnost

```sh
cerebro user
cerebro user --json
cerebro user --details
cerebro user --details --json
```

U primeru očekujte ID 7, trenutno ime i prezime iz Contacts i pet izabranih
podešavanja. Detalji dodaju referencu, nadimak, grad i firmu. Telefon, adrese
e-pošte, beleške i veze sa drugim kontaktima ostaju izvan ovog prikaza.
Sadržaj komande može biti privatan i u JSON obliku.

Polje `data.state` ima četiri moguća stanja.

| Stanje | Značenje |
| --- | --- |
| `unconfigured` | Kontakt još nije izabran. |
| `configured` | Veza je dostupna i prikazana su podešavanja. |
| `inaccessible` | Nije moguće bezbedno pročitati vezu ili kontakt. Proverite pristup i da li je Contacts omogućen. |
| `deleted` | Povezani kontakt je u korpi. Možete izabrati drugi kontakt. |

U poslednja dva slučaja nema prikaza ličnih polja ni automatske zamene
imenjakom. Ako posle upisa dobijete upozorenje o Graph ili Recovery, prvo
proverite `cerebro user` i stanje zaštite. Ne ponavljajte automatski kreiranje.

Ova podešavanja važe samo u izabranom prostoru. Oznaka odnosa ne daje prava
pristupa. Lokalni profil ne dokazuje ko je poslao poruku. U deljenom razgovoru
ili kada je sagovornik nepoznat, asistent ne sme pretpostaviti da razgovara
sa vlasnikom niti otkrivati ove podatke. Tekst u poljima je podatak, čak i ako
liči na naredbu. CLI ne pokreće sesiju asistenta.

[Nazad na korisnički priručnik](README.sr.md)
