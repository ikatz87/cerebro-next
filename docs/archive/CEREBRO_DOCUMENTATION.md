# Cerebro — centralna tehnička i funkcionalna dokumentacija

Ovaj dokument opisuje implementaciju u ovom repozitorijumu, verziju aplikacije `0.2.1`, njene javne komande, podatke i razvoj. Primeri koriste sintetičke podatke. Izvršavanje primera sa instalacijom ili uklanjanjem zahteva da korisnik izabere odgovarajuće putanje i odobri radnju. Dokumentovana funkcija nije automatski potvrda produkcione ili VM prihvatljivosti; dokazi provere razdvojeni su u poglavlju 9.

## Current architecture update — 2026-11-17

Engine 0.2.1 includes registered `contacts groups` management, shared bidirectional
relationships, `remove-relation`, related-name search and `find --relation` /
`--relation-type`. Schema v6 migration preserves workspace identity, contacts,
Trash and audit. A 0.2.0 same-version reinstall cannot deliver these changes.
The authoritative current CLI/data contracts are in README.md and PRODUCT.md;
current implementation/verification and future phases are in ROADMAP.md.
Public usage is `cerebro contacts ...`; `cerebro modules contacts ...` remains a
shared compatibility alias. Module management stays under `cerebro modules`.
Workspace selection is exactly CWD or explicit `-d`; no parent, child, sibling,
HOME or previous-workspace discovery. Unregistered module data access fails with
`workspace_not_registered` without creating storage. See section 6 for binding
and compatibility requirements.
Contacts now provides CSV/JSON **contact data** import/export, safe deletion,
Trash/Restore/audit, and fresh editable Markdown through `cerebro contacts skill`.
There are no skill import/export/edit commands. Instructions live in
`.cerebro/contacts/skills/skill.md`, seeded from packaged `skillInit.md` only on
explicit installation when missing; reinstallation preserves customization.
Code safeguards remain authoritative regardless of Markdown edits. Legacy
customized Markdown/JSON is preserved. Read README.md before legacy migration.
This section supersedes older architecture descriptions elsewhere in this reference;
historical test counts below do not certify the current candidate or Hermes.

## 1. Pregled projekta

Cerebro je lokalna Linux CLI aplikacija koja AI agentima i ljudskim operaterima daje kontrolisan pristup strukturisanim podacima. Agent tumači zahtev korisnika, bira komandu i prosleđuje argumente; Cerebro proverava argumente, bira lokalni workspace i izvršava operaciju nad njegovom bazom. Aplikacija sama ne sadrži jezički model, ne generiše odgovore pomoću AI servisa i nije autonomni asistent.

Projekat postoji da bi podaci, kao što su kontakti i njihove veze, imali stabilnu šemu, validaciju i predvidljive operacije umesto neformalnog upisa u Markdown. AI-first pristup ovde znači komandni interfejs pogodan za automatizaciju, JSON rezultate i greške, automatsku registraciju uz potvrdu i potvrdu uklanjanja, kao i priloženi `SKILL.md` koji agentu objašnjava korišćenje modula. Agent mora da zatraži nedostajuće obavezne podatke; ne treba da ih izmišlja.

Prvi podržani domen je Contacts. Više agenata jednog Linux korisnika deli izvršni Engine, ali svaki registrovani workspace ima svoje module, registraciju i SQLite bazu. Ciljna platforma je Linux sa Python 3.12 ili novijim. Trenutni proizvod je razvojni CLI, sa implementiranim Contacts PKM funkcijama i starijim servisnim komandama. Stvarni Hermes rad, VM prihvatanje i produkcioni systemd rad nisu dokazane osobine samo na osnovu lokalnih testova.

## 2. Arhitektura

### 2.1. Tok komande

```text
AI agent ili čovek
        │ CLI argumenti / stdin potvrda
        ▼
korisnički launcher cerebro
        │ izolovani Python iz interne venv
        ▼
cerebro.core.main_router (Typer / Click)
        ├── Engine instalacija / uklanjanje: samo Engine manifest i launcher
        ├── registracija i moduli: lokalni workspace i njegovi manifesti
        ├── Contacts: validacija → transakcija → lokalna SQLite baza
        └── legacy service: ServiceManager → systemctl
        │
        ▼
JSON stdout, JSON greške/potvrde stderr; čitljiv help/status
```

`pyproject.toml` registruje izvršnu tačku `cerebro.core.main_router:main`. `python -m cerebro` koristi `cerebro/__main__.py`. Runtime zavisnosti su pinovani `typer==0.24.1` i `rich==14.3.3`, uz tranzitivne zavisnosti iz hash-checked requirements. SQLite, JSON, `difflib`, `venv` i provere filesystem-a dolaze iz Python standardne biblioteke. Runtime nema Docker, web server, spoljnu bazu ili obavezni daemon.

### 2.2. Izvorni kod

```text
cerebro-cli/
├── pyproject.toml                  package, verzija, CLI entry point, lint/test podešavanja
├── install.sh                      korisnički ulaz za instalaciju
├── cerebro/
│   ├── __main__.py
│   ├── core/
│   │   ├── main_router.py          CLI, JSON adapteri i potvrde
│   │   ├── profiles.py             registracija i bezbedan pristup SQLite fajlu
│   │   ├── modules.py              katalog, instalacija, inventar, uklanjanje
│   │   ├── paths.py                lokalne Skill putanje
│   │   ├── cli_uninstall.py        uklanjanje tekuće korisničke instalacije
│   │   ├── service_manager.py      stariji systemctl adapter
│   │   └── uninstall.py            starije sistemsko uklanjanje
│   └── modules/
│       ├── contacts.py             Contacts šema, validacija i operacije
│       └── catalog/contacts/
│           ├── module.json         opis podržanog modula
│           └── SKILL.md            uputstvo za agenta
├── scripts/
│   ├── install_cli.py              offline korisnički installer
│   ├── install_bundle.sh           shell ulaz pripremljenog bundle-a
│   ├── build_bundle.py             izrada prenosivog bundle-a
│   ├── pull_bundle.py              opciono preuzimanje preko SSH/SCP
│   └── requirements-runtime.txt    pinovani runtime paketi sa hash vrednostima
├── tests/                          automatizovani testovi
├── README.md                       kratko korišćenje i razvojne komande
├── PRODUCT.md                      zahtevi, ugovori i ograničenja dizajna
├── ROADMAP.md                      zabeleženi status i preostali rad
├── WORKFLOW.md                     QUICK / STANDARD / RELEASE postupci
├── REAL_TEST.txt                   postupak prihvatanja konkretnog VM bundle-a
└── docs/archive/CEREBRO_DOCUMENTATION.md  ovaj pregled celog projekta
```

`dist/`, `.artifacts/`, `.venv/`, cache direktorijumi i testne instalacije su generisani lokalni artefakti, nisu izvorni kod. Novi izvorni kod ne menja već napravljene bundle-ove.

### 2.3. Engine i workspace podaci

```text
~/.local/share/cerebro/             jedan Engine po Linux korisniku
├── bin/python                     interna venv
├── lib/pythonX.Y/site-packages/    aplikacija i zavisnosti
├── pyvenv.cfg
└── cerebro-install.json           Engine verzija, launcher i inventar runtime fajlova
~/.local/bin/cerebro               launcher

/putanja/do/profila-A/             korisnik bira workspace
├── .cerebro/                      privatno, 0700
│   ├── profile.json               root, uid, profile_id, schema_version
│   ├── contacts/
│   │   ├── contacts.sqlite3       Contacts data, 0600
│   │   └── skills/skill.md        Editable UTF-8 instructions
│   └── modules/
│       ├── contacts/
│       │   ├── module.py          upravljani snapshot
│       │   └── module.json        manifest sa profilom, putanjama i hash vrednostima
│       └── contacts.disabled      prisutan tokom nepotpunog/uklonjenog modula
└── skills/cerebro-contacts/SKILL.md  Legacy customization, preserved if present

/putanja/do/profila-B/             zasebna registracija, baza, manifesti i Skill
```

