# Telegram MCP — Getting Started

Send messages to Telegram from VS Code via the Model Context Protocol.

---

## Step 1: Create a Telegram Bot

1. Open Telegram and message **[@BotFather](https://t.me/BotFather)**
2. Send the command: `/newbot`
3. Choose a name for your bot (e.g. `SeattleGiveCamp Alerts`)
4. Choose a username for your bot (must end in `bot`, e.g. `SGC_Alerts_bot`)
5. BotFather will reply with a **token** — it looks like:
   ```
   1234567890:ABCdefGHIjklMNOpqrsTUVwxyz
   ```
   **Copy this token.** This is your `TELEGRAM_BOT_TOKEN`.

---

## Step 2: Get Your Chat ID

1. Open Telegram and message your new bot (just send "hello")
2. Visit this URL in your browser (replace `<TOKEN>` with your real token):
   ```
   https://api.telegram.org/bot<TOKEN>/getUpdates
   ```
3. You'll see JSON like:
   ```json
   {
     "ok": true,
     "result": [{
       "message": {
         "chat": {
           "id": 123456789,
           ...
         }
       }
     }]
   }
   ```
4. The number under `chat.id` is your `TELEGRAM_CHAT_ID`.

---

## Step 3: Configure Your Tokens

### Option A: `.env` file (recommended — stored in this directory)

```bash
cp telegram-mcp/.env.example telegram-mcp/.env
```

Then edit `telegram-mcp/.env`:
```
TELEGRAM_BOT_TOKEN=1234567890:ABCdefGHIjklMNOpqrsTUVwxyz
TELEGRAM_CHAT_ID=123456789
```

### Option B: Environment variables (if you prefer)

Add to `~/.bashrc` or `~/.zshrc`:
```bash
export TELEGRAM_BOT_TOKEN="1234567890:ABCdefGHIjklMNOpqrsTUVwxyz"
export TELEGRAM_CHAT_ID="123456789"
```

---

## Step 4: Install Dependencies

```bash
cd telegram-mcp
pip install -r requirements.txt
```

---

## Step 5: Configure VS Code MCP

The MCP server needs to be registered in VS Code. Typically this goes in `.vscode/mcp.json` or your user settings.

Example configuration (stdio transport) in `.vscode/mcp.json`:
```json
{
  "servers": {
    "telegram": {
      "type": "stdio",
      "command": "/home/microshak/Source/SeattleGiveCamp/.venv/bin/python",
      "args": ["telegram-mcp/server.py"],
      "cwd": "/home/microshak/Source/SeattleGiveCamp"
    }
  }
}
```

---

## Step 6: Send a Message

Once configured, the MCP tool `send_message` becomes available. You can ask Copilot:

> "Send a hello world via Telegram"

And it will use the `send_message` tool with your message.

---

## Supported Formatting

The `send_message` tool supports:
- **None** — plain text (default)
- **Markdown** — basic Markdown (`*bold*`, `_italic_`, etc.)
- **MarkdownV2** — Telegram's extended Markdown
- **HTML** — HTML formatting (`<b>bold</b>`, `<i>italic</i>`, etc.)
