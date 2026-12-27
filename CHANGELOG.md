# Změny

## 1.8.2 – 27. 12. 2026

- **Oprava pádu při prvním spuštění po přihlášení (KDE):** když byla klíčenka KWallet ještě zamčená a o heslo ke cloudu si řeklo víc částí programu najednou, okno zamrzlo a program spadl. Klíčenka se teď otevírá v odděleném procesu, na odemčení se zeptá jednou a okno mezitím normálně běží.
- Hesla ke cloudu se po pozdním odemčení klíčenky načtou bez nového spuštění.
- Případné pády a chyby se zapisují do souboru pady.log ve složce s daty (na Linuxu ~/.local/share/audioforge).

## 1.8.1 – 26. 12. 2026

- **Složka v cloudu:** společné soubory jsou nově v Databáze/audioforge, ne v kořenu cloudu. Aplikace je sama přesune a prázdnou složku AudioForge smaže; na OneDrivu zůstává Aplikace/AudioForge.
- **Proud se neopakuje:** co hrálo za posledních 14 dní, se vrátí, až když se vystřídá půlka stylu. Počítá se i to, co jste přeskočili nebo poslouchali na druhém zařízení, a remaster nebo jiná kopie platí za stejnou skladbu. Víc skladeb, které ještě nehrály.

## 1.8.0 – 25. 12. 2026

- **Společné nastavení s mobilem:** pořadí a výběr řad na Domů, velikost obrázků, filtr ID3 tagů, hraní po konci playlistu, hledání textů a oblíbená rádia jsou stejné v počítači i v mobilu. Změna na jednom zařízení se sama ukáže na druhém, vyhrává ta novější.
- **Záloha ostatního nastavení** ve stejné složce AudioForge v cloudu, zvlášť pro počítač a zvlášť pro mobil. Hesla, přihlášení ani klíče se do ní neukládají.
- **Obnova po čisté instalaci:** stačí připojit stejný cloud a samy se vrátí playlisty, oblíbené, historie, složky knihovny i nastavení. V Nastavení jde záloha obnovit i ručně a je tam vidět, která zařízení se synchronizují a kdy se naposledy změnila.
- Synchronizuje se častěji: každých pět minut a po návratu do okna.

## 1.7.2 – 24. 12. 2026

- **SoundCloud, filtr Vše / Jde stáhnout:** ukáže jen skladby, u kterých autor povolil stažení. S filtrem se hledá mezi více výsledky.
- **Kam se stahuje ze SoundCloudu** jde určit i v Nastavení.

## 1.7.1 – 24. 12. 2026

- **Ukládání na OneDrive:** skladby ze SoundCloudu jdou uložit i tam. Při prvním výběru OneDrivu se v prohlížeči jednou potvrdí povolení zápisu.

## 1.7.0 – 24. 12. 2026

- **Uložení ze SoundCloudu:** skladbu, u které autor povolil stažení nebo ji dal pod volnou licenci, jde uložit do složky v cloudu nebo v počítači, i se značkami a obalem. V hledání je označená „jde uložit“ a po uložení je hned v Knihovně. Výchozí je složka SoundCloud vedle vaší hudby v cloudu, jinou vyberete tlačítkem Kam ukládat.

## 1.6.0 – 24. 12. 2026

- **Vlastní playlisty v Knihovně:** nová karta Playlisty. Playlist jde založit, naplnit, přeskládat myší, přejmenovat i smazat a sám se objeví v mobilu.
- **Playlist ze složky, alba nebo interpreta:** pravým tlačítkem na ně a Vytvořit z toho playlist, nebo Přidat do playlistu. Totéž udělá tlačítko Do playlistu se vším, co je právě v tabulce.
- **Složky v Knihovně:** nová karta prochází hudbu tak, jak je uložená na disku a v cloudu, i s podsložkami. Vybrat jich jde víc najednou.
- Jasnější názvy v nabídkách: Přidat do fronty je to, co se zrovna hraje, Přidat do playlistu ukládá do vašeho playlistu.

## 1.5.1 – 24. 12. 2026

- **Hudba po konci playlistu neskončí:** po Daily Mixu 1 naváže Daily Mix 2 a tak dál, po albu nebo jiném playlistu hudba ve stylu toho, co hrálo naposledy. V Nastavení jde vypnout, při opakování se nic nepřidává.

