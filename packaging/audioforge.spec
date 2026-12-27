Name:           audioforge
Version:        1.8.2
Release:        1%{?dist}
Summary:        AudioForge – přehrávač hudby a internetových rádií
License:        GPL-3.0-or-later
URL:            https://github.com/krovak1/audioforge
Source0:        audioforge-%{version}.tar.gz
BuildArch:      noarch
Requires:       python3 python3-pyqt6 qt6-qtsvg qt6-qtmultimedia python3-numpy python3-mutagen /usr/bin/ffmpeg
Recommends:     yt-dlp python3-keyring /usr/bin/fpcalc mpris-scrobbler

%description
Modernizovaný Winamp: skiny .wsz, desetipásmový ekvalizér, vizualizace, knihovna podle
značek ID3, rádia z celého světa s nahráváním do MP3, Auto DJ, SoundCloud, Last.fm
a hudba z pCloudu přes WebDAV.

%prep
%autosetup

%build

%install
bash packaging/install-files.sh %{buildroot}

%files
%{_bindir}/audioforge
%{_datadir}/audioforge
%{_datadir}/applications/audioforge.desktop
%{_datadir}/kio/servicemenus/audioforge.desktop
%{_datadir}/icons/hicolor/scalable/apps/audioforge.svg
%{_datadir}/pixmaps/audioforge.svg

%post
gtk-update-icon-cache -q %{_datadir}/icons/hicolor 2>/dev/null || :
update-desktop-database -q 2>/dev/null || :

%changelog
* Sun Dec 27 2026 Marek Chromý <marekchromy@seznam.cz> - 1.8.2-1
- Oprava pádu při prvním spuštění se zamčenou klíčenkou KWallet

* Sat Dec 26 2026 Marek Chromý <marekchromy@seznam.cz> - 1.8.1-1
- Společné soubory v cloudu ve složce Databáze/audioforge, Proud se neopakuje

* Fri Dec 25 2026 Marek Chromý <marekchromy@seznam.cz> - 1.8.0-1
- Společné nastavení s mobilem, záloha a obnova nastavení přes cloud

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.7.2-1
- SoundCloud: filtr Vše / Jde stáhnout, složka pro ukládání v Nastavení

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.7.1-1
- Ukládání ze SoundCloudu i na OneDrive

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.7.0-1
- Ukládání skladeb ze SoundCloudu do vybrané složky a do knihovny

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.6.0-1
- Knihovna: procházení po složkách a vlastní playlisty

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.5.1-1
- Po konci playlistu hraje dál další Daily Mix nebo podobná hudba

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.5.0-1
- Srdíčka společná s mobilem, přidání hrající skladby do playlistu

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.4.0-1
- Složky z cloudu v knihovně, přepínač Vše / Počítač / Cloud, přednost zdroje pro Domů

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.3.1-1
- Tlačítko Pokračovat z mobilu, spolehlivější pokračování mezi zařízeními

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.3.0-1
- Měsíční a roční přehled poslechu, společná historie přes cloud

* Thu Dec 24 2026 Marek Chromý <marekchromy@seznam.cz> - 1.2.0-1
- Proud, Daily Mixy podle stylu a období

* Wed Dec 23 2026 Marek Chromý <marekchromy@seznam.cz> - 1.1.0-1
- Karta Domů: náhodné album a playlist, Daily Mix

* Wed Dec 23 2026 Marek Chromý <marekchromy@seznam.cz> - 1.0.3-1
- Rozpoznávání funguje i při přetíženém MusicBrainz

* Wed Dec 23 2026 Marek Chromý <marekchromy@seznam.cz> - 1.0.2-1
- Rozpoznávání hudby neuvízne ve frontě a ukazuje průběh

* Wed Dec 23 2026 Marek Chromý <marekchromy@seznam.cz> - 1.0.1-1
- Posouvání textů, roztažitelný playlist v klasickém okně

* Wed Dec 23 2026 Marek Chromý <marekchromy@seznam.cz> - 1.0.0-1
- Rozpoznávání hudby a doplnění značek ID3

* Wed Dec 23 2026 Marek Chromý <marekchromy@seznam.cz> - 0.2.0-1
- DJ pult s gramofony, nové přechody Auto DJ, OneDrive, ostré klasické okno

* Wed Dec 23 2026 Marek Chromý <marekchromy@seznam.cz> - 0.1.0-1
- První beta
