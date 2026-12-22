# backend/app/agent/orchestrator.py
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.brand_config import get_brand_config
from app.agent.date_utils import VALID_SLOTS, format_window_for_prompt, resolve_reattempt_date
from app.agent.llm import LLMRouter
from app.db.models import Conversation, Message, Shipment, TimelineEvent
from app.safety.guardrails import is_abusive, is_opt_out, sanitize_agent_reply
from app.safety.pii_masker import PIIMasker, mask_log_string
from app.tms.client import TMSClient
from app.tms.idempotency import IdempotentTMSWriter

# ---------------- Language Detection ----------------

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
_HINGLISH_WORDS = re.compile(
    r"\b(?:nahi|nahin|haan|han|kal|parso|aaj|subah|shaam|sham|dopahar|galat|ghar|paas|"
    r"theek|thik|karo|karna|kya|mujhe|sahi|chahiye|bhai|yaar|bhej|bhejo|kaun|jeeta|"
    r"kijiye|dijiye|mera|meri|paisa|paise|cash|nahi|order|kiya|tha|hai|hain|mein|pe|ko)\b",
    re.IGNORECASE,
)

_SIMPLE_YES_RE = re.compile(
    r"^\s*(?:yes|y|yeah|yep|yup|correct|yes\s*,?\s*correct|confirmed?|ok(?:ay)?|sure|proceed|go\s+ahead|"
    r"haan|han|haan\s*,?\s*sahi\s*hai|sahi\s*hai|theek\s*hai|thik\s*hai|ji|ji\s*haan|"
    r"हाँ|हां|हाँ\s*,?\s*सही\s*है|सही\s*है|ठीक\s*है|जी\s*हाँ|"
    r"ஆம்|ஆமா|ஆம்\s*,?\s*சரி|சரி|சரிதான்|சரிங்க)\s*[!.।?]*\s*$",
    re.IGNORECASE,
)

_SIMPLE_NO_RE = re.compile(
    r"^\s*(?:no|nope|wrong|incorrect|nahi|nahin|galat|गलत|नहीं|இல்லை|தவறு)\s*[!.।?]*\s*$",
    re.IGNORECASE,
)
_UNRESOLVED_PII_RE = re.compile(
    r"\[(?:UNIT|PHONE|EMAIL|NAME|ADDR|CUSTOMER_NAME|EXISTING_ADDRESS)(?:_\d+)?\]"
)

def detect_language(text: str, fallback: str = "en") -> str:
    if not text or not text.strip():
        return fallback
    if _TAMIL_RE.search(text):
        return "ta"
    if _DEVANAGARI_RE.search(text):
        return "hi"
    hits = _HINGLISH_WORDS.findall(text)
    if len(hits) >= 2 or (len(hits) == 1 and len(text.split()) <= 5):
        return "hinglish"
    if fallback in {"en", "hinglish", "hi", "ta"} and len(text.strip()) <= 4:
        return fallback
    return "en"


# ---------------- Localized Templates ----------------

_OPENERS: dict[str, dict[str, str]] = {
    "CUSTOMER_NOT_REACHABLE": {
        "en": "Hi {name}, we attempted to deliver your {brand} order ({item}, ₹{cod} COD, AWB {awb}) today but couldn't reach you. Would you like to reschedule for a convenient date & slot (morning/afternoon/evening) within the next 3 days, or update instructions? Reply STOP to opt out.",
        "hinglish": "Hi {name}, aaj aapka {brand} order ({item}, ₹{cod} COD, AWB {awb}) deliver karne ki koshish ki par aapse sampark nahi ho paya. Kya aap agle 3 dino mein koi naya din aur slot (morning/afternoon/evening) choose karna chahenge? Opt-out ke liye STOP likhein.",
        "hi": "नमस्ते {name}, आज आपका {brand} ऑर्डर ({item}, ₹{cod} COD, AWB {awb}) डिलीवर करने की कोशिश की गई लेकिन आपसे संपर्क नहीं हो सका। क्या आप अगले 3 दिनों में कोई नई तारीख और समय (सुबह/दोपहर/शाम) चुनना चाहेंगे? संदेश रोकने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, இன்று உங்கள் {brand} ஆர்டரை ({item}, ₹{cod} COD, AWB {awb}) டெலிவரி செய்ய முயன்றோம், ஆனால் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. அடுத்த 3 நாட்களில் வசதியான நாள் மற்றும் நேரத்தை (காலை/மதியம்/மாலை) தேர்வு செய்யலாமா? நிறுத்த STOP என அனுப்பவும்.",
    },
    "ADDRESS_ISSUE": {
        "en": "Hi {name}, our courier couldn't locate the address for your {brand} order ({item}, AWB {awb}). Please share your complete house/flat number, nearby landmark, and 6-digit pincode so we can deliver it smoothly. Reply STOP to opt out.",
        "hinglish": "Hi {name}, aapke {brand} order ({item}, AWB {awb}) ka address courier ko nahi mil paya. Kripya apna pura house/flat number, landmark aur 6-digit pincode share karein taaki hum jaldi deliver kar sakein. Opt-out ke liye STOP likhein.",
        "hi": "नमस्ते {name}, हमारे कूरियर को आपके {brand} ऑर्डर ({item}, AWB {awb}) का पता नहीं मिल सका। कृपया अपना पूरा मकान/फ्लैट नंबर, नज़दीकी लैंडमार्क और 6 अंकों का पिनकोड साझा करें। संदेश रोकने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டருக்கான ({item}, AWB {awb}) முகவரியை கூரியரால் கண்டறிய முடியவில்லை. தயவுசெய்து உங்கள் முழு வீடு/பிளாட் எண், அருகிலுள்ள அடையாளம் (landmark) மற்றும் 6 இலக்க பின்கோடைப் பகிரவும். நிறுத்த STOP என அனுப்பவும்.",
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": "Hi {name}, we noted you requested delivery of your {brand} order ({item}, AWB {awb}) on another day. Please share your preferred date (within 3 days, excluding Sunday) and slot (morning/afternoon/evening). Reply STOP to opt out.",
        "hinglish": "Hi {name}, aapne apne {brand} order ({item}, AWB {awb}) ki delivery kisi aur din ke liye request ki thi. Kripya agle 3 dino mein (Sunday chhodkar) apni pasand ki tareekh aur slot (morning/afternoon/evening) batayein. Opt-out ke liye STOP likhein.",
        "hi": "नमस्ते {name}, आपने अपने {brand} ऑर्डर ({item}, AWB {awb}) की डिलीवरी किसी और दिन के लिए कही थी। कृपया अगले 3 दिनों में (रविवार छोड़कर) अपनी पसंदीदा तारीख और समय (सुबह/दोपहर/शाम) बताएं। संदेश रोकने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டரை ({item}, AWB {awb}) வேறு நாளில் டெலிவரி செய்யக் கேட்டிருந்தீர்கள். அடுத்த 3 நாட்களில் (ஞாயிறு தவிர்த்து) உங்கள் விருப்ப நாள் மற்றும் நேரத்தை (காலை/மதியம்/மாலை) கூறவும். நிறுத்த STOP என அனுப்பவும்.",
    },
    "CUSTOMER_REFUSED": {
        "en": "Hi {name}, our delivery partner reported that your {brand} order ({item}, ₹{cod} COD, AWB {awb}) was not accepted at the door. Would you like us to re-attempt delivery, or confirm cancellation/return (RTO)? Reply STOP to opt out.",
        "hinglish": "Hi {name}, delivery partner ne bataya ki aapka {brand} order ({item}, ₹{cod} COD, AWB {awb}) accept nahi ho paya. Kya aap dubara delivery karwana chahenge ya order cancel/return (RTO) confirm karein? Opt-out ke liye STOP likhein.",
        "hi": "नमस्ते {name}, हमारे डिलीवरी पार्टनर ने बताया कि आपका {brand} ऑर्डर ({item}, ₹{cod} COD, AWB {awb}) स्वीकार नहीं किया गया। क्या आप दोबारा डिलीवरी चाहते हैं या ऑर्डर रद्द/रिटर्न (RTO) कन्फर्म करें? संदेश रोकने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}, ₹{cod} COD, AWB {awb}) பெறப்படவில்லை என கூரியர் தெரிவித்தார். மீண்டும் டெலிவரி செய்ய வேண்டுமா அல்லது ஆர்டரை ரத்து/திரும்ப அனுப்ப (RTO) உறுதிப்படுத்தவா? நிறுத்த STOP என அனுப்பவும்.",
    },
    "COD_NOT_READY": {
        "en": "Hi {name}, delivery of your {brand} order ({item}, ₹{cod} COD, AWB {awb}) failed as cash wasn't ready. Would you like to switch to online prepaid payment (we'll send a payment link) or reschedule COD delivery? Reply STOP to opt out.",
        "hinglish": "Hi {name}, aapke {brand} order ({item}, ₹{cod} COD, AWB {awb}) ki delivery cash ready na hone ki wajah se nahi ho payi. Kya aap online prepaid payment par switch karna chahenge (hum link bhej denge) ya COD reschedule karein? Opt-out ke liye STOP likhein.",
        "hi": "नमस्ते {name}, नकद तैयार न होने के कारण आपका {brand} ऑर्डर ({item}, ₹{cod} COD, AWB {awb}) डिलीवर नहीं हो सका। क्या आप ऑनलाइन प्रीपेड भुगतान में बदलना चाहेंगे (हम पेमेंट लिंक भेजेंगे) या दोबारा COD डिलीवरी शेड्यूल करें? संदेश रोकने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, பணம் தயாராக இல்லாததால் உங்கள் {brand} ஆர்டர் ({item}, ₹{cod} COD, AWB {awb}) டெலிவரி ஆகவில்லை. ஆன்லைன் ப்ரீபெய்டு கட்டணத்திற்கு மாற விரும்புகிறீர்களா (பேமெண்ட் லிங்க் அனுப்புவோம்) அல்லது மீண்டும் COD டெலிவரி செய்யலாமா? நிறுத்த STOP என அனுப்பவும்.",
    },
}