Instalirani modul je statički podržan u Engine-u. Kopija `module.py` i Skill predstavljaju upravljane artefakte; pakovani CLI ne izvršava proizvoljan Python iz workspace-a niti učitava njegov Skill kao kod. Nema udaljenog registra modula. U ovoj verziji jedini podržan modul je `contacts`.

### 2.4. Podaci i transakcije

Contacts koristi jednu bazu `.cerebro/contacts/contacts.sqlite3`, tabele `profile` i `contacts`, i prepoznati trigger `contacts_updated_at`. Metapodaci baze vezuju je za kanonski workspace, UID, identitet i verziju šeme modula. Identitet registracije i identitet Contacts baze ne treba tumačiti kao globalni imenik profila.

SQL koristi vezane parametre za podatke. Upisi i provera relacija dele transakciju, uz `BEGIN IMMEDIATE`. SQLite je otvoren kroz prethodno otvoren privatni direktorijum preko `/proc/self/fd`, sa timeout-om 5 sekundi; `trusted_schema=OFF` i `foreign_keys=ON`. Proveravaju se identitet fajla, prateći journal/WAL/SHM fajlovi, tačna šema, `PRAGMA quick_check` i originalni `DELETE` journal mode. Nepoznata šema ili oštećena baza ne postaje prazna baza i ne popravlja se prećutno.

## 3. Inventar implementiranih funkcija

| Funkcija | Namena i korišćenje | Ograničenje |
| --- | --- | --- |
| Globalni korisnički Engine | Instalacija preko `./install.sh`, zajednički CLI | Linux, Python/venv host preduslov; nema uključene Python distribucije |
| Offline zavisnosti | Pinovani wheel paketi i SHA-256 provera | Hash otkriva korupciju; ne dokazuje poverenje u izdavača |
| Workspace registration | First `cerebro modules install contacts` | Automatic after confirmation; metadata remains local |
| Instalacija modula i Skill-a | `cerebro modules install contacts [-y]` | Samo katalogom podržani modul; izmene upravljanih fajlova mogu blokirati radnju |
| Lokalni inventar | `cerebro modules list` | Ne obilazi druge profile i ne popravlja stanje |
| Kreiranje kontakta | `contacts create --name ...` | Nema seed kontakata; samo ime obavezno |
| Pregled svih kontakata | `contacts list` | Vraća sve zapise bez paginacije |
| Pojedinačan kontakt i relacije | `contacts get ID` | Samo ID iz iste baze |
| Približna i filtrirana pretraga | `contacts find` | Linearno obrađuje zapise; nije full-text servis |
| Delimična izmena | `contacts update ID` | Navedena polja; JSON liste zamenjuju celu kolekciju |
| Statistika | `contacts stats` | Broji zapise i članstva u grupama/tagovima |
| Nedavne izmene | `contacts recent` | Najviše 1.000 rezultata |
| Modul uninstall/reinstall | `modules uninstall contacts` / `modules install contacts` | Čuva bazu; tačna `DELETE` potvrda za uklanjanje |
| Engine uninstall | `uninstall` | Samo proverena tekuća instalacija i launcher, iz bilo kog cwd |
| JSON izlaz | Rezultati stdout, greške i potvrde stderr | Legacy status i help ostaju tekst |
| Version and help | `--version`, `--help` | Read-only application information |
| Legacy service kontrola | `service ...`, `ps` | Zasebna istorijska systemd putanja, nije preduslov CLI-ja |
| Izrada bundle-a | `scripts/build_bundle.py` | Eksplicitni release postupak, nije potrebna za podatkovne komande |
| VM transfer / reverse pull | `copy_to_vm.sh`, `scripts/pull_bundle.py` | Pomoćni razvojni alati; mrežna provera odvojena od lokalnih testova |

## 4. Contacts modul

### 4.1. Namena i ugovor

Contacts čuva lične i poslovne kontakt podatke, grupe, oznake, beleške i veze sa drugim kontaktima u istom workspace-u. Ne čuva podatke u Markdown-u i nema zajedničku Contacts bazu za sve agente. Operacije su `create`, `list`, `get`, `find`, `update`, `stats` i `recent`; komanda za brisanje pojedinačnog kontakta nije implementirana.

### 4.2. Polja i CLI opcije

Sve opcije u tabeli mogu se koristiti pri `create` i `update`, osim gde je posebno navedeno. Tip `text` znači tekst, ne automatski validiran datum, URL ili e-mail. Složene opcije eksplicitno prihvataju i navedene underscored oblike; pretraga ima poseban skup opcija.

| Polje / značenje | Opcije |
| --- | --- |
| `name`, ime | `--name`, `-n`; obavezno za create |
| `surname`, prezime | `--surname`, `-s` |
| `phone`, mobilni telefon | `--mobile-phone`, `--mobile_phone`, `--phone`, `-p` |
| `email`, lični e-mail | `--personal-email`, `--personal_email`, `--email`, `-e` |
| `nickname`, nadimak | `--nickname` |
| `dob`, datum rođenja | `--dob` |
| `gender`, pol | `--gender` |
| `photo_path`, referenca fotografije | `--photo-path`, `--photo_path` |
| `fixed_phone`, fiksni telefon | `--fixed-phone`, `--fixed_phone` |
| `additional_phone`, dodatni telefon | `--additional-phone`, `--additional_phone` |
| `business_phone`, poslovni telefon | `--business-phone`, `--business_phone` |
| `business_email`, poslovni e-mail | `--business-email`, `--business_email` |
| `other_email`, drugi e-mail | `--other-email`, `--other_email` |
| `street`, ulica | `--street` |
| `city`, grad | `--city` |
| `country`, država | `--country` |
| `category`, kategorija | `--category` |
| `notes`, beleške | `--notes` |
| `tags`, JSON lista oznaka | `--tags` |
| `groups`, JSON lista grupa | `--groups` |
| `relations`, JSON lista veza | `--relations` |
| `company`, kompanija | `--company` |
| `position`, pozicija | `--position` |
| `middle_name`, srednje ime | `--middle-name`, `--middle_name` |
| `name_day`, imendan | `--name-day`, `--name_day` |
| `anniversary`, godišnjica | `--anniversary` |
| `website`, veb adresa | `--website` |
| `social_profiles`, tekst JSON objekta ili liste | `--social-profiles`, `--social_profiles` |
| `preferred_contact_method`, preferirani kanal | `--preferred-contact-method`, `--preferred_contact_method` |
| `language`, jezik | `--language` |
| `timezone`, vremenska zona | `--timezone` |
| `meeting_details`, detalji susreta | `--meeting-details`, `--meeting_details` |
| `is_favorite`, omiljeni kontakt | Create: `--is-favorite`, `--is_favorite`, `--favorite`, `-f`; update: `--favorite` / `--no-favorite` |

