# =========================================================
# MULTILINGUAL TRANSLITERATION NORMALIZER
# Covers major Indian language Romanized variations,
# typos, repeated letters, and informal chat patterns
# =========================================================

import re


def _normalize_transliteration(text: str) -> str:

    replacements = {

        # =====================================================
        # ENGLISH COMMON TYPOS / CHAT SHORTCUTS
        # =====================================================

        "pls": "please",
        "plszz": "please",
        "plzz": "please",
        "pleassee": "please",
        "plese": "please",
        "plz": "please",

        "cal me": "call me",
        "coll me": "call me",
        "cl me": "call me",
        "calll me": "call me",

        "cntact": "contact",
        "contct": "contact",

        "demoo": "demo",
        "meeeting": "meeting",

        # =====================================================
        # TELUGU ROMANIZATION
        # =====================================================

        "cheyyi": "cheyi",
        "cheyyandi": "cheyandi",
        "cheppu": "chepu",
        "cheppandi": "chepandi",

        "ardam": "artham",
        "ardham": "artham",

        "kaavali": "kavali",
        "kavaliii": "kavali",
        "kavli": "kavali",

        "matladandi": "matladali",
        "maatladali": "matladali",

        "ivvandi": "ivandi",

        "mallii": "malli",
        "mallle": "malli",

        "nak": "naku",
        "naak": "naaku",

        # =====================================================
        # HINDI ROMANIZATION
        # =====================================================

        "samaj me nahi aya": "samajh nahi aaya",
        "samjh nahi aya": "samajh nahi aaya",
        "samaj nahi aya": "samajh nahi aaya",
        "smjh nahi aya": "samajh nahi aaya",

        "dobra": "dobara",
        "smjhao": "samjhao",

        "muje": "mujhe",
        "mjh": "mujhe",

        "krna": "karna",
        "krdo": "kardo",

        "chaiye": "chahiye",
        "chayie": "chahiye",

        # =====================================================
        # TAMIL ROMANIZATION
        # =====================================================

        "koopdunga": "koopidunga",
        "koopdu": "koopidu",

        "puriyalaa": "puriyala",
        "puriyavilla": "puriyavillai",

        "sollunga": "sollunga",
        "solunga": "sollunga",

        "venuum": "venum",
        "venammm": "venum",

        # =====================================================
        # KANNADA ROMANIZATION
        # =====================================================

        "madiii": "madi",
        "madi plz": "madi",

        "bekuuu": "beku",
        "bekoo": "beku",

        "mathadbeku": "mathadbeku",
        "mathadbekuuu": "mathadbeku",

        "artha aglilla": "arthavagalilla",
        "artha agilla": "arthavagalilla",

        # =====================================================
        # MALAYALAM ROMANIZATION
        # =====================================================

        "manasilayila": "manasilayilla",
        "manasilaayilla": "manasilayilla",

        "parayuu": "parayu",
        "parayooo": "parayu",

        "venamm": "venam",
        "venammm": "venam",

        # =====================================================
        # BENGALI ROMANIZATION
        # =====================================================

        "bujhte pari নাই": "bujhte parini",
        "bujhte parina": "bujhte parini",

        "abar bolo": "abar bolun",
        "clear kore bolo": "clear kore bolun",

        # =====================================================
        # MARATHI ROMANIZATION
        # =====================================================

        "samajla naahi": "samajla nahi",
        "samjla nahi": "samajla nahi",

        "punha सांगा": "punha sanga",

        "pahijee": "pahije",
        "pahijettt": "pahijet",

        # =====================================================
        # GUJARATI ROMANIZATION
        # =====================================================

        "samjayu nthi": "samjayu nathi",
        "samjatu nathi": "samjayu nathi",

        "fari kahooo": "fari kaho",

        "joiee": "joie",

        # =====================================================
        # PUNJABI ROMANIZATION
        # =====================================================

        "samajh nahi ayaaa": "samajh nahi aya",
        "dubara daso": "dubara dasso",

        "chaida": "chahida",

        # =====================================================
        # GENERIC CHAT NORMALIZATION
        # =====================================================

        "plssss": "please",
        "hellooo": "hello",
        "hiiii": "hi",
        "okkk": "ok",
        "okk": "ok",

        "thnks": "thanks",
        "tnx": "thanks",
        "thanx": "thanks",
    }

    normalized = text.lower().strip()

    # =========================================================
    # REMOVE EXTRA SPACES
    # =========================================================

    normalized = re.sub(r"\s+", " ", normalized)

    # =========================================================
    # REMOVE REPEATED CHARACTERS
    # Example:
    # "pleassseeee" -> "pleassee"
    # =========================================================

    normalized = re.sub(r"(.)\1{2,}", r"\1\1", normalized)

    # =========================================================
    # APPLY REPLACEMENTS
    # =========================================================

    for src, target in replacements.items():
        normalized = normalized.replace(src, target)

    return normalized


