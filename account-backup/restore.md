# Restoring the Slate account server

You need the key backup (`slateos-keys-*.tar.gpg`, on the USB and Google
Drive) and its passphrase (on paper).

1. Unpack the key backup and import the backups key:

       gpg -d slateos-keys-YYYYMMDD.tar.gpg | tar -x
       export GNUPGHOME=$PWD/private-keys/backup-gnupg

2. Take the newest backup from `/var/backups/slate-account/` or the R2
   bucket (`account/` folder) and open it:

       gpg -d slate-account-YYYYMMDD-HHMMSS.tar.gpg | tar -x

   That gives `slate_account.dump` and `server.env`.

3. Put `server.env` back at `/etc/slate-account/server.env`
   (root:slate-account, 0640). Its `SLATE_ACCOUNT_TOTP_KEY` must be the one from the
   backup or two-step verification stops working for everyone.

4. Restore the database (the server stopped):

       sudo systemctl stop slate-account-server
       sudo -u postgres dropdb --if-exists slate_account
       sudo -u postgres createdb -O slate_account slate_account
       sudo -u postgres pg_restore -d slate_account --no-owner --role=slate_account slate_account.dump
       sudo systemctl start slate-account-server