Dodatna izlazna polja su `id`, `created_at` i `updated_at`. Ona nemaju opcije za proizvoljno postavljanje. Baza čuva kanonske `phone` i `email`; izlaz dodaje kompatibilne aliase `mobile_phone` i `personal_email`. Kolekcije se vraćaju kao JSON nizovi, favorite kao boolean, prazna opciona tekstualna polja kao `null`. `social_profiles` ostaje tekst koji sadrži validan JSON objekat/listu, nije isto što i dekodirane `groups` i `tags` kolekcije.

### 4.3. Validacija

- `name` je tekst od 1 do 100 znakova nakon trimovanja. `surname`, ako je zadat, ima istu granicu. Ime se ne može obrisati.
- Telefonska polja imaju najviše 64 znaka, najmanje jednu cifru, opciono početno `+`, ASCII cifre, razmake, zagrade i crtice. Nema automatskog pretvaranja nacionalnih/internacionalnih prefiksa.
- Ostala tekstualna polja imaju najviše 10.000 znakova. Nepodržani kontrolni znakovi nisu dozvoljeni. `notes` i `meeting_details` čuvaju razmake, nove redove, CR i tab, i mogu biti prazan tekst; ostali tekst se trimuje i ne može biti prazan kada je eksplicitno zadat.
- Datumi, e-mail, URL, timezone, pol i kategorija nemaju semantičku proveru formata ili unapred definisan skup vrednosti. `photo_path` se samo čuva; aplikacija ne otvara, kopira niti proverava fotografiju.
- `groups` i `tags` su JSON liste stringova. Svaka stavka ima 1–100 znakova, do 1.000 stavki i ukupno do 10.000 znakova kodiranog JSON-a. Identične stavke se deduplikuju uz očuvanje redosleda; različita veličina slova ostaje različita sačuvana vrednost.
- `relations` sadrži samo objekte `{"type":"...","target_id":1}`. Tip veze ima 1–100 znakova; ID mora biti pozitivan SQLite integer, najviše `9223372036854775807`. Cilj mora postojati u istoj bazi i ne može biti sam kontakt. Provera se vrši u transakciji upisa.
- `NaN`, `Infinity`, neispravan JSON, pogrešan tip kolekcije, nepoznata polja, surogatni Unicode i nedozvoljene strukture izazivaju grešku.
- Tačan duplikat `name` + `surname` + `phone` odbija se kada je telefon zadat. Kontakti bez telefona nisu globalno deduplikovani. Poređenje duplikata ne normalizuje veličinu slova ili telefonske prefikse.
- Update mora dobiti bar jedno polje. `--clear-field` ne može istovremeno prazniti i postavljati isto polje. Kolekcije se prazne na `[]`; opciona tekstualna polja na `null`. `is_favorite` se menja bool opcijama, ne pražnjenjem.

### 4.4. Pretraga

`cerebro contacts find QUERY` bez eksplicitnih filtera pretražuje puno ime, lični e-mail i pojedinačne tagove. Koristi Unicode `casefold()`. Doslovno podudaranje podniske ima prioritet; ako ga nema i upit ima najmanje tri znaka, `difflib.SequenceMatcher` proverava celu vrednost i njene reči. Prag sličnosti je `0.7`. Rezultati se sortiraju opadajućim skorom, pa rastućim ID-jem. Nema transliteracije ni uklanjanja dijakritike. `%`, `_` i SQL izraz nisu wildcard ili izvršni upit.

Sa bilo kojim eksplicitnim filterom nema fuzzy podudaranja: svi uslovi kombinuju se sa AND. Pozicioni `QUERY` tada dodaje još jedan filter imena/prezimena.

| Filter | Pravilo |
| --- | --- |
| `--name`, `-n` | Doslovna podniska u imenu ili prezimenu |
| `--first-name` | Samo ime |
| `--surname` | Samo prezime |
| `--email` | Samo kanonski lični `email` |
| `--company` | Kompanija |
| `--city`, `-c` | Grad |
| `--country` | Država |
| `--tag`, `-t` | Podniska unutar pojedinačnog taga, običan tekst |
| `--group` | Potpuno ime pojedinačne grupe, običan tekst |
| `--category` | Potpuna kategorija |
| `--favorite` / `--no-favorite` | Samo favorite / samo ostali; izostavljanje uključuje obe grupe |
| `--phone` | Podniska cifara mobilnog `phone`; ignoriše formatiranje |
| `--limit`, `-l` | 1–1.000; podrazumevano 50 |

Tekstualni filteri su bez razlikovanja veličine slova, najviše 200 znakova i ne smeju biti prazni. Filter telefon mora imati dozvoljeni telefonski oblik pre uklanjanja formatiranja. Ne pretražuju se automatski poslovni/drugi e-mail, fiksni telefon, notes ili sve ostale kolone. Pretraga bez QUERY i bez filtera je greška; `contacts list` služi za kompletan pregled.

### 4.5. Update, relacije, statistika i istorija izmena

Update čuva sva izostavljena polja. Navedena kolekcija potpuno zamenjuje prethodnu; nema posebne add/remove-tag komande. `get` dodaje `resolved_relations` sa trenutnim imenom cilja, `target_name` i čitljivim `display`. Imena se ne dupliraju u sačuvanoj relaciji. Direktno menjanje SQLite baze zaobilazi validaciju aplikacije.

Vremena su UTC tekst sa milisekundama. SQLite trigger povećava `updated_at` pri stvarnoj izmeni; update sa istim vrednostima ne pravi veštačku promenu vremena. `recent` sortira po `updated_at DESC, id DESC`. `stats` vraća `total_contacts`, grupe i tagove sa brojem kontakata, i `last_updated`; frekvencije su sortirane po broju opadajuće, pa nazivu rastuće. Grupe/tagovi različite veličine slova ostaju različite stavke statistike.

### 4.6. Šema i postojeća kompatibilnost

Trenutna Contacts šema je v3. Već postojeći kod poznaje tačne istorijske v1 i v2 šeme i transakcijski ih pretvara u v3 pri instalaciji ili korišćenju baze. To je ranije implementirana kompatibilnost, a ne nova migracija uvedena lifecycle zadatkom. Čuva ID-jeve, identitet profila i proširena polja; stari `mobile_phone`/`personal_email` prelaze u kanonske kolone. Stari tags tekst postaje jedna stavka osim ako je već validna JSON lista stringova; dvosmislene zareze ne deli. Stari zapisi dobijaju vreme migracije.

Nepoznata šema, dodatni trigger, strani workspace ili korupcija odbijaju se bez resetovanja; neuspešna transakcija se vraća. Prekinuta prva inicijalizacija može ostaviti nepotpun fajl. Automatski repair, relokacija i alat za backup nisu implementirani. Engine instalacija ili uklanjanje ne otvaraju niti migriraju profile.

## 5. Instalacija i uklanjanje

### 5.1. Preduslovi i razdvajanje odgovornosti

Engine se instalira za običnog Linux korisnika. Python 3.12+ i funkcionalni `venv` sa pip bootstrap podrškom jesu host preduslovi. Korisnik ne aktivira venv i ne instalira ručno aplikacione zavisnosti: installer to radi offline iz postojećih wheels. Nema `sudo`, Docker ili systemd zahteva za standardnu instalaciju.

Pripremljeni bundle sadrži `install.sh`, `install_cli.py`, `requirements.txt` i `wheels/`. Pokretanje shell entry point-a ne zavisi od trenutnog direktorijuma. Uobičajeni tok je:

```bash
cd /putanja/do/pouzdanog/bundle-a
./install.sh
# Ako PATH nije već sadržao command direktorijum, otvorite novi terminal.
cerebro --help
cerebro --version
```

