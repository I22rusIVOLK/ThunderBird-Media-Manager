<p align="center">
  <img src="assets/bird.svg" width="100" height="96" alt="ThunderBird">
</p>
<h1 align="center">ThunderBird Media Manager</h1>
<p align="center"><strong>Media Library Manager for <a href="https://jellyfin.org/">Jellyfin</a></strong><br>Менеджер медиатек для <a href="https://jellyfin.org/">Jellyfin</a></p>
<p align="center"><em>All your movies and shows, right where they belong.</em></p>
<p align="center"><code>Windows</code> · <code>Jellyfin</code> · <code>qBittorrent</code> · <code>TMDB</code> · <code>GPL v3</code> · <code>Vibe Coding</code></p>

[Русский](README.md) · **English**　 **1.0.4** · Windows 10/11 x64

**[Download for Windows](https://github.com/I22rusIVOLK/ThunderBird-Media-Manager/releases/tag/v1.0.4)** · [Questions and ideas](https://github.com/I22rusIVOLK/ThunderBird-Media-Manager/discussions) · [Report a bug](https://github.com/I22rusIVOLK/ThunderBird-Media-Manager/issues/new)

It started with a search for a better player for a TV box. I just wanted to settle into the couch, pick a movie and press play. By then, my folders were full of duplicate movies, confusing episode numbers and thousands of files.

That’s how ThunderBird came about. It helps you turn one mixed video folder into four libraries for [Jellyfin](https://jellyfin.org/). Preview the proposed names and paths, then create hard links for movies, TV shows, animated movies and animated series. Your original files stay where they are, so qBittorrent can keep using the same paths.

[Read the guide on GitHub (RU)](docs/Guide.md) · [PDF guide (RU)](docs/Guide.pdf) · [AI support guide](docs/AI.md) · [Release notes](CHANGELOG.md) · [Development](docs/Development.md)

![Sample library plan in the Russian desktop interface](docs/plan.png)

**ThunderBird is a vibe-coded project.** Alexander shapes the workflows and tests the app on his home media library. ChatGPT helps write code, tests and documentation. Updates and bug fixes will follow as time permits. We plan to translate the interface into widely used languages. The current UI is in Russian.

## Quick start

1. Open **Releases**, download **ThunderBird-1.0.4-win64.zip**, extract the entire archive into a new folder and run **ThunderBird.exe**.
2. Choose a folder of completed downloads on a local NTFS volume. Use **Мастер Jellyfin** to connect your local server and identify genres.
3. Review the plan. Filter to one movie, choose **Создать ссылки…** and check playback in Jellyfin before importing more titles.

Simple mode uses the configured link folder even when you drop a single show or season. The default is **JellyfinMedia** next to the source folder. Both names refer to the same file on the same volume. Changes to the contents through either name affect the original. Keep separate backups.

## Features

- **Simple mode** previews paths and highlights decisions that need your attention.
- **Pro mode** compares versions, checks episode numbering and lets you roll back selected link operations.
- **Library health** compares Jellyfin metadata with the link journal without walking video folders. Disk checks are separate.
- **Optional TMDB integration** flags complete new seasons and identifies missing released movies in film collections.

![Example Pro report with fictional data](docs/report.png)

The desktop UI is in Russian. Jellyfin integration requires a server on the same PC. qBittorrent and TMDB are optional. This independent project is unaffiliated with Jellyfin, Mozilla Thunderbird and OpenAI.

## Questions, ideas and contributions

We built ThunderBird for our own home media library. We hope it helps you enjoy yours, too.

Found a bug? Have an idea for making the app easier to use? Or just want to tell us about your setup? Write to us in English or Russian. We’d love to hear what worked and where you got stuck.

**ThunderBird is free software.** Explore the code, adapt the app to your needs and share your versions with the community under the terms of the [GNU GPL v3](LICENSE).

Maybe you’ve taught ThunderBird to recognize an unusual episode numbering scheme, translated the interface or found a simpler way to explain setup. We welcome pull requests. Your change might be just what someone else needs!

> My grandfather says, “Do good and cast it into the water.”
>
> — [*Ух ты, говорящая рыба!*](https://sahakyants.com/ru/museum/uh-ty-govorjashhaja-ryba/) (*Wow, a Talking Fish!*), Armenfilm, 1983. Written and directed by Robert Sahakyants, based on a tale by Hovhannes Tumanyan. Translated from Russian.

## Credits

**Copyright (c) 2026 Alexander "ThunderBird" (I22rusIVOLK)**  
Original concept and project lead.  
**ChatGPT · OpenAI** — AI assistance with development, testing and documentation.

[GPL v3 license](LICENSE) · [Third-party notices](docs/Notices.md)
