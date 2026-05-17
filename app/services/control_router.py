from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(slots=True)
class ControlDecision:
    action: str
    language: str | None = None


_LANGUAGE_SWITCH_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(telugu\s+lo\s+cheppu|telugu\s+lo|telugu\s+please)\b", re.IGNORECASE), "te"),
    (re.compile(r"\b(hindi\s+me\s+bolo|hindi\s+me|hindi\s+please)\b", re.IGNORECASE), "hi"),
    (re.compile(r"\b(english\s+lo\s+cheppu|english\s+me\s+bolo|english\s+please|in\s+english)\b", re.IGNORECASE), "en"),
    (re.compile(r"(తెలుగులో|हिंदी में|தமிழில்|ಕನ್ನಡದಲ್ಲಿ|മലയാളത്തിൽ|বাংলায়|मराठीत|ગુજરાતીમાં|ਪੰਜਾਬੀ ਵਿੱਚ)", re.IGNORECASE), "te"),
]

_AFFIRMATIVE = {"yes","y","ok","okay","sure","continue","haan","ha","ji","avunu","అవును","sare","aama","ஆம்","howdu","ಹೌದು","athe","അതെ","হ্যাঁ","हो","હા","ਹਾਂ"}
_NEGATIVE = {"no","n","nah","cancel","nahi","na","vaddu","వద్దు","illa","இல்லை","beda","ಬೇಡ","alla","അല്ല","না","नको","ના","ਨਹੀਂ"}
_RESTART = {"restart","start over","reset","begin again","మళ్లీ ప్రారంభించండి","फिर से शुरू","மீண்டும் தொடங்கு","ಮತ್ತೆ ಪ್ರಾರಂಭ","വീണ്ടും തുടങ്ങുക","আবার শুরু","पुन्हा सुरू","ફરીથી શરૂ","ਮੁੜ ਸ਼ੁਰੂ"}
_CONTINUE = {"continue","go on","కొనసాగించు","जारी रखो","தொடரவும்","ಮುಂದುವರಿಸಿ","തുടരുക","চালিয়ে যান","सुरू ठेवा","ચાલુ રાખો","ਜਾਰੀ ਰੱਖੋ"}
_CALL_ME = {"call me","contact me","callback","call back","naaku call cheyyandi","నాకు కాల్ చేయండి","mujhe call karo","मुझे कॉल करें","ennai koopidungal","என்னை அழைக்கவும்","nanage kare madi","ನನಗೆ ಕರೆ ಮಾಡಿ"}
_PRICING = {"pricing","price","cost","rate","ధర","कीमत","वிலை","ಬೆಲೆ","വില","দাম","किंमत","ભાવ","ਕੀਮਤ"}


def route_control_message(message: str) -> ControlDecision:
    text = str(message or "").strip().lower()
    if not text:
        return ControlDecision(action="none")

    native_switch = {"తెలుగులో":"te","हिंदी में":"hi","தமிழில்":"ta","ಕನ್ನಡದಲ್ಲಿ":"kn","മലയാളത്തിൽ":"ml","বাংলায়":"bn","मराठीत":"mr","ગુજરાતીમાં":"gu","ਪੰਜਾਬੀ ਵਿੱਚ":"pa"}
    for token, lang in native_switch.items():
        if token in text:
            return ControlDecision(action="language_switch", language=lang)
    for pattern, language in _LANGUAGE_SWITCH_PATTERNS:
        if pattern.search(text):
            return ControlDecision(action="language_switch", language=language)

    if text in _RESTART:
        return ControlDecision(action="restart")
    if text in _CONTINUE:
        return ControlDecision(action="continue")
    if text in _AFFIRMATIVE:
        return ControlDecision(action="affirmative")
    if text in _NEGATIVE:
        return ControlDecision(action="negative")
    if text in _CALL_ME:
        return ControlDecision(action="lead_capture")
    if text in _PRICING:
        return ControlDecision(action="pricing")

    return ControlDecision(action="none")
