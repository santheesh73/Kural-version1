"""Bilingual user-facing strings. Tamil first; every key has both languages."""

from __future__ import annotations

from typing import Literal

from kural.contracts.common import Bilingual

Lang = Literal["ta", "en"]

MESSAGES: dict[str, Bilingual] = {
    "consent.required": Bilingual(
        ta="தொடங்குவதற்கு முன் உங்கள் அனுமதி தேவை.",
        en="I need your permission before we start.",
    ),
    "run.cancelled": Bilingual(ta="சரி, நிறுத்திவிட்டேன்.", en="Okay, I have stopped."),
    # Said when a run stops after a write/irreversible step was already carried out (or
    # attempted): "I can't continue" alone would let the user think nothing was sent and
    # try again, paying twice.
    "run.sent_unconfirmed": Bilingual(
        ta=(
            "உங்கள் கோரிக்கை அனுப்பப்பட்டிருக்கலாம், ஆனால் இணையதளத்திலிருந்து உறுதிப்படுத்தலைப் "
            "படிக்க முடியவில்லை. மீண்டும் முயற்சிக்கும் முன் உங்கள் ரசீதைப் பாருங்கள்."
        ),
        en=(
            "Your request may have been sent, but I couldn't read the confirmation from "
            "the website. Please check your receipt before trying again."
        ),
    ),
    "run.not_confirmed": Bilingual(
        ta="நீங்கள் உறுதிப்படுத்தவில்லை, அதனால் எதுவும் செய்யவில்லை.",
        en="You didn't confirm, so I did nothing.",
    ),
    "guardian.waiting": Bilingual(
        ta="உங்கள் உதவியாளரின் ஒப்புதலுக்காகக் காத்திருக்கிறேன்.",
        en="Waiting for your helper to approve.",
    ),
    "guardian.none": Bilingual(
        ta=(
            "இதற்கு உங்கள் உதவியாளரின் ஒப்புதல் தேவை, ஆனால் உதவியாளர் யாரும் "
            "சேர்க்கப்படவில்லை. அதனால் எதுவும் செய்யவில்லை."
        ),
        en="This needs your helper's approval, but you haven't added a helper, so I did nothing.",
    ),
    "guardian.not_sent": Bilingual(
        ta="உங்கள் உதவியாளருக்குச் செய்தி அனுப்ப முடியவில்லை. அதனால் எதுவும் செய்யவில்லை.",
        en="I couldn't reach your helper, so I did nothing.",
    ),
    "guardian.approved": Bilingual(
        ta="உங்கள் உதவியாளர் ஒப்புதல் அளித்தார். தொடர்கிறேன்.",
        en="Your helper approved. Continuing.",
    ),
    "guardian.denied": Bilingual(
        ta="உங்கள் உதவியாளர் மறுத்தார். எதுவும் செய்யவில்லை.",
        en="Your helper said no. I did nothing.",
    ),
    # CAPTCHA handoff (Kural never solves one; a human answers through the secret field).
    "captcha.image": Bilingual(
        ta=(
            "இந்த இணையதளம் நீங்கள் மனிதர் என்று சரிபார்க்க ஒரு படப் புதிர் கேட்கிறது. அதை நான் "
            "தீர்க்க மாட்டேன். படத்தில் உள்ள எழுத்துகளைத் தட்டச்சு செய்யுங்கள், அல்லது உங்கள் "
            "உதவியாளரிடம் கேளுங்கள்."
        ),
        en=(
            "This website asks for a picture puzzle to check you are a person. I won't solve "
            "it. Type the letters in the picture, or ask your helper to."
        ),
    ),
    "captcha.audio": Bilingual(
        ta=(
            "இந்த இணையதளம் நீங்கள் மனிதர் என்று சரிபார்க்க ஒரு புதிர் கேட்கிறது. அதை நான் "
            "தீர்க்க மாட்டேன். இணையதளத்தின் ஒலிப் புதிரை இயக்கலாம்; கேட்பதைத் தட்டச்சு "
            "செய்யுங்கள், அல்லது உங்கள் உதவியாளரிடம் கேளுங்கள்."
        ),
        en=(
            "This website asks for a puzzle to check you are a person. I won't solve it. You "
            "can play the website's audio puzzle and type what you hear, or ask your helper."
        ),
    ),
    "captcha.label": Bilingual(
        ta="புதிரின் விடை (படத்தில் அல்லது ஒலியில் உள்ளது)",
        en="Puzzle answer (from the picture or the audio)",
    ),
    "captcha.gave_up": Bilingual(
        ta=(
            "இணையதளத்தின் மனிதச் சரிபார்ப்பைக் கடக்க முடியவில்லை, அதனால் நிறுத்திவிட்டேன். "
            "எதுவும் அனுப்பப்படவில்லை. பிறகு மீண்டும் முயற்சிக்கலாம்."
        ),
        en=(
            "I couldn't get past the website's human check, so I stopped. Nothing was sent. "
            "We can try again later."
        ),
    ),
    "guardian.secret_asked": Bilingual(
        ta="உங்கள் உதவியாளரிடம் இதைத் தட்டச்சு செய்யக் கேட்டிருக்கிறேன்.",
        en="I've asked your helper to type it in.",
    ),
    "guardian.secret_entered": Bilingual(
        ta="உங்கள் உதவியாளர் ரகசிய எண்ணைத் தட்டச்சு செய்தார்.",
        en="Your helper typed in the secret number.",
    ),
    "guardian.pair_started": Bilingual(
        ta="இந்தக் குறியீட்டை உங்கள் உதவியாளரிடம் சொல்லுங்கள்: {code}.",
        en="Read this code to your helper: {code}.",
    ),
    "guardian.confirm_pair": Bilingual(
        ta="{last4} இல் முடியும் எண்ணை உடையவரை உங்கள் உதவியாளராகச் சேர்க்கட்டுமா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
        en="Shall I add the person with the number ending {last4} as your helper? Say yes or no.",
    ),
    "guardian.paired_user": Bilingual(ta="உதவியாளர் சேர்க்கப்பட்டார்.", en="Your helper has been added."),
    "guardian.revoked_user": Bilingual(ta="உதவியாளர் நீக்கப்பட்டார்.", en="Your helper has been removed."),
    "guardian.helper_paired": Bilingual(
        ta="நீங்கள் இப்போது {name} அவர்களின் குரல் உதவியாளர்.",
        en="You are now {name}'s Kural helper.",
    ),
    "guardian.helper_removed": Bilingual(
        ta="நீங்கள் இனி {name} அவர்களின் குரல் உதவியாளர் இல்லை.",
        en="You are no longer {name}'s Kural helper.",
    ),
    "confirm.ask_yes_no": Bilingual(
        ta="ஆம் அல்லது இல்லை என்று மட்டும் சொல்லுங்கள்.", en="Please say only yes or no."
    ),
    "confirm.silence": Bilingual(
        ta="எனக்கு எதுவும் கேட்கவில்லை. ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
        en="I didn't hear anything. Please say yes or no.",
    ),
    "confirm.say_yes_again": Bilingual(
        ta="உறுதிப்படுத்த, மீண்டும் ஒருமுறை ஆம் என்று சொல்லுங்கள்.",
        en="To be sure, please say yes once more.",
    ),
    "dialog.no_match": Bilingual(
        ta="மன்னிக்கவும், அது எனக்குப் புரியவில்லை.", en="Sorry, I didn't understand."
    ),
    "dialog.rephrase": Bilingual(
        ta="மன்னிக்கவும், புரியவில்லை. வேறு வார்த்தைகளில் சொல்ல முடியுமா?",
        en="Sorry, I didn't understand. Could you say it another way?",
    ),
    "dialog.did_you_mean": Bilingual(
        ta="நீங்கள் கேட்பது: {title}. சரியா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
        en="Do you want: {title}? Please say yes or no.",
    ),
    "dialog.use_saved": Bilingual(
        ta="சேமித்து வைத்த {last4} இல் முடியும் எண்ணைப் பயன்படுத்தட்டுமா?",
        en="Shall I use your saved number ending {last4}?",
    ),
    "dialog.retry": Bilingual(ta="அது சரியாகத் தெரியவில்லை.", en="That didn't sound right."),
    "dialog.silence": Bilingual(ta="எனக்கு எதுவும் கேட்கவில்லை.", en="I didn't hear anything."),
    "dialog.too_long": Bilingual(
        ta="மன்னிக்கவும், மீண்டும் முதலிலிருந்து தொடங்குவோம்.",
        en="Sorry, let's start again from the beginning.",
    ),
    "dialog.expired": Bilingual(
        ta="நேரம் முடிந்துவிட்டது. மீண்டும் சொல்லுங்கள்.",
        en="That took too long. Please tell me again.",
    ),
    "dialog.busy": Bilingual(
        ta="கொஞ்ச நேரம் கழித்து முயற்சிக்கவும்.", en="Please try again in a little while."
    ),
    "confirm.gave_up": Bilingual(
        ta="உறுதி கிடைக்கவில்லை, அதனால் எதையும் சமர்ப்பிக்கவில்லை.",
        en="I didn't get a clear yes, so I have not submitted anything.",
    ),
    "site.busy": Bilingual(
        ta="அந்த இணையதளம் இப்போது பிஸியாக உள்ளது. சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கலாம்.",
        en="That website is busy right now. Let's try again in a little while.",
    ),
    "auth.otp_sent": Bilingual(
        ta="இந்த எண் பதிவு செய்யப்பட்டிருந்தால், ஒரு குறியீடு அனுப்பப்படும்.",
        en="If this number is registered, a code is on its way.",
    ),
    "auth.reauth_required": Bilingual(
        ta="இதைச் செய்ய முன், நீங்கள்தான் என்று மீண்டும் உறுதிப்படுத்துங்கள்.",
        en="Before I do that, please confirm it's you again.",
    ),
    "account.deletion_queued": Bilingual(
        ta="உங்கள் கணக்கும் தகவல்களும் நீக்கப்படுகின்றன. இனி எதுவும் இயங்காது.",
        en="Your account and data are being deleted. Nothing more will run.",
    ),
    "consent.withdrawn": Bilingual(
        ta="அனுமதி திரும்பப் பெறப்பட்டது. நீங்கள் மீண்டும் அனுமதிக்கும் வரை எதுவும் இயங்காது.",
        en="Permission withdrawn. Nothing will run until you allow it again.",
    ),
    # ---- v2 channels (WhatsApp, phone): what Kural says instead of doing something a
    # channel can't do safely.
    "channel.confirm_elsewhere": Bilingual(
        ta=(
            "இதைச் சமர்ப்பிக்க, குரல் செயலியில் அல்லது உங்கள் உதவியாளர் மூலம் "
            "உறுதிப்படுத்துங்கள். இங்கே 'ஆம்' சொன்னால் போதாது."
        ),
        en=(
            "To submit this, please confirm in the Kural app or through your helper. "
            "A yes here isn't enough."
        ),
    ),
    "channel.secret_elsewhere": Bilingual(
        ta=(
            "ரகசிய எண்களை இங்கே அனுப்ப வேண்டாம். குரல் செயலியில் பாதுகாப்பாக உள்ளிடுங்கள், "
            "அல்லது உங்கள் உதவியாளரிடம் கேளுங்கள்."
        ),
        en=(
            "Please don't send secret numbers here. Enter it safely in the Kural app, or "
            "ask your helper."
        ),
    ),
    "channel.picture_elsewhere": Bilingual(
        ta=(
            "இணையதளம் ஒரு படப் புதிரைக் காட்டுகிறது. குரல் செயலியில் அல்லது "
            "உங்கள் உதவியாளர் மூலம் பதில் சொல்லுங்கள்."
        ),
        en=(
            "The website is showing a picture puzzle. Please answer it in the Kural app "
            "or through your helper."
        ),
    ),
    "channel.file_in_app": Bilingual(
        ta="உங்கள் கோப்பு தயார். குரல் செயலியில் திறக்கலாம்.",
        en="Your file is ready. You can open it in the Kural app.",
    ),
    "channel.still_working": Bilingual(
        ta="இன்னும் வேலை செய்கிறேன். 'நிறுத்து' என்று சொன்னால் நிறுத்துகிறேன்.",
        en="I'm still working on it. Say 'stop' to stop.",
    ),
    "channel.not_linked": Bilingual(
        ta="இந்த எண் குரல் கணக்குடன் இணைக்கப்படவில்லை. குரல் செயலியின் 'இணைப்புகள்' பகுதியில் இணைக்கலாம்.",
        en=(
            "This number isn't linked to a Kural account. You can link it under Channels "
            "in the Kural app."
        ),
    ),
    "channel.secret_link": Bilingual(
        ta=("பாதுகாப்பாக உள்ளிட இந்த இணைப்பைத் திறந்து குரல் செயலியில் உள்நுழையுங்கள் (5 நிமிடம் மட்டும்): {link}"),
        en=(
            "To type it safely, open this link and sign in to the Kural app "
            "(5 minutes only): {link}"
        ),
    ),
    "channel.confirm_link": Bilingual(
        ta=(
            "இதைச் சமர்ப்பிக்க, இந்த இணைப்பைத் திறந்து குரல் செயலியில் உறுதிப்படுத்துங்கள் "
            "(5 நிமிடம் மட்டும்), அல்லது உங்கள் உதவியாளரிடம் கேளுங்கள். இங்கே 'ஆம்' போதாது: {link}"
        ),
        en=(
            "To submit this, open this link and confirm in the Kural app (5 minutes only), "
            "or ask your helper. A yes here isn't enough: {link}"
        ),
    ),
    "channel.linked": Bilingual(
        ta="இந்த எண் உங்கள் குரல் கணக்குடன் இணைக்கப்பட்டது. என்ன செய்ய வேண்டும் என்று சொல்லுங்கள்.",
        en="This number is now linked to your Kural account. Tell me what you'd like to do.",
    ),
    "channel.link_failed": Bilingual(
        ta="அந்த இணைப்புக் குறியீடு சரியில்லை அல்லது காலாவதியாகிவிட்டது. செயலியில் புதியதைப் பெறுங்கள்.",
        en="That link code is wrong or has expired. Please get a new one in the Kural app.",
    ),
    "channel.unlink_ask": Bilingual(
        ta="இந்த எண்ணை உங்கள் குரல் கணக்கிலிருந்து நீக்கவா? 'ஆம்' அல்லது 'இல்லை' என்று சொல்லுங்கள்.",
        en="Unlink this number from your Kural account? Say yes or no.",
    ),
    "channel.unlinked": Bilingual(
        ta="இந்த எண் நீக்கப்பட்டது. மீண்டும் இணைக்க குரல் செயலியைப் பயன்படுத்துங்கள்.",
        en="This number is unlinked. Use the Kural app to link it again.",
    ),
    "channel.unlink_kept": Bilingual(
        ta="சரி, இணைப்பு அப்படியே உள்ளது.",
        en="Okay, the link stays as it is.",
    ),
    "document.refused": Bilingual(
        ta=(
            "இந்தக் கோப்பைப் படிக்க முடியவில்லை. PDF அல்லது தெளிவான புகைப்படம் "
            "அனுப்புங்கள், 5 MB-க்குள், 10 பக்கங்களுக்குள்."
        ),
        en=(
            "I couldn't read this file. Please send a PDF or a clear photo, "
            "under 5 MB and 10 pages."
        ),
    ),
    "document.deleted": Bilingual(ta="அந்த ஆவணத்தை நீக்கிவிட்டேன்.", en="I've deleted that document."),
    "reminder.declined": Bilingual(ta="சரி, நினைவூட்டல் வேண்டாம்.", en="Okay, no reminder."),
    "reminder.no_safe_word": Bilingual(
        ta=(
            "நினைவூட்டலுக்கு முன், குரல் செயலியில் ஒரு பாதுகாப்புச் சொல்லை அமையுங்கள். "
            "ஒவ்வொரு நினைவூட்டலிலும் அதைச் சொல்வேன், போலிச் செய்திகளைக் கண்டுகொள்ள."
        ),
        en=(
            "Before I can remind you, set a safe word in the Kural app. I say it in every "
            "reminder, so you can tell a fake message from me."
        ),
    ),
    "reminder.no_address": Bilingual(
        ta="நினைவூட்டல்களை குரல் செயலியில் இயக்குங்கள், பிறகு மீண்டும் கேளுங்கள்.",
        en="Turn on reminders in the Kural app first, then ask me again.",
    ),
    "reminder.too_late": Bilingual(
        ta="கடைசி தேதி மிக அருகில் உள்ளது; நினைவூட்ட நேரம் இல்லை.",
        en="The due date is too close for a reminder.",
    ),
    "reminder.too_many": Bilingual(
        ta="ஏற்கெனவே நிறைய நினைவூட்டல்கள் உள்ளன. சிலவற்றை நீக்கிவிட்டு மீண்டும் கேளுங்கள்.",
        en="You already have a lot of reminders. Remove some, then ask again.",
    ),
    "reminder.failed": Bilingual(
        ta="நினைவூட்டலை அமைக்க முடியவில்லை.", en="I couldn't set that reminder."
    ),
    "reminder.stopped": Bilingual(
        ta="எல்லா நினைவூட்டல்களையும் நிறுத்திவிட்டேன்.", en="I've stopped all your reminders."
    ),
    "reminder.none_to_stop": Bilingual(
        ta="நிறுத்த வேண்டிய நினைவூட்டல் எதுவும் இல்லை.", en="You have no reminders to stop."
    ),
    "document.none": Bilingual(
        ta="நீக்க வேண்டிய ஆவணம் எதுவும் இல்லை.", en="There's no document to delete."
    ),
    "channel.unsupported": Bilingual(
        ta="மன்னிக்கவும், இதைப் புரிந்துகொள்ள முடியவில்லை. குரல் செய்தி அல்லது எழுத்தில் சொல்லுங்கள்.",
        en="Sorry, I can't understand that. Please send a voice note or text.",
    ),
    "channel.voice_failed": Bilingual(
        ta="மன்னிக்கவும், குரல் செய்தி கேட்கவில்லை. மீண்டும் அனுப்புங்கள்.",
        en="Sorry, I couldn't hear that voice note. Please send it again.",
    ),
    "channel.late": Bilingual(
        ta="உங்கள் செய்தி தாமதமாக வந்தது. தேவையென்றால் மீண்டும் அனுப்புங்கள்.",
        en="Your message reached me late. Please send it again if you still need it.",
    ),
    # ---- v2 phone calls
    "phone.greeting": Bilingual(
        ta=(
            "வணக்கம், இது குரல். தமிழுக்கு 1 அழுத்துங்கள். For English, press 2. "
            "மலையாளம் 3, தெலுங்கு 4, கன்னடம் 5. மீண்டும் கேட்க நட்சத்திரம் அழுத்துங்கள்."
        ),
        en=(
            "Vanakkam, this is Kural. For Tamil, press 1. For English, press 2. "
            "Malayalam 3, Telugu 4, Kannada 5. Press star to hear this again."
        ),
    ),
    "phone.enter_link_code": Bilingual(
        ta=(
            "இந்த எண் இணைக்கப்படவில்லை. குரல் செயலியின் இணைப்புகள் பகுதியில் உள்ள 6 இலக்கக் குறியீட்டை அழுத்துங்கள்."
        ),
        en=("This number isn't linked. Key in the 6-digit code from Channels in the Kural app."),
    ),
    "phone.no_pin": Bilingual(
        ta="முதலில் குரல் செயலியின் இணைப்புகள் பகுதியில் தொலைபேசி PIN அமையுங்கள். நன்றி.",
        en="Please set a phone PIN under Channels in the Kural app first. Goodbye.",
    ),
    "phone.enter_pin": Bilingual(
        ta="உங்கள் தொலைபேசி PIN-ஐ அழுத்தி, பிறகு ஹாஷ் அழுத்துங்கள். சொல்ல வேண்டாம்.",
        en="Key in your phone PIN, then press hash. Please don't say it aloud.",
    ),
    "phone.pin_wrong": Bilingual(
        ta="PIN சரியில்லை. மீண்டும் அழுத்துங்கள்.",
        en="That PIN isn't right. Please try again.",
    ),
    "phone.pin_locked": Bilingual(
        ta="PIN பூட்டப்பட்டது. பிறகு முயலுங்கள், அல்லது உங்கள் உதவியாளரிடம் கேளுங்கள். நன்றி.",
        en="Your PIN is locked. Please try later, or ask your helper. Goodbye.",
    ),
    "phone.ready": Bilingual(
        ta="சரி. என்ன செய்ய வேண்டும் என்று சொல்லுங்கள்.",
        en="Okay. Tell me what you'd like to do.",
    ),
    "phone.still_there": Bilingual(
        ta="இருக்கிறீர்களா? என்ன வேண்டும் என்று சொல்லுங்கள், அல்லது மீண்டும் கேட்க நட்சத்திரம் அழுத்துங்கள்.",
        en="Are you still there? Tell me what you need, or press star to hear it again.",
    ),
    "phone.goodbye": Bilingual(ta="நன்றி, வணக்கம்.", en="Thank you. Goodbye."),
    "phone.over_quota": Bilingual(
        ta="இன்றைய அழைப்பு நேரம் முடிந்துவிட்டது. நாளை அழையுங்கள், அல்லது குரல் செயலியைப் பயன்படுத்துங்கள்.",
        en="You've used today's call time. Please call tomorrow, or use the Kural app.",
    ),
    "phone.busy": Bilingual(
        ta="குரல் இப்போது பிஸியாக உள்ளது. சிறிது நேரம் கழித்து அழையுங்கள்.",
        en="Kural is busy right now. Please call again a little later.",
    ),
    "phone.time_up": Bilingual(
        ta="அழைப்பு நேரம் முடிந்தது. மீண்டும் அழைக்கலாம்.",
        en="This call has reached its time limit. You can call again.",
    ),
    "phone.confirm_keys": Bilingual(
        ta="ஆம் என்றால் 1, இல்லை என்றால் 2 அழுத்துங்கள், அல்லது சொல்லுங்கள்.",
        en="Press 1 or say yes; press 2 or say no.",
    ),
    "phone.secret_keys": Bilingual(
        ta="கீபேடில் அழுத்தி, பிறகு ஹாஷ் அழுத்துங்கள். சொல்ல வேண்டாம்.",
        en="Key it in on the keypad, then press hash. Please don't say it aloud.",
    ),
    "phone.didnt_hear": Bilingual(
        ta="மன்னிக்கவும், கேட்கவில்லை. மீண்டும் சொல்லுங்கள்.",
        en="Sorry, I didn't catch that. Please say it again.",
    ),
    # ---- v2 languages
    "lang.name.ta": Bilingual(ta="தமிழ்", en="Tamil"),
    "lang.name.en": Bilingual(ta="ஆங்கிலம்", en="English"),
    "lang.switched": Bilingual(ta="சரி, இனி தமிழில் பேசுகிறேன்.", en="Okay, I'll speak English now."),
    "lang.unavailable": Bilingual(
        ta="{name} இன்னும் தயாராகவில்லை. இப்போதைக்கு தமிழ் அல்லது ஆங்கிலத்தில் பேசலாம்.",
        en="{name} isn't ready yet. For now we can talk in Tamil or English.",
    ),
    # ---- v2 form copilot (docs/form-copilot.md) --------------------------------------
    "form.question": Bilingual(ta="கேள்வி {n} / {total}.", en="Question {n} of {total}."),
    "form.heard": Bilingual(
        ta="{label}: {value} என்று பதிவு செய்தேன்.", en="I have {label}: {value}."
    ),
    "form.retry": Bilingual(
        ta="அது இந்தக் கேள்விக்குப் பொருந்தவில்லை.", en="That doesn't fit this question."
    ),
    "form.required": Bilingual(
        ta="இந்தக் கேள்வி அவசியம்; தவிர்க்க முடியாது.",
        en="This one is needed; it can't be skipped.",
    ),
    "form.skipped": Bilingual(ta="தவிர்த்தேன்.", en="Skipped."),
    "form.first": Bilingual(ta="இது முதல் கேள்வி.", en="This is the first question."),
    "form.done": Bilingual(
        ta="அதுதான் கடைசிக் கேள்வி. 'தயார்' என்று சொன்னால் தளத்தில் படிவத்தை நிரப்புவேன்; "
        "அனுப்பும் முன் எல்லாவற்றையும் படித்துக் காட்டி உங்கள் ஒப்புதலைக் கேட்பேன். "
        "ஒரு பதிலை மாற்ற 'மாற்று' என்றும் அதன் பெயரையும் சொல்லுங்கள்.",
        en="That was the last question. Say 'ready' and I'll fill in the form on the site; "
        "before anything is sent I'll read it all back and ask for your yes. "
        "To fix an answer, say 'change' and its name.",
    ),
    "form.which_field": Bilingual(
        ta="எந்தப் பதிலை மாற்ற வேண்டும்? உதாரணமாக 'மாற்று கைபேசி எண்' என்று சொல்லுங்கள்.",
        en="Which answer should I change? For example, say 'change mobile number'.",
    ),
    "form.attach": Bilingual(
        ta="இதை ஆப்பில் இணைக்கலாம், அல்லது இங்கே படமாகவோ PDF ஆகவோ அனுப்பலாம்.",
        en="You can attach it in the app, or send it here as a photo or PDF.",
    ),
    "form.attach_elsewhere": Bilingual(
        ta="இதற்கு ஒரு கோப்பு தேவை. உங்கள் பதில்கள் சேமிக்கப்பட்டுள்ளன; Kural ஆப்பில் அல்லது "
        "வாட்ஸ்அப்பில் இணைத்துத் தொடருங்கள்.",
        en="This needs a file. Your answers are saved; attach it in the Kural app or on "
        "WhatsApp and carry on there.",
    ),
    "form.file_refused": Bilingual(
        ta="அந்தக் கோப்பை ஏற்க முடியவில்லை. 10 MB-க்குள் உள்ள PDF அல்லது படத்தை அனுப்புங்கள்.",
        en="I can't use that file. Please send a PDF or a picture under 10 MB.",
    ),
    "form.file_missing": Bilingual(
        ta="இணைத்த கோப்பு காலாவதியாகிவிட்டது. தயவுசெய்து மீண்டும் இணைக்கவும்.",
        en="The attached file has expired. Please attach it again.",
    ),
    "form.resumed": Bilingual(
        ta="சேமித்த விண்ணப்பம் உள்ளது: {total} கேள்விகளில் {n} பதில்கள். தொடரலாம்.",
        en="You have a saved application with {n} of {total} answers. Let's carry on.",
    ),
    "form.saved": Bilingual(
        ta="உங்கள் பதில்கள் {days} நாட்களுக்குச் சேமிக்கப்பட்டுள்ளன. தொடர, படிவத்தின் பெயரை மீண்டும் சொல்லுங்கள்.",
        en="Your answers are saved for {days} days. To carry on, say the form's name again.",
    ),
    "form.discarded": Bilingual(ta="விண்ணப்பத்தை நீக்கினேன்.", en="I've deleted the application."),
    "form.expired": Bilingual(ta="அந்த விண்ணப்பம் காலாவதியாகிவிட்டது.", en="That application has expired."),
    "form.sent_to_site": Bilingual(
        ta="இப்போது தளத்தில் படிவத்தை நிரப்புகிறேன்.", en="Filling in the form on the site now."
    ),
    # v2 explore mode (docs/explore-mode.md). {site} is the registry's own name for the
    # site, never page text.
    "explore.offer": Bilingual(
        ta="இதற்கு என்னிடம் தயாரான வழி இல்லை. {site} இல் பார்த்து, கிடைப்பதைப் "
        "படித்துச் சொல்லட்டுமா? நான் எதையும் நிரப்பவோ அனுப்பவோ மாட்டேன்.",
        en="I don't have a ready skill for that. Shall I look on {site} and read you what "
        "I find? I won't fill in or send anything.",
    ),
    "explore.looking": Bilingual(
        ta="{site} இல் பார்க்கிறேன். கொஞ்சம் பொறுங்கள்.",
        en="Looking on {site}. Please wait.",
    ),
    "explore.not_found": Bilingual(
        ta="{site} இல் பார்த்தேன், ஆனால் உறுதியாகப் படித்துச் சொல்லக்கூடிய தேதியோ "
        "தொகையோ கிடைக்கவில்லை. உங்கள் உதவியாளரிடம் கேட்கலாம்.",
        en="I looked on {site}, but couldn't find a date or amount I can read out safely. "
        "You could ask your helper.",
    ),
    "explore.declined": Bilingual(ta="சரி, பார்க்கவில்லை.", en="Okay, I won't look."),
    "explore.busy": Bilingual(
        ta="இப்போது நிறைய முறை பார்த்துவிட்டேன். சிறிது நேரம் கழித்து முயற்சிக்கவும்.",
        en="I've looked a lot just now. Please try again a little later.",
    ),
    "error.generic": Bilingual(ta="மன்னிக்கவும், ஏதோ தவறு நடந்தது.", en="Sorry, something went wrong."),
}


def t(key: str) -> Bilingual:
    return MESSAGES[key]


def pick(msg: Bilingual, lang: Lang) -> str:
    return msg.ta if lang == "ta" else msg.en
