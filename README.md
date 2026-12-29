# Vardagsagenterna

Household agents run by Claude Code. Built so far: the Inbox Assistant and the Meal Planner.

## Inbox Assistant

Open this folder in a new Claude Code session (so the command and agent load), with the Gmail and Google Calendar connectors on, and type:

| Command | What it does |
|---|---|
| `/inbox preview` | Reads the newest 25 threads and shows what it would do. Changes nothing. |
| `/inbox` | Labels new mail, updates to-dos and reminders, writes `digests/<date>.md` |
| `/inbox backlog` | One-time cleanup: subscription report and archive proposal |
| `/inbox apply` | Archives what you approve |

It uses its own `Action/…` and `Type/…` labels and leaves your other labels alone.

### Emil's dashboard

The assistant is called Emil. His dashboard shows emails per label, a color-coded to-do list, drafts to review, paid subscriptions, and every newsletter sender with the unsubscribe link from their mail (listed, never opened). To open it, double-click `emil-dashboard.command`, or run:

```bash
python3 agents/inbox/dashboard.py --serve
```

and go to http://localhost:8765. There you can mark a to-do complete and a newsletter unsubscribed, and undo either. Your ticks are saved in `state/` and only this computer can reach the page. Gmail's labels follow on Emil's next run; calendar reminders stay, since he may not delete events.

After each run Emil also writes `digests/dashboard.html`, a read-only copy that opens without the program running.

It is a local file holding private mail data; `state/` and `digests/` are kept out of git. A hook (`agents/inbox/record.py`) records what Emil does. To rebuild that record from past sessions, run it with `--backfill <this project's folder under ~/.claude/projects>`.

### What it cannot do

`tools/guard_hook.py` and `.claude/settings.json` block sending, deleting, marking as spam and archiving without your approval. The rules are in `tools/mail_policy.py`; how mail is judged is in `agents/inbox/RULES.md`.

If you reconnect Gmail or Calendar, the connector gets a new id. Update it in `tools/mail_policy.py`, `.claude/settings.json` and `.claude/agents/inbox-assistant.md`.

## Meal Planner

Plans the week's dinners and matlådor for the family (pescatarian plus chicken, no red meat) from the groceries you type in as being at home, plans the few meals to cook (about four a week, as many as the number of meals you ask for needs: each gives dinner for two and 2 to 6 matlådor for the lunches) with three recipes to pick from for each, every recipe with a photo, the amount of each grocery and the steps, builds the shopping list from the recipes you pick, prices it, and picks the cheapest stores for the week. The brief it follows is `agents/meals/README.md`.

1. Open the dashboard: double-click `meals-dashboard.command`, or run `python3 agents/meals/dashboard.py --serve` and go to http://localhost:8766.
2. On **1 · Request a plan**, type in what you have at home in the one list (one grocery per line with an amount, like `Spenat 1 påse`; no need to say if it is in the fridge, the freezer or the cupboard), set the week's budget, how many meals the week needs (42 by default: breakfast, lunch and dinner for two for seven days), the stores you shop at (a dropdown where you tick several; **Update the list** reads the city's stores again), matlådor and your preferences (say there if you eat out or have guests), then press **Request plan**. It starts making the plan straight away and shows how far it is, with a **Stop** button; it takes about five to ten minutes and uses your Claude usage (about twelve recipes; the page shows what the last plan used). Your current plan stays on the page until the new one is written, and comes back if you press **Stop**. **Save draft** keeps the form without asking for anything.
3. When it is done the plan is on the **Plan with recipes** tab. (If you prefer, open this folder in a Claude Code session and type `/meals`: it does the same steps by hand.)

| Command | What it does |
|---|---|
| `/meals` | The same job as **Request plan**, run from Claude Code: reads the request, writes the plan with the meals to cook and their recipes, and the priced shopping list, checks it, fetches the recipe photos and the store prices, and opens the dashboard |
| `/meals reprice` | Looks up this week's offers for groceries that only have a rough or no price |
| `/meals reprice all` | Reads every price on the list again from the stores you picked, replacing the old ones |

The dashboard shows the plan with its recipes (**2 · Plan with recipes**) and the shopping list (**3 · Shopping list**). The plan has tiles for the budget, the total for your dinners, where to shop, how many meals to cook and how many dinners you changed, and a line saying how those meals, their matlådor and the breakfasts add up to the number of meals you asked for. There are no weekdays: each meal to cook shows its three recipes (**Choose this** picks one, and the shopping list follows), with the chosen recipe open (**Hide recipe** folds it). Each recipe has a photo, how many it serves, every grocery with its exact amount (marked Buy, At home or Pantry) and numbered cooking steps. Under a recipe, **Save to my recipes (liked)** adds it to the favourites in `agents/meals/README.md`, and **Save to try later** keeps it apart for another week (it is not one of your recipes until you like it, and the planner does not see it unless you tick it on the request). The shopping list is built from the recipes you picked (the amounts are added up per grocery and rounded up to whole packs, and each row says which meals need it). On the list you can add and remove groceries, tick off what you have bought, and change a price by hand. A grocery you add needs no amount or price from you: it gets a price at once, from the price log, a store's website or else a rough typical price (labelled `ESTIMATED`). Every row has a price in SEK and the store to buy it at, and the **Total** at the bottom adds it all up per store against the budget. Groceries you typed in without an amount, or too little of, are listed under **Check at home first**, with **Have it** and **Buy it** buttons, and their cost is kept as a separate subtotal. The stores are chosen by code from the prices it knows: up to the number of stores you allow, and an extra stop only when it saves at least the amount you set. **Save plan and list as a file** writes `digests/meals-<week>.md`.

