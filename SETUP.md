# Early Signal: setup guide

Early Signal checks AI, crypto, stock and big world news every 30 minutes and sends you a Telegram message **only when something big happens** (max 5 a day, silent from 1am to 8am).

Setup takes about 20–30 minutes and you only do it once. You don't need to understand the code.

---

## Step 1: Create your Telegram bot (2 min)

1. In Telegram, search for **@BotFather** (the one with the blue check) and open it.
2. Send `/newbot`.
3. Name: `Early Signal`
4. Username: anything ending in `bot`, for example `hasan_early_signal_bot`
5. BotFather replies with a **token** that looks like `7123456789:AAH...`. Copy it somewhere safe. **Never share it with anyone.**
6. Tap the link BotFather gives you to open your new bot, then press **Start** (or send `/start`).
   This connects the bot to you. Anyone else who messages it later is ignored.

## Step 2: Get your Anthropic API key (5 min)

1. Go to **console.anthropic.com** and sign up.
2. Open **Billing**, then add a card and buy credit (**$5** is enough to start).
3. Open **Limits** and set a **monthly spend limit** (e.g. $10), so it can never charge more.
4. Open **API Keys**, click **Create Key**, name it `early-signal`, and copy it (it starts with `sk-ant-`).
   It's shown only once, so save it.

## Step 3: Put the bot on GitHub (5–10 min)

1. Sign up at **github.com** (free).
2. Click **+** (top right), then **New repository**.
   - Name: `early-signal`
   - Select **Public** (Public is free for this; your keys stay hidden in Step 4)
   - Click **Create repository**
3. On the new empty page, click the link **"uploading an existing file"**.
4. Unzip `early-signal.zip` on your PC, open the folder, select **everything** inside (Ctrl+A, **including the `.github` folder**) and drag it into the browser.
5. Scroll down and click **Commit changes**.
6. Check that you can see a `.github` folder in the file list. If it's missing, drag the `.github` folder in again.

## Step 4: Add your keys as secrets (3 min)

In your repository: **Settings**, then **Secrets and variables**, then **Actions**, then **New repository secret**.

Add these two (the names must be exactly like this):

| Name | Value |
|---|---|
| `TELEGRAM_TOKEN` | the token from BotFather (Step 1) |
| `ANTHROPIC_API_KEY` | the key from Anthropic (Step 2) |

Secrets are hidden. Nobody can see them, not even in a public repository.

## Step 5: Turn it on (2 min)

1. Open the **Actions** tab of your repository.
   If GitHub asks, click **"I understand my workflows, go ahead and enable them"**.
2. Click **Early Signal** on the left, then **Run workflow**, then the green **Run workflow** button.
3. Wait about 1 minute. You should get **"✅ Early Signal is live"** in Telegram.

Done! From now on it runs by itself every 30 minutes, even when your PC is off.

---

## Using it

- `/status`: is it working, alerts today, what it's watching
- `/watch AMD`: watch a new stock, coin or topic
- `/unwatch AMD`: stop watching
- 👍 / 👎 under alerts: it learns what you like

The bot wakes up every 30 minutes, so command replies can take up to half an hour.

## If something goes wrong

- The bot sends you a **⚠️ Early Signal problem** message when something breaks (credit ran out, wrong key, sources down).
- In GitHub, under **Actions**, a red ❌ means a run failed. Click it, then **Check the news**, copy the error text, and show it to Claude.

## Good to know

- **Cost:** GitHub and Telegram are free. The AI filter uses your Anthropic credit, about **$3–5 a month**. You can check usage at console.anthropic.com.
- **Public repository:** the code and the bot's memory file (`state.json`: your watchlist and alert headlines) are visible to anyone who finds the repo. Your keys are not.
- **Settings:** to change things like the alert limit, quiet hours or news sources, edit `config.json` on GitHub (pencil icon), or ask Claude to do it.
- Some sources (like Reddit) sometimes block GitHub's servers. The bot just skips them, and `/status` shows which ones aren't working.
