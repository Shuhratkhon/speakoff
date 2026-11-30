"""Bad-language check on transcripts (2026-11-25).

Rules (server/ranked.py, server/worker.py): the first time a player ever uses bad language they only get a warning.
After that, a ranked answer with bad language counts as a loss and is never played to the opponent, who may report
the player; 3 reports = a 1-week Ranked ban. Normal recordings only show a warning.
Whole words only, so "class", "assess", "Scunthorpe" or "cocktail" are fine.
"""

import re

WORDS = {
    # swearing
    "fuck", "fucks", "fucked", "fucker", "fuckers", "fucking", "fuckin", "motherfucker", "motherfuckers", "motherfucking",
    "shit", "shits", "shitty", "bullshit", "horseshit", "bitch", "bitches", "bitching", "bastard", "bastards",
    "asshole", "assholes", "arsehole", "dickhead", "dickheads", "prick", "pricks", "wanker", "wankers", "twat",
    "cunt", "cunts", "bollocks", "goddamn", "damnit", "piss", "pissed", "jackass", "dumbass", "douchebag",
    # sexual / 18+
    "porn", "porno", "pornography", "dick", "dicks", "cock", "cocks", "pussy", "pussies", "tits", "titties", "boobs",
    "blowjob", "handjob", "dildo", "orgasm", "horny", "slut", "sluts", "whore", "whores", "nude", "nudes", "sexting",
    "cum", "jizz", "masturbate", "masturbating", "rape", "raped", "rapist",
    # slurs
    "nigger", "niggers", "nigga", "niggas", "faggot", "faggots", "fag", "fags", "retard", "retarded", "spastic",
    "tranny", "chink", "chinks", "kike", "spic", "wetback",
}
_word = re.compile(r"[a-z]+(?:'[a-z]+)?")


# Spanish, German, Korean (2026-11-26): swearing, sexual words and slurs a speaking answer never needs
WORDS |= {
    "mierda", "joder", "jodido", "jodida", "coño", "puta", "putas", "puto", "putos", "cabrón", "cabrona", "gilipollas",
    "pendejo", "pendeja", "chingar", "chingada", "verga", "polla", "follar", "culero", "maricón", "marica", "zorra",
    "hijoputa", "porno", "pajero",
    "scheiße", "scheisse", "scheiß", "arschloch", "fick", "ficken", "gefickt", "fotze", "hure", "huren", "wichser",
    "schlampe", "missgeburt", "spast", "schwuchtel", "neger", "kanake", "hurensohn", "verpiss",
    "씨발", "시발", "씨팔", "개새끼", "병신", "좆", "존나", "지랄", "미친놈", "미친년", "닥쳐",
}
# Japanese has no spaces between words: these are looked for inside the text
JA_WORDS = ("くそったれ", "ちくしょう", "ぶっ殺", "死ね", "きちがい", "キチガイ", "まんこ", "ちんこ", "セックス", "クソ野郎")
_any_word = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")


def find(text):
    """The bad words in a transcript (lowercase, in order, repeats kept). Every language: words of any script, and
    the Japanese words inside the text."""
    low = (text or "").lower()
    found = [w for w in _any_word.findall(low) if w in WORDS]
    found += [w for w in JA_WORDS if w in (text or "")]
    return found