Prices come from `state/meals/price_log.txt` (one line per price: `2026-12-20 | Willys | Kycklingfilé | 69 kr/kg (kampanj)`), deals you paste as text, Matpriskollen (this week's offers on the pages of the stores you picked; its search is closed to automated readers by its robots.txt, and Matspar is not used) and, for groceries those leave without a price, the Hemköp and Willys websites. Each is labelled `VERIFIED` (an offer, a pasted deal, a receipt, or a website price at a chain you compare), `HISTORICAL` (the log) or `ESTIMATED` (rough, or a website price at a chain you do not compare). The program reads those two sites' own product listings, one category at a time, 10 seconds apart and only when their robots.txt allows it (Willys: 06:00-09:45 Swedish winter time), and keeps what it read for a day. ICA's website refuses automated readers and Coop's holds no prices without a browser, so ICA and Coop prices come only from Matpriskollen offers, your log or what you paste. The only guess is the price of a grocery nothing has a price for: a typical price from a built-in list, always `ESTIMATED`. Matpriskollen's own front page shows stores in Falkenberg, so the planner never uses it: it opens the page of each store you picked. Nothing about you goes into a web address. Matpriskollen shows no ICA or Hemköp offers at the moment; where it cannot be reached or has no offer, paste the prices into the request.

Everything it makes is a proposal: it cannot order or buy anything. What you type stays on this computer, and Claude only reads it when you press **Request plan** or run `/meals`. The recipe photos are fetched by code (`agents/meals/recipes.py`, run by `/meals`) from the recipe's own page and credited to it; ICA's pages refuse automated readers, so those dishes get another page's photo or a link. The request, plan, list, price log and photos live in `state/meals/`, which is kept out of git.

### In the cloud

The family uses a private app on claude.ai (`agents/meals/phone.html`), in Swedish, on phones and computers:

- **Inställningar** (top right): adults, children of 1 and over, children under 1, diet, allergies, dislikes, stores, how many of each dinner's three suggestions come from liked recipes, and how many percent over the budget a menu may cost.
- **Recept:** paste a recipe link (read through the viewer's Firecrawl connector, else paste the text) or heart a suggestion. Each saved recipe has a category (everyday, weekend and party, side, breakfast and snack, dessert and baking), suggested when saved and yours to change. Menus draw on the everyday ones, and on party food when the wishes ask for it.
- **Planera:** what is at home (items with quantities, grouped like the shopping list, kept between weeks, with suggestions as you type; the unit is set from the grocery and can be corrected in the list), wishes, budget, dinners and lunchboxes. A menu over the budget plus the allowed share gets the cheaper dishes picked, then one more try for cheaper dinners, and otherwise shows how far over it is. **Skapa veckomeny** asks Claude from the page, on the viewer's own limits.
- **Veckomeny** and **Inköpslista:** pick dinners, or press the refresh icon by one for three new suggestions; each with its estimated cost, then a shared shopping list sorted by grocery type, with item, quantity, price and what the price rests on on each row (your own price, this week's offer, a shelf price from willys.se or hemkop.se, or an estimate), quantities you can change, and your own items. Tap a price to say what it cost: the app uses that from then on, until you press **Glöm**. Each dinner says how many meals it gives. One button at the bottom locks in the week and saves it; the same button unlocks it and takes it out again. A new menu repeats nothing the last one offered and nothing locked in during the past three weeks.
- **Historik:** the saved weeks, with their recipes; heart the ones to keep.
- **Photos:** found through the viewer's Firecrawl connector (about 3 credits a dish, not from ica.se or social networks) and labelled as a similar dish, with a link to where they are from. A saved recipe keeps its first photo.

A scheduled Claude session fetches the stores' offers every Monday and, if a Willys or Hemköp store is picked, that chain's shelf prices (the ordinary prices on its website, not one branch's shelf). The app matches groceries to products by name and shows which product it used, and the model matches offers to groceries, so check the text under a price. ICA and Coop give no shelf prices, only their offers. The diet and allergy check is a word list: it can miss things, so read the ingredients. To share it, use **Share** on the page and let the others edit; anyone who can edit sees all of it.

The older cloud route still works: type `/meals` in a Claude Code session and give back the bundle (`agents/meals/cloud.py`) each week. It is private: do not commit it. The environment must allow `matpriskollen.se`, `www.hemkop.se`, `www.willys.se` and the recipe sites in `agents/meals/README.md`.

### What it cannot do

The `meal-planner` agent has no shell and no mail. `tools/meals_policy.py`, run by `tools/guard_hook.py`, lets it write only `state/meals/plan.json`, its `plan-recipes-<n>.json` files, `reprice.json` and `observed_prices.txt`, read only the meal planner's own files (not the recipes you saved to try), refuses any search or web address that contains a postcode left in an old request, and lets it fetch only Matpriskollen (not its closed paths, nor the pages that show its default area, Falkenberg) and the recipe sites from `agents/meals/README.md`. `python3 agents/meals/plan.py --check` rejects a plan with red meat or high-mercury fish for the children (in dinners, ingredients and steps), untagged or Matspar prices, a dinner without a recipe, an ingredient without an amount, or missing baby and toddler versions before it is shown. The photo fetcher only opens public https addresses, checks that a file really is a JPEG, PNG or WebP, and caps size and time.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```
