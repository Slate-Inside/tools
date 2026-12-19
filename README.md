# SlateOS

> This README lives in the `tools` repository
> (https://github.com/Slate-Inside/tools), which holds `slate-tools/`. To set
> up the workspace again, clone every Slate-Inside repository side by side and
> clone `tools` as `slate-tools` next to them.

SlateOS is a fork of [Raye Linux](https://github.com/Raye-Linux) **2.0** (the
`main` branch of every Raye repository on 2026-12-19), renamed SlateOS, with a
slate grey accent instead of Raye's violet and the SlateOS logo.

Each folder here is one git repository, a copy of the Raye repository of the
same name with its full history, plus one commit, "Fork Raye Linux 2.0 as
SlateOS". In each one:

- `origin` is `https://github.com/Slate-Inside/<repo>` (public, pushed)
- `upstream` is Raye Linux, to bring in their later fixes:
  `git fetch upstream && git merge upstream/main`, then run
  `slate-tools/rebrand.py` and `slate-tools/recolor.py` again over the result

| Folder | What it is |
|---|---|
| `theme` | colours, icons, cursors, taskbar, Start menu, sign-in, boot screen |
| `iso` | the installation image and the base packages |
| `installer` | from the USB stick to the first desktop |
| `settings`, `store`, `update`, `files`, `apps`, `archive` | the apps |
| `kernel`, `desktop`, `wine` | the kernel, the Plasma builds, Windows programs |
| `account`, `community`, `website`, `bot` | the online services and the site |
| `handbook` | the user guide (CC BY-SA 4.0) |
| `security`, `.github` | the security edition (work in progress), the org profile |

Raye's `packages` repository (the built apt archive, 760 MB of .deb files) is
not copied: SlateOS builds its own packages from these sources.

## slate-tools/

| Tool | Does |
|---|---|
| `rebrand.py` | Raye Linux → SlateOS in contents, file names and links; keeps copyright lines |
| `recolor.py` + `slatecolor.py` | every violet → slate grey of the same luminance (contrast unchanged), text and pictures |
| `cutout.py` | `SlateOS.png` (logo on black) → transparent logo + its three plates |
| `boot_logo.py` | the logo and the "SlateOS" letters in the boot animation |
| `replace_logo.py` | the logo into the website's SVGs and other pictures |
| `find_offsets.py` | finds code that cut a renamed string by its length |
| `set-domain.sh` | swaps the placeholder domain for your real one |

## Before the first release

1. **Domain.** Every address uses `slateos.invalid`, a name that can never
   resolve, so nothing reaches a server that is not yours. Buy a domain, set up
   `dl.`, `www.`, `account.`, `community.` and mail, then run
   `slate-tools/set-domain.sh yourdomain.tld`. Slate Update's release check
   refuses to build a release while the placeholder is there.
2. **Keys.** New SlateOS keys were made (the archive signing key, Secure Boot
   and module signing certificates); only their public halves are in the
   repositories. The private halves are in `private-keys/`: back them up
   offline, never commit them, and put a passphrase on the GPG key
   (`GNUPGHOME=private-keys/gnupg gpg --edit-key bonjour@slateos.invalid passwd`).
3. **Legal pages.** Raye's privacy policy, terms and legal notice described its
   own publisher and servers. They are replaced by a "being written" notice;
   write SlateOS's own (the old text stays in `website/tools/legal_text.py` as a
   model).
4. **Owner accounts.** The account server and Slate Community give full rights to
   the handle `slateadmin` (`account/server/src/admin.rs`,
   `community/src/server_admin.rs`): change it to yours.
5. **Website copy.** The pages still tell Raye's story in the first person
   (when it started, the beta dates, "made by one person"). Rewrite it as yours.
6. **Server configs.** `account`, `community` and `website/deploy` name the
   addresses of Raye's own servers (192.168.8.x): set your own when you deploy.
