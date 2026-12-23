# 🧠 Recallio

**Your mind has enough to remember.**

Recallio is a private, text-first memory app. Save useful details, dates, and notes, then ask questions in natural language and get answers grounded in your saved memories.

The application has a **Next.js frontend**, a **FastAPI backend**, **PostgreSQL with pgvector** for memory and embedding storage, a local **Sentence Transformers** model for embeddings, and **Cohere** for answer generation.

> 🔒 **Security note:** Recallio is a personal memory application, not a dedicated password manager or client-side encrypted vault. Protected memory text is encrypted in the database, but the backend holds the key and its search embedding remains in PostgreSQL. Read [Privacy and security](#-privacy-and-security) before storing highly sensitive information.

---

## 📑 Contents

- [✨ Features](#-features)
- [📂 Project structure](#-project-structure)
- [⚙️ How search works](#️-how-search-works)
- [🛠️ Requirements](#️-requirements)
- [🚀 Local development](#-local-development)
- [🔧 Configuration](#-configuration)
- [🗄️ Database migrations](#️-database-migrations)
- [🔌 API overview](#-api-overview)
- [🔒 Privacy and security](#-privacy-and-security)
- [🧪 Testing](#-testing)
- [🌐 Deployment checklist](#-deployment-checklist)

---

## ✨ Features

- 📝 Save, edit, browse, filter, and delete personal memories.
- 💬 Search memories conversationally, ask follow-up questions, and start a fresh chat.
- 🎯 Ground AI answers in retrieved memories, with cited source records and grouped sections where useful.
- 🧩 Get partial, ambiguous, conflicting, or not-found answers instead of treating every model response as a fact.
- 🔍 Detect possible duplicate, overlapping, and conflicting memory submissions; the user decides whether to update, keep both, or save separately.
- 🔐 Mark a memory as protected. Its content and date details are encrypted at rest, hidden in normal responses, and excluded from AI answer context. Viewing it requires an explicit reveal confirmation.
- 📅 Extract supported dates and times from memory text, review them, and edit their date, time, timezone, or description.
- 👍 Give answer feedback and remove conversations.
- 🕒 Preserve previous memory versions when a memory is edited.
- 🗑️ Delete an account and its associated memories and conversation data.

---

## 📂 Project structure

```text
.
├── backend/
│   ├── app/
│   │   ├── api/             # Authentication, memories, and brain/chat endpoints
│   │   ├── core/            # Settings and database setup
│   │   ├── models/          # SQLAlchemy models
│   │   ├── schemas/         # Pydantic request/response models
│   │   └── services/        # Embeddings, answers, dates, deduplication, security
│   ├── alembic/versions/    # Database migrations
│   ├── tests/               # Unit and PostgreSQL integration tests
│   ├── .env.example
│   ├── alembic.ini
│   └── requirements.txt
│
├── frontend/
│   ├── app/                 # Next.js App Router, layout, and global styles
│   ├── components/          # Recallio UI
│   ├── public/              # Application icons and static assets
│   ├── .env.example
│   ├── next.config.mjs      # API rewrite and response headers
│   ├── package.json
│   └── pnpm-lock.yaml
│
├── docker-compose.yml       # Optional local PostgreSQL/pgvector service
├── .gitignore
└── README.md
```

---

## ⚙️ How search works

1. The frontend sends the current question and, for follow-ups, the current conversation ID to FastAPI.
2. The backend builds a query from the current question and a limited amount of recent conversation context.
3. Sentence Transformers creates a normalized 384-dimensional embedding locally. PostgreSQL/pgvector ranks only the signed-in user's memories by cosine similarity.
4. Protected memories can be identified as possible matches, but their decrypted content is not included in the answer context.
5. Non-protected candidates are deduplicated and passed to the answer service. If no candidate meets the normal similarity threshold, a small set of lower-scoring candidates can still be considered. The model is instructed to use only facts supported by those records.
6. FastAPI validates the structured answer and only returns sources that were actually retrieved and cited.

> 💡 The model can still make mistakes. Check the cited memory when accuracy matters, and use feedback to flag an answer that is incorrect or incomplete.

---

## 🛠️ Requirements

Make sure the following are installed:

- **Node.js** 20.9 or newer
- **pnpm** 12 (the frontend declares its package manager version)
- **Python** 3.11 or newer
- **PostgreSQL** with the pgvector extension available
- A **Cohere API key** and a Cohere model enabled for that account, for generated answers

The embedding model is downloaded the first time the backend starts and loaded into the backend process. Model inference runs locally; downloading the model requires network access. The answer-generation request uses Cohere.

---

## 🚀 Local development

### 1️⃣ Configure PostgreSQL

Use a local PostgreSQL installation with pgvector, or start the optional database service from the repository root:

```bash
docker compose up -d db
```

> ⚠️ The Compose file uses development-only credentials. Do not reuse those credentials in a deployed environment. The first Alembic migration enables the `vector` extension, so the PostgreSQL installation must include pgvector and the database user must be allowed to create the extension if it is not already enabled.

### 2️⃣ Configure and install the backend

Copy `backend/.env.example` to `backend/.env`. Generate a unique `SECRET_KEY` of at least 32 characters:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Put that value in `backend/.env`. Set `DATABASE_URL` to the local database. Recallio currently needs one third-party API key: Cohere, for answer generation.

**Get your Cohere API key:**

1. Sign in or create an account at [Cohere Dashboard](https://dashboard.cohere.com/).
2. On the dashboard homepage, scroll to **API Keys** and select **Create an API Key**.
3. Copy the key when it is created, then set `COHERE_API_KEY` in `backend/.env`. Cohere does not let you retrieve the full key later, so store it securely.
4. Choose a generation model enabled for your account in `COHERE_MODEL`.

> 🔑 The local embedding model and PostgreSQL do not require external API keys. Keep the Cohere key in `backend/.env` only; do not put it in `frontend/.env.local`, browser code, or a `NEXT_PUBLIC_` variable. The backend template contains a placeholder and these steps as comments.

**Create a virtual environment and install dependencies from `backend/`:**

```bash
cd backend
python -m venv .venv
```

Activate it, then install and migrate:

```bash
# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# macOS/Linux (use this instead of the PowerShell command)
# source .venv/bin/activate

python -m pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

**Backend endpoints:**

- API health: `http://127.0.0.1:8000/health`
- Interactive API documentation: `http://127.0.0.1:8000/docs`

### 3️⃣ Install and start the frontend

In a second terminal:

```bash
cd frontend
pnpm install
pnpm dev
```

Open `http://localhost:3000`.

By default, Next.js proxies same-origin `/api/*` requests to `http://127.0.0.1:8000`. If the backend is elsewhere, copy `frontend/.env.example` to `frontend/.env.local` and set `FASTAPI_URL`.

**Production build locally:**

```bash
cd frontend
pnpm build
pnpm start
```

---

## 🔧 Configuration

Backend settings are read from `backend/.env` (or the process environment). Frontend settings are read by Next.js from `frontend/.env.local`.

| Variable | Component | Default/example | Purpose |
|---|---|---|---|
| `DATABASE_URL` | Backend | Local PostgreSQL URL in `.env.example` | SQLAlchemy connection string. |
| `SECRET_KEY` | Backend | Must be set | Signs session tokens and derives the protected-memory encryption key. Use a unique random value of at least 32 characters and keep it stable. |
| `APP_ENV` | Backend | `development` | Application environment. |
| `FRONTEND_URL` | Backend | `http://localhost:3000` | Allowed credentialed browser origin for CORS. |
| `COOKIE_SECURE` | Backend | `false` | Set to `true` behind HTTPS in production. Production settings reject insecure cookies. |
| `COHERE_API_KEY` | Backend only | `your-cohere-api-key-here` | Cohere API key for answer generation. See [Local development](#-local-development) for how to obtain it. Never expose it in browser code or a `NEXT_PUBLIC_` variable. |
| `COHERE_MODEL` | Backend | Example in `backend/.env.example` | Cohere model ID; choose one currently enabled for the account. |
| `EMBEDDING_MODEL` | Backend | `sentence-transformers/all-MiniLM-L6-v2` | Local embedding model. It currently produces 384-dimensional vectors. Changing it requires re-embedding stored memories. |
| `SIMILARITY_THRESHOLD` | Backend | `0.35` | Minimum similarity for a normal search match. |
| `DUPLICATE_SIMILARITY_THRESHOLD` | Backend | `0.78` | Candidate threshold for duplicate checks. |
| `SEARCH_DEDUPE_SIMILARITY_THRESHOLD` | Backend | `0.94` | Threshold for grouping near-duplicate search candidates. |
| `MEMORY_MAX_LENGTH` | Backend | `10000` | Maximum memory length; allowed range is 1–100,000 characters. |
| `FASTAPI_URL` | Frontend | `http://127.0.0.1:8000` | Destination for the Next.js `/api/*` rewrite. |

> 🔒 `backend/.env.example` and `frontend/.env.example` contain templates, not production credentials. Never commit `.env`, `.env.local`, API keys, database passwords, or real secrets.

---

## **🗄️ Database migrations**

Apply the migration from the `backend/` directory:

```bash
alembic upgrade head
```

The single baseline migration creates the complete schema needed by the current application:

| Revision        | Change                                                                                                                                                                              |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `0001_baseline` | Creates users, memories, memory versions, conversations, and answer feedback tables. Sets up pgvector embeddings, request idempotency, and fields for dates and sensitive memories. |

> ⚠️ Do not change or lose the `SECRET_KEY` after protected memories have been saved unless you have a deliberate key-rotation and re-encryption procedure. The application needs the original key to decrypt those records.

---

## 🔌 API overview

All authenticated API routes use the HTTP-only session cookie.

### 🔐 Authentication

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/api/auth/register` | Create an account and sign in. |
| `POST` | `/api/auth/login` | Sign in. |
| `GET` | `/api/auth/me` | Return the current account. |
| `POST` | `/api/auth/logout` | Clear the session cookie. |
| `DELETE` | `/api/auth/account` | Delete the account and associated data. |

### 🧠 Memory management

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/api/memories` | Save a memory. Clients should provide a UUID `Idempotency-Key` for safe retries. |
| `GET` | `/api/memories?limit=100&offset=0` | List the signed-in user's memories. |
| `GET` | `/api/memories/dates` | List non-protected memories with extracted dates. |
| `GET` | `/api/memories/{id}` | Read one owned memory. Protected content is redacted by default. |
| `POST` | `/api/memories/{id}/reveal` | Reveal an owned protected memory after explicit confirmation. |
| `PUT` | `/api/memories/{id}` | Edit an owned memory. |
| `PUT` | `/api/memories/{id}/date` | Correct date/time details. |
| `DELETE` | `/api/memories/{id}` | Delete an owned memory. |

### 💬 Brain and conversations

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/api/brain/search` | Ask a question grounded in retrieved memories. |
| `POST` | `/api/brain/conversations` | Create a conversation. |
| `GET` | `/api/brain/conversations/{id}` | Read an owned conversation and its messages. |
| `DELETE` | `/api/brain/conversations/{id}` | Delete an owned conversation. |
| `PUT` | `/api/brain/feedback` | Save or update feedback for an answer. |

### ❤️ Health

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/health` | Check API process health. |

FastAPI's generated OpenAPI page at `/docs` also documents request and response schemas.

---

## 🔒 Privacy and security

### 🔐 Account and session protection

- Passwords are hashed with Argon2id; plaintext passwords are not stored.
- A signed JWT is kept in an `HttpOnly`, `SameSite=Lax` cookie scoped to `/api`, with a seven-day lifetime.
- Production requires `COOKIE_SECURE=true`, so browsers only send the cookie over HTTPS.
- Every memory, conversation, feedback, and account operation is scoped to the authenticated user. PostgreSQL foreign keys cascade account deletion to related records.
- CORS allows the configured `FRONTEND_URL` with credentials; configure it to the exact deployed frontend origin.

### 🛡️ Protected memories and encryption limits

- Protected memory content and its date/time metadata are encrypted in PostgreSQL with AES-256-GCM. A random nonce is used for each encryption, and the 256-bit encryption key is derived from `SECRET_KEY` using HKDF-SHA256.
- Archived memory-version text is also encrypted. The migration encrypts existing protected records and version content.
- Normal API responses redact protected text and date fields. The UI requires explicit confirmation before requesting the decrypted content.
- Protected memory content is excluded from Cohere answer context. Search can report that a protected memory may be relevant without using its plaintext to generate an answer.
- **Embeddings are not encrypted.** Protected memory embeddings remain in PostgreSQL so the app can find relevant protected records. Treat the database and its backups as sensitive.
- Encryption is server-side, not end-to-end or client-side. The backend can decrypt protected records while serving an explicitly confirmed reveal.
- `SECRET_KEY` is also used for session signing. Losing or changing it invalidates sessions and makes existing protected content and archived versions undecryptable. Back it up securely and restrict access.

### 🤖 AI and third-party data

- The Sentence Transformers model computes embeddings locally after its model files are downloaded.
- For answer generation, the backend sends the current question, recent conversation context, and selected **non-protected** memory candidates to Cohere. Do not put passwords, API keys, or other secrets in ordinary chat messages; ordinary questions and conversation text may be sent to the answer provider.
- Protected memory plaintext is not sent to Cohere by the search-answer flow. Its embedding is still used for matching as described above.
- The answer prompt treats memories as untrusted evidence, and the API validates the response and source IDs. This reduces unsupported answers but cannot guarantee that an AI-generated answer is always correct.
- Conversation messages are stored in the database and remain until the conversation or account is deleted. Leaving the chat view clears the current UI state; it does **not** by itself delete the server-side conversation.

### 🌐 Production checklist

- Serve the frontend and API over HTTPS and set `COOKIE_SECURE=true`.
- Use a unique, random `SECRET_KEY`; keep it stable and backed up.
- Store `COHERE_API_KEY` and database credentials in a secret manager or protected environment, never in the frontend.
- Restrict database and API network access; use least-privilege database credentials and secure PostgreSQL backups.
- Review the Cohere account's data handling and retention terms before sending personal memory data.
- Remember that embeddings remain plaintext and protected memory encryption is not client-side.
- Use production-appropriate logging, monitoring, rate limits, backup retention, and key-rotation procedures.
- The project does not currently implement multi-factor authentication or client-side end-to-end encryption.

---

## 🧪 Testing

Run backend tests from `backend/`:

```bash
python -m pytest -q
```

Unit tests cover schemas, password/token handling, encryption, date extraction, deduplication, embedding failures, and answer parsing. Integration tests cover account isolation, memory CRUD, protected-memory behavior, conversations, feedback, and search.

> ⚠️ The API integration tests require `TEST_DATABASE_URL` pointing to a **disposable** PostgreSQL database whose name ends in `_test`, or a test schema configured with `TEST_DATABASE_SCHEMA` and named `recallio_test_<12 lowercase hex characters>_test`. Tests create and remove test tables or the isolated schema. Never point these variables at a development or production database. Integration tests skip when the test database configuration is absent.

---

## 🛠️ Troubleshooting

- **Database unavailable:** Check that PostgreSQL is running, pgvector is available, `DATABASE_URL` is correct, and migrations have been applied.
- **Protected memory cannot be decrypted:** Confirm that the original `SECRET_KEY` is still configured and that migration `0005_sensitive_memory_encryption` completed.
- **Answer generation unavailable:** Check `COHERE_API_KEY`, `COHERE_MODEL`, account model access, network connectivity, and provider limits.
- **Embedding unavailable on first start:** Confirm network access for the initial model download, then verify the backend's model configuration and available disk space.
- **Browser API requests fail:** Check that the backend is running, `FASTAPI_URL` points to it, and `FRONTEND_URL` exactly matches the browser origin.
- **Dates appear in the wrong timezone:** Set the correct IANA timezone in the frontend or edit the extracted date in the Dates view.