# =========================================================
# NATIVE LANGUAGE VARIATION NORMALIZER
# Covers major Indian languages:
# Telugu, Hindi, Tamil, Kannada, Malayalam,
# Bengali, Marathi, Gujarati, Punjabi
# =========================================================



def _normalize_native_variations(text: str) -> str:

    replacements = {

        # =====================================================
        # TELUGU
        # =====================================================

        "అర్ధం": "అర్థం",
        "అర్దం": "అర్థం",

        "చెయ్యి": "చేయి",
        "చెయ్యండి": "చేయండి",
        "చెప్పండి": "చెపండి",

        "కావలీ": "కావాలి",
        "కవాలి": "కావాలి",

        "మళ్ళీ": "మళ్లీ",
        "మల్లి": "మళ్లీ",

        "క్లియర్": "స్పష్టంగా",

        # =====================================================
        # HINDI
        # =====================================================

        "समझ में नहीं आया": "समझ नहीं आया",
        "समझमे नहीं आया": "समझ नहीं आया",

        "फिरसे": "फिर से",
        "दोबारा": "फिर से",

        "क्लियर नहीं है": "स्पष्ट नहीं है",

        # =====================================================
        # TAMIL
        # =====================================================

        "புரியல": "புரியவில்லை",
        "புரியலை": "புரியவில்லை",

        "மறுபடி சொல்லுங்கள்": "மீண்டும் சொல்லுங்கள்",

        "கிளியர்": "தெளிவாக",

        # =====================================================
        # KANNADA
        # =====================================================

        "ಅರ್ಥ ಆಗಲಿಲ್ಲ": "ಅರ್ಥವಾಗಲಿಲ್ಲ",
        "ಅರ್ತ ಆಗಲಿಲ್ಲ": "ಅರ್ಥವಾಗಲಿಲ್ಲ",

        "ಮತ್ತೊಮ್ಮೆ ಹೇಳಿ": "ಮತ್ತೆ ಹೇಳಿ",

        "ಕ್ಲಿಯರ್": "ಸ್ಪಷ್ಟವಾಗಿ",

        # =====================================================
        # MALAYALAM
        # =====================================================

        "മനസിലായില്ല": "മനസ്സിലായില്ല",
        "മനസിലായില്ലേ": "മനസ്സിലായില്ല",

        "വീണ്ടും പറയണം": "വീണ്ടും പറയൂ",

        "ക്ലിയർ": "വ്യക്തമായി",

        # =====================================================
        # BENGALI
        # =====================================================

        "বুঝিনি": "বুঝতে পারিনি",
        "আবার বলেন": "আবার বলুন",

        "ক্লিয়ার না": "স্পষ্ট করে বলুন",

        # =====================================================
        # MARATHI
        # =====================================================

        "समजलं नाही": "समजले नाही",
        "पुन्हा बोला": "पुन्हा सांगा",

        "क्लियर नाही": "स्पष्ट सांगा",

        # =====================================================
        # GUJARATI
        # =====================================================

        "સમજાતું નથી": "સમજાયું નથી",
        "ફરી બોલો": "ફરી કહો",

        "ક્લિયર નથી": "સ્પષ્ટ કહો",

        # =====================================================
        # PUNJABI
        # =====================================================

        "ਸਮਝ ਨਹੀਂ ਆਉਂਦਾ": "ਸਮਝ ਨਹੀਂ ਆਇਆ",
        "ਫਿਰ ਦੱਸੋ": "ਦੁਬਾਰਾ ਦੱਸੋ",

        "ਕਲੀਅਰ ਨਹੀਂ": "ਸਪਸ਼ਟ ਦੱਸੋ",
    }

    normalized = text.strip()

    # =========================================================
    # REMOVE EXTRA SPACES
    # =========================================================

    normalized = re.sub(r"\s+", " ", normalized)

    # =========================================================
    # REMOVE EXCESS CHARACTER REPETITIONS
    # Example:
    # "మళ్ళ్ళ్ళీ" -> "మళ్ళీ"
    # =========================================================

    normalized = re.sub(r"(.)\1{2,}", r"\1\1", normalized)

    # =========================================================
    # APPLY REPLACEMENTS
    # =========================================================

    for src, target in replacements.items():
        normalized = normalized.replace(src, target)

    return normalized



