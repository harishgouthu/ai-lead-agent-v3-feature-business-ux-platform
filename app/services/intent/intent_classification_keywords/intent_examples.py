# -------------------------------------------------------------------
# INTENT EXAMPLES
# -------------------------------------------------------------------

INTENT_EXAMPLES: dict[str, list[str]] = {
    "pricing": [
        # English
        "What is the price?",
        "price details",
        "pricing information",
        "how much does it cost",
        "budget details",
        "fees structure",
        "pricing plans",
        "cost of apartment",
        "monthly charges",
        "subscription cost",
        "quotation required",
        "share pricing",
        "price for 2 bhk",
        "tell me the cost",
        "what are the charges",

        # Roman Telugu
        "cost enti",
        "rate enti",
        "naku pricing kavali",
        "price cheppandi",
        "pricing kavali",
        "entha cost untundi",
        "budget enti",
        "dhara vivaralu cheppu",
        "rate cheppandi",
        "emi charges untayi",

        # Roman Hindi
        "mujhe price chahiye",
        "kitna cost hai",
        "price batao",
        "fees kitni hai",
        "mujhe pricing details chahiye",

        # Tamil
        "price venum",
        "rate sollunga",
        "cost details venum",

        # Kannada
        "price beku",
        "rate heli",
        "cost details beku",

        # Native Indic scripts
        "ధర ఎంత",
        "రేటు చెప్పండి",
        "कीमत बताओ",
        "कितना खर्च है",
        "விலை எவ்வளவு",
        "செலவு விவரம் வேண்டும்",
        "ಬೆಲೆ ಎಷ್ಟು",
        "ದರ ಹೇಳಿ",
        "വില എത്ര",
        "ചെലവ് വിവരങ്ങൾ വേണം",
        "দাম কত",
        "মূল্য বলুন",
        "किंमत किती",
        "दर सांगा",
        "ભાવ કેટલો",
        "કિંમત જણાવો",
        "ਕੀਮਤ ਕਿੰਨੀ",
        "ਦਾਮ ਦੱਸੋ",
    ],

    "product_inquiry": [
        # English
        "I need apartment",
        "looking for flat",
        "show available flats",
        "need property details",
        "looking for villa",
        "show me apartments",
        "available houses",
        "need 2 bhk",
        "need 3 bhk",
        "property available?",
        "looking for office space",
        "commercial property details",
        "show available properties",

        # Roman Telugu
        "2 bhk kavali",
        "naku flat kavali",
        "house kavali",
        "property details kavali",
        "villa available aa",
        "apartment details",
        "illu kavali",
        "site available aa",
        "commercial space kavali",
        "rent house kavali",

        # Roman Hindi
        "mujhe flat chahiye",
        "ghar chahiye",
        "property details batao",
        "villa chahiye",
        "office space chahiye",

        # Tamil
        "flat venum",
        "veedu venum",
        "apartment details venum",

        # Kannada
        "flat beku",
        "mane beku",
        "property details kodi",
    ],

    "services": [
        # English
        "what services do you offer",
        "what can you do",
        "company services",
        "tell me about your services",
        "what solutions provide",
        "available services",
        "business services",
        "service information",
        "what products do you provide",
        "tell me about company",
        "what are your offerings",
        "how can you help",

        # Roman Telugu
        "emi services unnayi",
        "available services enti",
        "meeru emi chestaru",
        "company gurinchi cheppu",
        "services details cheppandi",
        "solutions enti",

        # Roman Hindi
        "aap kya services dete ho",
        "company kya karti hai",
        "services batao",
        "kya solutions provide karte ho",

        # Tamil
        "ungal services enna",
        "enna solutions provide panreenga",

        # Kannada
        "nimma services yenu",
        "yen solutions ide",

        # Native Indic scripts
        "మీ సేవలు ఏమిటి",
        "మీరు ఏమి చేస్తారు",
        "आप कौन सी सेवाएं देते हैं",
        "कंपनी क्या करती है",
        "உங்கள் சேவைகள் என்ன",
        "நீங்கள் என்ன செய்கிறீர்கள்",
        "ನಿಮ್ಮ ಸೇವೆಗಳು ಯಾವುವು",
        "ನೀವು ಏನು ಮಾಡುತ್ತೀರಿ",
        "നിങ്ങളുടെ സേവനങ്ങൾ എന്തൊക്കെ",
        "আপনারা কী পরিষেবা দেন",
        "तुमच्या सेवा काय आहेत",
        "તમારી સેવાઓ શું છે",
        "ਤੁਹਾਡੀਆਂ ਸੇਵਾਵਾਂ ਕੀ ਹਨ",
    ],

    "contact": [
        # English
        "contact details",
        "phone number",
        "office address",
        "how can I reach you",
        "share contact information",
        "customer support number",
        "email address",
        "location details",
        "office location",
        "contact support",
        "branch address",
        "support contact",

        # Roman Telugu
        "call cheyyandi",
        "contact kavali",
        "sales number ivvandi",
        "address cheppandi",
        "office ekkada undi",
        "phone number pampandi",

        # Roman Hindi
        "mujhe contact chahiye",
        "phone number do",
        "address batao",
        "office kaha hai",
        "contact details bhejo",

        # Tamil
        "contact number venum",
        "office address venum",

        # Kannada
        "contact details kodi",
        "office address heli",

        # Native Indic scripts
        "సంప్రదింపు వివరాలు",
        "ఫోన్ నంబర్ ఇవ్వండి",
        "संपर्क विवरण भेजें",
        "फोन नंबर दो",
        "தொடர்பு எண் வேண்டும்",
        "அலுவலக முகவரி வேண்டும்",
        "ಸಂಪರ್ಕ ವಿವರಗಳು ಕೊಡಿ",
        "ಫೋನ್ ನಂಬರ್ ಕೊಡಿ",
        "ബന്ധപ്പെടാനുള്ള നമ്പർ വേണം",
        "যোগাযোগের নম্বর দিন",
        "संपर्क क्रमांक द्या",
        "સંપર્ક નંબર આપો",
        "ਸੰਪਰਕ ਨੰਬਰ ਦਿਓ",
    ],

    "lead_capture": [

        # =========================================================
        # ENGLISH
        # =========================================================

        "call me",
        "please call me",
        "can you call me",
        "someone call me",
        "need a call",
        "give me a call",
        "arrange a call",
        "call back",
        "callback",
        "request callback",
        "need callback",
        "want callback",
        "arrange callback",
        "please contact me",
        "contact me",
        "reach me",
        "connect with me",
        "schedule a call",
        "schedule meeting",
        "book meeting",
        "book appointment",
        "book consultation",
        "need consultation",
        "need expert advice",
        "talk to sales",
        "connect me to sales",
        "sales call",
        "sales support",
        "talk to advisor",
        "connect me with advisor",
        "want demo",
        "need demo",
        "book demo",
        "schedule demo",
        "interested in buying",
        "interested to buy",
        "i want to buy",
        "i am interested",
        "i need details call me",

        # =========================================================
        # ROMAN TELUGU
        # =========================================================

        "call cheyyandi",
        "call cheyandi",
        "call cheyyi",
        "call cheyi",
        "naaku call cheyyandi",
        "naku call cheyyandi",
        "naaku call cheyyi",
        "naku call cheyyi",
        "okasari call cheyyandi",
        "callback kavali",
        "call back kavali",
        "demo kavali",
        "demo arrange cheyyandi",
        "meeting arrange cheyyandi",
        "consultation kavali",
        "sales tho matladali",
        "advisor tho matladali",
        "nannu contact cheyyandi",
        "details kosam call cheyyandi",
        "matladali",
        "phone cheyyandi",
        "phone cheyyi",
        "contact kavali",
        "naaku details cheppandi",
        "naaku callback ivvandi",
        "okasari contact cheyyandi",

        # =========================================================
        # ROMAN HINDI
        # =========================================================

        "mujhe call karo",
        "mujhe phone karo",
        "please call karo",
        "callback karo",
        "call back karo",
        "mujhe contact karo",
        "demo chahiye",
        "consultation chahiye",
        "meeting schedule karo",
        "sales se baat karni hai",
        "advisor se baat karni hai",
        "mujhe details chahiye",
        "mujhe call chahiye",
        "contact karo",
        "baat karni hai",
        "call karna",
        "ek baar call karo",
        "mujhe connect karo",

        # =========================================================
        # TAMIL
        # =========================================================

        "call pannunga",
        "ennai koopidunga",
        "demo venum",
        "callback venum",
        "contact pannunga",
        "meeting arrange pannunga",
        "sales kitta pesanum",
        "advisor kitta pesanum",
        "consultation venum",
        "details venum",

        # =========================================================
        # KANNADA
        # =========================================================

        "call madi",
        "nanage call madi",
        "callback beku",
        "demo beku",
        "meeting arrange madi",
        "sales jothe mathadbeku",
        "advisor jothe mathadbeku",
        "consultation beku",
        "details beku",
        "contact madi",

        # =========================================================
        # MALAYALAM
        # =========================================================

        "enne vilikkuka",
        "call cheyyu",
        "callback venam",
        "demo venam",
        "consultation venam",
        "meeting arrange cheyyu",
        "sales team ayi samsarikkanam",
        "details venam",
        "contact cheyyu",

        # =========================================================
        # BENGALI
        # =========================================================

        "amake call korun",
        "call back chai",
        "demo chai",
        "meeting chai",
        "sales er sathe kotha bolte chai",
        "details chai",
        "contact korun",

        # =========================================================
        # MARATHI
        # =========================================================

        "mala call kara",
        "callback pahije",
        "demo pahije",
        "meeting tharva",
        "sales shi bolayche aahe",
        "details pahijet",
        "contact kara",

        # =========================================================
        # GUJARATI
        # =========================================================

        "mane call karo",
        "callback joie",
        "demo joie",
        "meeting gothavo",
        "sales sathe vaat karvi che",
        "details joie",
        "contact karo",

        # =========================================================
        # PUNJABI
        # =========================================================

        "mainu call karo",
        "callback chahida",
        "demo chahida",
        "meeting rakho",
        "sales nal gal karni hai",
        "details chahide",
        "contact karo",

        # =========================================================
        # TELUGU
        # =========================================================

        "నాకు కాల్ చేయండి",
        "నాకు కాల్ చెయ్యండి",
        "కాల్ చేయండి",
        "కాల్ చెయ్యండి",
        "కాల్ చేయి",
        "కాల్ చెయ్యి",
        "ఒకసారి కాల్ చేయండి",
        "డెమో కావాలి",
        "కాల్ బ్యాక్ కావాలి",
        "సంప్రదించండి",
        "మీటింగ్ ఏర్పాటు చేయండి",
        "సేల్స్ తో మాట్లాడాలి",
        "అడ్వైజర్ తో మాట్లాడాలి",
        "నాకు వివరాలు కావాలి",

        # =========================================================
        # HINDI
        # =========================================================

        "मुझे कॉल करें",
        "मुझे कॉल करो",
        "कॉल बैक",
        "डेमो चाहिए",
        "संपर्क करें",
        "मीटिंग शेड्यूल करें",
        "सेल्स से बात करनी है",
        "एडवाइजर से बात करनी है",
        "मुझे जानकारी चाहिए",

        # =========================================================
        # TAMIL
        # =========================================================

        "என்னை அழைக்கவும்",
        "கால் செய்யுங்கள்",
        "டெமோ வேண்டும்",
        "தொடர்பு கொள்ளவும்",
        "மீட்டிங் ஏற்பாடு செய்யவும்",
        "சேல்ஸுடன் பேச வேண்டும்",
        "விவரங்கள் வேண்டும்",

        # =========================================================
        # KANNADA
        # =========================================================

        "ನನಗೆ ಕರೆ ಮಾಡಿ",
        "ಕಾಲ್ ಮಾಡಿ",
        "ಡೆಮೊ ಬೇಕು",
        "ಸಂಪರ್ಕಿಸಿ",
        "ಮೀಟಿಂಗ್ ವ್ಯವಸ್ಥೆ ಮಾಡಿ",
        "ಸೇಲ್ಸ್ ಜೊತೆ ಮಾತಾಡಬೇಕು",
        "ವಿವರಗಳು ಬೇಕು",

        # =========================================================
        # MALAYALAM
        # =========================================================

        "എന്നെ വിളിക്കുക",
        "കോൾ ചെയ്യൂ",
        "ഡെമോ വേണം",
        "ബന്ധപ്പെടുക",
        "മീറ്റിംഗ് ക്രമീകരിക്കുക",
        "സെയിൽസ് ടീമുമായി സംസാരിക്കണം",
        "വിശദാംശങ്ങൾ വേണം",

        # =========================================================
        # BENGALI
        # =========================================================

        "আমাকে কল করুন",
        "কল ব্যাক",
        "ডেমো চাই",
        "যোগাযোগ করুন",
        "মিটিং করুন",
        "সেলসের সাথে কথা বলতে চাই",
        "বিস্তারিত চাই",

        # =========================================================
        # MARATHI
        # =========================================================

        "मला कॉल करा",
        "कॉल बॅक",
        "डेमो पाहिजे",
        "संपर्क करा",
        "मीटिंग ठरवा",
        "सेल्सशी बोलायचे आहे",
        "माहिती पाहिजे",

        # =========================================================
        # GUJARATI
        # =========================================================

        "મને કૉલ કરો",
        "કૉલ બેક",
        "ડેમો જોઈએ",
        "સંપર્ક કરો",
        "મીટિંગ ગોઠવો",
        "સેલ્સ સાથે વાત કરવી છે",
        "વિગતો જોઈએ",

        # =========================================================
        # PUNJABI
        # =========================================================

        "ਮੈਨੂੰ ਕਾਲ ਕਰੋ",
        "ਕਾਲ ਬੈਕ",
        "ਡੈਮੋ ਚਾਹੀਦਾ",
        "ਸੰਪਰਕ ਕਰੋ",
        "ਮੀਟਿੰਗ ਰੱਖੋ",
        "ਸੇਲਜ਼ ਨਾਲ ਗੱਲ ਕਰਨੀ ਹੈ",
        "ਵੇਰਵੇ ਚਾਹੀਦੇ",
    ],

    "affirmative": [
        "yes",
        "ok",
        "sure",
        "అవును",
        "avunu",
        "हाँ",
        "haan",
        "ஆம்",
        "aam",
        "ಹೌದು",
        "haudu",
        "അതെ",
        "athe",
        "হ্যাঁ",
        "haan",
        "होय",
        "hoy",
        "હા",
        "ha",
        "ਹਾਂ",
        "haan",
    ],

    "negative": [
        "no",
        "not now",
        "లేదు",
        "ledu",
        "नहीं",
        "nahi",
        "இல்லை",
        "illai",
        "ಇಲ್ಲ",
        "illa",
        "ഇല്ല",
        "illa",
        "না",
        "na",
        "नाही",
        "nahi",
        "ના",
        "na",
        "ਨਹੀਂ",
        "nahi",
    ],

    "restart": [
        "restart",
        "start over",
        "మళ్లీ మొదలు",
        "malli modalu",
        "दोबारा शुरू",
        "dobara",
        "மீண்டும் தொடங்கு",
        "meendum thodangu",
        "ಮತ್ತೆ ಆರಂಭಿಸಿ",
        "matte shuru",
        "വീണ്ടും തുടങ്ങുക",
        "veendum thudangu",
        "আবার শুরু",
        "abar shuru",
        "पुन्हा सुरू",
        "punha suru",
        "ફરી શરૂ",
        "fari sharu",
        "ਮੁੜ ਸ਼ੁਰੂ",
        "mur shuru",
    ],

    "general": [
        "hello",
        "hi",
        "good morning",
        "good evening",
        "thanks",
        "thank you",
        "ok",
        "fine",
        "bye",
        "who are you",
        "help me",
        "can you help",
        "namaste",
        "hello there",
        "hey",

        # Roman Telugu
        "hi anna",
        "ela unnaru",
        "thanks andi",
        "sare",
        "help kavali",

        # Roman Hindi
        "kaise ho",
        "theek hai",

        # Tamil
        "vanakkam",

        # Kannada
        "namaskara",
    ],
    "clarification": [

        # =========================================================
        # ENGLISH
        # =========================================================

        "i did not understand",
        "didn't understand",
        "can you explain",
        "explain again",
        "please explain clearly",
        "not clear",
        "confused",
        "what do you mean",

        # =========================================================
        # ROMAN TELUGU
        # =========================================================

        "naku ardam kaaledhu",
        "naaku ardam kaaledhu",
        "artham kaaledhu",
        "clear ga cheppu",
        "malli cheppu",
        "emi ardam kaaledhu",

        # =========================================================
        # ROMAN HINDI
        # =========================================================

        "samajh nahi aaya",
        "dobara samjhao",
        "clear nahi hai",

        # =========================================================
        # TELUGU
        # =========================================================

        "అర్థం కాలేదు",
        "మళ్ళీ చెప్పండి",
        "క్లియర్ గా చెప్పండి",

        # =========================================================
        # HINDI
        # =========================================================

        "समझ नहीं आया",
        "फिर से समझाइए",

        # =========================================================
        # TAMIL
        # =========================================================

        "புரியவில்லை",

        # =========================================================
        # KANNADA
        # =========================================================

        "ಅರ್ಥವಾಗಲಿಲ್ಲ",

        # =========================================================
        # MALAYALAM
        # =========================================================

        "മനസ്സിലായില്ല",
    ]
}
