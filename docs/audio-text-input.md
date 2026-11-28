# Audio and text input

The primary teacher input is now pasted text, UTF-8 TXT, or MP3/WAV/M4A.
Open `import_content.php?courseid=<id>`.

- Pasted text/TXT: decoded locally; no OCR and no external API call.
- Audio: explicitly opted-in Gemini transcription, up to 5 MB and 300 seconds.
  The original audio is sent directly from Moodle to Google. This uses the current user’s encrypted Gemini key/model
  and may consume quota or incur charges. No automatic retries are performed.
- Transcripts are reviewed before the separate optional Gemini explanation step.
- Text is limited to 50,000 characters / 50 sections. A line containing `---`
  separates sections; long text is split into pieces up to 8,000 characters.
- Successful input results are reused for identical input/model within the current
  Moodle session for two hours. Failed requests are not automatically retried.
- The reviewed script continues to the existing local VieNeu narration pipeline.
  Uploading lecture audio does not enroll or clone the speaker's voice.

PDF/PPTX extractors remain available internally for compatibility, but the primary
upload form now accepts only TXT and audio. No OCR or Colab integration is used.
Audio is processed synchronously in this prototype; longer recordings need a
separate durable transcription queue. There is no microphone recording UI.

Validation: text form submitted against Moodle, unit tests for text decoding and
chunking, audio consent, duration and structured transcript parsing. Audio quality
must still be reviewed, especially names, numbers, silence and overlapping speakers.

## Personal Gemini credentials

Open `ai_settings.php?courseid=<id>` to save/replace, test, or delete a personal key.
Moodle login and the course upload capability are required. Text-to-speech and TXT
extraction work without a Gemini key. There is no shared-key fallback.

Credentials are stored in `local_microlearning_aikeys`, one encrypted record per
user, using libsodium secretbox with a fresh nonce and an encrypted owner ID.
Set `MICROLEARNING_KEY_ENCRYPTION` to a base64-encoded random 32-byte secret in the
web server environment (local Docker: ignored `dev/.env`). Keep a secure backup
separate from the database. Losing this secret requires users to re-enter keys;
changing it requires decrypt/re-encrypt migration before replacing the old secret.
Do not commit `.env` or include credentials in logs or database exports in plaintext.

The form never returns saved keys. Save/delete/test require a session key. Remote
(non-localhost) key configuration requires HTTPS. Deploy behind correctly configured
HTTPS and prevent reverse proxies/APM from recording credential form bodies.

Moodle calls only Google's fixed HTTPS endpoint; personal Gemini keys never enter
Python, the job queue or browser responses. Calls have a per-user concurrency lock,
a short cooldown, time/response-size limits, and no automatic retries. Provider
errors are replaced by generic messages. Users remain responsible for provider
quotas/billing; the cooldown is not a monetary spending cap.

The old speech `/documents/explain` endpoint returns 410, `/documents/config` is
always disabled, and `/documents/extract` accepts only local document formats.
The audio validation endpoint checks duration locally without contacting Google.
Legacy `GEMINI_API_KEY`/`GEMINI_MODEL` entries in `engine/.env` are no longer used.