# =========================================================
# COMMON TYPO NORMALIZER
# Covers:
# - English typing mistakes
# - Indian transliteration typos
# - Repeated characters
# - Chat shortcuts
# - Multilingual intent normalization
# =========================================================


def _normalize_common_typos(text: str) -> str:

    replacements = {

        # =====================================================
        # ENGLISH BUSINESS INTENTS
        # =====================================================

        "cll me": "call me",
        "cal me": "call me",
        "calll me": "call me",
        "coll me": "call me",
        "cl me": "call me",
        "caal me": "call me",

        "demoo": "demo",
        "dmeo": "demo",
        "deomo": "demo",

        "contcat": "contact",
        "cntact": "contact",
        "conatct": "contact",

        "meting": "meeting",
        "meetng": "meeting",
        "meating": "meeting",

        "consultatoin": "consultation",
        "consulation": "consultation",

        "advsor": "advisor",
        "adivisor": "advisor",

        "seles": "sales",
        "salse": "sales",

        # =====================================================
        # COMMON CHAT SHORTCUTS
        # =====================================================

        "pls": "please",
        "plszz": "please",
        "plzz": "please",
        "plz": "please",
        "pleassee": "please",

        "tnx": "thanks",
        "thnks": "thanks",
        "thanx": "thanks",

        "okkk": "ok",
        "okk": "ok",

        # =====================================================
        # ROMAN TELUGU
        # =====================================================

        "cheyyii": "cheyi",
        "cheyyi": "cheyi",

        "cheyyandi": "cheyandi",
        "cheyandiii": "cheyandi",

        "kaavli": "kavali",
        "kaavali": "kavali",
        "kavli": "kavali",

        "ardam": "artham",
        "ardham": "artham",

        "matladu": "matladu",
        "matladandi": "matladali",

        "mallii": "malli",

        "nak": "naku",
        "naak": "naaku",

        # =====================================================
        # ROMAN HINDI
        # =====================================================

        "samjh": "samajh",
        "smjh": "samajh",

        "samaj me nahi aya": "samajh nahi aaya",
        "samjh nahi aya": "samajh nahi aaya",

        "dobra": "dobara",

        "muje": "mujhe",
        "mje": "mujhe",

        "krna": "karna",
        "krdo": "kardo",

        "chaiye": "chahiye",

        # =====================================================
        # ROMAN TAMIL
        # =====================================================

        "puriyalaa": "puriyala",
        "puriyavilla": "puriyavillai",

        "koopdunga": "koopidunga",

        "solunga": "sollunga",

        "venuum": "venum",

        # =====================================================
        # ROMAN KANNADA
        # =====================================================

        "madiii": "madi",
        "madi plz": "madi",

        "bekuuu": "beku",
        "bekoo": "beku",

        "artha aglilla": "arthavagalilla",

        # =====================================================
        # ROMAN MALAYALAM
        # =====================================================

        "manasilayila": "manasilayilla",
        "manasilaayilla": "manasilayilla",

        "parayuu": "parayu",

        "venamm": "venam",

        # =====================================================
        # ROMAN BENGALI
        # =====================================================

        "bujhte parina": "bujhte parini",

        "abar bolo": "abar bolun",

        # =====================================================
        # ROMAN MARATHI
        # =====================================================

        "samjla nahi": "samajla nahi",

        "punha bola": "punha sanga",

        # =====================================================
        # ROMAN GUJARATI
        # =====================================================

        "samjayu nthi": "samjayu nathi",

        "fari bolo": "fari kaho",

        # =====================================================
        # ROMAN PUNJABI
        # =====================================================

        "dubara daso": "dubara dasso",

        "chaida": "chahida",
    }

    normalized = text.lower().strip()

    # =========================================================
    # REMOVE EXTRA SPACES
    # =========================================================

    normalized = re.sub(r"\s+", " ", normalized)

    # =========================================================
    # REDUCE EXCESSIVE CHARACTER REPETITIONS
    # Example:
    # "pleassssseeeee" -> "pleassee"
    # =========================================================

    normalized = re.sub(r"(.)\1{2,}", r"\1\1", normalized)

    # =========================================================
    # APPLY TYPO REPLACEMENTS
    # =========================================================

    for src, target in replacements.items():
        normalized = normalized.replace(src, target)

    return normalized





def _normalize_repeated_characters(text: str) -> str:

    # Reduce repeated characters:
    # helloooo -> helloo
    # pleassssse -> pleasse

    return re.sub(
        r"(.)\1{2,}",
        r"\1\1",
        text,
    )