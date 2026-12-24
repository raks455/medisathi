# Medicine knowledge base

The medicine assistant answers **only** from the documents in `documents/`.
If a medicine is not covered here, the assistant says so instead of guessing,
so what you put in this folder decides what it can answer.

## Adding a document

1. Copy `documents/_TEMPLATE.md` to a new file, e.g. `documents/paracetamol.md`.
   Files whose name starts with `_` are not imported.
2. Fill in the header. All three fields are required; a file without them is
   rejected, because every answer must say where it comes from:

   ```
   ---
   title: Paracetamol for adults
   publisher: NHS
   source: https://www.nhs.uk/medicines/paracetamol-for-adults/
   ---
   ```

3. Paste the text under headings (`## Side effects`, `## Pregnancy`, ...).
   Headings matter: each chunk keeps its heading, and the app shows it as the
   source of an answer.
4. Import (from the backend folder, with the virtual environment active):

   ```
   python -m scripts.import_medicine_documents
   ```

   Run it again after any change; unchanged files are skipped. Add `--prune`
   to delete documents whose file you removed.

Run the import against each database: locally, and against the production
database by setting `DATABASE_URL` to it for that one command.

## Where to get trusted text

Only use text you are allowed to copy, from a source a pharmacist would
accept, and keep its URL in `source`:

- **NHS medicines A to Z** (nhs.uk/medicines): plain-language leaflets,
  reusable under the Open Government Licence with attribution.
- **DailyMed** (dailymed.nlm.nih.gov): official US drug labels, public domain.
- **WHO Model Formulary** and WHO essential medicines documents: check the
  licence of each document.
- **Department of Drug Administration, Nepal** (dda.gov.np): national
  notices and medicine information.

Do not write medicine facts yourself or have an AI write them: the whole
point is that answers come from documents a reviewer can check.

## Database: pgvector

The chunks are stored in Postgres with the
[pgvector](https://github.com/pgvector/pgvector) extension. Without it the API
still starts; only `/api/v1/assistant/ask` answers 503 and the import script
stops with a message.

### Local: PostgreSQL 18 on Windows

pgvector is compiled from source once. You need the
[Visual Studio Build Tools](https://visualstudio.microsoft.com/downloads/#build-tools-for-visual-studio-2022)
with the "Desktop development with C++" workload, and Git.

1. Open **"x64 Native Tools Command Prompt for VS"** *as Administrator*
   (Start menu; a normal terminal does not have `nmake`).
2. Build and install:

   ```
   set "PGROOT=C:\Program Files\PostgreSQL\18"
   cd %TEMP%
   git clone --branch v0.8.7 https://github.com/pgvector/pgvector.git
   cd pgvector
   nmake /F Makefile.win
   nmake /F Makefile.win install
   ```

   (Use the newest tag from the pgvector releases page instead of v0.8.7.)
3. Turn it on in the MediSathi database **as the `postgres` superuser**
   (the app's own user is not allowed to create extensions):

   ```
   "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -d medisathi -c "CREATE EXTENSION IF NOT EXISTS vector;"
   ```

4. Restart the backend. The log no longer says "pgvector is not available",
   and you can run the import script.

**Alternative, no compiling:** run Postgres in Docker with pgvector included
and point `DATABASE_URL` at it (your existing local data stays in the other
server):

```
docker run -d --name medisathi-db -e POSTGRES_USER=medisathi_user -e POSTGRES_PASSWORD=yourpassword -e POSTGRES_DB=medisathi -p 5433:5432 -v medisathi-db:/var/lib/postgresql pgvector/pgvector:pg18
```

```
DATABASE_URL=postgresql+asyncpg://medisathi_user:yourpassword@localhost:5433/medisathi
```

### Production: Render Postgres

pgvector is already installed on Render; the server runs
`CREATE EXTENSION IF NOT EXISTS vector` at startup, so a redeploy is enough.
Then import the documents into the production database from your computer,
using Render's **External Database URL** (change `postgresql://` to
`postgresql+asyncpg://` and add `?ssl=require`, because Render only accepts
encrypted connections from outside):

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://USER:PASSWORD@HOST.render.com/DBNAME?ssl=require"
python -m scripts.import_medicine_documents
Remove-Item Env:DATABASE_URL   # back to the local database
```

Also add `GEMINI_API_KEY` and `GROQ_API_KEY` under the web service's
**Environment** tab on Render, or the endpoint answers 503.