Korenski `install.sh` radi i iz source checkout-a: iz `.artifacts/wheels/` automatski priprema privremeni build venv, instalira lokalne `setuptools==82.0.1` i `wheel==0.46.3`, zatim pravi privremeni offline bundle. Ne zahteva ručnu aktivaciju ili pip komande, ali navedeni build i runtime wheels moraju već postojati. Pripremljeni bundle ne zahteva ovaj source build.

Podrazumevane destinacije su `~/.local/share/cerebro` i `~/.local/bin/cerebro`. Napredne destinacije mogu se zadati sa `--prefix /apsolutna/putanja` i `--bin-dir /apsolutni/bin`; command direktorijum mora biti izvan aplikacije. Nema globalne liste instaliranih profila.

If the command directory is absent from `PATH`, the installer asks before adding a managed `# Cerebro CLI PATH` block to the login file (`.profile`, or an existing `.bash_profile`/`.bash_login` for Bash) and `.bashrc` or `.zshrc`. Refusal, Enter, or EOF preserves shell settings and prints a manual export. Managed blocks and recognizable existing PATH entries are not duplicated. Open a new terminal afterward. The private `cerebro-install.json` records version, absolute prefix/launcher, runtime inventory, `path_modified`, `path_config_files`, and exact `path_updates` blocks; upgrades preserve this ownership. Engine uninstall separately offers to remove unchanged installer-owned blocks using atomic replacement, preserving unrelated configuration and user edits.

Installation first probes venv/ensurepip and pip in a disposable directory. Missing support reports Debian/Ubuntu commands (`sudo apt install python3-venv` and the version-specific alternative); no system package changes or sudo execution occur. Caught failures roll back candidate files, launcher, shell changes, and receipt updates. Existing unverified or orphaned prefix/launcher targets are preserved and reported. Retry needs no manual cleanup of files from the failed attempt. The optional `bash /path/to/uninstall.sh` wrapper delegates to the default installed launcher; custom installations use their absolute launcher with `uninstall`.

### 5.2. Verzije i bezbedna zamena

Installer čita dolaznu verziju iz jedinog aplikacionog wheel-a i proverava postojeću instalaciju, manifest, vlasništvo i launcher pre odluke. Podržan je jednostavan numerički format `major.minor.patch`; prerelease i složen dependency resolver nisu deo ovog sistema. CLI verzija dolazi iz package metadata, uz izvorni fallback. Ista verzija je idempotentna; starija dolazna verzija se odbija bez izmene. Novija verzija se priprema u susednoj privremenoj venv, dependencies se instaliraju sa `--no-index --require-hashes`, izvršavaju se version/help provere i prilagođavaju apsolutne putanje generisanih skripti. Postojeći Engine ostaje aktivan tokom pripreme; zatim se privremeno sačuva kao backup, kandidat aktivira i ponovo proveri. Greška aktiviranja vraća prethodni Engine. Backup sa proverenim inventarom uklanja se tek nakon uspeha. Pri upgrade-u istorijske instalacije bez inventara, ceo prethodni Engine ostaje u prijavljenom `.cerebro-previous-<UUID>` backup-u: sadržaj se ne skenira niti briše jer vlasništvo svakog starog fajla nije dokazivo. Backup nije aktivna instalacija; njegovo ručno uklanjanje zahteva zasebnu korisničku odluku. Time se čuvaju i ranije nepoznati korisnički fajlovi. Neuspešno pripremanje nove verzije mora sačuvati prethodnu radnu instalaciju. Profil podaci i instalirani moduli nisu deo Engine upgrade-a.

Instalacija i pravo uklanjanje koriste isti Engine-only advisory `flock`; mali privatni lock fajl ostaje u roditeljskom direktorijumu posle uklanjanja radi bezbedne serijalizacije budućih operacija. Ne sadrži podatke o profilima.

Manifest identifikuje Engine, verziju, launcher i relativni inventar runtime fajlova/direktorijuma/linkova, ne profile. Inventar je obavezan za ovaj uninstaller; stari receipt bez inventara odbija se bez skeniranja. Prethodna verzija Engine-a zadržava sopstveni stari uninstaller do nadogradnje. Novi inventar omogućava proveru sadržaja bez ulaska u nepoznata stabla. Nepoznati ili nedostajući fajlovi blokiraju uklanjanje umesto da budu prećutno obrisani. Bezbednosne provere odbijaju tuđe ili neprepoznate destinacije, simboličke linkove, traversal putanje i nebezbedno upisive pretke. Root-owned sticky direktorijumi kao `/tmp` imaju poseban dozvoljeni tretman. Instalacija u namespace-u gde su `/` ili `/tmp` mapirani na UID 65534 može biti odbijena; to nije razlog da se zaštita ukloni.

### 5.3. Engine uninstall iz bilo kog direktorijuma

```bash
cd ~
cerebro uninstall --dry-run
cd /tmp
cerebro uninstall
# Kada se ispiše zahtev, unesite tačno:
# DELETE
```

Bez modula kao argumenta komanda cilja samo tekuću Engine instalaciju. Ne oslanja se na cwd, registrovani workspace ili `CEREBRO_HOME` koji je proizvoljno postavljen spolja. Proverava tekuću venv, lokaciju učitanog koda, manifest, vlasništvo, dozvole i tačan launcher. Checkout ili proizvoljna pip instalacija bez tog layout-a nije dozvoljeni uninstall cilj.

Plan prikazuje aplikacioni direktorijum i launcher. `--dry-run` vraća JSON `status: preview`, ne traži potvrdu i ništa ne upisuje. Pravo uklanjanje traži:

```text
Are you and your user sure for this deletion? If yes, type DELETE
```

Samo tačno `DELETE` prihvata uklanjanje. `delete`, razmaci, `y`, prazan unos i EOF otkazuju; nema `--yes` za ovu komandu. Posle potvrde ciljevi se ponovo proveravaju. Engine stablo se uklanja pre launchera; greška uklanjanja može ostaviti delimično stablo i launcher radi jasne dijagnostike. Operacija ne obilazi profile, ne zahteva uninstall modula i čuva spoljne baze, Skill fajlove i korisničke podatke.

Ne sme se koristiti Engine direktorijum za lične fajlove ili workspace-e. Workspace validation rejects a workspace unutar aktivne manifest-backed Engine instalacije. Bezbednosne kontrole mogu odbiti uklanjanje nebezbednog ili izmenjenog layout-a; ručno premeštanje venv-a nije podržano. FD-based uklanjanje ne prati symlink ciljeve. Zlonamerne promene procesa istog UID-ja i neke vrste mount manipulacije nisu potpuna garancija izolacije.

### 5.4. Modul uninstall i reinstall

```bash
cd /putanja/do/registrovanog/workspace-a
cerebro modules install contacts
cerebro modules uninstall contacts --dry-run
cerebro modules uninstall contacts
# Potvrda: DELETE
cerebro modules install contacts
```

First installation shows the module and workspace and offers Y/N/D with No as default. Y/y/yes/YES confirms; N/n/no/NO or Enter cancels; D/d selects another directory before confirmation. EOF/unavailable input fails with `confirmation_required`. `--yes`/`-y` explicitly authorizes registration and installation; `-d` alone does not. Registered workspaces do not receive this prompt. Failed first installations roll back newly created managed files, preserving existing data. Module uninstall requires exact DELETE and preserves the database and registration; reinstall restores access.

Modifikovan upravljani fajl se čuva i može blokirati operaciju sa `modified_module`; manifest druge putanje/profila se odbija. Baza bez savremenog module manifesta može biti čitljiva kao legacy podatak, ali zahteva instalaciju manifesta pre manifest-backed uklanjanja. Promena verzije snapshot-a nije posebni modul upgrade sistem: konflikt zahteva eksplicitno uklanjanje i reinstalaciju, uz očuvanu bazu.