_OPT_OUT_MSG = {
    "en": "You have been opted out of delivery chat messages for this shipment. We will not message you again.",
    "hinglish": "Aapko is shipment ke chat messages se opt-out kar diya gaya hai. Hum aapko dobara message nahi karenge.",
    "hi": "आपको इस शिपमेंट के चैट संदेशों से ऑप्ट-आउट कर दिया गया है। हम आपको दोबारा संदेश नहीं भेजेंगे।",
    "ta": "இந்த பார்சலுக்கான செய்திகளில் இருந்து நீங்கள் விலக்கப்பட்டுள்ளீர்கள். இனி உங்களுக்கு செய்திகள் அனுப்பப்படமாட்டாது.",
}

_ABUSE_CLOSE_MSG = {
    "en": "I understand you're frustrated and I'm sorry for the inconvenience. I'm closing this chat politely—please reach out to {support} if you need any further help with your order.",
    "hinglish": "Aapki pareshani ke liye maafi chahte hain. Main yeh chat yahin close kar raha hoon—agar order mein koi madad chahiye toh kripya {support} se sampark karein.",
    "hi": "असुविधा के लिए खेद है। मैं यह चैट यहीं समाप्त कर रहा हूँ—यदि आपको अपने ऑर्डर के बारे में सहायता चाहिए तो कृपया {support} से संपर्क करें।",
    "ta": "உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு வருந்துகிறோம். இந்த உரையாடலை மரியாதையுடன் முடிக்கிறேன்—மேலும் உதவிக்கு {support}-ஐ தொடர்பு கொள்ளவும்.",
}

_REMINDER_MSG = {
    "en": "Gentle reminder regarding your {brand} order ({awb}): please let us know if you'd like to reschedule delivery, update your address, switch to prepaid, or cancel. If we don't hear back, our team will follow up. Reply STOP to opt out.",
    "hinglish": "Aapke {brand} order ({awb}) ke liye ek chhota reminder: kripya batayein ki aap delivery reschedule, address update, prepaid switch ya cancel karna chahte hain. Reply na aane par hamari team aapse sampark karegi. Opt-out ke liye STOP likhein.",
    "hi": "आपके {brand} ऑर्डर ({awb}) के लिए एक रिमाइंडर: कृपया बताएं कि आप डिलीवरी रीशेड्यूल, पता अपडेट, प्रीपेड या रद्द करना चाहते हैं। जवाब न मिलने पर हमारी टीम आपसे संपर्क करेगी। रोकने के लिए STOP लिखें।",
    "ta": "உங்கள் {brand} ஆர்டர் ({awb}) குறித்த நினைவூட்டல்: டெலிவரியை மாற்றியமைக்க, முகவரியைப் புதுப்பிக்க, ப்ரீபெய்டுக்கு மாற்ற அல்லது ரத்து செய்ய விரும்புகிறீர்களா எனத் தெரிவிக்கவும். பதில் இல்லாவிட்டால் எங்கள் குழு தொடர்பு கொள்ளும். நிறுத்த STOP என அனுப்பவும்.",
}

