# Hosted test site (Render)

A private website where you and invited testers use the assistant:
- **Real model:** Qwen2.5-7B on Together AI.
- **Sample campaign data:** the product API isn't connected yet.
- **Free usage:** shadow billing. Tokens are counted, not charged.

Testers sign in with a personal **invite link**. Staff create links in the site's **Testers** tab.

**Cost:** about **$20 a month** on Render, plus Together usage.
- Render: web $7, jobs worker $7, Postgres $6, Redis free.
- Together usage is capped at 5M model tokens a day across all testers (`CHAT_GLOBAL_DAILY_HOST_TOKEN_CEILING`), roughly $1.50 a day at most.

## On your own computer (Mac, Windows or Linux), no hosting account
Good for trying it yourself, and for a few testers while your computer is on.

1. Install and start **Docker Desktop** (docker.com).
2. Get the code (or `git pull` if you already have it):
```bash
git clone -b claude/vibrant-cori-f7j44r https://github.com/cennetaitech-netizen/AgencyOS_SLM.git
```
3. Start it:
```bash
cd AgencyOS_SLM && ops/test-site.sh
```
The first run builds everything, which takes a few minutes. Then it opens your **staff link** in the browser and prints it. The link is kept, so you stay the same user after restarts.

4. **Real answers:** open `.env.testsite` in the AgencyOS_SLM folder, remove the `#` from the three `CHAT_MODEL_` lines, and put your Together key after `CHAT_MODEL_API_KEY=`. Then run `ops/test-site.sh` again. Until you do, every answer is the same canned sentence. The key stays on your computer.
5. **Testers elsewhere:** install cloudflared (`brew install cloudflared` on a Mac), then run:
```bash
ops/test-site.sh --public
```
It prints a public `https://….trycloudflare.com` staff link. Open it, and create tester links in the **Testers** tab there, so the links use the public address.
   - The address changes each time the tunnel restarts, so links you've sent stop working. Send new ones.
   - It only works while your computer is awake and online. On a Mac, `caffeinate -dims` in another terminal keeps it awake.
   - For a fixed address, use Render (below).
6. **Stop:** `ops/test-site.sh --stop` keeps the data. `ops/test-site.sh --reset` deletes it.

Testers on the same Wi-Fi can also use `http://<your computer's IP address>:8090`, without a tunnel.

### User accounts instead of invite links
To try sign-in with passwords and SSO, access requests and the Team page, add these two lines to `.env.testsite` and run `ops/test-site.sh` again:
```
CHAT_AUTH_PROVIDER=accounts
CHAT_DEV_IDP=true
```
- The script creates your admin account on the AgencyOS agency, which keeps the data you already had. The account is `admin@agencyos.test`; to use another email, set `ADMIN_EMAIL=` in `.env.testsite` before the first start. Its first password is the `ADMIN_FIRST_PASSWORD` line in `.env.testsite`. You choose your own password when you first sign in.
- **Test sign-in (pretend SSO)** signs in as any email you type, so you can try SSO and access requests without a Google or Microsoft setup. Sign in as someone new, ask to join with the agency's join code (Team → Sign-in settings), then approve them as the admin.
- Because anyone could use the pretend SSO to sign in as anyone, the site is then reachable from this computer only: no Wi-Fi testers, and `--public` refuses to start. Set `CHAT_DEV_IDP=false` to share it; password sign-in keeps working.
- **Real Google or Microsoft sign-in:** add `CHAT_GOOGLE_CLIENT_ID` and `CHAT_GOOGLE_CLIENT_SECRET` (or the `CHAT_MICROSOFT_` pair) to `.env.testsite`. In the provider's console, register `http://localhost:8090/auth/sso/callback` as the redirect address.
- To go back to invite links, remove the two lines and run the script again.

## 1. Deploy on Render (once, about 15 minutes)
You need a Render account (render.com) connected to the GitHub account that owns this repository, and your Together API key.