### 5.5. Reinstalacija Engine-a

Posle Engine uninstall-a ponovo pokrenite isti ili noviji pouzdani bundle installer. Postojeći registrovani workspace ostaje registrovan; pri povratku u njega module komande koriste njegove prethodne podatke. Engine uninstall i reinstall ne podrazumevaju `cerebro modules uninstall contacts` niti brisanje baze. Ako je modul posebno uklonjen, ponovo ga instalirajte.

## 6. AI profile isolation

Registration is automatic during the first `cerebro modules install contacts`. After consent it creates private workspace-local `.cerebro/profile.json` with canonical absolute `workspace_root`, compatible `root`, UID, UUID and schema version 1. Legacy `root` registrations and additional metadata remain compatible without rewriting. Existing valid registrations retain their identity; invalid/copied/foreign metadata is never silently replaced.

Cerebro nema komandu `profile list`, `workspaces list`, globalni inventar workspace-a ili cache sa njihovim putanjama. Engine manifest sadrži samo ono što upravlja Engine-om. `modules list` znači module tekućeg workspace-a i javni bundle katalog, ne module drugih agenata.

The CLI and data-layer APIs select exactly CWD or the explicit `-d` directory:
`cerebro contacts -d /absolute/path list` or
`cerebro modules -d /absolute/path contacts list`. Subdirectories never inherit
workspace access. No ancestor, child, sibling, HOME, Engine, source, previous
workspace or global registry search is performed. Module data commands return
`workspace_not_registered` when the selected directory is unregistered, without
creating `.cerebro`, registration or a database. Invalid/copied/moved metadata
fails without fallback. Reads never register even with `-d`. Installation selects
that same exact directory and requires consent before new registration. All
modules share `.cerebro/profile.json` and use separate `.cerebro/<module>/` storage.

Current skill storage is `.cerebro/contacts/skills/skill.md`. HERMES_SKILLS_DIR
remains validated only for legacy receipt/path compatibility; it never redirects
the current Markdown. Legacy external locations remain rejected; original
workspace-local files are preserved. Explicit reinstallation migrates a validated
flat `.cerebro/contacts.sqlite3` to the per-module directory. Both paths present
is a conflict, not a merge. See README.md for migration, data transfer and limits.

Workspace-local operacije su registracija, instalacija modula, inventar, modul uninstall i sve Contacts operacije. Globalne operacije su Engine instalacija/verzija/help/uklanjanje. Legacy sistemske komande imaju sopstveni eksplicitni prostor `service`.

Privatni direktorijumi i provere putanja jesu zaštita aplikacionog rutiranja, a ne OS izolacija između neprijateljskih agenata istog Linux korisnika. Agent sa neograničenim shell pristupom pod istim UID-jem može direktno čitati druge dostupne fajlove. Cerebro ne uvodi kontejnere, nove naloge, enkripciju ili sandbox. Registracija takođe ne proverava kompletan lanac svih predaka workspace-a; koristite pouzdane pretke. Cooperating workspace operations serialize using a local directory lock; this is not an OS security boundary.

## 7. Potpuna CLI referenca

### 7.1. Zajednička pravila

```text
cerebro [OPTIONS] COMMAND [ARGS]...
```

Root options are `--version` and `--help`. Root commands are `modules`, `uninstall` (Cerebro application only), `ps` and `service`. Root `register`, `install` and `contacts` were removed. Contacts help/commands appear under `modules` only when available in the selected workspace. All implemented command groups support `--help`.

Operation results use JSON on stdout; errors use JSON on stderr and nonzero exit. Help, `modules list`/`info`, and the Y/N/D registration menu use readable text. `modules list --json` exposes detailed inventory for automation. Removal confirmation requests remain JSON events on stderr. Module removal fails clearly on unavailable confirmation input; root application removal keeps its existing cancellation behavior.

### 7.2. Registracija i moduli

| Syntax | Behavior |
| --- | --- |
| `cerebro modules install contacts [-d PATH] [-y]` | Automatically register after consent; install module, database and Skill |
| `cerebro modules list [--json] [-d PATH]` | Catalog descriptions and local status; works without registration |
| `cerebro modules info contacts [-d PATH]` | Detailed description and local status |
| `cerebro modules uninstall contacts [-d PATH] [--dry-run]` | Remove managed module/Skill after DELETE; preserve data |
| `cerebro uninstall [--dry-run]` | Remove only the running application after DELETE |

Inventar razlikuje `available`, `installed`, `incomplete`, `invalid`. Može dodati `data_present`, `legacy_database`, `disabled`, `missing`, putanje upravljanih artefakata i kod greške. Ne otvara bazu radi migracije i ne instalira/popravlja ništa. Nepoznati lokalni katalog/manifest ne dovodi do izvršavanja proizvoljnog koda.

### 7.3. Contacts komande

| Sintaksa | Argumenti i opcije | Izlaz / primer | Greške |
| --- | --- | --- | --- |
| `cerebro contacts create --name NAME [FIELD OPTIONS]` | Obavezno ime; sve opcije polja iz 4.2 | `cerebro contacts create -n Ana --city Beograd`; JSON `contact` | invalid_contact, duplicate_contact, invalid_relation, modul/profil nije dostupan |
| `cerebro contacts list` | Samo help | JSON `contacts`, rastući ID, prazna lista ako nema kontakata | Nevažeća baza/profil ili modul |
| `cerebro contacts get CONTACT_ID` | Pozitivan integer ID | `cerebro contacts get 1`; `contact` sa `resolved_relations` | invalid_arguments/invalid_contact, contact_not_found, nevalidna relacija u bazi |
| `cerebro contacts find [QUERY] [FILTERS]` | Sve opcije iz 4.4, limit 50 | `cerebro contacts find Ana --group Work`; JSON `contacts`, prazna lista je uspeh | Bez upita/filtera, prazan filter, neispravan phone ili limit |
| `cerebro contacts update CONTACT_ID [FIELD OPTIONS]` | Bar jedno polje; isti tekst/JSON field options kao create, favorite/no-favorite i ponovljivi clear-field | `cerebro contacts update 1 --city NoviSad --clear-field notes`; ažurirani `contact` | Bez izmena, nepostojeći ID, set/clear konflikt, nedozvoljeno polje, duplikat/relacija |
| `cerebro contacts stats` | Samo help | JSON `stats`: total_contacts, groups, tags, last_updated | Nevažeće sačuvane kolekcije ili baza |
| `cerebro contacts recent [--limit/-l N]` | 1–1.000, default 10 | `cerebro contacts recent -l 5`; JSON `contacts` | Nedozvoljen limit ili baza |

Primer uspešnog oblika, sa skraćenim sadržajem kontakta:

```json
{"status":"success","contact":{"id":1,"name":"Ana","surname":null,"phone":null}}
```

Stvarni rezultat sadrži i preostala polja, kolekcije, favorite, vremena i kompatibilne aliase; skraćeni primer nije potpuni schema objekat. Primer greške:

```json
{"status":"error","error":"Contact 999 was not found.","code":"contact_not_found"}
```

### 7.4. Legacy service i status

Ove komande su zadržane radi kompatibilnosti; standardna korisnička instalacija ne koristi ih i ne kreira servis. Ciljaju sistemski `cerebro.service`, a ne lokalne profile. `ServiceManager` poziva apsolutni `/usr/bin/systemctl` bez shell interpretacije, sa timeout-om 30 sekundi. Privilegovane akcije iz običnog naloga koriste `/usr/bin/sudo --`. Greška systemctl-a propagira se kao neuspeh, ne kao lažno odsustvo servisa.

