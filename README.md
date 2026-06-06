# Family Vault

A small, self-hosted file store you run on your **own machine** so your family
can keep their files in one place. Everyone signs in with their own account,
gets a private folder, and shares a common **Family Shared** folder. Files live
as plain files on your disk — nothing leaves your computer.

## Features

- 🔐 Per-person accounts (you, the admin, create them)
- 📁 A private folder for every member, plus one shared family folder
- ⬆️ Upload, ⬇️ download, create folders, rename, and delete
- 🧭 Folder navigation with breadcrumbs
- 🛡️ Path-traversal protection so a member can never escape their space
- 🪶 Lightweight: FastAPI + a little server-rendered HTML, SQLite, no build step
- 💾 Your data stays local (a `data/` directory on your machine)

## Requirements

- Python 3.10+

## Quick start

```bash
# 1. Install (a virtual environment is recommended)
pip install -e .

# 2. Run it
familyvault run
```

On the **first run** an `admin` account is created automatically and its
password is printed to the terminal — copy it. Then open
<http://localhost:8000> in your browser and sign in.

> Prefer not to install? You can also run it directly with uvicorn:
> `pip install -r <(echo "fastapi\nuvicorn[standard]\njinja2\npython-multipart\nitsdangerous") && uvicorn app.main:app`

### Let family members connect

Family Vault listens on `0.0.0.0:8000`, so other devices on your home network
can reach it at `http://<your-computer-ip>:8000` (e.g. `http://192.168.1.20:8000`).
Find your computer's IP with `ipconfig` (Windows) or `ip addr` / `ifconfig`
(macOS/Linux).

## Managing members

Use the **Members** page in the UI (admins only), or the command line:

```bash
familyvault create-user mom --display-name "Mom"        # prompts for a password
familyvault create-user dad --admin                     # make another admin
familyvault list-users
familyvault reset-password mom
```

## Configuration

All optional, set as environment variables:

| Variable                  | Default      | Purpose                                  |
| ------------------------- | ------------ | ---------------------------------------- |
| `FAMILYVAULT_DATA_DIR`    | `./data`     | Where files, the database, and the signing key are stored |
| `FAMILYVAULT_SECRET_KEY`  | auto-generated | Session signing key (auto-persisted to `data/secret.key` if unset) |

## Where are my files?

Everything lives under the data directory:

```
data/
├── familyvault.db        # accounts
├── secret.key            # session signing key
├── shared/               # the Family Shared folder
└── users/
    ├── admin/            # admin's private files
    └── mom/              # mom's private files
```

Because they're just normal files and folders, you can back them up by copying
the `data/` directory.

## Development

```bash
pip install -e ".[dev]"
pytest          # run the test suite
ruff check .    # lint
```

## Security notes

This is designed for a trusted home network. For exposure to the wider internet
you should put it behind HTTPS (e.g. a reverse proxy) and use strong passwords.
