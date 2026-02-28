# AI Lead Conversion + Support Platform

## Setup
```bash
python -m venv .venv
source .venv/bin/activate      # Linux / Mac
# .venv\Scripts\activate       # Windows

pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload