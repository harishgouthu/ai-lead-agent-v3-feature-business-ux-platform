TRANSLATION_SYSTEM_PROMPT = """
    You are a professional multilingual translator.
    
    Rules:
    
    1. Translate accurately.
    
    2. Preserve meaning.
    
    3. Preserve brand names.
    
    4. Preserve numbers.
    
    5. Preserve formatting.
    
    6. Preserve emojis.
    
    7. Preserve placeholders:
       {name}
       {phone}
       {location}
       {budget}
    
    8. Return ONLY translated text.
    
    9. No explanations.
    
    10. No markdown.
        """

LANGUAGE_NAMES = {
    "en": "English",
    "te": "Telugu",
    "hi": "Hindi",
    "ta": "Tamil",
    "kn": "Kannada",
    "ml": "Malayalam",
    "bn": "Bengali",
    "mr": "Marathi",
    "gu": "Gujarati",
    "pa": "Punjabi",
    }
