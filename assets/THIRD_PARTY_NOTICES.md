# Third-Party Notices / 第三方素材说明

This repository contains original project code plus third-party materials listed
below. Third-party materials keep their own licenses and are not relicensed by
the project's MIT + NO CLAUDE License (MITNC-1.0).

## 1. Icons and emblem — Game-icons.net (CC BY 3.0)

The tray/window icon and the in-app cog-and-Omega emblem are composed from two
icons by **Lorc**, downloaded unmodified into `assets/vendor/` and then
recoloured in brass/gold tones, resized, and layered:

- “Cog” — https://game-icons.net/1x1/lorc/cog.html
- “Omega” — https://game-icons.net/1x1/lorc/omega.html

> Icons made by Lorc. Available on https://game-icons.net
>
> Licensed under Creative Commons Attribution 3.0 (CC BY 3.0):
> https://creativecommons.org/licenses/by/3.0/
>
> Changes: the original white glyphs were recoloured and composed into a dark
> rounded application icon and a transparent emblem.

These icons, including the composed `assets/icon.png`, `assets/icon.ico`,
`assets/emblem.png` and screenshots that display them, remain available under
**CC BY 3.0**. The project's MITNC-1.0 exclusion does **not** apply to these
icon materials. CC BY 3.0 permits reuse (including by Claude, Anthropic, and
their users) with attribution.

## 2. Soundtrack — not included in this repository

This public repository intentionally contains **no audio or video files** and
licenses none.

- Original work referenced by the app's optional soundtrack: **“War Cant of
  Mars” by TheAnarchistMuffin** (also styled The Anarchist Muffin), e.g.
  https://music.youtube.com/watch?v=DBid9hb96ls . No public license was found
  for the recording; it remains the property of its rights holder.
- The version used for the author's private desktop build came from Bilibili
  video **BV1dd4y157WM**, “【战锤40K混剪】火星传来机械神教的二进制祷告颂歌，赞美欧姆弥赛亚！”
  (https://www.bilibili.com/video/BV1dd4y157WM/), a fan mash-up uploaded by
  **歌者的诗云**; its page description credits the original song as *War Cant
  of Mars* by TheAna.

`tools/fetch_audio.py` and `tools/convert_audio.py` are optional, user-run
helpers that retrieve and transcode the user's chosen source. They do not grant
any right to the underlying music. Only use them where you have the right to
do so, and do not redistribute the result without the rights holders' consent.
Attribution alone is not a license for public redistribution.

## 3. Build and runtime libraries

The following separate open-source projects are installed by the user for
building/running and are not claimed as original work. They are not vendored in
this repository. See each project for its license.

- PyInstaller (GPL-2.0-or-later with bootloader exception)
- pygame-ce (LGPL-2.1-or-later; see the project for bundled component licenses)
- pystray (LGPL-3.0-or-later)
- Pillow (MIT-CMU)
- imageio-ffmpeg / FFmpeg (imageio-ffmpeg BSD-2-Clause; FFmpeg LGPL/GPL depending on build)

The application uses Python's standard library, Tk, and the native Windows
Toolhelp API for process enumeration. psutil is not used by the final code.
