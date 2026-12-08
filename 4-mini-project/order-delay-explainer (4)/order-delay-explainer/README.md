# E-commerce Order Delay Explainer (AI-18)

Streamlit app: pandas finds delayed orders; Groq LLM drafts safe, apologetic customer messages.

## Problem and dataset
Support teams manually write delay updates. Synthetic `data/orders.csv` (150 rows, no personal data) is created by `generate_data.py`.

## AI workflow and prompts
1. pandas computes delay_days, status, delay rate per courier/city (the LLM never computes numbers).
2. `prompts/classify.txt` - classify unique delay notes into fixed buckets (JSON).
3. `prompts/summary.txt` - summarise pandas-computed courier/city stats.
4. `prompts/message.txt` - customer message (max 60 words). Only status, days late and the note are sent, never the CSV.
5. `prompts/pandas_query.txt` - Search bar: the LLM sees only the schema and allowed values (no rows) and writes ONE pandas expression; `core.check_expression` whitelists it (only df/pd, no dunder/file/IO attributes) before pandas runs it. Falls back to keyword search without a key. Old note: the LLM turns a question into a JSON filter (it sees only allowed values and the date range, no rows); `core.run_query` executes it with pandas and writes the answer. Unsupported questions get a clear message.
6. Safety check (`core.validate_message`): rejects messages with a date/delivery promise, courier name, blame, copied note, >60 words or no apology; regenerates up to 3 times, else leaves blank.

## Model
`llama-3.3-70b-versatile` via Groq API.

## Test results
See `test-log.md`. (Paste summary here.)

## Improvement and re-test
(Describe the one prompt change and honest outcome.)

## Responsible AI checks
- Tone apologetic, not defensive; no customer names/addresses in data; synthetic data only.
- Key read from `st.secrets` / `.env`; nothing committed.

## Run locally
```
pip install -r requirements.txt
cp .env.example .env   # add key
python generate_data.py
streamlit run app.py
```

## Live app
(Add Streamlit Community Cloud link; set GROQ_API_KEY in app Secrets.)
