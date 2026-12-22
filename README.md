# Raye Linux package files

Every package file (`.deb`) of the Raye Linux update channels, as a second
place to download from. **You normally don't need this page.** Raye Linux
updates itself: Settings > Raye Update. The update address is
`https://dl.rayelinux.com/apt/`.

## Find a file

The files are in the [releases](https://github.com/Raye-Linux/package-files/releases),
one release per source package. A release has the name of the folder on the
update server, so the address of a file is the same on both:

    https://dl.rayelinux.com/apt/pool/main/r/raye-store/raye-store_2.0.8_amd64.deb
    https://github.com/Raye-Linux/package-files/releases/download/pool/main/r/raye-store/raye-store_2.0.8_amd64.deb

GitHub does not accept `~` in a file name: such a file has a `.` there.

## Check a file

`SHA256SUMS` lists all files and is signed. In the folder of your download:

    base=https://github.com/Raye-Linux/package-files/raw/main
    curl -LO $base/SHA256SUMS -LO $base/SHA256SUMS.asc -LO $base/raye-archive.asc
    gpg --import raye-archive.asc
    gpg --verify SHA256SUMS.asc SHA256SUMS
    sha256sum -c SHA256SUMS --ignore-missing

The key is `E005 1553 6D13 82C4 ABB3 1485 A5B0 9A59 F05E 0DA0`.

## How it is filled

Raye's publishing tools write and sign the list `FILES` after each
publication (`tools/publish-package-files` in
[iso](https://github.com/Raye-Linux/iso)). `sync.py` then runs here, on
GitHub: it checks the signature, fetches each new file from
dl.rayelinux.com, checks it, and adds it to its release. It ends with an
error when a file is missing, and checks again every day.

## Source code

No Raye Linux program is made here. The [organisation page](https://github.com/Raye-Linux)
says which repository each package is made from. Sources that are too big for
a repository are on https://dl.rayelinux.com/source/, for example
[Raye Proton](https://dl.rayelinux.com/source/raye-proton/11.14%2Braye2/README.txt).

## License

`sync.py` is GPL-3.0-or-later (`LICENSE`). Each package has its own license, in `/usr/share/doc/<package>/copyright`.
The texts for packages that do not have that file yet are in
https://dl.rayelinux.com/source/licences/README.txt.

Something wrong? Tell us on [Discord](https://discord.gg/rayelinux) or open an
issue in the repository of the package.
