"""One-emoji suggestions matched from words, Android-strip style."""

_EMOJI = {
    # greetings / social
    "hello": "👋", "hi": "👋", "hey": "👋", "bye": "👋", "goodbye": "👋",
    "thanks": "🙏", "thank": "🙏", "please": "🙏", "sorry": "🙏", "welcome": "🙏",
    "yes": "👍", "okay": "👍", "ok": "👍", "no": "👎", "nope": "👎",
    "love": "❤️", "heart": "❤️", "kiss": "😘", "hug": "🤗", "friend": "🤝",
    # feelings
    "happy": "😄", "smile": "😊", "funny": "😄", "laugh": "😂", "lol": "😂",
    "lmao": "😂", "sad": "😢", "cry": "😭", "angry": "😠", "mad": "😠",
    "hate": "😠", "tired": "😴", "sleep": "😴", "bored": "🥱", "confused": "🤔",
    "think": "🤔", "wow": "😮", "surprised": "😮", "cool": "😎", "scared": "😨",
    "afraid": "😨", "sick": "🤒", "hot": "🥵", "cold": "🥶", "crazy": "🤪",
    "beautiful": "😍", "cute": "🥰", "best": "🏆", "win": "🏆", "winner": "🏆",
    # food & drink
    "food": "🍕", "eat": "🍔", "hungry": "🍔", "pizza": "🍕", "burger": "🍔",
    "coffee": "☕", "tea": "🍵", "water": "💧", "drink": "🥤", "beer": "🍺",
    "wine": "🍷", "cake": "🍰", "sweet": "🍬", "apple": "🍎", "banana": "🍌",
    "chicken": "🍗", "bread": "🍞", "rice": "🍚", "egg": "🥚", "milk": "🥛",
    # tech
    "computer": "💻", "laptop": "💻", "phone": "📱", "mobile": "📱",
    "internet": "🌐", "wifi": "📶", "email": "📧", "message": "💬", "chat": "💬",
    "call": "📞", "video": "🎬", "camera": "📷", "photo": "📷", "music": "🎵",
    "song": "🎵", "game": "🎮", "play": "🎮", "code": "💻", "bug": "🐛",
    "error": "❌", "crash": "💥", "fire": "🔥", "power": "⚡", "battery": "🔋",
    "rocket": "🚀", "launch": "🚀", "security": "🔒", "secret": "🤫", "key": "🔑",
    # work & money
    "work": "💼", "job": "💼", "office": "🏢", "meeting": "📅", "money": "💰",
    "cash": "💵", "dollar": "💵", "buy": "🛒", "shop": "🛒", "cart": "🛒",
    "sale": "🏷️", "gift": "🎁", "present": "🎁", "boss": "👔", "deadline": "⏰",
    # time & nature
    "time": "⏰", "clock": "⏰", "morning": "🌅", "night": "🌙", "evening": "🌆",
    "today": "📅", "tomorrow": "📅", "yesterday": "📅", "weekend": "🎉",
    "sun": "☀️", "sunny": "☀️", "rain": "🌧️", "rainy": "🌧️", "snow": "❄️",
    "wind": "💨", "storm": "⛈️", "weather": "🌤️", "moon": "🌙", "star": "⭐",
    "tree": "🌳", "flower": "🌸", "sea": "🌊", "beach": "🏖️", "mountain": "⛰️",
    "forest": "🌲", "earth": "🌍", "world": "🌍", "nature": "🌿", "animal": "🐾",
    # animals
    "dog": "🐶", "cat": "🐱", "bird": "🐦", "fish": "🐟", "horse": "🐴",
    "lion": "🦁", "bear": "🐻", "snake": "🐍", "monkey": "🐒", "duck": "🦆",
    # places & transport
    "home": "🏠", "house": "🏠", "city": "🏙️", "car": "🚗", "drive": "🚗",
    "bus": "🚌", "train": "🚆", "plane": "✈️", "flight": "✈️", "trip": "🧳",
    "travel": "✈️", "vacation": "🏖️", "hotel": "🏨", "school": "🏫",
    "class": "🏫", "teacher": "🏫", "student": "🎓", "study": "📚", "book": "📖",
    "read": "📖", "write": "✍️", "learn": "🎓", "idea": "💡", "problem": "⚠️",
    "question": "❓", "answer": "💬", "important": "❗", "new": "🆕",
    "check": "✅", "done": "✅", "success": "✅", "fail": "❌", "warning": "⚠️",
    # health & body
    "health": "💪", "strong": "💪", "gym": "🏋️", "run": "🏃", "walk": "🚶",
    "sport": "⚽", "football": "⚽", "basketball": "🏀", "soccer": "⚽",
    "doctor": "🩺", "medicine": "💊", "sleep": "😴", "birthday": "🎂",
    "party": "🎉", "celebrate": "🎉", "wedding": "💒", "baby": "👶", "kid": "🧒",
    # misc
    "king": "👑", "queen": "👑", "crown": "👑", "magic": "✨", "dream": "💭",
    "peace": "🕊️", "war": "⚔️", "fight": "⚔️", "gun": "🔫", "death": "💀",
    "ghost": "👻", "alien": "👽", "robot": "🤖", "brain": "🧠", "smart": "🧠",
    "fast": "⚡", "slow": "🐢", "big": "🐘", "small": "🐜", "good": "👍",
    "bad": "👎", "plus": "➕", "minus": "➖", "star": "⭐", "level": "📈",
    "up": "⬆️", "down": "⬇️", "left": "⬅️", "right": "➡️",
}


def suggest_emoji(*words: str) -> str:
    """Pick one related emoji for the given words, or '' if none fits."""
    for w in words:
        w = (w or "").lower().strip()
        if not w:
            continue
        if w in _EMOJI:
            return _EMOJI[w]
        for key, emoji in _EMOJI.items():
            if len(key) >= 4 and key in w:
                return emoji
    return ""
