# AudioForge

![AudioForge](docs/audioforge.png)

Přehrávač hudby a internetových rádií pro Linux a Windows 10/11. Modernizovaný Winamp ve vzhledu Strážce a Čističe. Čeština a angličtina podle systému.

**Verze 1.0** – hlaste prosím chyby v [Issues](https://github.com/krovak1/audioforge/issues).

![DJ pult](docs/dj-pult.png)

## Co umí

- **Přehrávání:** MP3, FLAC, OGG, Opus, M4A, WAV, WMA, APE a další; navázání bez mezery, prolínání, ReplayGain.
- **Playlisty:** kolik chcete, M3U/M3U8/PLS, přetahování, řazení, hledání, duplicity.
- **Knihovna podle ID3:** interpreti, alba, žánry, hledání bez háčků; editor značek včetně obalu a hromadných úprav.
- **Uložení ze SoundCloudu:** skladby, u kterých to autor povolil, do vašeho cloudu nebo počítače a rovnou do knihovny.
- **Vlastní playlisty a složky:** playlist ze skladeb, alba, interpreta nebo celé složky, procházení knihovny po složkách.
- **Cloud v knihovně:** složky z pCloudu, OneDrivu a WebDAVu vedle místní hudby, bez duplicit a s volbou, co má přednost.
- **Rádia celého světa:** filtry podle země, žánru, jazyka, formátu a kvality, řazení, oblíbené, vlastní stanice.
- **Domů:** Proud (hudba podle vás, která nekončí), Daily Mix, měsíční a roční Best of a řady s obaly z vaší knihovny.
- **Společné s mobilem:** přes stejný cloud (pCloud/WebDAV, OneDrive) jsou v počítači i v [AudioForge pro Android](https://github.com/krovak1/audioforge-android) stejné Daily Mixy, playlisty i oblíbené skladby a hudba pokračuje tam, kde jste na druhém zařízení skončili.
- **Společné nastavení:** vzhled karty Domů, filtr ID3 a oblíbená rádia jsou v počítači i mobilu stejné, ostatní nastavení se zálohuje do vašeho cloudu a po čisté instalaci se samo vrátí. Hesla se neukládají.
- **Texty skladeb:** běží s hudbou, klepnutí na řádek přetočí skladbu. Z `.lrc`, ze značek nebo z LRCLIB; jdou posunout, vyměnit a uložit.
- **Rozpoznávání hudby:** doplní chybějící značky a obal podle zvuku (AcoustID) nebo podle názvu souboru (MusicBrainz).
- **Nahrávání rádia do MP3:** rozdělí skladby, vyplní ID3 a běží i při poslechu něčeho jiného.
- **Auto DJ:** pozná tempo, doby a tóninu, srovná rytmus, prohodí basy a skladby smíchá. Umí i seřadit playlist.
- **DJ pult:** dva virtuální gramofony se scratchem, sync, smyčky, cue body, efekty, poslech do sluchátek a záznam setu.
- **Ekvalizér:** 10 pásem, předvolby i vlastní, ochrana proti přebuzení.
- **Vizualizace:** sloupce s padajícími špičkami, osciloskop, zrcadlo, kruh, vodopád, tunel, celá obrazovka.
- **Skiny:** šest vestavěných, vlastní barvy a **původní skiny Winampu `.wsz`** v klasickém okně.
- **SoundCloud**, **Last.fm** (scrobbling, srdíčka), **OneDrive, pCloud a Nextcloud**.
- Nabídka AudioForge v Dolphinu a Průzkumníku, multimediální klávesy, ovládání z panelu KDE.

## Instalace

Balíčky jsou v [Releases](https://github.com/krovak1/audioforge/releases).

| Systém | Příkaz |
|---|---|
| Fedora | `sudo dnf install ./audioforge-*.rpm` |
| Debian, Ubuntu, Kubuntu | `sudo apt install ./audioforge_*.deb` |
| Arch, Manjaro | `sudo pacman -U audioforge-*.pkg.tar.zst` |
| Windows | `AudioForge-*-setup.exe`, nebo bez instalace `AudioForge-*-portable.exe` (nastavení si drží ve složce vedle sebe) |

## Last.fm

Zápis poslechu a srdíčka potřebují klíč aplikace, který Last.fm [vydává](https://www.last.fm/api/account/create) jen předplatitelům Last.fm Pro. Bez něj funguje všechno ostatní.

Poslech může zapisovat i jiný program, protože AudioForge hlásí skladbu systému (MPRIS na Linuxu, SMTC ve Windows): [Pano Scrobbler](https://kawaiidango.github.io/pano-scrobbler/) pro Linux i Windows, nebo na Fedoře `mpris-scrobbler`, který se nainstaluje a přihlásí přímo ze stránky Last.fm v AudioForge.

 Klíč buď vyplňte v aplikaci, nebo před sestavením do `audioforge_app/config.py`, a uživatelé se pak jen přihlásí.

## SoundCloud

Používá modul [yt-dlp](https://github.com/yt-dlp/yt-dlp). Když SoundCloud něco změní, stačí na stránce SoundCloud kliknout na **Aktualizovat modul**. Skladby zamčené v SoundCloud Go+ hrají jen jako ukázka.

## Klávesy DJ pultu

| | Deck A | Deck B |
|---|---|---|
| Cue / přehrát / sync | Q / W / E | I / O / P |
| Cue body 1–4 | 1 2 3 4 | 7 8 9 0 |
| Crossfader | `,` doleva | `.` doprava |

## Sestavení

`./build.sh` (Linux) nebo `build.bat` (Windows). `./nahraj na git.sh release` nahraje kód a GitHub Actions sestaví všechny balíčky.

Nahrávky z rádií si dělejte jen pro vlastní potřebu. Licence GPL-3.0-or-later. Verze pro Windows obsahuje [fpcalc](https://acoustid.org/chromaprint) (LGPL) a ffmpeg.

## Rozpoznávání podle zvuku

Klíč aplikace je součástí programu. Od 1. ledna 2027 chce AcoustID ještě osobní klíč každého uživatele: zdarma ho najdete po přihlášení na [acoustid.org/api-key](https://acoustid.org/api-key) a zadáte v Nastavení → Rozpoznávání hudby. Bez něj se hledá podle názvu souboru a délky.

Odesílá se jen otisk a délka skladby.
