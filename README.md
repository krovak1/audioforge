# AudioForge

![AudioForge](docs/audioforge.png)

Music and internet radio player for Linux and Windows 10/11 – a modern take on Winamp. English and Czech. [Česky](README.cs.md)

**Version 1.0** – please report bugs in [Issues](https://github.com/krovak1/audioforge/issues).

- Plays MP3, FLAC, OGG, Opus, M4A, WAV, WMA, APE and more; gapless, crossfade, ReplayGain
- Home page with an endless mix based on your taste, Daily Mixes, monthly and yearly Best of and random albums from your library
- Cloud folders (pCloud, OneDrive, WebDAV) in the library next to local music, without duplicates
- Daily Mixes, playlists, liked songs and the playback position shared with [AudioForge for Android](https://github.com/krovak1/audioforge-android) through your own cloud
- Synced lyrics from `.lrc` files, tags or LRCLIB; click a line to seek
- Music recognition: fills in missing tags and covers by sound (AcoustID, free personal key required from 2027) or by file name (MusicBrainz, no key)
- Playlists (M3U, M3U8, PLS) and an ID3 library with a tag and cover editor
- Radio stations from around the world with filters and sorting, recording to tagged MP3 tracks
- Auto DJ: detects tempo, beats and key, matches the beat, swaps the bass and mixes
- Shared settings with the Android app through your own cloud (Home layout, ID3 filter, favourite stations), plus a backup that restores everything after a clean install; passwords are never stored
- DJ console: two virtual turntables with scratching, sync, loops, cue points, effects, headphone cue and set recording
- 10-band equalizer, visualizations with falling peaks and an oscilloscope, full screen
- Built-in skins, custom colors and original Winamp 2.x `.wsz` skins
- SoundCloud, Last.fm, OneDrive, pCloud and other WebDAV storage
- Dolphin and Explorer context menu, media keys, MPRIS

Packages for Fedora, Debian/Ubuntu, Arch and Windows are in [Releases](https://github.com/krovak1/audioforge/releases).

Last.fm scrobbling is optional and needs an application key, which Last.fm issues only to Last.fm Pro subscribers. Enter it in the app or in `audioforge_app/config.py` before building.

Record radio for personal use only. License: GPL-3.0-or-later.
