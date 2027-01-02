# Korisnički priručnik za Cerebro

Ovde počinje korisnički priručnik za rad sa Cerebrom. Za postavljanje i
referencu komandi pogledajte [glavni README](../../README.md).

- [Kome se asistent obraća](USER.sr.md) objašnjava opcioni izbor kontakta
  posle inicijalizacije, način obraćanja i granice privatnog konteksta.
- [Veze između kontakata](CONTACT_RELATIONS.sr.md) pokazuje kako da proverite
  smer veze, promenite jednu ulogu, sačuvate istoriju i dopunite rečnik.
- [Prelazak sa šeme Contacts 9 na 10](WORKSPACE_MIGRATION.sr.md) objašnjava
  kako da sačuvate postojeći prostor, razjasnite stare veze i proverite ishod
  kada status za Contacts prikazuje `migration_required`.
- [Rokovi za zadatke](#rokovi-za-zadatke) pokazuju kako da zadate dan ili
  tačno vreme, proverite kašnjenje i promenite ili uklonite rok.
- [Timeline — istorija renoviranja](TIMELINE.sr.md) objašnjava kako da
  obuhvatite podgrane, nastavite pregled i ispravite mesto događaja.
- [Kako asistent proverava ceo zahtev](REQUEST_COMPLETION.sr.md) prati primer
  sa dva kontakta, vezom i beleškom. U razvojnoj verziji 1.0.0a5 sa izmenom
  UX008, `cerebro capabilities --module contacts --schema --json` prikazuje
  dostupne komande, njihove parametre i način provere. Prikaz ne daje dozvole.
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

## Kratak prikaz i detalji

Ovo važi za izvorni kod Next CLI, verziju `1.0.0a5` sa izmenom BTS-UX-005.
U registrovanom prostoru pokrenite `cerebro tasks list`. Uz naziv zadatka
vidite stanje, prioritet i rok ako je zadat. Za pun ID i dostupna tehnička
polja koristite `cerebro tasks list --details`. Isti prikaz dobijate i uz
`cerebro --details tasks list` ili `cerebro tasks --details list`.
Pri izboru istoimenih zapisa proverite ceo ID.

U razvojnoj verziji `1.0.0a5` sa izmenom BTS-UX-006 komanda
`cerebro contacts list` prikazuje samo kolone `ID`, `Name` i `Surname`.
Svaki kontakt ima svoj red. Istoimene kontakte razlikujte po punom
lokalnom broju u izabranom prostoru. Ako prezime nedostaje,
u koloni `Surname` stoji `—`. Duga imena i prezimena prelamaju se unutar
kolona. Za praznu listu vidite `Contacts: No results.`

`--details` prikazuje podatke koje je komanda već vratila. Komandom
`cerebro contacts list --details` vidite i veze iz kratkog odgovora ako
postoje. Za sve dostupne podatke, uključujući telefone, adrese e-pošte
i beleške, koristite `cerebro contacts list full --details`. Za ceo tekst
beleške upotrebite `cerebro notes get ID` sa njenim punim ID-jem. Proverite
`Next offset`, broj rezultata i upozorenja o skraćenju ili nedostupnosti.
Za skripte koristite `--json`. Uz obe opcije rezultat je i dalje isti JSON.
Izbor prikaza ne ponavlja radnju, ne menja prava i ne daje potvrdu.

U spiskovima kalendara početak i kraj termina prate vremensku zonu prikaza.
Za pojedinačni događaj važi njegova poznata zona, a ako nedostaje, sistemska
zona ili UTC kada sistemska nije dostupna. Celodnevni datumi ostaju isti.
[Primer pripreme za sastanak](TUTORIAL.sr.md#priprema-za-sastanak) pokazuje
kako da proverite termin i pročitate odluke projekta.

## Rokovi za zadatke

Ovo važi za razvojnu verziju `1.0.0a5` sa izmenom TASKS-001. U svom radnom
prostoru zapišite da ponudu treba poslati do kraja 29. februara.

```sh
cerebro tasks create --title "Poslati ponudu" --due-date 2028-02-29
cerebro tasks list --due-date-after 2028-02-29 --due-date-before 2028-02-29
```

U spisku aktivnih zadataka videćete ponudu sa datumom, bez sata i minuta.
Za zadatak bez roka izostavite i `--due-date` i `--due-at` pri unosu.
Rok ne zakazuje podsetnik, ne menja kalendar i ne završava zadatak.

U sledećim komandama zamenite `ID` punom oznakom zadatka iz
`cerebro tasks list --details`. Prvo proverite rok, zatim ga pomerite
na 15 časova po beogradskom vremenu tog dana i na kraju ga uklonite.

```sh
cerebro tasks get ID --timezone Europe/Belgrade
cerebro tasks update ID --due-at 2028-02-29T15:00:00+01:00
cerebro tasks get ID --json
cerebro tasks update ID --clear due-at
```

Treća komanda prikazuje isti trenutak kao `14:00` po UTC i `due_date` kao `null`.
Da biste se vratili na ceo dan, upotrebite
`cerebro tasks update ID --due-date 2028-02-29`. Takav rok uklanjate sa
`cerebro tasks update ID --clear due-date`. Jedan rok zamenjuje drugi.
Ako menjate samo naslov, rok ostaje isti. Ponavljanje iste vrednosti ne
menja vreme poslednje izmene. Ako zadate oba roka ili nepostojeći datum,
Cerebro odbija celu izmenu. Ako je zadatak povezan sa zapisom u modulu
Timeline, u pregledu tog zapisa videćete trenutni rok zadatka.

Za ceo dan kašnjenje počinje kada u izabranoj zoni počne sledeći dan.
Za tačno vreme počinje čim taj trenutak prođe. Završeni zadaci i zadaci
bez roka ne kasne. Običan prikaz koristi lokalnu zonu ako je poznata.
Ako je sistem morao da pređe na UTC jer ne zna zonu, nema procene kašnjenja.
Možete izričito izabrati `--timezone UTC` ili drugu IANA zonu.
U JSON prikazu dobijate `overdue` samo kada navedete zonu, na primer
`cerebro tasks get ID --timezone Europe/Belgrade --json`.

Za rokove sa satnicom koristite `--due-after` i `--due-before` sa vremenom
i oznakom `Z` ili pomakom kao što je `+01:00`. U obe vrste pretrage možete
zadati jednu ili obe granice. Rezultat obuhvata i same granice.
Svaka pretraga bira samo svoju vrstu roka pre podele
na stranice. Za obe vrste pokrenite dve odvojene pretrage.

### Ako imate starije zadatke

Ako prostor traži prelazak sa šeme 1 na 2, zadaci se ne menjaju sami.
Vlasnik u istom prostoru prvo pokreće `cerebro workspace status --json` i
`cerebro workspace migrate --module tasks --preview --json`. Pregled ništa
ne menja. Proverite putanju, oznaku prostora, broj zadataka i prepreke
(`blockers`). Ako postoji prepreka, uključujući zajedničku zaštitu
(`shared_recovery_requires_complete_source`), stanite. Ne isključujte zaštitu.

Samo vlasnik u lokalnom terminalu pokreće `cerebro workspace migrate --module tasks`
i posle provere potvrđuje sa `yes`. Pre izmene Cerebro pravi i proverava
rezervnu kopiju. Stari rokovi, oznake, vremena, veze i zadaci u korpi ostaju
sačuvani. Ponovo proverite stanje prostora i nekoliko poznatih zadataka.

Ako se postupak prekine, zaustavite upise. Cerebro prvo menja bazu zadataka,
a zatim beleži novu verziju u modulu Graph. Prvi korak je možda već uspeo.
Sačuvajte poruku i kopiju, proverite stanje zaštite i ponovite samo pregled.
Ako vidite `resume=true` i nema prepreka, nastavak zahteva novu potvrdu
i proveru stare kopije. Tada se dovršava samo drugi korak.
Ako zaštita još čeka potvrdu, pogledajte
[postupak oporavka](../WORKSPACES_A2.md#tasks-schema-1-to-2).

## Kada komanda traži potvrdu

Ovo uputstvo važi za izvorni kod BTS-UX-004. Ponašanje instaliranog paketa
zavisi od njegove verzije. Pre rada proverite putanju komandom `pwd -P`,
a za registrovan prostor i `cerebro workspace status`.

U ličnom lokalnom terminalu čitanje, pregled, računanje, čuvanje nacrta
i pojedinačna izmena u okviru postojećih prava izvršavaju se odmah.
Na primer, `cerebro contacts delete 7` odmah premešta samo kontakt 7 u
korpu ako postoji i dostupan je. Proverite ID pre komande. Veze ostaju
sačuvane. `cerebro contacts restore 7` vraća isti kontakt. Za projekat sa
zapisima ili listu sa stavkama prvo dobijate upozorenje o tome šta će još
biti sakriveno. Za uklanjanje svih veza komandom `contacts remove-relation`,
trajno brisanje grupe ili vraćanje stare revizije preko trenutnog sadržaja
potrebna je potvrda. U UX009 komande `contacts relations end` i
`contacts relations replace` odmah menjaju jednu vezu ako se njen ID poklapa
sa zadatim. Proverite [trenutno stanje](CONTACT_RELATIONS.sr.md) pre izmene.

Cerebro prikazuje prostor, cilj i posledice osetljive radnje. Na primer,
pri opozivu prava za brojanje kontakata i čitanje istorije, Workflow gubi
pristup brojanju i starim rezultatima. Kontakti ostaju sačuvani. Poslednji
red je uvek isti.

```text
Type yes to confirm or press Enter to cancel:
```

Za potvrdu otkucajte tačno `yes` malim slovima bez razmaka i pritisnite
Enter. Sam Enter, `y`, `YES`, drugi tekst, Ctrl+C ili kraj unosa otkazuju
radnju. Ako se cilj, prava ili revizija promene, proverite trenutno stanje
pre novog pokušaja. Za detalje koristite `definitions rights show`,
`definitions diff`, `workflows plan-show` ili odgovarajući pregled pre izmene.
Promena prava, aktivacija definicije, uključivanje ili isključivanje modula
i odobrenje Forge koda traže zasebnu odluku za svaku komandu.

`--json` menja prikaz. Pitanje se ispisuje na ulaznom terminalu, rezultat
na standardnom izlazu, a greške na izlazu za greške. Cev, fajl, promenljiva
okruženja, JSON polje i MCP ne mogu da daju lični odgovor. Samo komande
koje već podržavaju `--yes` ili `-y` zadržavaju taj način ovlašćenog rada
bez terminala. Ove opcije ne preskaču pitanje na terminalu. Terminal ne
dokazuje ko kuca. Procesi pod istim sistemskim nalogom nisu međusobno
izolovani. Instalacija i njeno održavanje, administracija Recovery i MCP
imaju zasebna pravila.

Za prelazak sa šeme Contacts 9 na 10 u izmeni UX011 vlasnik prvo pokreće
`cerebro workspace migrate --module contacts --preview` u postojećem
prostoru. Pregled ništa ne menja. Čak i kada su sve veze razjašnjene,
potrebni su [privatan predlog i lična potvrda](WORKSPACE_MIGRATION.sr.md).
`init` i `modules enable` ne prevode postojeće kontakte u novu šemu.

## E4.2 — sačuvani planovi u terminalu

Izvorni kod `1.0.0a5`, grana `feature/bts-schema-core`, čeka nezavisnu
proveru. Ovde `cerebro` označava CLI iz tog izvora. Postojeći Forge tokovi
i dalje koriste `workflows save`, `show`, `run` i `execution`. Za planove sa
zapisima koristite komande `plan-*`. Nema Web interfejsa ni mrežnog servisa.

### Priprema primera Materijali → Topljenja

Radite samo u novom, praznom privatnom probnom prostoru. Primer za Bash koristi
Python 3 za pripremu JSON zahteva i čitanje odgovora. Za Forge je potreban
podržani izolovani izvršilac na Linux x86_64 sa CPython 3.12 i odgovarajućim
Pillow paketom. Neka `TMPDIR` pokazuje na privatni probni direktorijum izvan
radnog prostora. Tamo držite ulazne fajlove i izlaz CLI komandi. Nemojte
menjati fajlove u prostoru između pregleda i potvrde.

```sh
umask 077
D=$(mktemp -d "${TMPDIR:?}/flow.XXXXXXXX")
cerebro init
cerebro definitions prepare-recovery
cerebro workflows --help
cerebro capabilities --module workflows --json
cat > "$D/materials.json" <<'JSON'
{"schema_version":"1.0","kind":"module","id":"user.materials","revision":1,
 "name":"Materijali","fields":{"mass":{"type":"number"},"control":{"type":"number"}},
 "operations":[{"id":"record.create","contract_version":1},{"id":"record.read","contract_version":1},
               {"id":"record.list","contract_version":1},{"id":"record.update","contract_version":1}]}
JSON
cat > "$D/melts.json" <<'JSON'
{"schema_version":"1.0","kind":"module","id":"user.melts","revision":1,
 "name":"Topljenja","fields":{"cost":{"type":"number"}},
 "operations":[{"id":"record.create","contract_version":1},{"id":"record.read","contract_version":1},
               {"id":"record.list","contract_version":1}]}
JSON
for m in materials melts; do
  cerebro definitions rights replace "user.$m" 0 definition.read definition.edit definition.activate effect.read effect.write
  cerebro definitions activate "$D/$m.json"
done
cerebro definitions rights replace user.materials 1 definition.read definition.use effect.read effect.write record.read record.list record.create record.update record.history
cerebro definitions rights replace user.melts 1 definition.read definition.use effect.read effect.write record.read record.list record.create record.history
cerebro user.materials create --revision 1 --request-id mat-1 --fields '{"mass":10,"control":4}' --json > "$D/selected.json"
cerebro user.materials create --revision 1 --request-id mat-2 --fields '{"mass":5,"control":2}'
cerebro user.melts list
```

Prva priprema zaštite je neposredna. Svaku promenu prava i aktivaciju potvrdite sa `yes`.
Ako neki korak ne uspe, stanite i proverite stanje. Očekujte dva materijala i
prazna Topljenja. Prava za vidljivost cele definicije moraju pokrivati sve
deklarisane operacije. Za naknadni pregled ishoda treba i `record.history`
na svakom uključenom korisničkom modulu. Plan ne dodeljuje prava.

### Tri odvojeno odobrena alata

Alati udvostručuju masu, oduzimaju jedan i množe rezultat sa tri.
Pročitajte izvor i proverite otisak svake verzije pre lične potvrde na
terminalu. Sledeće komande prepisuju tačne ID-eve i otiske iz JSON odgovora.
Nijedna ne šalje odgovor umesto vas.

```sh
python3 - "$D" <<'PY'
import json, pathlib, sys
directory = pathlib.Path(sys.argv[1])
port = {"type": "Number", "required": True}
for name, expr in [("Double", "* 2"), ("Loss", "- 1"), ("Price", "* 3")]:
    tool = {"name": name, "description": name, "inputs": {"x": port}, "outputs": {"y": port},
            "source": "def run(inputs):\n    return {'y': inputs['x'] " + expr + "}"}
    (directory / (name + ".json")).write_text(json.dumps(tool))
PY
for tool in Double Loss Price; do
  cerebro forge create --request "@$D/$tool.json" --json > "$D/$tool-created.json"
  cerebro forge show --request "{\"target\":\"$tool\",\"version\":1}"
  approval=$(python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; print(json.dumps(dict(target=d["id"],version=d["version"],fingerprint=d["fingerprint"])))' < "$D/$tool-created.json")
  cerebro forge approve --request "$approval"
done
V='{"representation_version":1}'
cerebro workflows plan-operations --request "$V" --json > "$D/choices.json"
cat "$D/choices.json"
```

Svaki element `data.operations` prikazuje dozvoljenu operaciju, ulaze,
izlaze, tipove i ograničenja. Kopirajte `selection` i dodajte jedinstveni
`id` koraka. Ista operacija sme da se pojavi više puta. Verzija JSON
prikaza je `representation_version`, revizija plana je `revision`, verzija
ugovora operacije je `version`, a verzija alata je `tool_version`.

### Sastavljanje, provera i odobrenje

Ovo je čitljiv primer zahteva. Tri oznake alata zamenjuju se izborima
iz kataloga pre slanja. U definiciju ne unosite podatke konkretnog pokretanja.

```sh
cat > "$D/template.json" <<'JSON'
{"representation_version":1,"definition":{
  "id":"flow.melt","name":"Obračun topljenja","revision":1,
  "description":"Pregled cene pre upisa",
  "trigger":{"kind":"manual","fields":{"selected":{"type":"record"}}},
  "steps":[
    {"id":"read","operation":"record.read","version":1,"module":"user.materials","revision":1},
    {"id":"double","choice":"Double"},
    {"id":"loss","choice":"Loss"},
    {"id":"price","choice":"Price"},
    {"id":"save","operation":"record.create","version":1,"module":"user.melts","revision":1}],
  "links":[
    {"from":{"source":"trigger","port":"selected"},"to":{"step":"read","port":"ref"}},
    {"from":{"source":"read","port":"mass"},"to":{"step":"double","port":"x"}},
    {"from":{"source":"double","port":"y"},"to":{"step":"loss","port":"x"}},
    {"from":{"source":"loss","port":"y"},"to":{"step":"price","port":"x"}},
    {"from":{"source":"price","port":"y"},"to":{"step":"save","port":"cost"}}],
  "outputs":{"price":{"source":"price","port":"y"}}}}
JSON
python3 - "$D" <<'PY'
import json, pathlib, sys
d = pathlib.Path(sys.argv[1])
plan = json.loads((d / "template.json").read_text())
catalog = json.loads((d / "choices.json").read_text())["data"]["operations"]
for step in plan["definition"]["steps"]:
    if "choice" in step:
        name = step.pop("choice")
        selection, = [op["selection"] for op in catalog
                      if op["name"] == name and op["selection"]["operation"] == "forge.run"]
        step.update(selection)
(d / "plan.json").write_text(json.dumps(plan, indent=2))
PY
P='{"representation_version":1,"id":"flow.melt","revision":1}'
cerebro workflows plan-check --request "@$D/plan.json"
cerebro workflows plan-save --request "@$D/plan.json"
cerebro workflows plan-list --request "$V"
cerebro workflows plan-show --request "$P" --json > "$D/view.json"
cat "$D/view.json"
cerebro workflows plan-check --request "$P"
review=$(python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; print(json.dumps({k:d[k] for k in ("representation_version","id","revision","fingerprint")}))' < "$D/view.json")
cerebro workflows plan-approve --request "$review"
```

`plan-check` proverava strukturu bez obračuna ili upisa. Posle čuvanja
očekujte `approval_required`. Pregledajte kartice, veze, odredište i otisak.
Za ovaj plan sa kodom i predlogom upisa unesite `yes` uz `plan-approve`.
Odobrenje plana ništa ne upisuje u Topljenja.
Odobrenje važi samo za tu reviziju do opoziva ili izmene. Za svako novo
čuvanje povećajte reviziju za jedan, čak i za promenu imena, opisa ili
povratak na raniji sadržaj. Ponovo pregledajte i odobrite. Raspored pripada
klijentu. Opcioni `layout` uz `plan-show` prihvata `positions` po ID-u
koraka sa koordinatama `x` i `y`, `zoom` i `appearance` (`light` ili `dark`).
Ne čuva se u planu, ne prima rezultate i ne menja odobrenje.

### Pregled i zaseban upis

```sh
ID=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["record"]["ref"]["record_id"])' < "$D/selected.json")
run="{\"representation_version\":1,\"id\":\"flow.melt\",\"revision\":1,\"request_id\":\"melt-01\",\"inputs\":{\"selected\":{\"module_id\":\"user.materials\",\"record_id\":\"$ID\"}}}"
cerebro workflows plan-preview --request "$run" --json > "$D/preview.json"
cat "$D/preview.json"
cerebro user.melts list
ref=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["reference"])' < "$D/preview.json")
lookup="{\"representation_version\":1,\"reference\":\"$ref\"}"
cerebro workflows plan-outcome --request "$lookup"
cerebro workflows plan-confirm --request "$lookup"
cerebro workflows plan-outcome --request "$lookup" --json
cerebro user.melts list
cerebro user.materials read "$ID"
```

Pre potvrde očekujte `preview`, ID prostora, `record.create`, `user.melts`,
reviziju 1, `cost` 57 i praznu listu Topljenja. Pregled daje i tačnu komandu
`confirmation_command` za isti prostor. Tek posle provere lično unesite
`yes` na terminalu. Prazan odgovor ili odbijanje ne potvrđuju upis.
Posle uspeha očekujte isti `execution_id`, jedan zapis verzije 1, njegov
`record.ref.record_id`, `written: true` i `protected: true`. Oba materijala
ostaju nepromenjena. Proverite zapis komandom `cerebro user.melts read ID`
sa dobijenim ID-em. Za drugi rezultat, u reviziji 2 promenite vezu
`read.mass` u `read.control`, ponovite proveru, čuvanje i odobrenje, pa
zatražite pregled sa revizijom 2 i ključem `melt-02`. Očekujte 21.

Ako se izgubi odgovor pregleda, ponovite identičan zahtev sa istim
`request_id`. Ako je pregled sačuvan, obračun se ne ponavlja. Prekinut
obračun bez sačuvanog predloga mora se izračunati ponovo. Ako se izgubi
odgovor potvrde, prvo proverite `plan-outcome`. Za nastavak ponovite
`plan-confirm` sa istom referencom i ponovo lično potvrdite. Komanda ne
pokreće alate. `confirmed` označava sačuvanu odluku, `publication_pending`
započetu objavu, a `protection_pending` već upisan zapis koji još čeka
zaštitu. Sačuvajte referencu. Za prekinutu zaštitu već izvršene promene
posle provere stanja koristite `cerebro recovery reprotect --workspace "$PWD"`.
Recovery ne započinje nepotvrđeni upis. Nedostupan ishod ne dokazuje
da upisa nije bilo. Do razjašnjenja ne koristite nov ključ.

Izmena izvora, odredišta, plana, alata ili druga zaštićena promena između
pregleda i upisa zahteva nov pregled. Prethodni međurezultati nisu dostupni.
Za opoziv prve revizije dok je još aktivna pokrenite
`cerebro workflows plan-revoke --request "$P"` i potvrdite. Opoziv blokira
izvršavanje i stare ishode. Isključenje modula ili nedostatak prava takođe
sprečavaju prikaz. Lokalna potvrda ne razlikuje vlasnika i agenta na istom
OS nalogu. Budući server zahteva posebno ovlašćenje.

### Brojanje bez Forge alata

U istom primeru posle završenog upisa sačuvajte zaseban plan. Filter je
deo definicije. Prazan skup daje nulu.

```sh
cat > "$D/count.json" <<'JSON'
{"representation_version":1,"definition":{
  "id":"flow.heavy","revision":1,"name":"Masa najmanje deset",
  "trigger":{"kind":"manual","fields":{}},
  "steps":[{"id":"rows","operation":"record.list","version":1,"module":"user.materials","revision":1},
           {"id":"total","operation":"count","version":1}],
  "filters":{"rows":{"operator":"gte","field":"mass","value":10}},
  "links":[{"from":{"source":"rows","port":"items"},"to":{"step":"total","port":"items"}}],
  "outputs":{"matches":{"source":"total","port":"count"}}}}
JSON
cerebro workflows plan-check --request "@$D/count.json"
cerebro workflows plan-save --request "@$D/count.json" --json > "$D/saved.json"
cat "$D/saved.json"
review=$(python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; print(json.dumps({k:d[k] for k in ("representation_version","id","revision","fingerprint")}))' < "$D/saved.json")
cerebro workflows plan-approve --request "$review"
cerebro workflows plan-run --request '{"representation_version":1,"id":"flow.heavy","revision":1,"inputs":{},"request_id":"count-01"}' --json
```

Očekujte `data.result.matches` jednako 1, bez novog zapisa u Topljenjima.
Ručno pokretanje čuva ishod u zaštićenoj istoriji. Brojanje je ograničeno
na 5.000 redova i 256 stranica. Podržani su linearni planovi, skalarni
Forge portovi i najviše jedan završni upis u drugi korisnički modul.
Nema grananja, petlji, rasporeda ni pozadinskog izvršavanja.

## E4.3 — brojanje aktivnih kontakata iz terminala

Razvojni izvor `1.0.0a5` na grani `feature/bts-schema-core` čeka nezavisnu
proveru. U ovom primeru `cerebro` označava CLI iz tog izvora. Plan čita
aktivne kontakte preko `builtin.contacts` i vraća samo broj. Kontakti u
korpi se preskaču. Plan ne prima ručno sastavljen spisak, ne prikazuje
pojedinačne kontakte i ne može da ih menja. Nema filtera, Forge alata,
Web interfejsa ili servera u ovom primeru.

### Priprema i prava

Pokrenite Bash u **novom, praznom, privatnom probnom direktorijumu** sa
izolovanim korisničkim okruženjem. Koristite samo probne podatke. Neka
`TMPDIR` bude privatan direktorijum izvan radnog prostora. Za obradu JSON
odgovora potreban je Python 3. Ako neki korak ne uspe, stanite i proverite
stanje. U praznom privatnom prostoru `init` i prva priprema zaštite prolaze
bez pitanja. Promenu prava potvrdite sa `yes` posle provere prostora i prava.

```sh
umask 077
D=$(mktemp -d "${TMPDIR:?}/contacts.XXXXXXXX")
cerebro init
cerebro definitions prepare-recovery
cerebro definitions rights show builtin.contacts --json
```

U novom prostoru očekujte `rights_revision` 0 i prazan niz `rights`.
Potreban je lokalni vlasnik registrovanog prostora sa pripremljenom
zaštitom Recovery i omogućenim modulima Workflows i Contacts. Vlasništvo
samo po sebi ne daje prava. Za otkrivanje izvora, proveru plana, čitanje i
prikaz novog rezultata potrebna su sva tri prava `definition.read`,
`effect.read` i `record.list`. Za ponavljanje istog zahteva i pregled
sačuvanog ishoda potrebno je i `record.history`. To su jedina dozvoljena
prava za ovaj ID. Ne daju pristup uređivanju definicije Contacts.

```sh
cerebro definitions rights replace builtin.contacts 0 definition.read effect.read record.list record.history
V='{"representation_version":1}'
cerebro workflows plan-operations --request "$V" --json
```

Proverite da je revizija prava sada 1 i da među ponuđenim operacijama
vidite `record.list` za `builtin.contacts` i zaseban korak `count`.

### Jedan plan, dva obračuna

```sh
cat > "$D/plan.json" <<'JSON'
{"representation_version":1,"definition":{
  "id":"flow.contacts","revision":1,"name":"Active contacts",
  "trigger":{"kind":"manual","fields":{"size":{"type":"integer"}}},
  "steps":[{"id":"rows","module":"builtin.contacts","revision":1,"operation":"record.list","version":1},
           {"id":"total","operation":"count","version":1}],
  "links":[{"from":{"source":"trigger","port":"size"},"to":{"step":"rows","port":"limit"}},
           {"from":{"source":"rows","port":"items"},"to":{"step":"total","port":"items"}}],
  "outputs":{"active":{"source":"total","port":"count"}}}}
JSON
cerebro workflows plan-check --request "@$D/plan.json" --json
cerebro workflows plan-save --request "@$D/plan.json" --json > "$D/saved.json"
cat "$D/saved.json"
review=$(python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; print(json.dumps({k:d[k] for k in ("representation_version","id","revision","fingerprint")}))' < "$D/saved.json")
cerebro workflows plan-approve --request "$review"
```

Pre odobrenja proverite ID, reviziju, otisak i vezu `rows.items → total.items`.
Za ručni plan koji samo čita i broji, lična komanda `plan-approve` sa tačnom
revizijom i otiskom predstavlja odobrenje. Nema dodatnog pitanja.
`plan-save` samo čuva plan, a `plan-run` pre odobrenja vraća `approval_required`.
Izmena definicije zahteva novo odobrenje. Opoziv pojedinačnog odobrenja
komandom `plan-revoke` sa ID-em i revizijom ovog plana takođe je neposredan.
U narednom primeru `size` određuje veličinu stranice. Svako novo računanje
koristi drugi `request_id`. Komande `contacts create` dodaju probne kontakte
direktno, izvan plana.

```sh
first='{"representation_version":1,"id":"flow.contacts","revision":1,"inputs":{"size":5},"request_id":"first"}'
second='{"representation_version":1,"id":"flow.contacts","revision":1,"inputs":{"size":5},"request_id":"second"}'
for i in {1..10}; do
  cerebro contacts create --name "PrivatePerson$i" --json || break
done
cerebro workflows plan-run --request "$first" --json > "$D/first.json"
cat "$D/first.json"
cerebro contacts create --name PrivatePerson11 --json
cerebro workflows plan-run --request "$second" --json > "$D/second.json"
cat "$D/second.json"
old=$(python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; print(json.dumps({k:d[k] for k in ("representation_version","reference")}))' < "$D/first.json")
new=$(python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; print(json.dumps({k:d[k] for k in ("representation_version","reference")}))' < "$D/second.json")
cerebro workflows plan-outcome --request "$old" --json
cerebro workflows plan-outcome --request "$new" --json
cerebro workflows plan-run --request "$first" --json
```

Prvi `data.result.active` je **10** posle dve pune stranice. Drugi je **11**
posle tri stranice od 5, 5 i 1 kontakta. Prazan izvor daje 0. Stara referenca
i ponovljeni prvi zahtev vraćaju prvobitnih 10 i isti `execution_id`, bez
novog čitanja. Drugi obračun ima svoju referencu. Izmena ulaza uz već
iskorišćen ključ izaziva grešku.

Isti zahtev može da pošalje i nezavisan lokalni klijent. Iz istog probnog
prostora, uz Python okruženje koje učitava isti izvor kao CLI, sledeći
primer poredi ceo objekat `data` i ispisuje `10`.

```sh
python3 - "$first" "$D/first.json" <<'PY'
import json
from pathlib import Path
import sys
from cerebro.application.workflow_service import LocalWorkflows

client = LocalWorkflows.select(directory=Path.cwd())
response = client.call("plan-run", json.loads(sys.argv[1]))
saved = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
if response["status"] != "ok" or response["data"] != saved["data"]:
    raise SystemExit("The original result is unavailable or differs.")
print(response["data"]["result"]["active"])
PY
```

Brojanje počinje od pomeraja 0 i prati sve stranice. `limit` je od 1 do 100,
podrazumevano 25 kada port nije povezan. Granice su 256 stranica, 5.000
redova, 2 MiB po stranici i 30 sekundi za obradu. Sa veličinom stranice 5
može se obraditi najviše 1.280 kontakata. Pri prekoračenju ili otkrivenoj
nedoslednosti nema delimičnog rezultata. Stranice nemaju zajednički snimak,
pa izbegavajte istovremene izmene.

### Opoziv i stari ishodi

Za isti primer proverite reviziju prava, zatim lično potvrdite opoziv.
Poslednje četiri komande namerno proveravaju odbijanje pristupa.

```sh
cerebro definitions rights show builtin.contacts --json
cerebro definitions rights revoke builtin.contacts 1
cerebro workflows plan-run --request '{"representation_version":1,"id":"flow.contacts","revision":1,"inputs":{"size":5},"request_id":"third"}' --json
cerebro workflows plan-run --request "$first" --json
cerebro workflows plan-outcome --request "$old" --json
cerebro workflows plan-outcome --request "$new" --json
```

Očekujte `operation_unavailable` bez broja kontakata za novi zahtev,
ponavljanje i oba stara ishoda. Isključivanje modula Contacts takođe
blokira pristup. Opoziv čuva podatke i ne menja direktne komande Contacts.
Ranije sačuvani izlazni fajlovi ostaju kod vas.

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
`cerebro init`. Za BTS-UX-004 novi prazan privatan direktorijum (0700)
i `cerebro workspace create Proba` na novoj putanji ne traže odgovor.
Za postojeći sadržaj, `workspace register` i `workspace initialize` proverite
putanju i unesite `yes` samo ako odobravate prikazanu radnju. Pri inicijalizaciji
ceo sadržaj ulazi u Recovery. Ako sadržaj ne može da se proveri, postupak staje. Očekujte ID prostora i pripremljene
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
Proverite putanju i ID prostora pre prve pripreme. Komanda ne traži odgovor. Recovery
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
odobrite pravo. Proverite tačan cilj pre izvršavanja komande u terminalu. Pogledajte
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
odobrava izvršavanje. Ako je dostupan `delete`, lična komanda za tačnu
referencu, reviziju i verziju premešta zapis u korpu bez dodatnog pitanja.
Komanda za samostalno vraćanje ovog korisničkog zapisa još nije dostupna.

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
| Contacts | Kontakti, grupe i veze | [Veze između kontakata](CONTACT_RELATIONS.sr.md) · [Prelazak sa šeme 9 na 10](WORKSPACE_MIGRATION.sr.md) |
| Forge | Korisnički alati sa verzijama | [Forge i Workflows](TUTORIAL.sr.md) |
| Learning | Oblasti, pojmovi i sesije učenja | Još nije napisano |
| Links | Sačuvane veb veze | Još nije napisano |
| Notes | Beleške | Još nije napisano |
| Places | Mesta | Još nije napisano |
| Projects | Projekti i njihovi zapisi | Još nije napisano |
| Shopping | Spiskovi za kupovinu | Još nije napisano |
| Tasks | Zadaci | [Rokovi za zadatke](#rokovi-za-zadatke) |
| Timeline | Istorija događaja i grane | [Istorija renoviranja](TIMELINE.sr.md) |
| Workflows | Ponovljivi tokovi rada | [Forge i Workflows](TUTORIAL.sr.md) |

[Tehnička dokumentacija i uputstva za agente](../README.md) imaju sopstveni indeks.