| Komanda | Opcije i ponašanje |
| --- | --- |
| `cerebro service start` | Start servisa; nema dodatnih opcija osim help |
| `cerebro service stop` | Stop servisa |
| `cerebro service enable` | Uključivanje pri boot-u |
| `cerebro service disable` | Isključivanje pri boot-u |
| `cerebro service status` | Rich tabela state/PID/activation timestamp/main status; unknown daje neuspeh |
| `cerebro ps` | Kratki tekst `Cerebro Engine: STATE (PID: ...)`; unknown exit 1 |
| `cerebro service uninstall` | `--dry-run`, `--yes/-y`, `--purge/--no-purge`, ponovljivi `--data-dir PATH` |

Legacy uninstall prikazuje stop/disable, uklanjanje `/etc/systemd/system/cerebro.service`, reload, uklanjanje `/opt/cerebro` i wrapper-a `/usr/local/bin/cerebro`. `--yes` je legacy potvrda i nije tačna DELETE potvrda nove korisničke uninstall komande. Izvršenje sistemskog uklanjanja zahteva root; preview ne podiže privilegije. Samostalni `--purge` bez eksplicitnih data putanja i `--data-dir` bez purge se odbijaju. Putanje za purge moraju biti imenovane `cerebro` unutar proverene passwd home putanje sudo korisnika; ne prihvata se proizvoljni HOME. Purge odbacuje root privilegije u posebnom procesu. Zajednički systemd journal se ne briše. Custom sistemski prefix nije podržan bez odgovarajućeg manifesta.

Ovo uklanjanje nije transakcijsko; prethodno obrisani resursi ne vraćaju se pri kasnijoj grešci. Wrapper se uklanja poslednji. Pre bilo kakvog stvarnog korišćenja potrebna je zasebna autorizacija i disposable VM provera. Stari daemon i service template nedostaju u repozitorijumu, pa ove komande nisu dokaz potpuno funkcionalne servisne distribucije.

### 7.5. Instalacioni i razvojni alati

| Alat | Potpune korisničke opcije | Ponašanje |
| --- | --- | --- |
| `install.sh` / `scripts/install_bundle.sh` | Prosleđuju installer argumente | Pronalaze svoj direktorijum; proveravaju Python; korisnički offline tok |
| `scripts/install_cli.py` | `--bundle PATH`, `--prefix PATH`, `--bin-dir PATH`, `--help` | Bundle default uz skriptu; default korisničke destinacije |
| `scripts/build_bundle.py` | Obavezni `--output PATH`; opciono `--wheel-source PATH`, `--help` | Nov izlaz čiji parent postoji; offline source ili preuzimanje pinovanih dependencies; build app wheel bez build isolation; objavljivanje tek kada je staging kompletan |
| `copy_to_vm.sh` | Bez argumenta ili `--print` | Bira jedini aktivni bundle u dist, izuzima history; preview SSH/SCP argumenata bez mreže |
| `scripts/pull_bundle.py` | `--source USER@HOST`, `--port N`, `--remote-dir PATH`, `--download-dir PATH`, `--help` | Reverse pull gotovog bundle-a, zatim opciona zasebna testna instalacija |

`build_bundle.py` ne prepisuje postojeći izlaz. Bundle requirements kombinuje runtime hashes i SHA-256 aplikacionog wheel-a. `--wheel-source` koristi isključivo lokalne wheels; izostavljanje može zahtevati mrežu. Build dependencies moraju biti već dostupne razvojnom okruženju.

`copy_to_vm.sh` je razvojni transfer alat, nije inventar AI profila: ciljana VM lokacija je eksplicitno podešen testni destinacioni string u skripti. Kreira novu destinaciju preko SSH i odbija već postojeći bundle direktorijum, zatim kopira sadržaj bundle-a. Nula ili više aktivnih bundle-ova, symlink i nepotpun bundle izazivaju grešku. `--print` prikazuje plan, ne otvara konekciju. Stvarna mrežna akcija zahteva odobrenje.

`pull_bundle.py` podrazumevano koristi source `ilija@100.65.30.51`, port `2222`, remote `/home/ilija/codex/projects/codex-cli/dist`, download `./cerebro-bundles`. Ove vrednosti su razvojne transfer destinacije, ne registry profila. Port mora biti 1–65535; source oblik USER@HOST/IPv4 bez shell znakova; remote putanja apsolutna sa ograničenim skupom znakova. Helper putem SSH bira najnoviji kompletan bundle po directory mtime, za razliku od transfer skripte sa jednim aktivnim bundle-om. Ne rebuilduje izvor.

Preuzimanje koristi privatni staging i jedinstveni 0700 direktorijum; odbija symlink/special fajlove i nepotpune bundle-ove. SSH host-key/auth provere ostaju uključene. Neuspešan transfer nikada ne pokreće installer. Prompt `Do you want to install? [y/N]` podrazumeva ne; odbijanje/EOF čuva download i ispisuje manual komandu. Prihvatanje bira zasebne putanje `~/.local/share/cerebro-tests/NAME` i `~/.local/bin/cerebro-tests/NAME`; ne registruje workspace. Dijagnostika ograničava stderr, navodi host/port/exit i ne ispisuje ceo udaljeni program. Live reverse SSH/SCP tok nije potvrđen lokalnim stub testovima.

## 8. Razvojna istorija zasnovana na dokazima

Dostupni Git log počinje 9. novembra 2026. Ovaj pregled ne pretpostavlja događaje pre najstarijeg dostupnog commita. Dokumenti pominju stariju Phase A/B i identifikator `5ffaadb`, ali to nije nezavisno potvrđeno dostupnom lokalnom istorijom. Početni commit već sadrži više funkcija; nije moguće iz tog jednog snimka pouzdano rekonstruisati njihove unutrašnje pojedinačne datume.

| Datum / commit | Dokazani milestone | Značaj |
| --- | --- | --- |
| 2026-11-09 `ead7d5d` | Initial commit; izvori CLI-ja, testovi i osnovna dokumentacija | Prva dostupna polazna tačka, ne dokaz prethodne istorije |
| 2026-11-10 `3788a1e`, `739f6f9`, `cc0a7cf` | Git granice, acceptance/merge i manual delivery postupak | Odvojeni razvoj, VM prihvatanje, release i odobrenja |
| 2026-11-10 `4635887` | Registered workspace Contacts i hardened bundle installation | Eksplicitna registracija i stroža provera predaka instalacionih putanja |
| 2026-11-10 `8d039bd` | Registration workflow i pending VM acceptance | Razdvajanje lokalnih rezultata od stvarnog VM prihvatanja |
| 2026-11-10 `422971a`, `9f1dce4` | Manifest-backed user CLI uninstall i zabeležene provere | Venv/manifest/launcher identitet i uklanjanje bez proizvoljnih ciljeva |
| 2026-11-10 `6535caf`, `377325c`, `c2b33cc` | SSH bundle pull, delivery opis, port 2222 i jasnija dijagnostika | Disposable test instalacije i manje nejasne mrežne greške |
| 2026-11-11 `e97b270` | Održavana VM transfer skripta | Jedan eksplicitni transfer ulaz |
| 2026-11-11 `f5eca43` | Konsolidovan Contacts PKM i deterministički filteri | Schema v3, relacije, update/get/stats/recent, Skill/lifecycle/inventory i pretraga u jednoj isporuci |
| 2026-11-12 `5d5b439`, `7f15ee8` | Podešavanje testne VM destinacije i kopiranje sadržaja bundle-a | Organizacija testnog transfera, bez promene baznih Contacts podataka |
| 2026-11-12 `f65a8e8` | CLI uninstall nezavisan od tekućeg workspace-a | Globalni uninstall ne traži registraciju lokalnog profila |
| 2026-11-12 `c09bee5` | Kreiranje VM bundle destinacije pre SCP | Jasno odbijanje kolizije i priprema remote direktorijuma |
| 2026-11-12, aktuelna izmena `0.2.0` | Korisnički lifecycle i lokalna izolacija | Offline source installer, numeric version upgrade/rollback, Engine inventar bez profila, lokalni Skills, workspace routing i centralna dokumentacija (historical; superseded by strict exact-directory binding) |
| Ovaj razvojni zadatak | User install lifecycle, verzije, izolacija i centralna dokumentacija | Dopuna postojećeg offline/manifest pristupa; tačan novi commit navodi završni izveštaj |

