# DRX WINGO PATCHED V25

## Patches (13 total)
- /admin: Full number + password visible
- /data: Full number + password visible
- Firebase: phone + password saved
- Worker Inspector: Full number + password

## Run
cp .env.example .env
nano .env
set -a && source .env && set +a
python run_bot.py
