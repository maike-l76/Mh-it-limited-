# Mh-it-limited- — SMM Telegram বট

SMMGen API দিয়ে চলা একটি Telegram রিসেলার বট। গ্রাহক সার্ভিস বেছে অর্ডার দেয়, বট সেটা প্যানেলে পাঠায়, আর আপনার মার্কআপসহ দাম নেয়।

## ফিচার

- `/services`: সার্ভিস ID, দাম (মার্কআপসহ), min/max
- `/order <service_id> <quantity> <link>`: অর্ডার দেওয়া, ব্যালেন্স থেকে দাম কাটা
- `/status <order_no>`: অর্ডারের অবস্থা
- `/balance`: গ্রাহকের ব্যালেন্স
- অ্যাডমিন: `/credit <tg_id> <amount>` (ব্যালেন্স যোগ), `/panelbalance` (প্যানেল ব্যালেন্স)

## ইনস্টল

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # এরপর .env-এ মানগুলো বসান
```

`.env`-এ লাগবে:

- `BOT_TOKEN`: @BotFather থেকে নেওয়া টোকেন
- `SMM_API_KEY`: SMMGen ড্যাশবোর্ডের API সেকশন থেকে
- `ADMIN_IDS`: আপনার Telegram user ID (একাধিক হলে কমা দিয়ে)
- `MARKUP_PERCENT`: আপনার মার্কআপ, যেমন 30

## সার্ভিস যোগ করা

`services.json`-এ সার্ভিস ID ও নাম লিখুন। ID প্যানেলের সার্ভিস তালিকা থেকে নিতে হবে:

```json
[
  {"id": 1234, "name": "Instagram followers"},
  {"id": 5678, "name": "Telegram members"}
]
```

শুধু এখানে থাকা সার্ভিসগুলোই গ্রাহককে দেখানো হবে ও অর্ডার নেওয়া হবে।

## চালানো

```bash
python bot.py
```

বটটি সার্ভারে সবসময় চালু থাকতে হবে (VPS, Render, Railway বা নিজের কম্পিউটার)। GitHub শুধু কোড রাখে, বট সেখানে চলে না।

## নিরাপত্তা

- `.env` ও `*.db` ফাইল গিটহাবে যায় না (`.gitignore`-এ আছে)।
- API key বা BotFather টোকেন কখনো কোডে বা চ্যাটে দেবেন না।
- অর্ডার নিশ্চিত না হলে (নেটওয়ার্ক সমস্যা) বট নিজে থেকে ফেরত দেয় না বা আবার অর্ডার দেয় না। এডমিন প্যানেল দেখে সিদ্ধান্ত নেবেন।

## দ্রষ্টব্য

- SMMGen-এর Terms and Conditions পড়ে নিন, রিসেলিং বা API ব্যবহারের নিয়ম মেনে চলুন।
- প্রথমে ছোট পরিমাণে টেস্ট অর্ডার দিন।