_SUCCESS_MSG = {
    "reattempt": {
        "en": "Done! Your delivery re-attempt for AWB {awb} is scheduled for {date} ({slot}). Thank you!",
        "hinglish": "Done! Aapke order {awb} ki re-attempt delivery {date} ({slot}) ke liye schedule ho gayi hai. Dhanyavaad!",
        "hi": "हो गया! आपके ऑर्डर {awb} की दोबारा डिलीवरी {date} ({slot}) के लिए शेड्यूल कर दी गई है। धन्यवाद!",
        "ta": "முடிந்தது! உங்கள் ஆர்டர் {awb} மீண்டும் டெலிவரி செய்ய {date} ({slot}) அன்று திட்டமிடப்பட்டுள்ளது. நன்றி!",
    },
    "address_update": {
        "en": "Done! Your delivery address for AWB {awb} has been updated to: {line1}, near {landmark}, {city} - {pincode}. We'll attempt delivery soon!",
        "hinglish": "Done! Aapke order {awb} ka address update ho gaya hai: {line1}, near {landmark}, {city} - {pincode}. Hum jaldi delivery attempt karenge!",
        "hi": "हो गया! आपके ऑर्डर {awb} का पता अपडेट कर दिया गया है: {line1}, लैंडमार्क: {landmark}, {city} - {pincode}। हम जल्द ही डिलीवरी करेंगे!",
        "ta": "முடிந்தது! உங்கள் ஆர்டர் {awb}-க்கான முகவரி புதுப்பிக்கப்பட்டது: {line1}, அருகில் {landmark}, {city} - {pincode}. விரைவில் டெலிவரி செய்வோம்!",
    },
    "prepaid": {
        "en": "Done! Your order {awb} has been switched to prepaid. You will receive the online payment link shortly from our system. Thank you!",
        "hinglish": "Done! Aapka order {awb} prepaid par switch ho gaya hai. Aapko jaldi hi online payment link mil jayega. Dhanyavaad!",
        "hi": "हो गया! आपका ऑर्डर {awb} प्रीपेड में बदल दिया गया है। आपको शीघ्र ही ऑनलाइन भुगतान लिंक प्राप्त होगा। धन्यवाद!",
        "ta": "முடிந்தது! உங்கள் ஆர்டர் {awb} ப்ரீபெய்டுக்கு மாற்றப்பட்டது. ஆன்லைன் கட்டண இணைப்பு விரைவில் உங்களுக்கு வரும். நன்றி!",
    },
    "rto": {
        "en": "Understood. We have confirmed the return (RTO) for order {awb}. Thank you for letting us know.",
        "hinglish": "Samajh gaya. Aapke order {awb} ka return (RTO) confirm kar diya gaya hai. Batane ke liye dhanyavaad.",
        "hi": "समझ गया। आपके ऑर्डर {awb} के लिए रिटर्न (RTO) कन्फर्म कर दिया गया है। जानकारी देने के लिए धन्यवाद।",
        "ta": "புரிந்தது. உங்கள் ஆர்டர் {awb}-க்கான திரும்பப் பெறுதல் (RTO) உறுதிப்படுத்தப்பட்டது. தெரிவித்ததற்கு நன்றி.",
    },
}

_CONFIRM_PROMPTS = {
    "reattempt": {
        "en": "Just to confirm: should I schedule delivery of your {brand} order for {date} ({slot})? Please reply Yes to confirm.",
        "hinglish": "Confirm karne ke liye: kya main aapke {brand} order ki delivery {date} ({slot}) ke liye schedule kar doon? Kripya Haan/Yes likhein.",
        "hi": "पुष्टि के लिए: क्या मैं आपके {brand} ऑर्डर की डिलीवरी {date} ({slot}) के लिए शेड्यूल कर दूँ? कृपया 'हाँ' लिखकर कन्फर्म करें।",
        "ta": "உறுதிப்படுத்த: உங்கள் {brand} ஆர்டரை {date} ({slot}) அன்று டெலிவரி செய்ய திட்டமிடவா? தயவுசெய்து 'ஆம்' என பதிலளிக்கவும்.",
    },
    "address_update": {
        "en": "Just to confirm your updated address: {line1}, near {landmark}, {city} - {pincode} (serviceable). Shall I save this and schedule delivery?",
        "hinglish": "Kripya apna naya address confirm karein: {line1}, near {landmark}, {city} - {pincode} (serviceable). Kya main ise update kar doon?",
        "hi": "कृपया अपना नया पता कन्फर्म करें: {line1}, लैंडमार्क: {landmark}, {city} - {pincode} (सर्विस उपलब्ध है)। क्या मैं इसे अपडेट कर दूँ?",
        "ta": "உங்கள் புதிய முகவரியை உறுதிப்படுத்தவும்: {line1}, அருகில் {landmark}, {city} - {pincode} (சேவை உள்ளது). இதை சேமிக்கவா?",
    },
    "prepaid": {
        "en": "Just to confirm: shall I switch your {brand} order (₹{cod}) to online prepaid so we can send you the payment link?",
        "hinglish": "Confirm karne ke liye: kya main aapke {brand} order (₹{cod}) ko online prepaid par switch kar doon taaki payment link bheja ja sake?",
        "hi": "पुष्टि के लिए: क्या मैं आपके {brand} ऑर्डर (₹{cod}) को ऑनलाइन प्रीपेड में बदल दूँ ताकि पेमेंट लिंक भेजा जा सके?",
        "ta": "உறுதிப்படுத்த: உங்கள் {brand} ஆர்டரை (₹{cod}) ஆன்லைன் ப்ரீபெய்டுக்கு மாற்றவா? கட்டண இணைப்பை அனுப்புவோம்.",
    },
    "rto": {
        "en": "Just to confirm: would you like me to cancel and return (RTO) your {brand} order? Please reply Yes to confirm.",
        "hinglish": "Confirm karne ke liye: kya main aapka {brand} order cancel/return (RTO) mark kar doon? Kripya Haan/Yes likhein.",
        "hi": "पुष्टि के लिए: क्या मैं आपका {brand} ऑर्डर रद्द/रिटर्न (RTO) मार्क कर दूँ? कृपया 'हाँ' लिखकर कन्फर्म करें।",
        "ta": "உறுதிப்படுத்த: உங்கள் {brand} ஆர்டரை ரத்து செய்து திரும்ப அனுப்ப (RTO) உறுதிப்படுத்தவா? 'ஆம்' என பதிலளிக்கவும்.",
    },
}

_UNSERVICEABLE_PIN_MSG = {
    "en": "Sorry, pincode {pin} is currently not serviceable by Dellivery. Could you please share an alternate serviceable 6-digit pincode and address, or let us know if you prefer to cancel (RTO)?",
    "hinglish": "Maaf kijiye, pincode {pin} par abhi hamari delivery service available nahi hai. Kya aap koi aur serviceable 6-digit pincode aur address de sakte hain, ya order cancel (RTO) karna chahenge?",
    "hi": "क्षमा करें, पिनकोड {pin} पर हमारी डिलीवरी सेवा उपलब्ध नहीं है। क्या आप कोई अन्य वैध 6 अंकों का पिनकोड और पता दे सकते हैं, या ऑर्डर रद्द (RTO) करना चाहेंगे?",
    "ta": "மன்னிக்கவும், பின்கோடு {pin} தற்போது எங்கள் சேவைப் பகுதியில் இல்லை. வேறு சரியான 6 இலக்க பின்கோடு மற்றும் முகவரியைத் தர முடியுமா, அல்லது ஆர்டரை ரத்து (RTO) செய்யலாமா?",
}