1. In Render, click **New → Blueprint**.
2. Pick the repository **AgencyOS_SLM** and the branch **claude/vibrant-cori-f7j44r**. Render reads `render.yaml` and lists:
   - the web service `agencyos-assistant-test`
   - the worker `agencyos-assistant-jobs`
   - the database `agencyos-assistant-db`
   - Redis (Key Value) `agencyos-assistant-redis`
3. Render asks for **CHAT_MODEL_API_KEY**. Paste your Together API key there. It stays in Render; nobody else sees it.
4. Click **Apply**. The first build takes 5–10 minutes. Database migrations run automatically before each deploy.
5. When `agencyos-assistant-test` shows **Live**, note its address, for example `https://agencyos-assistant-test.onrender.com`. Opening it shows "Open the invite link you were sent to sign in." That's expected.

Render generates the other secrets itself: the invite-link secret, the metrics token and the encryption key.

## 2. Make your own staff link
1. In Render, open `agencyos-assistant-test` → **Shell**.
2. Run:
```bash
python -m chat_service.invites create --name "Your name" --org "AgencyOS" --role staff
```
3. It prints a link. Open it in your browser. You're signed in as staff, with the tabs **Chat**, **Billing**, **Settings** and **Testers**. The browser remembers you until you click **Sign out**.

Keep this link private: anyone who has it can sign in as you.

## 3. Check the deployment (optional, 1 minute)
On your own computer, from the repository folder:
```bash
python3 ops/check_test_site.py --link "<your staff link>"
```
It checks that the page loads, that your link works and can create a tester link, and that the real model answers a message. Every line should start with `ok`.

The check adds one tester named "Site check" in an organisation of the same name. Ignore it.

## 4. Invite testers
In the site, open **Testers**, fill in the form, click **Create link**, then **Copy**, and send the link to the person privately.

| Field | What it does |
|---|---|
| Name | Shown in the app, and in the audit log and feedback |
| Organisation | Testers with the same organisation name share a token balance, settings and chat approvals. Use one name per company being tested, e.g. "Acme Media". Creating a link also switches the assistant on for that organisation |
| Role | **Org admin**: chat, billing and settings. **Planner**: chat and billing. **AgencyOS staff**: everything, plus inviting others; only for your own team |
| Valid for | Days until the link stops working (default 30) |

Links are shown only once. If someone loses theirs, make a new one. It signs them in as a new user in the same organisation, so their earlier chats stay with the old link.

**What to tell testers:** "Open this link in Chrome, Safari or Edge, on a computer or phone. Ask the assistant about campaigns, budgets, pacing, audiences or ad copy. The campaign figures are sample data. Use 👍 / 👎 under each answer, and say what was wrong when you click 👎."

## 5. Read the feedback
- Thumbs-down answers and their comments are under staff quality review: `GET /chat/admin/quality/review`. See [docs/chat/](chat/) and the staff endpoints in the README.
- Each organisation starts with the 200,000-token free trial. Top it up from the staff endpoints (goodwill grant) if a tester runs out.

## 6. Withdraw access
- **One person:** links can't be withdrawn one at a time. Make links short-lived (Valid for: 7 days) for people you're unsure about.
- **Everyone:** in Render, open `agencyos-assistant-test` → **Environment**, change **CHAT_INVITE_SECRET** to a new random value (32+ characters), and save. Every existing link stops working; make new ones as in step 2.
- **Pause the site:** suspend the web service in Render (Settings → Suspend). Nothing is charged for model usage while it's suspended.

## 7. Updating the site
Deploys are manual, so a push doesn't change what testers see mid-test. To ship the latest code, open each service in Render (`agencyos-assistant-test` and `agencyos-assistant-jobs`) and click **Manual Deploy → Deploy latest commit**.

## What's different from production
| Here | Production |
|---|---|
| Invite links (`CHAT_AUTH_PROVIDER=invite`) | Sign-in through the AgencyOS product (`product`). The app refuses `invite` in production |
| Sample campaign data (`CHAT_PRODUCT_ADAPTER=mock`) | The product API (`http`) |
| `CHAT_ENV=staging` | `production`, with the full start-up checks |
| Usage is free (shadow billing) | Shadow during the pilot, then live billing |
| The API docs page `/docs` is visible | Off |
