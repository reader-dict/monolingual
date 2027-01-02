# reader.dict - The Official Dictionary Engine

![reader.dict logo](https://github.com/reader-dict/.github/raw/refs/heads/main/profile/header-logo.svg)

**This is the official, actively maintained source repository behind [reader.dict](https://www.reader-dict.com)** (originally started in 2020 as *eBook Reader Dictionaries*).

Over the past six years, this engine has been continuously refined to parse Wiktionary data into clean, inflection-aware dictionaries for Kobo, Kindle, PocketBook, Vivlio (and many others, including KOReader), and desktop readers.

---

## Official Dictionaries (Monolingual & Bilingual)

Compiling Wiktionary dumps yourself takes gigabytes of storage, hours of processing, and constant maintenance whenever Wiktionary changes its templates. If you just want reliable dictionaries that work out of the box, grab the official builds on **[reader-dict.com](https://www.reader-dict.com)**:

- **Monolingual dictionaries (free):** released under the [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) license.
- **Bilingual dictionaries (complete packs):** ready-to-use translation dictionaries across dozens of language pairs, built with full inflection support so lookups work even on conjugated verbs and plural nouns.

### Why stick to official builds?

- **Actively maintained:** Wiktionary markup breaks older parsers all the time. Official releases get continuous bug fixes, linguistic improvements, and regular updates.
- **Tested on real hardware:** formatted and verified specifically for Kobo, Kindle, PocketBook, Vivlio, and StarDict/GoldenDict.
- **Directly funds open source:** every bilingual pack sold pays for server hosting, ongoing development, and direct donations to the **Wikimedia Foundation (Wiktionary)** and other open-source tools/data.

👉 **[Download official dictionaries on reader-dict.com](https://www.reader-dict.com)**  
🔎 **[Try the free online lookup at lookup.reader-dict.com](https://lookup.reader-dict.com)**  
🐛 **[Report a word directly on GitHub](https://github.com/reader-dict/report-a-word)**

*(Installation guides, supported formats, and monthly changelogs are all on [reader-dict.com](https://www.reader-dict.com)).*

---

## Development

Set up a virtual environment:

```bash
python3.13 -m venv venv

# For Linux and Mac users
. venv/bin/activate

# For Windows users
. venv/Scripts/activate
```

Install, or update, dependencies:

```bash
python -m pip install -U pip
python -m pip install -r requirements-tests.txt
```

Run tests:

```bash
# All tests, must be run in two steps to prevent database issues
python -m pytest --doctest-modules wikidict
python -m pytest tests

# Skip those requiring a working internet connection
python -m pytest tests -m "not webtest"
```

Run linters, and quality checkers, before submitting a pull-request ([uv](https://docs.astral.sh/uv/) is required):

```bash
./checks.sh
```

## Contributors 💖

[![All Contributors](https://img.shields.io/github/all-contributors/reader-dict/monolingual?color=ee8449&style=flat-square)](#contributors)

Thanks go to these wonderful people ([emoji key](https://allcontributors.org/docs/en/emoji-key)):

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- prettier-ignore-start -->
<!-- markdownlint-disable -->
<table>
  <tbody>
    <tr>
      <td align="center" valign="top" width="16.66%"><a href="https://www.tiger-222.fr"><img src="https://avatars.githubusercontent.com/u/2033598?v=4&size=100" width="100px" height="100px" alt="Mickaël Schoentgen"/><br /><sub><b>Mickaël Schoentgen</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/issues?q=author%3ABoboTiG" title="Bug reports">🐛</a> <a href="https://github.com/reader-dict/monolingual/commits?author=BoboTiG" title="Code">💻</a> <a href="https://github.com/reader-dict/monolingual/commits?author=BoboTiG" title="Documentation">📖</a> <a href="#projectManagement-BoboTiG" title="Project Management">📆</a></td>
      <td align="center" valign="top" width="16.66%"><a href="http://lasconic.com"><img src="https://avatars0.githubusercontent.com/u/234271?v=4&size=100" width="100px" height="100px" alt="Nicolas Froment"/><br /><sub><b>Nicolas Froment</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/issues?q=author%3Alasconic" title="Bug reports">🐛</a> <a href="https://github.com/reader-dict/monolingual/commits?author=lasconic" title="Code">💻</a> <a href="https://github.com/reader-dict/monolingual/commits?author=lasconic" title="Documentation">📖</a> <a href="#projectManagement-lasconic" title="Project Management">📆</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/atti84it"><img src="https://avatars.githubusercontent.com/u/817905?v=4&size=100" width="100px" height="100px" alt="Attilio"/><br /><sub><b>Attilio</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=atti84it" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/chopinesque"><img src="https://avatars.githubusercontent.com/u/10416842?v=4&size=100" width="100px" height="100px" alt="chopinesque"/><br /><sub><b>chopinesque</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=chopinesque" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/ilius"><img src="https://avatars.githubusercontent.com/u/197648?v=4&size=100" width="100px" height="100px" alt="Saeed Rasooli"/><br /><sub><b>Saeed Rasooli</b></sub></a><br /><a href="#infra-ilius" title="Infrastructure (Hosting, Build-Tools, etc)">🚇</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/Moonbase59"><img src="https://avatars.githubusercontent.com/u/3706922?v=4&size=100" width="100px" height="100px" alt="Matthias C. Hormann"/><br /><sub><b>Matthias C. Hormann</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=Moonbase59" title="Code">💻</a></td>
    </tr>
    <tr>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/tjaderxyz"><img src="https://avatars.githubusercontent.com/u/81907?v=4&size=100" width="100px" height="100px" alt="tjader"/><br /><sub><b>tjader</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=tjaderxyz" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/victornove"><img src="https://avatars.githubusercontent.com/u/10910369?v=4&size=100" width="100px" height="100px" alt="Victor"/><br /><sub><b>Victor</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=victornove" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/drkoll"><img src="https://avatars.githubusercontent.com/u/128939759?v=4&size=100" width="100px" height="100px" alt="John Koll"/><br /><sub><b>John Koll</b></sub></a><br /><a href="#translation-drkoll" title="Translation">🌍</a></td>
      <td align="center" valign="top" width="16.66%"><a href="http://www.linkedin.com/in/martamalberti/"><img src="https://avatars.githubusercontent.com/u/129286939?v=4&size=100" width="100px" height="100px" alt="Marta Malberti"/><br /><sub><b>Marta Malberti</b></sub></a><br /><a href="#translation-MartaMalb" title="Translation">🌍</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/g1r0"><img src="https://avatars.githubusercontent.com/u/17737200?v=4&size=100" width="100px" height="100px" alt="Arsenii Chaplinskii"/><br /><sub><b>Arsenii Chaplinskii</b></sub></a><br /><a href="#translation-g1r0" title="Translation">🌍</a></td>
      <td align="center" valign="top" width="16.66%"><a href="http://and4po.github.io"><img src="https://avatars.githubusercontent.com/u/94716615?v=4&size=100" width="100px" height="100px" alt="Ander Romero"/><br /><sub><b>Ander Romero</b></sub></a><br /><a href="#translation-and4po" title="Translation">🌍</a></td>
    </tr>
    <tr>
      <td align="center" valign="top" width="16.66%"><a href="http://blog.yue-dongchen.xyz"><img src="https://avatars.githubusercontent.com/u/38829129?v=4&size=100" width="100px" height="100px" alt="Dongchen Yue &#124; 岳东辰"/><br /><sub><b>Dongchen Yue &#124; 岳东辰</b></sub></a><br /><a href="#translation-yue-dongchen" title="Translation">🌍</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://larssonjohan.com"><img src="https://avatars.githubusercontent.com/u/13087841?v=4&size=100" width="100px" height="100px" alt="Johan Larsson"/><br /><sub><b>Johan Larsson</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=jolars" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/kyxap"><img src="https://avatars.githubusercontent.com/u/3080529?v=4&size=100" width="100px" height="100px" alt="kyxap"/><br /><sub><b>kyxap</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=kyxap" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/Baitur5"><img src="https://avatars.githubusercontent.com/u/73650784?v=4&size=100" width="100px" height="100px" alt="Baitur Ulukbekov"/><br /><sub><b>Baitur Ulukbekov</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=Baitur5" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/StillerHarpo"><img src="https://avatars.githubusercontent.com/u/25526706?v=4&size=100" width="100px" height="100px" alt="Florian Engel"/><br /><sub><b>Florian Engel</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=StillerHarpo" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://kylefeng28.github.io/"><img src="https://avatars.githubusercontent.com/u/4147382?v=4&size=100" width="100px" height="100px" alt="Kyle Feng"/><br /><sub><b>Kyle Feng</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=kylefeng28" title="Code">💻</a></td>
    </tr>
    <tr>
      <td align="center" valign="top" width="16.66%"><a href="https://dera.page"><img src="https://avatars.githubusercontent.com/u/42696684?v=4&size=100" width="100px" height="100px" alt="Mubelotix"/><br /><sub><b>Mubelotix</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=Mubelotix" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://monosans.ru"><img src="https://avatars.githubusercontent.com/u/76561516?v=4&size=100" width="100px" height="100px" alt="Almaz"/><br /><sub><b>Almaz</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=monosans" title="Code">💻</a></td>
      <td align="center" valign="top" width="16.66%"><a href="https://github.com/6801318d8d"><img src="https://avatars.githubusercontent.com/u/144167388?v=4&size=100" width="100px" height="100px" alt="6801318d8d"/><br /><sub><b>6801318d8d</b></sub></a><br /><a href="https://github.com/reader-dict/monolingual/commits?author=6801318d8d" title="Code">💻</a></td>
    </tr>
  </tbody>
</table>

<!-- markdownlint-restore -->
<!-- prettier-ignore-end -->

<!-- ALL-CONTRIBUTORS-LIST:END -->

This project follows the [all-contributors](https://github.com/all-contributors/all-contributors) specification. Contributions of any kind welcome!

## Stars ✨

<a href="https://simrepo.dera.page/?repos=255039105&type=timeline&legend=bottom-right&style=github">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://simrepo.dera.page/svg?repos=255039105&type=timeline&theme=dark&legend=bottom-right&style=github" />
   <source media="(prefers-color-scheme: light)" srcset="https://simrepo.dera.page/svg?repos=255039105&type=timeline&legend=bottom-right&style=github" />
   <img alt="Star History Chart" src="https://simrepo.dera.page/svg?repos=255039105&type=timeline&legend=bottom-right&style=github" />
 </picture>
</a>
