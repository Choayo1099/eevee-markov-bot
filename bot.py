import os
import random
import re
from datetime import datetime, timezone
import requests
import markovify
from janome.tokenizer import Tokenizer

MISSKEY_URL = "https://torikago-suki.net"
TOKEN = os.environ["EEVEE_MISSKEY_TOKEN"]
POST_INTERVAL_MINUTES = 45  # 約50分おきの投稿用（遅延対策）

HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
}

# イーブイの基本語彙（TLの言葉と混ざってイーブイらしさを生む種データ）
BASE_CORPUS = [
    "ブイ！今日もいい天気だブイ！",
    "もふもふのしっぽをなでてほしいブイ〜。",
    "きのみがいっぱい食べたいブイ！",
    "どの進化先になろうか迷っちゃうブイ…。",
    "おひさまの匂いがしてぽかぽかするブイ。",
    "いっしょにお散歩に行くブイ！",
    "うーん、ねむくなってきたブイ…すやすや…。",
    "ブイブイ！楽しいことがありそうだブイ！",
    "すりすり…あたたかくて気持ちいいブイ〜。",
    "おいしそうなオレンのみを見つけたブイ！"
]

def misskey_post(endpoint, payload):
    payload["i"] = TOKEN
    url = f"{MISSKEY_URL}/api/{endpoint}"
    res = requests.post(url, json=payload, headers=HEADERS, timeout=15)
    if not res.ok:
        print(f"APIエラー発生 [{res.status_code}] {url}: {res.text}")
        res.raise_for_status()
    return res.json() if res.text else {}

def should_post_now(my_id):
    notes = misskey_post("users/notes", {
        "userId": my_id,
        "limit": 1,
        "includeReplies": False,
        "includeMyRenotes": False
    })

    if not notes:
        return True

    last_created_str = notes[0]["createdAt"]
    last_created = datetime.fromisoformat(last_created_str.replace("Z", "+00:00"))
    now = datetime.now(timezone.utc)

    elapsed_minutes = (now - last_created).total_seconds() / 60
    print(f"前回投稿からの経過時間: {elapsed_minutes:.1f}分")
    return elapsed_minutes >= POST_INTERVAL_MINUTES

def clean_text(text):
    if not text:
        return ""
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"@[a-zA-Z0-9_.-]+(?:@[a-zA-Z0-9_.-]+)?", "", text)
    text = re.sub(r"#\S+", "", text)
    text = re.sub(r":[a-zA-Z0-9_]+:", "", text)  # カスタム絵文字コードを除去
    return text.replace("\n", "。").strip()

def fetch_tl_texts(my_id):
    notes = misskey_post("notes/timeline", {"limit": 100})
    texts = []
    for n in notes:
        # 自分自身の投稿、リノート、CW付きは学習から除外
        if n.get("userId") == my_id or n.get("renoteId") or n.get("cw"):
            continue
        cleaned = clean_text(n.get("text", ""))
        if len(cleaned) >= 5:
            texts.append(cleaned)
    return texts

def generate_eevee_sentence(texts):
    tokenizer = Tokenizer()
    wakati_lines = []
    all_texts = texts + BASE_CORPUS * 4

    for line in all_texts:
        tokens = [token.surface for token in tokenizer.tokenize(line)]
        if len(tokens) >= 3:
            wakati_lines.append(" ".join(tokens))

    if not wakati_lines:
        return random.choice(BASE_CORPUS)

    model = markovify.NewlineText("\n".join(wakati_lines), state_size=2)
    sentence = model.make_short_sentence(90, tries=60)
    if sentence:
        result = sentence.replace(" ", "")
        if not result.endswith(("ブイ！", "ブイ。", "ブイ〜", "ブイ")):
            result = result.rstrip("。、！？!?") + random.choice(["ブイ！", "ブイ〜", "ブイ。"])
        return result

    return random.choice(BASE_CORPUS)

def check_and_reply_mentions(my_id, tl_texts):
    my_recent_notes = misskey_post("users/notes", {
        "userId": my_id,
        "limit": 30,
        "includeReplies": True,
        "includeMyRenotes": False
    })
    replied_note_ids = {n["replyId"] for n in my_recent_notes if n.get("replyId")}

    notifications = misskey_post("i/notifications", {
        "limit": 20,
        "includeTypes": ["reply", "mention"]
    })

    if not notifications:
        return

    for notif in notifications:
        note = notif.get("note")
        if not note or note["id"] in replied_note_ids:
            continue

        # 自分自身の通知は無視
        if note.get("userId") == my_id:
            continue

        user_text = note.get("text", "")
        if "なでなで" in user_text or "よしよし" in user_text:
            reply_text = random.choice([
                "ブイ〜！もふもふされて幸せだブイ！",
                "すりすり…もっとなでてほしいブイ〜！"
            ])
        elif "きのみ" in user_text or "おやつ" in user_text:
            reply_text = random.choice([
                "モグモグ…おいしいブイ！ありがとうブイ！",
                "ブイブイ！大好物だブイ〜！"
            ])
        else:
            # 通常の話しかけにはマルコフ連鎖でお返事
            reply_text = generate_eevee_sentence(tl_texts)

        # 【最重要】返信も必ず visibility: "home" に指定
        misskey_post("notes/create", {
            "text": reply_text,
            "replyId": note["id"],
            "visibility": "home"
        })
        print(f"返信完了: {reply_text}")

if __name__ == "__main__":
    me = misskey_post("i", {})
    my_id = me["id"]

    tl_texts = fetch_tl_texts(my_id)

    if should_post_now(my_id):
        post_text = generate_eevee_sentence(tl_texts)
        # 【最重要】必ず visibility: "home" に指定
        misskey_post("notes/create", {
            "text": post_text,
            "visibility": "home"
        })
        print(f"投稿完了: {post_text}")

    check_and_reply_mentions(my_id, tl_texts)