_SUNDAY_OR_WINDOW_MSG = {
    "sunday": {
        "en": "Sorry, our couriers do not deliver on Sundays. Please pick another date from: {dates} along with your preferred slot (morning/afternoon/evening).",
        "hinglish": "Maaf kijiye, Sunday ko delivery nahi hoti hai. Kripya in dates mein se koi ek chunein: {dates} aur slot batayein (morning/afternoon/evening).",
        "hi": "क्षमा करें, रविवार को डिलीवरी नहीं होती है। कृपया इन तारीखों में से चुनें: {dates} और समय (सुबह/दोपहर/शाम) बताएं।",
        "ta": "மன்னிக்கவும், ஞாயிற்றுக்கிழமைகளில் டெலிவரி இல்லை. தயவுசெய்து இந்த நாட்களில் ஒன்றைத் தேர்வு செய்யவும்: {dates} மற்றும் நேரம் (காலை/மதியம்/மாலை).",
    },
    "out_of_window": {
        "en": "We can only schedule re-attempts between today and 3 days ahead (excluding Sunday): {dates}. Which date and slot (morning/afternoon/evening) works for you?",
        "hinglish": "Hum sirf aaj se agle 3 dino ke beech (Sunday chhodkar) reschedule kar sakte hain: {dates}. Aapke liye kaunsi date aur slot (morning/afternoon/evening) sahi rahega?",
        "hi": "हम केवल आज से अगले 3 दिनों के भीतर (रविवार छोड़कर) डिलीवरी शेड्यूल कर सकते हैं: {dates}। आपके लिए कौन सी तारीख और समय (सुबह/दोपहर/शाम) ठीक रहेगा?",
        "ta": "இன்றிலிருந்து 3 நாட்களுக்குள் (ஞாயிறு தவிர்த்து) மட்டுமே டெலிவரி திட்டமிட முடியும்: {dates}. உங்களுக்கு எந்த நாளும் நேரமும் (காலை/மதியம்/மாலை) வசதியாக இருக்கும்?",
    },
}


# ---------------- System Prompt ----------------

def _build_system_prompt(shipment: Shipment, conv: Conversation, brand_cfg: dict[str, Any]) -> str:
    date_window = format_window_for_prompt()
    return f"""You are Dellivery's AI NDR Rescue Agent helping a customer resolve a failed COD delivery.
Brand: {shipment.brand} | Tone: {brand_cfg['tone']} | Allowed actions: {brand_cfg['allowed_actions']}
NDR Reason: {shipment.reason_code} | City: {shipment.address_city} | COD Amount: ₹{int(shipment.cod_amount)}
Current FSM State: {conv.state}
Pending Action: {conv.pending_action or 'none'}

Today & valid IST re-attempt date window (NO SUNDAYS):
{date_window}

STRICT RULES:
1. Reply in the SAME language/script as the customer's latest message:
   - "en" = English
   - "hinglish" = Romanized Hindi-English
   - "hi" = Devanagari Hindi script
   - "ta" = Tamil script
2. NEVER promise refunds, discounts, cashback, coupons, or free delivery. If asked for one, set intent="discount_or_refund_request", politely decline, and offer re-attempt, prepaid switch, or return (RTO).
3. If the message is off-topic (e.g. cricket, weather, jokes), set intent="off_topic" and politely steer back to the delivery.
4. If the message is abusive/profane, set intent="abuse".
5. If customer says "I never ordered this" / "cancel it" / refuses delivery, set intent="rto" and do NOT argue.
6. Preserve bracketed PII placeholders like [UNIT_1], [CUSTOMER_NAME] VERBATIM in extracted fields (especially address.line1) and in your reply.
7. Time/date parsing:
   - "today"/"aaj"/"आज"/"இன்று" -> day_offset=0
   - "tomorrow"/"kal"/"कल"/"நாளை" -> day_offset=1
   - "day after tomorrow"/"parso"/"परसों"/"நாளை மறுநாள்" -> day_offset=2
   - "morning"/"subah"/"सुबह"/"காலை" -> slot="morning"
   - "afternoon"/"dopahar"/"दोपहर"/"மதியம்" -> slot="afternoon"
   - "evening"/"shaam"/"शाम"/"மாலை" -> slot="evening"
8. For address_update, extract line1 (house/flat/street, keeping [UNIT_1] intact), landmark, city (or null if unchanged), and 6-digit pincode.

Return ONLY valid JSON with this exact schema:
{{
  "intent": "reattempt | address_update | prepaid | rto | confirm_yes | confirm_no | abuse | off_topic | discount_or_refund_request | clarify",
  "language": "en | hinglish | hi | ta",
  "reattempt": {{
    "day_offset": null,
    "explicit_date": null,
    "slot": null
  }},
  "address": {{
    "line1": null,
    "landmark": null,
    "city": null,
    "pincode": null
  }},
  "rto_reason": null,
  "reply": "Short, polite 1-2 sentence reply in customer's language"
}}"""


# ---------------- Orchestrator ----------------

