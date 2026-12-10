"""Phrase templates. 'hi' is conversational Hinglish (as retailers actually speak
on the phone), 'en' is Indian English. Greetings exist in all 10 preferred
languages in the dataset; in LLM mode the whole call runs in that language."""

SPEECH_CODES = {"Hindi": "hi-IN", "English": "en-IN", "Tamil": "ta-IN", "Telugu": "te-IN", "Kannada": "kn-IN",
                "Malayalam": "ml-IN", "Bengali": "bn-IN", "Marathi": "mr-IN", "Gujarati": "gu-IN", "Odia": "or-IN",
                "Assamese": "as-IN", "hi": "hi-IN", "en": "en-IN"}

# Languages whose speakers are typically comfortable continuing in Hindi.
HINDI_FALLBACK = {"Hindi", "Marathi", "Gujarati"}

NATIVE_GREETING = {
    "Tamil": "வணக்கம்! நான் Marico-விலிருந்து பேசுகிறேன்.",
    "Telugu": "నమస్కారం! నేను Marico నుండి మాట్లాడుతున్నాను.",
    "Kannada": "ನಮಸ್ಕಾರ! ನಾನು Marico ಇಂದ ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ.",
    "Malayalam": "നമസ്കാരം! ഞാൻ Marico-യിൽ നിന്നാണ് വിളിക്കുന്നത്.",
    "Bengali": "নমস্কার! আমি Marico থেকে বলছি।",
    "Odia": "ନମସ୍କାର! ମୁଁ Marico ରୁ କହୁଛି।",
    "Assamese": "নমস্কাৰ! মই Marico ৰ পৰা কৈছোঁ।",
    "Gujarati": "નમસ્તે! હું Marico તરફથી બોલું છું.",
    "Marathi": "नमस्कार! मी Marico कडून बोलतोय.",
}

