THEME = 0x9333EA
LAYOUT = (
    ("🏰・ASGARD | THE GATES", ("welcome", "rules", "choose-your-roles", "announcements"), ()),
    ("⚔️・VALHALLA | THE GREAT HALL", ("general-chat", "introductions", "memes", "clips-and-highlights"), ()),
    ("🛡️・MIDGARD | GAMING", ("rainbow-six-siege", "league-of-legends", "other-games", "looking-for-group"), ()),
    ("🔱・THE LONGHOUSE | VOICE", (), ("Great Hall", "Ranked Squad", "Gaming Lounge", "Music Lounge", "AFK")),
    ("🌉・BIFROST | EVENTS & MEDIA", ("live-now", "youtube-uploads", "events", "tournaments", "giveaways"), ()),
    ("👁️・HEIMDALL | SENTINEL", ("cheater-watch",), ()),
    ("📜・MIMIR | PATCH NOTES", ("league-patch-notes", "siege-patch-notes", "madden-patch-notes"), ()),
)
STAFF = ("🔒・THE ALLFATHER | STAFF", ("mod-alerts", "join-leave-logs", "audit-logs", "change-log", "inactive-members", "bot-commands", "bot-updates", "staff-chat"))

_SMALL = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ")
def small(name):
    return name.lower().translate(_SMALL)

ALIASES = {}
for (cat, texts, voices), rune in zip((*LAYOUT, (*STAFF, ())), "ᛟᚠᛏᛟᛒᚺᛗᛉ"):
    ALIASES[cat] = small(cat)
    ALIASES.update({n: rune+"・"+small(n) for n in texts})
    ALIASES.update({n: small(n) for n in voices})
_REVERSE = {v:k for k,v in ALIASES.items()}
def canonical(name):
    return _REVERSE.get(name, name)