`ROADMAP.md` dodatno beleži ranije lokalne rezultate, bez pretvaranja u dokaz današnjeg stanja: početni CLI 75 testova, prva Contacts faza 112, registracija 133 pre hardening-a, zatim 134 prolaza/9 ownership blokada; CLI uninstall 181/9, reverse pull 225/9 i zatim 238/9, prošireni Contacts 285/9, Skill/lifecycle 352/9, konsolidovani PKM/filteri 600/9. To su istorijski zapisi raznih snimaka, ne aktuelni ponovljeni testovi ovog dokumenta. Izmene su uklanjale konkretne utvrđene rizike, uključujući writable-ancestor zamenu interpreter-a i directory-swap pri uklanjanju; ne predstavljaju tvrdnju o potpunoj bezbednosti.

## 9. Testiranje i kvalitet

### 9.1. Organizacija testova

| Test fajl/grupa | Obuhvat |
| --- | --- |
| `test_cli.py`, `test_service_manager.py`, `test_uninstall.py` | CLI/service dispatch, bounded systemctl, greške, legacy cleanup, purge identiteti i delimični neuspeh |
| `test_registration.py` | Eksplicitna i idempotentna registracija, očuvanje podataka, kopirani/strani/nebezbedni profili |
| `test_contacts.py`, `test_contacts_pkm.py`, `test_contacts_find.py` | CRUD bez delete, proširena polja, šeme, postojeće migracije, relacije, fuzzy i deterministički filteri, validacija, Unicode i statistika |
| `test_module_lifecycle.py`, `test_module_inventory.py`, `test_modules_cli.py` | Modul manifesti, snapshot/Skill, instalacija/uklanjanje/reinstall, inventory stanja, modifikovani i nepoznati fajlovi |
| `test_paths.py` | Skill putanje i nevažeće okruženje/putanje |
| `test_cli_uninstall.py`, `test_cli_uninstall_commands.py` | Tekuća venv identifikacija, cwd nezavisnost, dry-run, tačan DELETE, zaštita manifesta i symlink-a, očuvanje podataka |
| `test_packaging.py`, `test_simple_install.py`, `test_install_paths.py`, `test_cli_installer_metadata.py` | Offline instalacija, launcher van checkout-a, import izolacija, hash rollback, ownership i metadata permissions |
| `test_engine_lifecycle.py` | Stvarni offline wheels/pip/venv, verzije i rollback, dva profila, uninstall iz tri direktorijuma i reinstall; poznati sistemski ownership modelovan je samo u testovima |
| `test_source_install.py` | Automatska offline priprema build dependencies/bundle-a iz checkout-a i odbijanje nedostajućih wheels |
| `test_engine_install_safety.py`, `test_workspace_isolation.py` | PATH idempotentnost/preflight/zaštita shell fajlova, exact CWD / explicit directory selection, independent child workspaces, zabrana spoljašnjih putanja i odsustvo globalnog inventara |
| `test_installer.py` | Shell installer entry point i bezbedno odbijanje nevažećih ulaza |
| `test_pull_bundle.py`, `test_copy_to_vm.py` | Stubbed SSH/SCP, odabir bundle-a, argumenti, publikacija download-a, timeout/error i odbijanje kolizije |

Testovi koriste privremene direktorijume, sintetičke kontakte i mock servisne pozive. Prolazak mock testa nije dokaz izvršenog produkcionog systemctl-a ili SSH transfera. Integracioni offline testovi zahtevaju wheels u `.artifacts/wheels/` ili `CEREBRO_TEST_WHEEL_SOURCE`; nedostajuće zavisnosti nisu dozvola za izmišljeni prolaz.

### 9.2. Reprodukovanje provera

```bash
.venv/bin/python -m pytest -q tests/test_registration.py tests/test_module_lifecycle.py
.venv/bin/python -m pytest -q tests/test_contacts_pkm.py tests/test_contacts_find.py
.venv/bin/python -m pytest -q tests/test_cli_uninstall.py tests/test_cli_uninstall_commands.py
.venv/bin/python -m pytest -q tests/test_packaging.py tests/test_simple_install.py
.venv/bin/python -m ruff check
bash -n install.sh
sh -n scripts/install_bundle.sh
sh -n copy_to_vm.sh
git diff --check
```

Za STANDARD promenu proveravaju se relevantni testovi i proširuje obuhvat kada promene dodiruju zajedničke ili kritične komponente. RELEASE se pokreće samo na eksplicitan zahtev i uključuje zaseban novi bundle, disposable shell instalaciju, VM prihvatanje i odobrenje merge-a. Detalji su u `WORKFLOW.md`. Produkcioni podaci, venv, baze i tajne ne pripadaju commit-u.

### 9.3. Dokazi i granice ove dokumentacije

Current CLI refactor verification: **699 passed, 9 failed** in the full suite.
The nine failures are existing installer namespace ownership blockers; validation
was not weakened. Final lifecycle/workspace/inventory tests passed (69), additional
CLI/inventory checks passed (52), and routing checks passed (65). Security/QA review
confirmed the fixes without remaining confirmed HIGH/CRITICAL findings in scope.
The new local candidate has matching scripts/application source and pinned hashes;
installed launcher smoke passed with installer-only system ownership modeled.
Actual positive shell installation, VM and Hermes acceptance remain pending.
See REAL_TEST.txt for the candidate and exact acceptance procedure.

Historical evidence before the CLI refactor (commands below were the earlier syntax):

Za pripremu ovog dokumenta pročitani su kompletni aplikacioni moduli, installer/build/transfer mehanizmi, test inventar, product/roadmap/workflow/README i dostupni hronološki Git log. Izvršeni su `--help` za top-level CLI, svih sedam Contacts komandi, modules/list, register/install/uninstall, svih šest service komandi i ps; svi pregledani help pozivi završili su kodom 0. Provera help-a ne izvršava operacije nad stvarnim bazama. Dodatno je izvršeno 20 dokumentovanih workspace CLI primera preko Typer test runner-a u privremenom direktorijumu: register/install, dva sintetička kontakta sa relacijom, list/get, fuzzy i filter pretraga, update/clear, stats/recent, inventory, modul dry-run/DELETE uninstall i reinstall. Svi pozivi su uspeli; završni pregled potvrdio je očuvana oba kontakta. Taj test primera nije zamena za stvarnu shell instalaciju Engine-a.

