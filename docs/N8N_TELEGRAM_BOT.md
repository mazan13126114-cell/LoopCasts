# LoopCasts n8n - Telegram command bot (read-only)

## Context
LoopCasts is a Django school project (a fictional video-course company). Django runs at http://127.0.0.1:8000,
n8n at http://localhost:5678. Other LoopCasts workflows already exist; do not touch them and do not change Django code.

Build ONE new workflow: **LoopCasts - Telegram Bot**. It only passes messages between Telegram and Django.
Django decides the answer. The bot is read-only: no command changes any data.

## Before you start (I do this, you wait for me)
1. In Telegram I open **@BotFather**, send `/newbot`, choose a name, and get a **bot token**.
2. In Telegram I open **@userinfobot** and get my **user id** (a number). I put it in my Django `.env` as
   `TELEGRAM_ALLOWED_CHAT_ID=<my id>` and restart Django.
3. Ask me for the bot token and store it ONLY in an n8n credential of type **Telegram API** named `LoopCasts Bot`.
4. Reuse the existing Header Auth credential **LoopCasts API** for the Django call (do not create a new one).

## Django API the workflow uses
POST http://127.0.0.1:8000/api/n8n/bot/ with credential `LoopCasts API`, JSON body:
```json
{ "chat_id": 123456789, "text": "/overdue" }
```
Answer:
```json
{ "reply": "Overdue invoices (older than 30 days): 3 ..." }
```
Django refuses (403) any chat id that is not mine, so a stranger who finds the bot gets nothing.

Commands Django understands: `/help`, `/summary`, `/overdue`, `/pending`, `/expiring`, `/followup`, `/invoice 2026-0287`.

## Build it like this
1. **Telegram Trigger** "Telegram message"
   - Credential: `LoopCasts Bot`
   - Updates: `message`
2. **HTTP Request** "Ask Django"
   - POST `http://127.0.0.1:8000/api/n8n/bot/`
   - Authentication: Generic Credential Type -> Header Auth -> `LoopCasts API`
   - Body JSON: `{ "chat_id": {{ $json.message.chat.id }}, "text": {{ JSON.stringify($json.message.text || "") }} }`
   - Settings: On Error -> Continue (so a refused stranger does not make the workflow fail)
3. **IF** "Has reply" - condition: `{{ $json.reply }}` is not empty
   - true -> 4. false -> nothing (strangers get no answer)
4. **Telegram** "Send reply" (Send Message)
   - Credential: `LoopCasts Bot`
   - Chat ID: `{{ $('Telegram message').item.json.message.chat.id }}`
   - Text: `{{ $json.reply }}`
   - Additional field: Append n8n attribution = off
5. Save and activate.

## Test
- Django and n8n must be running.
- Send `/help` to the bot: it lists the commands.
- Send `/summary`, `/overdue` and `/invoice 2026-0001`: each returns an answer.
- Ask me to send a message from another Telegram account (or skip): it gets no answer.

## When you are done, tell me
- that the workflow is active,
- the bot's username,
- the result of the tests.
