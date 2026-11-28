# Local integrated Moodle 5.3 demo

This setup uses the existing Moodle checkout at `/Users/vothuy/Documents/moodle`
at the official `v5.3.1` tag and mounts this plugin into
`public/local/microlearning`. Apache serves the Moodle `public/` directory.
The runtime uses PHP 8.3 and MySQL 8.4. It creates separate Docker
volumes and a separate database; it does not use other running MySQL databases.
The web interface is bound to http://127.0.0.1:8088.

Configuration secrets live in ignored `dev/.env` and `engine/.env`.
The local administrator is `admin`; its generated password is
`MOODLE_ADMIN_PASSWORD` in `dev/.env`. Do not commit this file.

```sh
docker compose -f dev/compose.yaml up -d db web speech cron
```

To stop without deleting data:

```sh
docker compose -f dev/compose.yaml stop
```

The speech image must first be built using `docker build -t microlearning-speech:local engine`.
On a fresh machine build the web image too. This is a local demo, not a production
hosting setup. Model downloads require internet during initial provisioning.

The demo course has ID 2. Direct entry:
http://127.0.0.1:8088/local/microlearning/narration.php?courseid=2
A generated two-slide sample is available in the administrator's narration history.

The Apache configuration denies web access to `dev`, `engine`, and dotfiles.
Do not remove these restrictions or expose this development environment publicly.
`install.sh` is for a fresh database only; do not rerun it on the installed instance.

## Existing local instance upgraded to 5.3

The Moodle core checkout is pinned to official tag `v5.3.1` (separate from this
plugin repository). Do not run `install.sh` against the existing database.
After changing Moodle core, stop cron, back up the database, moodledata and
config.php, check the target release requirements, then run the upgrade CLI:

```sh
docker compose -f dev/compose.yaml stop cron
docker compose -f dev/compose.yaml up -d --build db web
docker compose -f dev/compose.yaml exec -T -u www-data web php admin/cli/upgrade.php --non-interactive
docker compose -f dev/compose.yaml up -d --build speech cron
```

The pre-5.3 local backup is outside the web root at
`/Users/vothuy/Documents/moodle/.upgrade-backups/pre-5.3/`: `database.tar.gz`
(cold MySQL 8.0 data), `moodledata.tar.gz`, `config.php`, and `core-commit.txt`.
These contain private data and must not be committed or shared.
To roll back, stop all Moodle services and restore **both** database and
moodledata archives into separate empty volumes, restore the recorded core
commit/config and the previous Docker configuration using MySQL 8.0.
Never start MySQL 8.0 against the upgraded MySQL 8.4 volume or downgrade just
the Moodle code against the upgraded database. Keep current volumes until the
restored instance has been verified.

Personal Gemini keys require `MICROLEARNING_KEY_ENCRYPTION` in the web environment:
a base64-encoded random 32-byte secret, stored in ignored `dev/.env`. Configure it
before opening the personal AI settings page. Never regenerate it on restarts.
Back it up securely and separately from the database. See
[personal AI configuration](../docs/audio-text-input.md#personal-gemini-credentials).
