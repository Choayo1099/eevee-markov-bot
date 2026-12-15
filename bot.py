import os
import random
import re
from datetime import datetime, timezone
import requests
import markovify
from janome.tokenizer import Tokenizer

MISSKEY_URL = "https://pokeski.fd-sns.com"
TOKEN = os.environ["EEVEE_MISSKEY_TOKEN"]
POST_INTERVAL_MINUTES = 45
REPLY_TIME_LIMIT_MINUTES = 25  # 25分以上前の古い通知には絶対に返信しない

HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
}

REACTION_EMOJIS = [
    "❤️", "🧡", "💛", "✨", "🌟", "🐾", "🍎", "🍓", "🎵", "🎶", "💤", "🌸", "🍀", "👍"
]

NG_WORDS = [
    "http", "www", "@", "#", "$", "%", "&", "*", "+", "-", "/", "=",
    "<", ">", "|", "\\", "^", "~", "_", "`", ";", ":", '"', "'",
    "(", ")", "[", "]", "{", "}", "（", "）", "「", "」", "『", "』",
    "【", "】", "〈", "〉", "《", "》", "〔", "〕", "［", "］", "｛", "｝",
    "・", "※", "＊", "＋", "－", "／", "＝", "＜", "＞", "｜", "￥",
    "＾", "～", "＿", "；", "：", "”", "’", "●", "○", "■", "□", "▲", "△",
    "▼", "▽", "◆", "◇", "★", "☆", "♪", "♫", "♬", "→", "←", "↑", "↓"
]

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
        print(f"APIエラー [{res.status_code}] {url}: {res.text}")
        res.raise_for_status()
    return res.json() if res.text else {}

def get_all_user_ids(endpoint, my_id, key_name):
    user_ids = set()
    until_id = None
    while True:
        payload = {"userId": my_id, "limit": 100}
        if until_id:
            payload["untilId"] = until_id
        items = misskey_post(endpoint, payload)
        if not items:
            break
        for item in items:
            if isinstance(item.get(key_name), dict):
                uid = item[key_name].get("id")
            elif item.get(f"{key_name}Id"):
                uid = item.get(f"{key_name}Id")
            else:
                uid = item.get("id")

            if uid and uid != my_id:
                user_ids.add(uid)

        until_id = items[-1]["id"]
        if len(items) < 100:
            break
    return user_ids

def sync_follow_status(my_id):
    followers = get_all_user_ids("users/followers", my_id, "follower")
    following = get_all_user_ids("users/following", my_id, "followee")
    print(f"現在のフォロワー数: {len(followers)}人 / フォロー中: {len(following)}人")

    to_follow = followers - following
    for uid in to_follow:
        try:
            misskey_post("following/create", {"userId": uid})
            print(f"フォロバ完了: {uid}")
        except Exception as e:
            print(f"フォロバ失敗 ({uid}): {e}")

    if len(followers) > 0 or len(following) > 0:
        to_unfollow = following - followers
        for uid in to_unfollow:
            try:
                misskey_post("following/delete", {"userId": uid})
                print(f"フォロー解除完了: {uid}")
            except Exception as e:
                print(f"フォロー解除失敗 ({uid}): {e}")

def react_to_recent_notes(my_id, raw_notes):
    for n in raw_notes[:15]:
        if n.get("userId") == my_id or n.get("renoteId") or n.get("cw") or n.get("myReaction"):
            continue

        emoji = random.choice(REACTION_EMOJIS)
        try:
            misskey_post("notes/reactions/create", {
                "noteId": n["id"],
                "reaction": emoji
            })
            print(f"リアクション完了 ({n['id']}): {emoji}")
        except Exception as e:
            print(f"リアクション失敗 ({n['id']}): {e}")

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
    text = re.sub(r":[a-zA-Z0-9_]+:", "", text)

    for ng in NG_WORDS:
        text = text.replace(ng, "")

    text = re.sub(r"[、。]{2,}", "。", text)
    return text.replace("\n", "。").strip()

def extract_tl_texts(my_id, raw_notes):
    texts = []
    for n in raw_notes:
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
    # 直近100件の自分の投稿から返信済みの相手ノートIDをすべて取得
    my_recent_notes = misskey_post("users/notes", {
        "userId": my_id,
        "limit": 100,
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

    now = datetime.now(timezone.utc)

    for notif in notifications:
        note = notif.get("note")
        if not note:
            continue

        note_id = note["id"]
        # 1. すでに返信済みならスキップ
        if note_id in replied_note_ids:
            continue

        # 2. 自分自身の投稿は無視
        if note.get("userId") == my_id:
            continue

        # 3. 25分以上前の古い通知には返信しない（連投・過去遡り防止）
        created_str = note.get("createdAt")
        if created_str:
            created_at = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            age_minutes = (now - created_at).total_seconds() / 60
            if age_minutes > REPLY_TIME_LIMIT_MINUTES:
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
            reply_text = generate_eevee_sentence(tl_texts)

        misskey_post("notes/create", {
            "text": reply_text,
            "replyId": note_id,
            "visibility": "public"
        })
        # 同じ実行内で重複しないよう即座に既読リストへ登録
        replied_note_ids.add(note_id)
        print(f"返信完了 ({note_id}): {reply_text}")

if __name__ == "__main__":
    me = misskey_post("i", {})
    my_id = me["id"]

    # 1. 自動フォロバ＆リムーブ返し
    sync_follow_status(my_id)

    # 2. ローカルTLの取得
    raw_notes = misskey_post("notes/local-timeline", {"limit": 100})

    # 3. 最新投稿へのランダム絵文字リアクション
    react_to_recent_notes(my_id, raw_notes)

    # 4. ローカルTL学習と定期パブリック投稿
    tl_texts = extract_tl_texts(my_id, raw_notes)
    if should_post_now(my_id):
        post_text = generate_eevee_sentence(tl_texts)
        misskey_post("notes/create", {
            "text": post_text,
            "visibility": "public"
        })
        print(f"投稿完了: {post_text}")

    # 5. リプライ・メンション応答
    check_and_reply_mentions(my_id, tl_texts)