## 1.5.0 – 24. 12. 2026

- **Srdíčko** u hrající skladby je teď vaše vlastní, neposílá se na Last.fm. Oblíbené jsou na Domů a mezi uloženými playlisty a přes připojený cloud jsou společné s mobilem.
- **Lepší doporučování:** oblíbené skladby, jejich interpreti a styly mají větší váhu v Proudu a Daily Mixech.
- **Filtr ID3 v Knihovně:** všechny skladby, jen s ID3 tagy, nebo jen bez nich, stejně jako v mobilu.
- Domů už nemá velké karty Náhodné album a Náhodný playlist, stejně jako v mobilu. Náhodná alba mají svou řadu a místo playlistu je Proud.
- **Přidat do playlistu:** tlačítko plus vedle srdíčka přidá právě hrající skladbu do uloženého nebo nového playlistu.

## 1.4.0 – 24. 12. 2026

- **Složky z cloudu v knihovně:** na kartě Cloud otevřete složku a klepněte na Přidat do knihovny. Hudba z pCloudu, OneDrivu nebo WebDAVu je pak v Knihovně, na Domů, v Daily Mixech i v Proudu a hraje se bez stahování.
- **Bez duplicit:** skladba, která je v počítači i v cloudu, se ukáže jen jednou. V Knihovně jde přepnout Vše, Počítač, nebo Cloud.
- **Domů vybírá hudbu:** v Nastavení zvolíte hlavně počítač (výchozí), hlavně cloud, jen jedno z nich, nebo všechno stejně.
- Značky souborů, které jsou i v počítači, se nemusí číst z cloudu, takže se velká knihovna přidá rychle.

## 1.3.1 – 24. 12. 2026

- **Tlačítko Pokračovat z mobilu** na kartě Domů: pustí hudbu tam, kde jste v mobilu skončili, i když tady zrovna hraje něco jiného. Když to nejde, řekne proč.
- Stejná skladba se v počítači a v cloudu pozná i podle složky a názvu souboru, nejen podle interpreta a názvu. Funguje to tedy i bez značek a u skladeb, které jsou na více albech.
- Místo přehrávání se do cloudu ukládá častěji a po výpadku sítě se odeslání zopakuje.

## 1.3.0 – 24. 12. 2026

- **Měsíční a roční přehled:** každý měsíc vznikne na kartě Domů „Best of“ minulého měsíce a každý rok „Best of“ minulého roku, s dobou poslechu a nejhranějšími interprety. Počítá se od téhle verze.
- **Společné s mobilem:** přes připojený cloud má AudioForge na počítači i v Androidu stejné Daily Mixy a uložené playlisty včetně úprav.
- **Pokračování jinde:** co přestanete poslouchat v mobilu, na tom samém místě pokračuje počítač, a naopak.
- Historie poslechu se sama ukládá do připojeného cloudu (pCloud, OneDrive, WebDAV), takže je společná s AudioForge pro Android. V Nastavení jde změnit účet nebo ukládání vypnout.

## 1.2.0 – 24. 12. 2026

- **Proud** na kartě Domů, první v řadě Daily Mix: hudba podle vás, která nekončí. Vychází z interpretů a stylů, které posloucháte, přimíchává skladby, které ještě nehrály, a co přeskočíte, bude hrát méně.
- **Daily Mixy** jsou pořád šest a každý drží jeden styl: podle období („Rock · 1990–1999“), užšího žánru („Eurodance“) nebo Oldies. Stejný styl může být i ve více mixech, pokaždé s jinými skladbami. Skladby bez žánru se zařadí podle interpreta, stejně se skládá i náhodný playlist.
- Do náhodných výběrů, Daily Mixů a Proudu jdou jen skladby s vyplněným interpretem a názvem v ID3.

## 1.1.0 – 23. 12. 2026