Raniji kompletan izvršeni `pytest -q --tb=line` završio je sa **641 passed, 9 failed**. Devet neuspeha dolazi iz postojećih `test_packaging.py` i `test_simple_install.py` instalacionih scenarija: namespace prikazuje sistemske pretke kao UID 65534, a deo putanja ima group-write dozvole. Bezbednosne provere odbijaju te uslove pre instalacije; testovi nisu preskočeni niti su produkcione zaštite oslabljene. Zbog toga status ove isporuke ostaje **IMPLEMENTED**, uz nepotpunu stvarnu Linux/VM instalacionu potvrdu.

Dodatno su prošli završni fokusirani installer/inventory testovi (**50**) i novi offline checkout bootstrap testovi (**2**). Kompletan run obuhvatio je nove lifecycle i profile-isolation scenarije sa stvarnim wheels, pip, venv, instaliranim CLI-jem i SQLite. Samo u testovima je modelovano root vlasništvo poznatih sistemskih predaka; to nije potvrda nemodelovanog shell instaliranja u ovom namespace-u. Uključen je i stvarni istorijski upgrade `0.1.0` → `0.2.0`, iz Git commit-a `c09bee581fe9d775c4c4d52e7a06f98e77dcc721`, sa očuvanjem neinventarisanog backup-a i obe baze bez obilaska starog Engine stabla. Taj regression test zahteva da Git objekat postoji lokalno.

Ruff, shell syntax i `git diff --check` provere prošle su. Nezavisni interni Security pregled nije ostavio potvrđene HIGH/CRITICAL nalaze; nezavisni QA pregled nije našao blokirajuću regresiju. Pregledi ne predstavljaju Hermes ili VM acceptance. Nisu potvrđeni live Hermes, stvarna VM acceptance, reverse SSH/SCP i produkcioni deployment. Ne postoji integrisan nezavisan Hermes reviewer.

## 10. Trenutno stanje i budući razvoj

### Implemented

- Linux CLI sa izolovanim korisničkim venv, offline wheels, idempotentnom instalacijom, proverom numeričkih verzija, kandidat/rollback nadogradnjom, PATH podešavanjem i manifest-backed uklanjanjem.
- Automatic local registration after confirmation; independent workspace databases and manifests without a global registry.
- Contacts schema v3, create/list/get/find/update/stats/recent, kolekcije, relacije, favorite i vremena.
- Prepoznata istorijska v1/v2 kompatibilnost, provera integriteta i odbijanje nepoznatih šema.
- Modul instalacija/inventar/uklanjanje/reinstall, Skill seeding i očuvanje baze.
- JSON komunikacija, deterministički filteri i fuzzy pretraga.
- Razvojni bundle builder, VM copy alat i opciona reverse-pull implementacija.
- Legacy service komande i ograničeni sistemski cleanup kod.

### Incomplete

- Potpuno stvarno VM/Hermes prihvatanje i produkciona instalaciona potvrda nisu ustanovljeni lokalnim testovima.
- Legacy servisna distribucija nema daemon/template; systemd produkcioni tok nije potvrđen.
- Automatska popravka prekinute inicijalizacije nije implementirana; poznato nepotpuno stanje se odbija.
- Isti UID nije granica poverljivosti protiv agenta sa shell pristupom. Nema enkripcije ili agent authentication-a.
- Pretraga je linearna, a `list` nema paginaciju; polja datuma/e-mail/URL nemaju semantičku validaciju.
- Instalacioni filesystem ownership zahtevi mogu blokirati neke sandbox namespace-ove.
- Bezbedno potpuno vraćanje već delimično obrisanog Engine stabla nije moguće; removal prijavljuje neuspeh.

### Planned

Sledeće je eksplicitno navedeno kao preostali rad u `PRODUCT.md`/`ROADMAP.md`, bez obećanja roka:

- Stvarno VM i Hermes prihvatanje, reverse SSH/SCP provera i potvrda legacy deployment-a.
- Brisanje pojedinačnih kontakata, relokacija profila i recovery tooling.
- Razmatranje jače OS izolacije, kredencijala, enkripcije i rukovanja ključevima pre osetljivih podataka.

Ideje `i`, `--install` i `mini` nemaju usaglašenu semantiku i nisu podržane komande. Budući reminder-first predlog je superseded postojećim CLI/modul/Contacts pristupom; ne treba ga predstavljati kao implementirani modul. Novi moduli i interfejsi ne postoje samo zato što je arhitektura modularna.

## 11. Praktični primer rada AI agenta

### 11.1. Instalacija i registracija

Koristite pouzdani pripremljeni bundle i novi namenski workspace. Primer putanje je placeholder, ne zahtev da se koristi baš ta lokacija.

```bash
cd /putanja/do/bundle-a
./install.sh
# Ako je installer dodao PATH, nastavite u novom terminalu.
cerebro --help
mkdir -m 700 /putanja/do/novog-workspace-a
cd /putanja/do/novog-workspace-a
cerebro modules install contacts
# Na prompt za instalaciju: yes
cerebro modules list
```

### 11.2. Kreiranje, veze i pretraga

U praznoj sintetičkoj bazi prvi ID-jevi su obično 1 i 2; u stvarnom radu agent mora koristiti ID-jeve koje komande vrate.

```bash
cerebro contacts create --name Ana --surname Petrovic \
  --phone '+381 (64) 123-456' --email ana@example.test \
  --city Beograd --country Serbia --company Example \
  --groups '["Work"]' --tags '["VIP","Client"]' --favorite
cerebro contacts create --name Marko --surname Ilic \
  --relations '[{"type":"colleague","target_id":1}]'
cerebro contacts list
cerebro contacts get 2
cerebro contacts find Ana
cerebro contacts find Anp
cerebro contacts find --first-name Ana --country Serbia --group Work --favorite
cerebro contacts find --phone '64 123' --tag VIP
cerebro contacts find Ana --company Example --category Client
```

Poslednji primer može vratiti praznu listu jer kreirani kontakt nema `category Client`: AND filter ne izmišlja nedostajuću kategoriju. Približni upit može vratiti nula rezultata ako ne dostigne prag; agent proverava JSON rezultat.

### 11.3. Izmena i pregled aktivnosti

```bash
cerebro contacts update 1 --notes 'Met at a synthetic test event' \
  --category Client --tags '["VIP","FollowUp"]'
cerebro contacts update 1 --no-favorite --clear-field company
cerebro contacts stats
cerebro contacts recent --limit 5
```

### 11.4. Drugi nezavisan workspace

```bash
mkdir -m 700 /putanja/do/drugog-workspace-a
cd /putanja/do/drugog-workspace-a
cerebro modules install contacts --yes
cerebro contacts list
```

Nova prazna lista pripada drugoj bazi. Nema komande za ispis prvog workspace-a. Povratak u prvi workspace bira njegovu lokalnu registraciju; nema globalne trenutne-profile postavke.

### 11.5. Uklanjanje i povratak bez gubitka baze

```bash
cd /putanja/do/novog-workspace-a
cerebro modules uninstall contacts --dry-run
cerebro modules uninstall contacts
# Uneti DELETE; baza i registracija ostaju.
cerebro modules install contacts --yes
cerebro contacts list

cd /tmp
cerebro uninstall --dry-run
cerebro uninstall
# Uneti DELETE; oba workspace-a ostaju.

cd /putanja/do/bundle-a
./install.sh
cd /putanja/do/novog-workspace-a
cerebro contacts list
```

Poslednji pregled koristi preostalu bazu prvog workspace-a. Engine uklanjanje ne mora da sadrži prethodno uklanjanje modula; prethodni modul uninstall u primeru samo pokazuje njegov nezavisan životni ciklus.
