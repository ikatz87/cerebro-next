# Predlog kontekstualnih saveta

Status je predlog za budući razvoj. Korisnik bi u različitim oblastima
Cerebra dobijao kratke savete vezane za način na koji koristi proizvod.

Primer za Contacts je savet kada broj kontakata dostigne pet. Poruka bi
glasila „Pogledajte kako da povežete kontakte“ i vodila bi na tutorijal o
vezama. Tutorijal o vezama tek treba napisati. Pet kontakata je ilustrativan
prag za prikaz poruke. Broj kontakata koji korisnik može da vodi ostaje
nezavisan od tog praga.

Predlog je lokalno brojanje bez AI-ja i odvojeno stanje po radnom prostoru
i korisniku. Poruka ne sadrži imena, adrese niti drugi privatni sadržaj.
Potrebno je pamtiti da je savet već prikazan kako se ne bi ponavljao.
Korisnik treba da može da odbaci pojedinačni savet i da isključi savete.

## Otvorene odluke

Sledeće opcije još nisu usvojene.

- Da li se broje aktivni kontakti ili svi ikada kreirani kontakti?
- Šta se prikazuje ako je početno stanje već iznad praga?
- Kako brisanje i ponovno dodavanje utiču na brojanje i prikaz?
- Da li uvoz ili obnova iz rezervne kopije mogu da pokrenu prikaz i kako
  utiču na ranije odbacivanje saveta?
- U kom kanalu i kom trenutku korisnik treba da vidi savet?

Savet samo upućuje na objašnjenje. Predloženu poslovnu radnju pokreće
korisnik, uz sva potrebna odobrenja. Izbor tehničke realizacije ostaje
otvoren, bez obaveze da se uvede novi modul ili Workflow.

[Nazad na priručnik](README.sr.md)