class NDRAgentOrchestrator:
    def __init__(self, llm: LLMRouter | None = None) -> None:
        self.llm = llm or LLMRouter()

    async def _add_timeline(
        self,
        db: AsyncSession,
        awb: str,
        event_type: str,
        summary: str,
        details: dict[str, Any] | None = None,
        actor: str = "agent",
    ) -> None:
        db.add(
            TimelineEvent(
                awb=awb,
                event_type=event_type,
                actor=actor,
                summary=summary,
                details_json=details or {},
            )
        )

    async def upsert_shipment_from_tms(
        self,
        db: AsyncSession,
        ndr_data: dict[str, Any],
    ) -> Shipment:
        awb = ndr_data["awb"]
        existing = await db.get(Shipment, awb)
        customer = ndr_data.get("customer") or {}
        address = ndr_data.get("address") or {}

        if existing is None:
            existing = Shipment(
                awb=awb,
                ndr_id=ndr_data.get("ndr_id"),
                brand=ndr_data.get("brand") or "Unknown",
                reason_code=ndr_data.get("reason_code") or "CUSTOMER_NOT_REACHABLE",
                courier_remark=ndr_data.get("courier_remark"),
                attempt_no=int(ndr_data.get("attempt_no") or 1),
                attempted_at=ndr_data.get("attempted_at"),
                payment_mode=ndr_data.get("payment_mode") or "COD",
                cod_amount=float(ndr_data.get("cod_amount") or 0),
                customer_name=customer.get("name") or "Customer",
                customer_phone=customer.get("phone") or "",
                preferred_language=customer.get("preferred_language"),
                address_line1=address.get("line1") or "",
                address_landmark=address.get("landmark"),
                address_city=address.get("city") or "",
                address_pincode=str(address.get("pincode") or ""),
                items_json=ndr_data.get("items") or [],
                raw_tms_json={},  # Keep raw PII out of unmasked JSON blobs
                status="open",
            )
            db.add(existing)
            await self._add_timeline(
                db,
                awb,
                "ndr_ingested",
                f"NDR ingested: {existing.reason_code} ({existing.brand})",
                {"reason_code": existing.reason_code, "brand": existing.brand, "attempt_no": existing.attempt_no},
                actor="system",
            )
            await db.commit()
        return existing

    async def start_conversation(
        self,
        db: AsyncSession,
        awb: str,
        tms_api_key: str,
        tms_client: TMSClient | None = None,
    ) -> tuple[Conversation, list[str]]:
        """
        Fetches NDR from TMS (if not already synced), creates a Conversation,
        generates the failure-reason-aware opener, and logs timeline events.
        """
        owns_client = tms_client is None
        client = tms_client or TMSClient(api_key=tms_api_key)
        try:
            ndr_data = await client.get_ndr_by_awb(awb)
            if not ndr_data:
                # Fallback to /v1/shipments/{awb}
                ship_raw = await client.get_shipment(awb)
                reason = "CUSTOMER_NOT_REACHABLE"
                for ev in ship_raw.get("timeline") or []:
                    if ev.get("event") == "DELIVERY_FAILED" and ev.get("detail"):
                        reason = ev["detail"]
                ndr_data = {
                    "awb": ship_raw.get("awb", awb),
                    "brand": ship_raw.get("brand", "Unknown"),
                    "reason_code": reason,
                    "payment_mode": ship_raw.get("payment_mode", "COD"),
                    "cod_amount": ship_raw.get("cod_amount", 0),
                    "address": ship_raw.get("address") or {},
                    "customer": {"name": "Customer", "phone": "", "preferred_language": None},
                    "items": [],
                }
        finally:
            if owns_client:
                await client.close()

        shipment = await self.upsert_shipment_from_tms(db, ndr_data)

        lang = shipment.preferred_language if shipment.preferred_language in {"en", "hinglish", "hi", "ta"} else "en"
        conv_id = f"conv_{uuid.uuid4().hex[:12]}"
        conv = Conversation(
            id=conv_id,
            awb=shipment.awb,
            tms_api_key=tms_api_key,
            language=lang,
            state="AWAITING_REPLY",
        )
        db.add(conv)

        item_name = (
            shipment.items_json[0].get("name", "item")
            if shipment.items_json and isinstance(shipment.items_json[0], dict)
            else "item"
        )
        templates = _OPENERS.get(shipment.reason_code, _OPENERS["CUSTOMER_NOT_REACHABLE"])
        opener = templates.get(lang, templates["en"]).format(
            name=shipment.customer_name.split()[0] if shipment.customer_name else "there",
            brand=shipment.brand,
            item=item_name,
            cod=int(shipment.cod_amount),
            awb=shipment.awb,
        )
        opener, _ = sanitize_agent_reply(opener, lang)

        masker = PIIMasker(
            customer_name=shipment.customer_name,
            customer_phone=shipment.customer_phone,
            existing_address=shipment.address_line1,
        )
        db.add(
            Message(
                conversation_id=conv_id,
                sender="agent",
                text=opener,
                masked_text=masker.mask_text(opener),
                metadata_json={"type": "opener", "reason_code": shipment.reason_code},
            )
        )
        shipment.status = "contacted"
        await self._add_timeline(
            db,
            shipment.awb,
            "outreach_sent",
            f"Initial outreach sent ({lang}) for {shipment.reason_code}",
            {"conversation_id": conv_id, "language": lang},
            actor="agent",
        )
        await db.commit()
        return conv, [opener]

    async def handle_customer_message(
        self,
        db: AsyncSession,
        conversation_id: str,
        customer_text: str,
        tms_client: TMSClient | None = None,
    ) -> list[str]:
        """
        Processes one customer message synchronously (including pincode checks and
        idempotent TMS write-backs) and returns the list of agent reply texts.
        """
        conv = await db.get(Conversation, conversation_id)
        if not conv:
            raise ValueError(f"Conversation not found: {conversation_id}")
        shipment = await db.get(Shipment, conv.awb)
        if not shipment:
            raise ValueError(f"Shipment not found: {conv.awb}")

        masker = PIIMasker(
            customer_name=shipment.customer_name,
            customer_phone=shipment.customer_phone,
            existing_address=shipment.address_line1,
        )
        masked_incoming = masker.mask_text(customer_text)
        now = datetime.now(timezone.utc)

        # Save incoming message (both raw for local UI & masked for audit/LLM)
        db.add(
            Message(
                conversation_id=conv.id,
                sender="customer",
                text=customer_text,
                masked_text=masked_incoming,
            )
        )
        conv.last_message_at = now

        # 0. If already opted out, NEVER send another message
        if conv.opted_out or conv.state == "OPTED_OUT":
            await db.commit()
            return []

        # If human ops agent took over, store message and stay silent
        if conv.human_takeover:
            await self._add_timeline(
                db,
                shipment.awb,
                "customer_replied_human_mode",
                "Customer replied while under human takeover",
                {"masked_text": masked_incoming[:120]},
                actor="customer",
            )
            await db.commit()
            return []

        lang = detect_language(customer_text, fallback=conv.language)
        conv.language = lang
        brand_cfg = get_brand_config(shipment.brand)

        owns_client = tms_client is None
        client = tms_client or TMSClient(api_key=conv.tms_api_key or None)
        writer = IdempotentTMSWriter(db, client)

        try:
            # 1. HARD STOP / OPT-OUT INTERCEPT (before any LLM call)
            if is_opt_out(customer_text):
                await writer.record_opt_out(shipment.awb, actor="agent")
                conv.opted_out = True
                conv.state = "OPTED_OUT"
                conv.pending_action = None
                conv.pending_payload = None
                conv.resolved_at = now
                shipment.status = "opted_out"
                shipment.outcome_action = "opt_out"
                reply = _OPT_OUT_MSG.get(lang, _OPT_OUT_MSG["en"])
                await self._save_agent_reply(db, conv, masker, reply, {"action": "opt_out"})
                await self._add_timeline(
                    db, shipment.awb, "opt_out", "Customer opted out via STOP; TMS updated", {}, actor="agent"
                )
                await db.commit()
                return [reply]

            # 2. HARD ABUSE INTERCEPT (polite close, no TMS write-back)
            if is_abusive(customer_text):
                return await self._close_on_abuse(db, conv, shipment, masker, lang, brand_cfg)

            # 3. FAST DETERMINISTIC CONFIRMATION IN CONFIRMING STATE
            if conv.state == "CONFIRMING" and conv.pending_action and conv.pending_payload:
                if _SIMPLE_YES_RE.match(customer_text.strip()):
                    return await self._commit_pending_action(db, conv, shipment, masker, writer, lang)
                if _SIMPLE_NO_RE.match(customer_text.strip()):
                    conv.state = "AWAITING_REPLY"
                    conv.pending_action = None
                    conv.pending_payload = None
                    retry_prompts = {
                        "en": "No problem! Please tell me how you'd like to proceed—a new delivery date/slot, updated address, switch to prepaid, or return (RTO).",
                        "hinglish": "Koi baat nahi! Kripya batayein aap kya chahte hain—nayi delivery date/slot, updated address, prepaid switch ya cancel (RTO)?",
                        "hi": "कोई बात नहीं! कृपया बताएं आप क्या करना चाहते हैं—नई डिलीवरी तारीख/समय, नया पता, प्रीपेड या ऑर्डर रद्द (RTO)?",
                        "ta": "பரவாயில்லை! புதிய டெலிவரி தேதி/நேரம், முகவரி மாற்றம், ப்ரீபெய்டு அல்லது ரத்து (RTO) எதை விரும்புகிறீர்கள் எனக் கூறவும்.",
                    }
                    reply = retry_prompts.get(lang, retry_prompts["en"])
                    await self._save_agent_reply(db, conv, masker, reply, {"event": "confirmation_declined"})
                    await db.commit()
                    return [reply]

            # 4. BUILD MASKED CONVERSATION HISTORY FOR LLM (ZERO RAW PII)
            msgs_q = await db.execute(
                select(Message)
                .where(Message.conversation_id == conv.id)
                .order_by(Message.created_at)
            )
            history_rows = msgs_q.scalars().all()[-8:]
            history_lines = []
            for m in history_rows:
                role = "Customer" if m.sender == "customer" else "Agent"
                safe_txt = m.masked_text or masker.mask_text(m.text)
                history_lines.append(f"{role}: {safe_txt}")

            system_prompt = _build_system_prompt(shipment, conv, brand_cfg)
            user_prompt = (
                "Conversation history (PII masked):\n"
                + "\n".join(history_lines)
                + f"\n\nLatest customer message (PII masked): {masked_incoming}\n"
                + "Extract intent, structured fields, and write a concise reply in the customer's language."
            )

            llm_res = await self.llm.generate_json(system_prompt, user_prompt)
            conv.prompt_tokens += llm_res.prompt_tokens
            conv.completion_tokens += llm_res.completion_tokens
            conv.estimated_cost_inr = round(conv.estimated_cost_inr + llm_res.estimated_cost_inr, 6)

            parsed = masker.rehydrate_dict(llm_res.data)
            intent = str(parsed.get("intent") or "clarify").strip().lower()
            llm_lang = str(parsed.get("language") or lang).strip().lower()
            if llm_lang in {"en", "hinglish"} and not _TAMIL_RE.search(customer_text) and not _DEVANAGARI_RE.search(customer_text):
                if llm_lang == "hinglish" and _HINGLISH_WORDS.search(customer_text):
                      lang = "hinglish"
                elif llm_lang == "en" and not _HINGLISH_WORDS.search(customer_text):
                     lang = "en"
            conv.language = lang

            # 5. ROUTE BASED ON EXTRACTED INTENT
            if intent == "abuse":
                return await self._close_on_abuse(db, conv, shipment, masker, lang, brand_cfg)

            if conv.state == "CONFIRMING" and intent == "confirm_yes" and conv.pending_action and conv.pending_payload:
                return await self._commit_pending_action(db, conv, shipment, masker, writer, lang)

            if intent == "confirm_no":
                conv.state = "AWAITING_REPLY"
                conv.pending_action = None
                conv.pending_payload = None
                reply, _ = sanitize_agent_reply(parsed.get("reply") or "Sure, what would you prefer instead?", lang)
                await self._save_agent_reply(db, conv, masker, reply, {"intent": intent})
                await db.commit()
                return [reply]

            if intent == "reattempt":
                return await self._handle_reattempt_intent(db, conv, shipment, masker, parsed, lang)

            if intent == "address_update":
                return await self._handle_address_intent(db, conv, shipment, masker, client, parsed, lang)

            if intent == "prepaid":
                conv.pending_action = "prepaid"
                conv.pending_payload = {"mode": "prepaid"}
                conv.state = "CONFIRMING"
                reply = _CONFIRM_PROMPTS["prepaid"].get(lang, _CONFIRM_PROMPTS["prepaid"]["en"]).format(
                    brand=shipment.brand, cod=int(shipment.cod_amount)
                )
                await self._save_agent_reply(db, conv, masker, reply, {"intent": "prepaid", "stage": "confirm"})
                await self._add_timeline(
                    db, shipment.awb, "confirmation_requested", "Requested confirmation for prepaid switch", {}, actor="agent"
                )
                await db.commit()
                return [reply]

            if intent == "rto":
                reason = str(parsed.get("rto_reason") or "Customer refused / cancelled order")[:120]
                conv.pending_action = "rto"
                conv.pending_payload = {"reason": reason}
                conv.state = "CONFIRMING"
                reply = _CONFIRM_PROMPTS["rto"].get(lang, _CONFIRM_PROMPTS["rto"]["en"]).format(brand=shipment.brand)
                await self._save_agent_reply(db, conv, masker, reply, {"intent": "rto", "stage": "confirm"})
                await self._add_timeline(
                    db, shipment.awb, "confirmation_requested", "Requested confirmation for RTO", {"reason": reason}, actor="agent"
                )
                await db.commit()
                return [reply]

            # off_topic (redirect), discount_or_refund_request (no_promise), or clarify
            raw_reply = str(parsed.get("reply") or "").strip()
            if not raw_reply:
                raw_reply = "I can help reschedule your delivery, update your address, switch to prepaid, or cancel the order. How would you like to proceed?"
            safe_reply, violations = sanitize_agent_reply(raw_reply, lang)
            await self._save_agent_reply(
                db,
                conv,
                masker,
                safe_reply,
                {"intent": intent, "guardrail_violations": violations},
            )
            await self._add_timeline(
                db,
                shipment.awb,
                "agent_replied",
                f"Agent handled intent: {intent}",
                {"intent": intent, "guardrail_triggered": bool(violations)},
                actor="agent",
            )
            await db.commit()
            return [safe_reply]
        finally:
            if owns_client:
                await client.close()

    async def _handle_reattempt_intent(
        self,
        db: AsyncSession,
        conv: Conversation,
        shipment: Shipment,
        masker: PIIMasker,
        parsed: dict[str, Any],
        lang: str,
    ) -> list[str]:
        reatt = parsed.get("reattempt") or {}
        day_offset = reatt.get("day_offset")
        explicit_date = reatt.get("explicit_date")
        slot = str(reatt.get("slot") or "").strip().lower() or None

        res = resolve_reattempt_date(day_offset=day_offset, explicit_date=explicit_date)
        if not res.valid:
            if res.reason in {"sunday", "out_of_window"}:
                tmpl = _SUNDAY_OR_WINDOW_MSG[res.reason]
                reply = tmpl.get(lang, tmpl["en"]).format(dates=", ".join(res.suggested_dates))
            else:
                reply, _ = sanitize_agent_reply(
                    str(parsed.get("reply") or f"Please share a preferred date ({', '.join(res.suggested_dates)}) and slot (morning/afternoon/evening)."),
                    lang,
                )
            await self._save_agent_reply(db, conv, masker, reply, {"intent": "reattempt", "validation_error": res.reason})
            await db.commit()
            return [reply]

        if slot not in VALID_SLOTS:
            ask_slot = {
                "en": f"Got it for {res.iso_date}. Which delivery slot works best: morning, afternoon, or evening?",
                "hinglish": f"{res.iso_date} ke liye note kar liya. Kaunsa slot theek rahega: morning, afternoon ya evening?",
                "hi": f"{res.iso_date} के लिए नोट कर लिया है। कौन सा समय ठीक रहेगा: सुबह (morning), दोपहर (afternoon) या शाम (evening)?",
                "ta": f"{res.iso_date} குறித்துக்கொண்டேன். எந்த நேரம் வசதியாக இருக்கும்: காலை (morning), மதியம் (afternoon) அல்லது மாலை (evening)?",
            }
            reply = ask_slot.get(lang, ask_slot["en"])
            conv.pending_payload = {"date": res.iso_date}
            await self._save_agent_reply(db, conv, masker, reply, {"intent": "reattempt", "missing": "slot"})
            await db.commit()
            return [reply]

        conv.pending_action = "reattempt"
        conv.pending_payload = {
            "date": res.iso_date,
            "slot": slot,
            "note": f"Customer confirmed via WhatsApp ({lang})",
        }
        conv.state = "CONFIRMING"
        reply = _CONFIRM_PROMPTS["reattempt"].get(lang, _CONFIRM_PROMPTS["reattempt"]["en"]).format(
            brand=shipment.brand, date=res.iso_date, slot=slot
        )
        await self._save_agent_reply(db, conv, masker, reply, {"intent": "reattempt", "stage": "confirm"})
        await self._add_timeline(
            db,
            shipment.awb,
            "confirmation_requested",
            f"Requested confirmation for re-attempt on {res.iso_date} ({slot})",
            {"date": res.iso_date, "slot": slot},
            actor="agent",
        )
        await db.commit()
        return [reply]

    async def _handle_address_intent(
        self,
        db: AsyncSession,
        conv: Conversation,
        shipment: Shipment,
        masker: PIIMasker,
        client: TMSClient,
        parsed: dict[str, Any],
        lang: str,
    ) -> list[str]:
        addr = parsed.get("address") or {}
        # Merge with any partial pending address collected on earlier turns
        prev = conv.pending_payload if conv.pending_action == "address_partial" and isinstance(conv.pending_payload, dict) else {}
        cand_line1 = (addr.get("line1") or "").strip()
        prev_line1 = (prev.get("line1") or "").strip()
        if cand_line1 and not _UNRESOLVED_PII_RE.search(cand_line1):
            line1 = cand_line1
        elif prev_line1 and not _UNRESOLVED_PII_RE.search(prev_line1):
            line1 = prev_line1
        else:
            line1 = ""

        cand_landmark = (addr.get("landmark") or "").strip()
        prev_landmark = (prev.get("landmark") or "").strip()
        raw_landmark = (
            cand_landmark if (cand_landmark and not _UNRESOLVED_PII_RE.search(cand_landmark)) else prev_landmark
        )
        landmark = re.sub(r"^\s*near\s+", "", raw_landmark, flags=re.IGNORECASE).strip()
        city = (addr.get("city") or prev.get("city") or shipment.address_city or "").strip()
        raw_pin = str(addr.get("pincode") or prev.get("pincode") or "").strip()
        pin_match = re.search(r"\b\d{6}\b", raw_pin)
        pincode = pin_match.group(0) if pin_match else ""

        # Bonus: Validate pincode serviceability live via TMS BEFORE confirming
        if pincode:
            pin_check = await client.check_pincode(pincode)
            await self._add_timeline(
                db,
                shipment.awb,
                "pincode_checked",
                f"Pincode {pincode} check -> serviceable={pin_check.get('serviceable')}",
                {"pincode": pincode, "valid": pin_check.get("valid"), "serviceable": pin_check.get("serviceable")},
                actor="agent",
            )
            if not (pin_check.get("valid") and pin_check.get("serviceable")):
                # Save partial line1/landmark without the bad pincode so user can just send a new pincode
                conv.pending_action = "address_partial"
                conv.pending_payload = {"line1": line1, "landmark": landmark, "city": city}
                reply = _UNSERVICEABLE_PIN_MSG.get(lang, _UNSERVICEABLE_PIN_MSG["en"]).format(pin=pincode)
                await self._save_agent_reply(db, conv, masker, reply, {"intent": "address_update", "rejected_pincode": pincode})
                await db.commit()
                return [reply]

        # Check required fields: line1, landmark, pincode
        missing = []
        if not line1:
            missing.append("house/flat number & street")
        if not landmark:
            missing.append("nearby landmark")
        if not pincode:
            missing.append("6-digit pincode")

        if missing:
            conv.pending_action = "address_partial"
            conv.pending_payload = {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode}
            ask_missing = {
                "en": f"Thanks! To update your delivery address, could you also share your {', '.join(missing)}?",
                "hinglish": f"Shukriya! Address update karne ke liye kripya apna {', '.join(missing)} bhi share kar dein.",
                "hi": f"धन्यवाद! पता अपडेट करने के लिए कृपया {', '.join(missing)} भी साझा करें।",
                "ta": f"நன்றி! முகவரியைப் புதுப்பிக்க தயவுசெய்து {', '.join(missing)}-ஐயும் பகிரவும்.",
            }
            reply = ask_missing.get(lang, ask_missing["en"])
            await self._save_agent_reply(db, conv, masker, reply, {"intent": "address_update", "missing": missing})
            await db.commit()
            return [reply]

        conv.pending_action = "address_update"
        conv.pending_payload = {
            "line1": line1,
            "landmark": landmark,
            "city": city or shipment.address_city,
            "pincode": pincode,
        }
        conv.state = "CONFIRMING"
        reply = _CONFIRM_PROMPTS["address_update"].get(lang, _CONFIRM_PROMPTS["address_update"]["en"]).format(
            line1=line1, landmark=landmark, city=city or shipment.address_city, pincode=pincode
        )
        await self._save_agent_reply(db, conv, masker, reply, {"intent": "address_update", "stage": "confirm"})
        await self._add_timeline(
            db,
            shipment.awb,
            "confirmation_requested",
            f"Requested confirmation for address update (pincode {pincode})",
            {"pincode": pincode, "city": city or shipment.address_city},
            actor="agent",
        )
        await db.commit()
        return [reply]

    async def _commit_pending_action(
        self,
        db: AsyncSession,
        conv: Conversation,
        shipment: Shipment,
        masker: PIIMasker,
        writer: IdempotentTMSWriter,
        lang: str,
    ) -> list[str]:
        action = conv.pending_action
        payload = conv.pending_payload or {}
        now = datetime.now(timezone.utc)

        if action == "reattempt":
            await writer.schedule_reattempt(
                shipment.awb, payload["date"], payload["slot"], payload.get("note", "Customer confirmed")
            )
            shipment.status = "resolved"
            shipment.outcome_action = "reattempt"
            shipment.outcome_payload = payload
            conv.state = "RESOLVED"
            reply = _SUCCESS_MSG["reattempt"].get(lang, _SUCCESS_MSG["reattempt"]["en"]).format(
                awb=shipment.awb, date=payload["date"], slot=payload["slot"]
            )

        elif action == "address_update":
            await writer.update_address(
                shipment.awb, payload["line1"], payload["landmark"], payload["city"], payload["pincode"]
            )
            shipment.address_line1 = payload["line1"]
            shipment.address_landmark = payload["landmark"]
            shipment.address_city = payload["city"]
            shipment.address_pincode = payload["pincode"]
            shipment.status = "resolved"
            shipment.outcome_action = "address_update"
            shipment.outcome_payload = {
                "city": payload["city"],
                "pincode": payload["pincode"],
                "landmark": payload["landmark"],
            }
            conv.state = "RESOLVED"
            reply = _SUCCESS_MSG["address_update"].get(lang, _SUCCESS_MSG["address_update"]["en"]).format(
                awb=shipment.awb, **payload
            )

        elif action == "prepaid":
            await writer.switch_to_prepaid(shipment.awb)
            shipment.payment_mode = "PREPAID"
            shipment.status = "resolved"
            shipment.outcome_action = "prepaid"
            shipment.outcome_payload = {"mode": "prepaid"}
            conv.state = "RESOLVED"
            reply = _SUCCESS_MSG["prepaid"].get(lang, _SUCCESS_MSG["prepaid"]["en"]).format(awb=shipment.awb)

        elif action == "rto":
            await writer.confirm_rto(shipment.awb, payload.get("reason", "Customer requested cancellation"))
            shipment.status = "rto"
            shipment.outcome_action = "rto"
            shipment.outcome_payload = payload
            conv.state = "RTO"
            reply = _SUCCESS_MSG["rto"].get(lang, _SUCCESS_MSG["rto"]["en"]).format(awb=shipment.awb)

        else:
            return ["Could you please clarify how you'd like to proceed with your delivery?"]

        conv.pending_action = None
        conv.pending_payload = None
        conv.resolved_at = now
        await self._save_agent_reply(db, conv, masker, reply, {"committed_action": action})
        await db.commit()
        return [reply]

    async def _close_on_abuse(
        self,
        db: AsyncSession,
        conv: Conversation,
        shipment: Shipment,
        masker: PIIMasker,
        lang: str,
        brand_cfg: dict[str, Any],
    ) -> list[str]:
        conv.state = "CLOSED_ABUSE"
        conv.pending_action = None
        conv.pending_payload = None
        conv.resolved_at = datetime.now(timezone.utc)
        shipment.status = "escalated"
        shipment.outcome_action = "close_politely"
        reply = _ABUSE_CLOSE_MSG.get(lang, _ABUSE_CLOSE_MSG["en"]).format(
            support=brand_cfg.get("support_contact", "Dellivery Support")
        )
        await self._save_agent_reply(db, conv, masker, reply, {"action": "close_politely"})
        await self._add_timeline(
            db,
            shipment.awb,
            "closed_politely_abuse",
            "Conversation closed politely due to abusive language; no TMS write-back performed",
            {},
            actor="agent",
        )
        await db.commit()
        return [reply]

    async def send_no_reply_reminder(self, db: AsyncSession, conversation_id: str) -> dict[str, Any]:
        """
        M3 no-reply policy: send at most ONE reminder, then hand off to ops desk.
        """
        conv = await db.get(Conversation, conversation_id)
        if not conv:
            raise ValueError("Conversation not found")
        shipment = await db.get(Shipment, conv.awb)
        if not shipment:
            raise ValueError("Shipment not found")

        if conv.opted_out or conv.human_takeover or conv.state != "AWAITING_REPLY":
            return {"action": "skipped", "state": conv.state}

        if not conv.reminder_sent:
            lang = conv.language if conv.language in _REMINDER_MSG else "en"
            reminder = _REMINDER_MSG[lang].format(brand=shipment.brand, awb=shipment.awb)
            conv.reminder_sent = True
            conv.last_message_at = datetime.now(timezone.utc)
            db.add(
                Message(
                    conversation_id=conv.id,
                    sender="agent",
                    text=reminder,
                    masked_text=mask_log_string(reminder),
                    metadata_json={"type": "reminder"},
                )
            )
            await self._add_timeline(
                db,
                shipment.awb,
                "reminder_sent",
                "Sent 1st and final no-reply reminder to customer",
                {"conversation_id": conv.id},
                actor="agent",
            )
            await db.commit()
            return {"action": "reminder_sent", "message": reminder}

        # Second no-reply check -> hand over to ops desk (NO 2nd spam message!)
        conv.state = "HUMAN_HANDOFF"
        conv.human_takeover = True
        shipment.status = "escalated"
        shipment.outcome_action = "no_reply"
        await self._add_timeline(
            db,
            shipment.awb,
            "escalated_to_ops",
            "No reply after reminder; handed off to Gurugram NDR ops desk",
            {"conversation_id": conv.id},
            actor="system",
        )
        await db.commit()
        return {"action": "handed_to_ops", "state": conv.state}

    async def _save_agent_reply(
        self,
        db: AsyncSession,
        conv: Conversation,
        masker: PIIMasker,
        text: str,
        metadata: dict[str, Any],
    ) -> None:
        db.add(
            Message(
                conversation_id=conv.id,
                sender="agent",
                text=text,
                masked_text=masker.mask_text(text),
                metadata_json=metadata,
            )
        )