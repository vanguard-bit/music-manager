# Romanized lyrics (sing-along Latin)

Optional pipeline to turn LRCLIB’s native-script synced lyrics (Hindi, Tamil, etc.) into **Latin letters** for karaoke-style reading. This is **romanization**, not English translation.

---

## Commands (choose one workflow)

| Command | Scope | API | Updates `.lrc` | Updates M4A lyrics tag |
|---------|--------|-----|----------------|-------------------------|
| `romanize-lrc` | One artist/playlist | Optional (`--method ai`) | Yes | No |
| **`romanize-embed`** | **Whole `MUSIC_DIR`** | **Yes (Gemma)** | Yes | **Yes (lyrics only)** |
| `re-embed` | Per collection | iTunes + LRCLIB | Overwrites from LRCLIB | **Avoid after romanize** |

**Recommended for a full library:** `romanize-embed` once, with `--dry-run` first.

Do **not** use `re-embed` after romanizing — it clears all tags and re-fetches LRCLIB in native script.

---

## Which files are selected?

Both commands use the same file-level rules:

1. **Indic letter share** — only if **more than 20%** of alphabetic characters are in Indic Unicode blocks (Devanagari, Tamil, Telugu, Kannada, Malayalam, Bengali, Gurmukhi, Gujarati, Oriya).  
   - Plain **English** → skipped  
   - **Already romanized** ASCII (`tum hi ho`) → skipped  
   - **Mostly English + a short Indic chorus** → usually skipped  
   - Override on `romanize-embed`: `--min-indic-percent 25`

2. **Already processed** — skips files that contain  
   `[by:music-manager — AI-romanized; may not match original lyrics]`

3. **Smart quotes / café** — not counted as Indic (letters only).

4. **`romanize-embed` sources** (in order):
   - Sidecar **`.lrc`** next to a matching **`.m4a`** (synced lyrics), or
   - **Plain lyrics** embedded in **`.m4a`** (`©lyr`) when there is **no** sidecar `.lrc` (e.g. after `re-embed` plain LRCLIB fallback). Creates a `.lrc` without fake timestamps, then embeds lyrics only.

---

## AI disclaimer marker

After a successful **AI** run (`romanize-embed`, or `romanize-lrc --method ai`), the LRC gets:

```text
[by:music-manager — AI-romanized; may not match original lyrics]
```

Inserted once after existing `[ar:]` / `[ti:]` tags. The same text is embedded in the M4A lyrics tag when using `romanize-embed`.

**Rules mode** (`romanize-lrc --method rules`) does **not** add this marker.

---

## Gemma API concurrency

| Command | Concurrent requests to Gemma | Requests per song |
|---------|------------------------------|-------------------|
| **`romanize-embed`** | **`--workers N` (default `2`)** | **1** (whole `.lrc` in one call) |
| `romanize-lrc --method ai` | **1** (forced sequential) | **1** per file |

So with defaults, **`romanize-embed` runs at most 2 Gemma `generateContent` calls at the same time**, each sending one full song’s non-Latin lines in a single prompt.

Tune for your quota:

```bash
# Safer on free tier (lower RPM)
music-manager romanize-embed --workers 1 --backup

# Faster if billing/RPM allows
music-manager romanize-embed --workers 4 --backup
```

Model default: `gemma-4-31b-it` (`--model` to override). Requires `GEMINI_API_KEY` and `pip install -e ".[romanize-ai]"`.

---

## Install

```bash
pip install -e ".[romanize]"       # rules only (romanize-lrc --method rules)
pip install -e ".[romanize-ai]"    # + google-genai for Gemma

export MUSIC_DIR=/mnt/hdd/music
```

---

## API key (required for AI commands)

AI commands use the **Gemini Developer API** with an **API key** from [Google AI Studio](https://aistudio.google.com/apikey).

| Method | Supported? |
|--------|------------|
| `GEMINI_API_KEY` or `GOOGLE_API_KEY` environment variable | **Yes** |
| `gcloud auth application-default login` (ADC) | **No** |
| GCP service account JSON | **No** |
| Vertex AI project/region | **No** (not implemented) |

### Set the key

**Shell (recommended):**

```bash
export GEMINI_API_KEY="AIza..."
music-manager romanize-embed --dry-run
```

`GOOGLE_API_KEY` works as a fallback if `GEMINI_API_KEY` is unset.

**Project `.env` file:**

Add to the repo `.env`:

```env
GEMINI_API_KEY=AIza...
```

Romanize commands do **not** call `load_dotenv()` automatically (unlike Spotify credential helpers). Load it in the shell before running:

```bash
cd /mnt/hdd/music-manager
set -a && source .env && set +a
music-manager romanize-embed --dry-run
```

**From an existing GCP API key** (still an API key string, not ADC):

```bash
export GEMINI_API_KEY="$(gcloud services api-keys get-key-string \
  projects/PROJECT_NUMBER/locations/global/keys/KEY_ID \
  --project=YOUR_PROJECT_ID | awk '{print $2}')"
```

### Create a new key

1. Open [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
2. Select the intended GCP project (e.g. **My First Project** — not `vidyanet-staging` unless you mean to use that quota)
3. Create API key → copy → `export GEMINI_API_KEY=...`

Do not commit the key to git. `.env` should stay out of version control.

---

## Examples

```bash
# 1. Preview library-wide (no API, no writes)
music-manager romanize-embed --dry-run

# 2. Pilot five tracks
music-manager romanize-embed --limit 5 --backup

# 3. Full run (2 concurrent Gemma calls)
music-manager romanize-embed --backup --workers 2

# Per-artist, offline rules only (no M4A embed)
music-manager romanize-lrc "Pritam" --all --method rules --backup --threads 5
```

---

## Rules backend (`romanize-lrc --method rules`)

Offline stack: Aksharamukha → Velthuis, with indic-transliteration fallback and an informal Hindi pass (`tuma`→`tum`, etc.). No API key. Can run with `--threads` > 1.

---

## See also

- [cli-reference.md](cli-reference.md) — full flag lists  
- [metadata-and-lyrics.md](metadata-and-lyrics.md) — LRCLIB and sync behaviour
