# Timeline — istorija renoviranja

UX010 je pripremljen u izvornom kodu 1.0.0a5 i čeka nezavisnu proveru.
Ovaj vodič ne potvrđuje instalaciju niti promenu postojećeg radnog prostora.
Primer koristite u novom, već pripremljenom probnom prostoru sa pravom upisa.
Za pregled su dovoljna prava čitanja.

## Napravite hronologiju

U svakoj sledećoj komandi zamenite oznake stvarnim vrednostima iz polja
`data.id` prethodnih odgovora. `ROOT_ID` je ID renoviranja, `BATH_ID` kupatila,
`TILES_ID` pločica, a `EVENT_ID` isporuke. Koristite ceo UUID. Dve grane
mogu imati isto ime, pa pre izbora proverite putanju i identitet.

```sh
cerebro timeline create "Renoviranje" --json
cerebro timeline create "Kupatilo" --kind branch --timeline-id ROOT_ID --json
cerebro timeline create "Pločice" --kind branch --timeline-id ROOT_ID --parent-id BATH_ID --json
cerebro timeline create "Kupovina" --kind event --timeline-id ROOT_ID --branch-id TILES_ID --occurred-at 2020-02-10 --json
cerebro timeline create "Isporuka" --kind event --timeline-id ROOT_ID --branch-id TILES_ID --occurred-at 2020-02-12 --json
```

Dobijate dve grane i dva događaja. Oba su vezana za pločice. Datum bez
vremena ostaje datum. Za tačan trenutak unesite vreme sa zonom, na primer
`2020-02-12T14:30:00+01:00`. Budući događaj, početak ili kraj ne možete upisati
kao istorijsku činjenicu.

## Pregledajte celinu i nastavite čitanje

Od UX010, `overview`, `events` i `context` podrazumevano obuhvataju i sve
podgrane. Ranije su poslednje dve komande podrazumevale samo neposredni
opseg. Ako su vam potrebni stari rezultati, dodajte `--no-descendants`.
Izričito uključivanje je `--descendants`. Kada izaberete događaj, opseg
uvek obuhvata samo taj događaj.

```sh
cerebro timeline overview ROOT_ID --json
cerebro timeline events ROOT_ID --limit 1 --json
cerebro timeline events ROOT_ID --limit 1 --offset 1 --json
cerebro timeline events ROOT_ID --no-descendants --json
cerebro timeline events ROOT_ID --recent --occurred-to 2099-01-01 --json
cerebro timeline context BATH_ID --json
cerebro timeline structure ROOT_ID --branch-id BATH_ID --json
```

Pregled pokazuje `event_count=2`. Prva stranica daje kupovinu i
`next_offset=1`, druga isporuku. Direktno na korenu nema događaja.
Sa `--recent` prvo dobijate isporuku. Istorija u kontekstu kupatila ima
oba događaja, čak i kada nema spoljnih veza. Struktura ispod kupatila
prikazuje granu „Pločice“.

- Polje `scope` potvrđuje izabrani zapis i da li su obuhvaćene podgrane.
  U `filters` proverite granice i redosled događaja. Granice čitanja smeju
  biti u budućnosti. Završni datum uključuje ceo dan po UTC-u, a vremenska
  oznaka tačan trenutak. Obrnut raspon posle preračunavanja u UTC je greška.
- `complete=false` znači da treba proveriti `incomplete_sections`. Svaki deo
  ima svoj `truncated` i `next_offset`. Vrednost `complete=true` važi od
  zadatih pozicija. Stavke preskočene pomoću `--offset` nisu vraćene.
- U `continuations` svaki ponuđeni nastavak ima `operation` i `arguments`.
  Agent ih prosleđuje zajedno u istom prostoru. U terminalu koristite
  odgovarajuću komandu, isti ID, opseg, redosled i filtere. Prepišite
  `offset` u `--offset`, `limit` u `--limit` i `output_budget` u
  `--output-budget`. Za nastavak grana koristite `structure` sa ID-jem
  korena i zadržite `--branch-id` ako je naveden.
- `context --offset` pomera samo veze. Kratka istorija se ponavlja.
  Za `history` i `recent_events` nastavite pomoću `events --recent` od
  njihovog položaja. Ako nijedan zapis nije stao, nastavak može krenuti
  od nule uz drugu komandu ili veći budžet. Za `timeline_output_budget`
  povećajte budžet do 262144 UTF-8 bajta ili suzite opseg.
- Kada je deo sa vezama ograničen, `total=null` znači da broj nije poznat.
  Iznad 100 izvora odaberite užu granu ili direktan opseg. Takav nastavak
  pokriva samo uži izbor. Iznad 100 veza jednog izvora pogledajte uputstvo
  za listanje veza u Graph-u ako za to imate prava. Nedostupan povezani
  zapis ne znači da je veza obrisana.

Bez `--json` vidite sažet pregled. Vreme iz kalendara koristi deklarisanu
zonu događaja. Timeline čuva trenutke u UTC-u, a prikazuje ih u potvrđenoj
sistemskoj zoni ili izričito u UTC-u ako zona nije dostupna. Za pune oznake,
reference i tehničke podatke dodajte `--details` ili izaberite `--json`.
Za ceo opis pojedinačnog zapisa koristite `get`.

## Ispravite mesto isporuke i vratite je u granu

Ispravku radite samo na izričit zahtev i sa pravom upisa. U obe komande
`update` zamenite `REVISION` vrednošću `data.updated_at` iz neposredno
prethodnog čitanja isporuke. Prva izmena premešta isporuku na koren, a druga
je vraća u pločice. Posle svake izmene revizija je drugačija.

```sh
cerebro timeline get EVENT_ID --json
cerebro timeline update EVENT_ID --changes '{"branch_id":null}' --expected-updated-at REVISION --json
cerebro timeline events ROOT_ID --no-descendants --json
cerebro timeline get EVENT_ID --json
cerebro timeline update EVENT_ID --changes '{"branch_id":"TILES_ID"}' --expected-updated-at REVISION --json
cerebro timeline overview BATH_ID --json
```

Posle prve izmene direktan pregled korena daje isporuku. Na kraju pregled
kupatila ponovo pokazuje dva događaja. UUID, sadržaj i datum isporuke ostaju
isti. Za premeštanje grane koristite `parent_id` umesto `branch_id`. Vrednost
`null` vraća je na koren zajedno sa podgranama i događajima. Dozvoljena je
samo aktivna odredišna grana iste hronologije, izvan podstabla koje pomerate.

Za ovu pojedinačnu ispravku nema dodatnog pitanja u terminalu ni opcije
`--yes`. Ostala pravila odobravanja ostaju na snazi. Ako revizija nedostaje
ili je zastarela, prvo ponovo pročitajte zapis i proverite nameru. Ako
dobijete `committed_pending_sync` ili `graph_sync_pending`, upis je već
sačuvan. Proverite zapis i uskladite Graph samo uz odgovarajuće ovlašćenje.
Nemojte ponoviti upis.

[Povratak na korisnički vodič](README.sr.md)
