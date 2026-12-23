# Security

Only the newest version is looked after: `main` is the last published version, and work goes on in `dev`.

## How to report a problem

Do not open a public issue. Use GitHub's private report:
[Security → Report a vulnerability](https://github.com/Kisnov/firmament-app/security/advisories/new). Say what you saw, what
it lets somebody do, how to make it happen again, and your system and version.

## What counts

- Another web page, or another computer, being able to use the app: it listens on 127.0.0.1 only, and every change needs
  its own header and the right origin.
- Reading or writing files outside the working folder, the NAS folder you typed and the app's own folder.
- Running a command through something that comes from outside: a file name, a title, a track name.
- A program that the app fetches being run without its checksum having been checked.

## What to expect

One person looks after this, with no promised times. The report is answered when it is seen, and the fix goes into the next version.