- **Karta Domů:** náhodné album, náhodný playlist, šest Daily Mixů a řady s obaly (naposledy hrané, nově přidané, náhodný výběr, moje playlisty). Vše z místní knihovny. Řady jdou skrýt, přeskládat a přidat vlastní podle žánru.
- Pět zobrazení karty Domů: velké, střední a malé dlaždice, seznam a kompaktní seznam.
- Daily Mix se skládá podle žánrů a toho, co posloucháte, od každého interpreta nejvýš tři skladby. Přes den zůstává stejný, o půlnoci se složí nový.
- Opraveno: rozpoznané značky se nezapsaly, když v souboru už nějaké byly. Teď se zapíše přesně to, co je v tabulce; změny proti souboru jsou barevně a program po zápisu ověří, že v souboru opravdu jsou. Obaly se stahují až potom na pozadí.
- Opraveno: loga stanic se v 1.0.3 stahovala jen po jednom.

## 1.0.3 – 23. 12. 2026

- **Rozpoznávání podle zvuku** funguje, i když je MusicBrainz přetížený. Interpret, název, album, rok i číslo se berou rovnou z AcoustID.
- U přetíženého serveru program chvíli počká a zkusí to znovu. Neúspěšné skladby zopakuje tlačítko Zkusit znovu a chyba říká, která služba neodpovídá.

## 1.0.2 – 23. 12. 2026

- **Rozpoznávání hudby** má vlastní frontu, takže ho nezdrží jiná práce na pozadí. U každé skladby je vidět, co se právě děje, případně chyba.
- Názvy souborů bez pomlčky („Interpret Název“) se hledají podle jednotlivých slov.

## 1.0.1 – 23. 12. 2026

- **Texty** začínají nahoře a posouvají se samy až do konce, i když text nemá časování (poloha se odhadne podle délky skladby).
- **Klasické okno:** playlist jde roztáhnout do výšky i do šířky tažením za pravý dolní roh, spodní nebo pravý okraj. Velikost se pamatuje.

## 1.0.0 – 23. 12. 2026

- **Texty skladeb** (klávesa T nebo tlačítko v horním panelu, stejně se jde i zpět): běží s hudbou, i na celou obrazovku. Berou se z `.lrc`, ze značek v souboru nebo z databáze LRCLIB. Klepnutím na řádek se skladba přetočí, časování jde posunout.
- Opraveno: program občas spadl při ukončení (Ubuntu 24.04).
- **Windows:** přenosná verze v jediném `.exe`.
- **Rozpoznávání hudby:** doplní interpreta, název, album, rok, žánr, číslo i obal skladbám bez značek. Podle zvuku (AcoustID, od roku 2027 s osobním klíčem zdarma) nebo podle názvu souboru a délky (MusicBrainz).
- Návrhy se před zápisem ukážou i s mírou shody a jdou upravit. Co už v souboru je, zůstane, pokud nezvolíte přepsání.
- Volitelně samo po načtení knihovny. Také v nabídce Dolphinu a Průzkumníku a jako `audioforge --identify`.

## 0.2.0 beta – 23. 12. 2026

- **DJ pult:** dva gramofony se scratchem, sync, zámek tóniny, smyčky, 8 cue bodů, tříkanálový ekvalizér, filtr, ozvěna, flanger, sekání, poslech do sluchátek, nahrávání setu do MP3.
- **Auto DJ:** styly přechodu, délka hraní ze skladby, výběr další skladby podle ladění, otáčející se gramofony.
- **OneDrive:** přihlášení v prohlížeči, jen pro čtení.
- **Klasické okno:** vlastní skiny jsou vektorové a ostré, skiny Winampu se vyhlazují.
- Opraveno: na Ubuntu 24.04 (Qt 6.4) po několika přeskočených skladbách ztichl zvuk.
- Opraveno: výběr souborů má zase systémový vzhled, hlasitost a vyvážení se v úzkém okně nepřekrývají, nabídka v Dolphinu se zobrazí i s KDE Frameworks 6.29.0.

## 0.1.0 beta – 23. 12. 2026

- První beta: přehrávač, playlisty, knihovna s editorem ID3, rádia celého světa s nahráváním do MP3, Auto DJ, ekvalizér, vizualizace, skiny Winampu, SoundCloud, Last.fm, pCloud přes WebDAV, nabídka v Dolphinu a Průzkumníku.
- Skladbu hlásí systému přes MPRIS (Linux) a SMTC (Windows), takže poslech může zapisovat i samostatný scrobbler.