T = {
    "open": {
        "hi": "Namaste! Main Marico ka digital sales assistant bol raha hoon, aapke distributor {dist} ki taraf se. Kya meri baat {store} se ho rahi hai?",
        "en": "Hello! This is Marico's digital sales assistant, calling on behalf of your distributor {dist}. Am I speaking with {store}?",
    },
    "open_lang_offer": {
        "hi": "",
        "en": "We can talk in English or Hindi, whichever you prefer.",
    },
    "verified_generic": {
        "hi": "Shukriya {addr}! Aapka replenishment order lene ke liye call kiya hai, bas do minute lagenge. {recs} Is baar kya bhejein?",
        "en": "Thank you {addr}! I'm calling to take your replenishment order; it'll take just two minutes. {recs} What shall we send this time?",
    },
    "recs_intro": {
        "hi": "Aapke store mein {items} ka stock dobara bharne ka time ho gaya hai.",
        "en": "It's about time to restock {items} at your store.",
    },
    "history_brand": {
        "hi": "Ji {addr}. Aapne pichhli baar {items} liye the. Is baar kitna order karna chahenge?",
        "en": "Sure {addr}. Last time you took {items}. How much would you like this time?",
    },
    "no_history_brand": {
        "hi": "Ji. {brand} mein yeh packs available hain: {packs}. Kaunsa aur kitna bhejein?",
        "en": "Sure. In {brand} we have: {packs}. Which one and how many?",
    },
    "added": {"hi": "Theek hai, {items} note kar liya.", "en": "Got it, {items} noted."},
    "updated": {"hi": "Theek hai, {item} ab {qty} kar diya.", "en": "Done, {item} is now {qty}."},
    "removed": {"hi": "{item} order se hata diya.", "en": "I've removed {item} from the order."},
    "anything_else": {"hi": "Aur kuch chahiye?", "en": "Anything else?"},
    "ask_pack": {
        "hi": "{line} mein {options} aate hain - kaunsa pack chahiye?{usual}",
        "en": "{line} comes in {options} - which pack size would you like?{usual}",
    },
    "usual": {"hi": " Aap usually {pack} lete hain.", "en": " You usually take the {pack}."},
    "ask_line": {
        "hi": "{brand} mein kaunsa product - {options}?",
        "en": "Which {brand} product - {options}?",
    },
    "ask_qty": {"hi": "{item} ke kitne pieces bhejein?{last}", "en": "How many units of {item}?{last}"},
    "last_was": {"hi": " Pichhli baar {n} liye the.", "en": " Last time it was {n}."},
    "vague_qty": {
        "hi": "Pichhli baar {item} ke {last} liye the. Is baar exact kitne bhejein - jaise {suggest}?",
        "en": "Last time you took {last} of {item}. How many exactly this time - say {suggest}?",
    },
    "bulk_unit": {
        "hi": "{item} ke {n} {unit} - ek {unit} mein kitne pieces hote hain, iski jaankari mere paas nahi hai. Kripya pieces mein bata dijiye, kitne pieces bhejein?",
        "en": "{n} {unit} of {item} - I don't have the per-{unit} pack conversion, so I don't want to guess. Could you tell me the number of pieces?",
    },
    "out_of_stock": {
        "hi": "Maaf kijiye, {item} abhi distributor ke paas stock mein nahi hai.",
        "en": "Sorry, {item} is currently out of stock at your distributor.",
    },
    "offer_alt": {
        "hi": " Chahein to iski jagah {alt} bhej sakte hain - warna koi baat nahi.",
        "en": " If you like, I can send {alt} instead - no pressure.",
    },
    "exceeds": {
        "hi": "{item} ke abhi sirf {avail} pieces available hain. Kya {avail} bhej doon, ya quantity badalni hai?",
        "en": "Only {avail} units of {item} are available right now. Shall I send {avail}, or would you like a different quantity?",
    },
    "cross_sell": {"hi": "Ek chhota suggestion, {addr}: {pitch}", "en": "One quick suggestion, {addr}: {pitch}"},
    "cs_declined": {"hi": "Koi baat nahi.", "en": "No problem."},
    "suggest": {
        "hi": "Aapki pichhli khareed ke hisaab se mera suggestion: {items}. Yeh sab add kar doon?",
        "en": "Based on your past orders I'd suggest: {items}. Shall I add these?",
    },
    "nothing_due": {
        "hi": "Abhi koi item urgent nahi lag raha. Aap jo chahein bata dijiye.",
        "en": "Nothing looks urgent right now. Just tell me what you need.",
    },
    "readback": {
        "hi": "{addr}, order confirm kar loon? {items}. Total Rs {total} hua. Kya main order place kar doon?",
        "en": "{addr}, let me confirm your order: {items}. The total is Rs {total}. Shall I place the order?",
    },
    "readback_fix": {
        "hi": "Theek hai, badal diya. Updated order: {items}. Total Rs {total}. Ab confirm kar doon?",
        "en": "Okay, corrected. Updated order: {items}. Total Rs {total}. Shall I confirm now?",
    },
    "what_change": {"hi": "Ji, batayiye kya badalna hai?", "en": "Sure, what would you like to change?"},
    "confirmed": {
        "hi": "Thank you {addr}! Aapka order {oid} capture ho gaya hai, distributor {dist} se delivery hogi. Dhanyavaad!",
        "en": "Thank you {addr}! Your order {oid} has been placed and {dist} will deliver it. Have a good day!",
    },
    "empty_order": {
        "hi": "Abhi order mein kuch nahi hai. Kya bhejein?",
        "en": "The order is empty right now. What shall I send?",
    },
    "busy": {
        "hi": "Bilkul {addr}, koi baat nahi. Main aapko {when} call karunga. Dhanyavaad!",
        "en": "Of course {addr}, no problem. I'll call you back {when}. Thank you!",
    },
    "not_interested": {
        "hi": "Koi baat nahi {addr}, aapka time dene ke liye shukriya. Jab zaroorat ho, hum haazir hain. Dhanyavaad!",
        "en": "No problem {addr}, thanks for your time. We're here whenever you need us. Have a good day!",
    },
    "dnc": {
        "hi": "Maaf kijiye pareshani ke liye. Maine aapka number do-not-call list mein daal diya hai, aage se call nahi aayega. Dhanyavaad.",
        "en": "Sorry for the trouble. I've added your number to our do-not-call list and you won't be called again. Thank you.",
    },
    "wrong_person": {
        "hi": "Maaf kijiye, shayad galat number lag gaya. Aapka samay lene ke liye maafi. Dhanyavaad.",
        "en": "I'm sorry, I seem to have the wrong number. Apologies for the disturbance. Goodbye.",
    },
    "human": {
        "hi": "Bilkul {addr}. Maine hamare sales representative ko aapko call karne ki request bhej di hai - woh {when} aapse sampark karenge. Dhanyavaad!",
        "en": "Absolutely {addr}. I've asked our sales representative to call you - they'll reach you {when}. Thank you!",
    },
    "complaint": {
        "hi": "Maaf kijiye {addr}, pichhla order galat aaya - yeh hamari galti hai. Maine complaint {cid} darj kar di hai, sales representative 24 ghante mein aapse sampark karke isse theek karenge. Kya aaj ka order bhi le loon?",
        "en": "I'm sorry about that, {addr} - that shouldn't have happened. I've logged complaint {cid} and a sales representative will contact you within 24 hours to fix it. Would you still like to place today's order?",
    },
    "discount": {
        "hi": "{addr}, main apni taraf se koi extra discount ya scheme promise nahi kar sakta.{price} Schemes ke liye sales representative se baat karwa doon?",
        "en": "{addr}, I'm not able to offer or promise any extra discount myself.{price} Would you like a sales representative to call you about schemes?",
    },
    "discount_price": {"hi": " {item} ka aapka billing price Rs {price} hai (MRP Rs {mrp}).", "en": " Your billing price for {item} is Rs {price} (MRP Rs {mrp})."},
    "discount_escalated": {
        "hi": "Theek hai, maine request bhej di hai. Tab tak order current price par continue karein?",
        "en": "Done, I've passed that on. Shall we continue the order at the current price meanwhile?",
    },
    "insight": {
        "hi": "Samajh gaya {addr}, jaankari ke liye shukriya - main yeh baat team tak pahuncha dunga. Koi order abhi nahi chahiye to agle cycle mein phir call karein?",
        "en": "Understood {addr}, thanks for letting me know - I'll pass that on to the team. If you don't need anything today, shall I call again next cycle?",
    },
    "insight_close": {
        "hi": "Theek hai, agle cycle mein call karenge. Dhanyavaad {addr}!",
        "en": "Alright, I'll check in next cycle. Thank you {addr}!",
    },
    "price": {
        "hi": "{item}: MRP Rs {mrp}, aapka billing price Rs {price}.{stock}",
        "en": "{item}: MRP Rs {mrp}, your billing price Rs {price}.{stock}",
    },
    "in_stock": {"hi": " Stock available hai.", "en": " It's in stock."},
    "no_stock": {"hi": " Lekin abhi stock mein nahi hai.", "en": " But it's out of stock right now."},
    "packs": {"hi": "{line} ke packs: {packs}.", "en": "{line} packs: {packs}."},
    "repeat_cart": {"hi": "Abhi order mein hai: {items}. Total Rs {total}.", "en": "So far the order has: {items}. Total Rs {total}."},
    "not_understood": {
        "hi": "Maaf kijiye, theek se samajh nahi aaya. Ek baar product aur quantity phir se bata dijiye?",
        "en": "Sorry, I didn't quite catch that. Could you repeat the product and quantity?",
    },
    "low_conf": {
        "hi": "Line thodi saaf nahi thi - kya aapne {heard} kaha?",
        "en": "The line wasn't very clear - did you say {heard}?",
    },
    "low_conf_retry": {"hi": "Theek hai, kripya ek baar phir boliye.", "en": "Okay, could you please say it once more?"},
    "too_many_fails": {
        "hi": "Maaf kijiye, line mein dikkat lag rahi hai. Main sales representative se aapko call karwata hoon. Dhanyavaad!",
        "en": "Sorry, the line seems to be unclear. I'll have a sales representative call you back. Thank you!",
    },
    "hold": {"hi": "Ji, koi baat nahi, main line par hoon.", "en": "Sure, take your time - I'm on the line."},
    "dnc_blocked": {
        "hi": "Yeh retailer do-not-call list mein hai. Call nahi kiya jayega.",
        "en": "This retailer is on the do-not-call list. The call will not be placed.",
    },
    "lang_switched": {"hi": "Ji, Hindi mein baat karte hain.", "en": "Sure, let's continue in English."},
    "goodbye": {"hi": "Dhanyavaad {addr}!", "en": "Thank you {addr}!"},
    "and": {"hi": "aur", "en": "and"},
    "units": {"hi": "pieces", "en": "units"},
}


def t(key: str, lang: str, **kw) -> str:
    s = T[key].get(lang) or T[key]["en"]
    return s.format(**kw)


def join(items: list[str], lang: str) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {T['and'][lang]} " + items[-1]
